# Phase 4: Intermediate code
#
# Turns the checked syntax tree into THREE-ADDRESS CODE (TAC): a list of very
# small instructions where each one does at most ONE operation, like
#
#     #t0 = load.i * 2
#     load.x = #t0 + 1
#
# That is exactly what Minecraft can do: one scoreboard command = one
# operation. So (a + b) * 2 becomes two instructions, which later become two
# scoreboard commands.
#
# The instructions are grouped into BASIC BLOCKS. A basic block is a list of
# instructions that always runs from top to bottom, and ends with a jump:
#     goto L                       always continue at block L
#     branch c ? L1 : L2           continue at L1 if c is 1, otherwise at L2
#     return                       go back to whoever called this function
# Minecraft has no jumps, but it has functions, so later every basic block
# becomes its own .mcfunction file and a jump becomes a function call.
#
# Translation rules (one tree walk, O(n) in the size of the program):
#   x = expr            -> instructions for expr, then  x = result
#   a + b               -> code for a, code for b, then  #tN = a + b
#   -a / not a          ->  #tN = 0 - a  /  #tN = a == 0
#   true / false        ->  1 / 0
#   if c { A } else { B }
#                       -> code for c; branch c ? then : else
#                          then: A; goto end    else: B; goto end    end: ...
#   while c { A }       -> goto cond
#                          cond: code for c; branch c ? body : end
#                          body: A; goto cond
#                          end: ...
#   f(a, b)             -> code for a and b; f.a = a; f.b = b; call f; #tN = f.#ret
#   return v            -> f.#ret = v; return
#
# Names:
#   - user variables use the slot from the semantic check: "load.i", "square.n", "g"
#   - temporaries are "#t0", "#t1", ... numbered across the WHOLE program, so two
#     functions never share one (all scoreboard values are global in Minecraft)
#   - a function's return value goes in "<name>.#ret"
#   "#" can't appear in a Blocky identifier, so these never clash with user names.

from dataclasses import dataclass, field

from .nodes import (FnDecl, Event, VarDecl, Assign, If, While, Return,
                    Number, String, Bool, Name, Call, BinOp, UnaryOp)


# ---------- instructions ----------
# An "operand" is either an int (a constant) or a str (a variable name).

def show(operand):
    return str(operand)


@dataclass
class Copy:                 # dest = src
    dest: str
    src: object

    def __str__(self):
        return f"{self.dest} = {show(self.src)}"


@dataclass
class Compute:              # dest = a op b      op: + - * / % == != < <= > >= and or
    op: str
    dest: str
    a: object
    b: object

    def __str__(self):
        return f"{self.dest} = {show(self.a)} {self.op} {show(self.b)}"


@dataclass
class CallFn:               # run another function (arguments are copied in before)
    name: str

    def __str__(self):
        return f"call {self.name}"


@dataclass
class Say:                  # parts: ("text", "abc") | ("int", operand) | ("bool", operand)
    parts: list

    def __str__(self):
        shown = []
        for kind, value in self.parts:
            shown.append(repr(value) if kind == "text" else f"{show(value)}:{kind}")
        return "say " + ", ".join(shown)


@dataclass
class SetBlock:
    x: object
    y: object
    z: object
    block: str

    def __str__(self):
        return f"setblock {show(self.x)} {show(self.y)} {show(self.z)} {self.block}"


@dataclass
class Fill:                 # fills the box between two corners
    x1: object
    y1: object
    z1: object
    x2: object
    y2: object
    z2: object
    block: str

    def corners(self):
        return [self.x1, self.y1, self.z1, self.x2, self.y2, self.z2]

    def __str__(self):
        return "fill " + " ".join(show(v) for v in self.corners()) + f" {self.block}"


@dataclass
class Summon:
    entity: str
    x: object
    y: object
    z: object

    def __str__(self):
        return f"summon {self.entity} {show(self.x)} {show(self.y)} {show(self.z)}"


@dataclass
class Give:
    item: str
    count: object

    def __str__(self):
        return f"give {self.item} {show(self.count)}"


# --- the three ways a block can end ---

@dataclass
class Goto:
    target: str

    def __str__(self):
        return f"goto {self.target}"


@dataclass
class Branch:               # if cond == 1 go to if_true, else go to if_false
    cond: object
    if_true: str
    if_false: str

    def __str__(self):
        return f"branch {show(self.cond)} ? {self.if_true} : {self.if_false}"


@dataclass
class BranchCmp:            # made by the optimizer: go to if_true if (a op b), else if_false
    op: str                 # == != < <= > >=
    a: object
    b: object
    if_true: str
    if_false: str

    def __str__(self):
        return f"branch {show(self.a)} {self.op} {show(self.b)} ? {self.if_true} : {self.if_false}"


@dataclass
class Ret:
    def __str__(self):
        return "return"


ENDS_BLOCK = (Goto, Branch, BranchCmp, Ret)


# ---------- blocks and units ----------

@dataclass
class Block:
    label: str
    instrs: list = field(default_factory=list)

    def is_finished(self):
        return bool(self.instrs) and isinstance(self.instrs[-1], ENDS_BLOCK)


@dataclass
class Unit:
    """One piece of code that becomes a Minecraft function: a user function,
    an 'on load' / 'on tick' block, or the global variable setup ("init")."""
    name: str               # "square", "load", "tick", "init", ...
    kind: str               # "function", "load", "tick" or "init"
    params: list            # parameter slots, e.g. ["square.n"]
    blocks: list            # the first block is where it starts
    returns: str = "void"   # "int", "bool" or "void"

    def instr_count(self):
        return sum(len(b.instrs) for b in self.blocks)


@dataclass
class IRProgram:
    units: list             # init first, then functions (callees first), then events

    def instr_count(self):
        return sum(u.instr_count() for u in self.units)


def ret_slot(fn_name):
    return fn_name + ".#ret"


# ---------- the translator ----------

class IRBuilder:
    def __init__(self, check_result):
        self.functions = check_result.functions
        self.temp_count = 0         # shared by the whole program
        self.blocks = []
        self.current = None
        self.label_count = 0
        self.unit_name = None

    # --- helpers ---

    def new_temp(self):
        name = f"#t{self.temp_count}"
        self.temp_count += 1
        return name

    def start_block(self, label):
        block = Block(label)
        self.blocks.append(block)
        self.current = block
        return block

    def emit(self, instr):
        self.current.instrs.append(instr)

    def jump_to(self, label):
        # end the current block with a goto, unless it already ended (e.g. with a return)
        if not self.current.is_finished():
            self.emit(Goto(label))

    def new_unit(self, name, kind, params, body, returns="void"):
        self.blocks = []
        self.label_count = 0
        self.unit_name = name
        self.start_block("entry")
        for s in body:
            self.stmt(s)
        if not self.current.is_finished():
            self.emit(Ret())
        return Unit(name, kind, params, self.blocks, returns)

    # --- whole program ---

    def program(self, prog, order):
        units = []

        globals_ = [i for i in prog.items if isinstance(i, VarDecl)]
        units.append(self.new_unit("init", "init", [], globals_))

        fns = {i.name: i for i in prog.items if isinstance(i, FnDecl)}
        for name in order:          # callees first, same order as the semantic check
            fn = fns[name]
            params = [name + "." + p for p in fn.params]
            units.append(self.new_unit(name, "function", params, fn.body,
                                       self.functions[name].return_type))

        seen = {}
        for ev in [i for i in prog.items if isinstance(i, Event)]:
            # two 'on load' blocks become units "load" and "load_2"
            seen[ev.kind] = seen.get(ev.kind, 0) + 1
            name = ev.kind if seen[ev.kind] == 1 else f"{ev.kind}_{seen[ev.kind]}"
            units.append(self.new_unit(name, ev.kind, [], ev.body))

        return IRProgram(units)

    # --- statements ---

    def stmt(self, s):
        if isinstance(s, (VarDecl, Assign)):
            value = self.expr(s.value)
            self.emit(Copy(s.slot, value))

        elif isinstance(s, If):
            # labels become file names later, so keep them readable: if_then_3, while_body_4 ...
            self.label_count += 1
            n = self.label_count
            then_label = f"if_then_{n}"
            else_label = f"if_else_{n}"
            end_label = f"if_end_{n}"

            cond = self.expr(s.cond)
            if s.else_body:
                self.emit(Branch(cond, then_label, else_label))
            else:
                self.emit(Branch(cond, then_label, end_label))

            self.start_block(then_label)
            for x in s.then_body:
                self.stmt(x)
            self.jump_to(end_label)

            if s.else_body:
                self.start_block(else_label)
                for x in s.else_body:
                    self.stmt(x)
                self.jump_to(end_label)

            self.start_block(end_label)

        elif isinstance(s, While):
            self.label_count += 1
            n = self.label_count
            cond_label = f"while_cond_{n}"
            body_label = f"while_body_{n}"
            end_label = f"while_end_{n}"

            self.jump_to(cond_label)
            self.start_block(cond_label)
            cond = self.expr(s.cond)
            self.emit(Branch(cond, body_label, end_label))

            self.start_block(body_label)
            for x in s.body:
                self.stmt(x)
            self.jump_to(cond_label)

            self.start_block(end_label)

        elif isinstance(s, Return):
            if s.value is not None:
                self.emit(Copy(ret_slot(self.unit_name), self.expr(s.value)))
            self.emit(Ret())
            # anything written after a return can never run, but it still needs a
            # block to go in. The optimizer deletes these unreachable blocks later.
            self.label_count += 1
            self.start_block(f"after_return_{self.label_count}")

        elif isinstance(s, Call):
            self.call(s, want_result=False)

    # --- expressions: return the operand that holds the value ---

    def expr(self, e):
        if isinstance(e, Number):
            return e.value
        if isinstance(e, Bool):
            return 1 if e.value else 0
        if isinstance(e, Name):
            return e.slot
        if isinstance(e, Call):
            return self.call(e, want_result=True)
        if isinstance(e, UnaryOp):
            a = self.expr(e.operand)
            t = self.new_temp()
            if e.op == "-":
                self.emit(Compute("-", t, 0, a))
            else:  # not
                self.emit(Compute("==", t, a, 0))
            return t
        if isinstance(e, BinOp):
            # note: 'and' / 'or' always evaluate both sides (no short-circuit)
            a = self.expr(e.left)
            b = self.expr(e.right)
            t = self.new_temp()
            self.emit(Compute(e.op, t, a, b))
            return t
        raise ValueError(f"can't translate {type(e).__name__}")

    def call(self, node, want_result):
        name = node.name

        if name == "say":
            parts = []
            for a in node.args:
                if isinstance(a, String):
                    parts.append(("text", a.value))
                else:
                    parts.append((a.type, self.expr(a)))     # a.type is "int" or "bool"
            self.emit(Say(parts))
            return None

        if name == "setblock":
            x, y, z = (self.expr(a) for a in node.args[:3])
            self.emit(SetBlock(x, y, z, node.args[3].value))
            return None

        if name == "fill":
            corners = [self.expr(a) for a in node.args[:6]]
            self.emit(Fill(*corners, node.args[6].value))
            return None

        if name == "summon":
            x, y, z = (self.expr(a) for a in node.args[1:])
            self.emit(Summon(node.args[0].value, x, y, z))
            return None

        if name == "give":
            self.emit(Give(node.args[0].value, self.expr(node.args[1])))
            return None

        # user function: work out ALL arguments first, then copy them into the
        # parameter slots (so f(g(1), 2) can't overwrite f's params halfway)
        values = [self.expr(a) for a in node.args]
        for param, value in zip(self.functions[name].params, values):
            self.emit(Copy(name + "." + param, value))
        self.emit(CallFn(name))
        if want_result:
            t = self.new_temp()
            self.emit(Copy(t, ret_slot(name)))
            return t
        return None


def build_ir(program, check_result):
    """Checked Program node -> IRProgram."""
    return IRBuilder(check_result).program(program, check_result.order)


def show_ir(ir):
    """Text form of the IR (used by `python -m blocky ir`)."""
    lines = []
    for u in ir.units:
        if u.kind == "function":
            params = ", ".join(p.split(".", 1)[1] for p in u.params)
            lines.append(f"function {u.name}({params}) -> {u.returns}")
        else:
            lines.append(f"{u.kind} {u.name}" if u.kind != u.name else u.kind)
        for b in u.blocks:
            lines.append(f"  {b.label}:")
            for ins in b.instrs:
                lines.append(f"    {ins}")
        lines.append("")
    lines.append(f"total: {ir.instr_count()} instructions in "
                 f"{sum(len(u.blocks) for u in ir.units)} blocks")
    return "\n".join(lines)