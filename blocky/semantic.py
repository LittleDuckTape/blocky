# Phase 3: Semantic check
#
# The parser only checks that the code has the right SHAPE. This phase checks
# that it MAKES SENSE. Minecraft never complains about wrong commands at
# runtime, it just does the wrong thing, so every mistake has to be caught here.
# The rules are in docs/LANGUAGE.md section 5.
#
# What it checks:
#   - every variable is declared before it is used, and only declared once
#   - types: math needs int, conditions need bool, strings can't be stored
#   - functions and built-ins get the right number and type of arguments
#   - no recursion (Minecraft has no call stack, see below)
#   - a function that returns a value returns it on every path
#
# How it works:
#   1. Collect all function declarations.
#   2. Build the call graph (which function calls which) and run a depth-first
#      search on it. If the DFS finds a cycle, that is recursion -> error.
#      The DFS also gives us an order where every function comes AFTER the
#      functions it calls (post-order). O(V + E) for V functions, E calls.
#   3. Check global variables, then functions in that order, then events.
#      Because callees are checked first, we always know a function's
#      return type before we see a call to it.
#   4. While checking, every expression node gets a `.type` and every variable
#      gets a `.slot` (its scoreboard name), which the code generator uses.
#
# A symbol table (a stack of dicts, one per block) keeps track of variables.
# Lookups are O(depth of nesting), so the whole check is O(n) in program size.

import re

from .errors import BlockyError
from .nodes import (Program, FnDecl, Event, VarDecl, Assign, If, While, Return,
                    Number, String, Bool, Name, Call, BinOp, UnaryOp)

# Built-in commands and their parameter kinds.
#   "int"            -> any int expression
#   "block", "entity", "item" -> a Minecraft id in quotes, like "gold_block"
# say() is special: it takes one or more values of any type.
BUILTINS = {
    "say":      None,
    "setblock": ["int", "int", "int", "block"],
    "fill":     ["int", "int", "int", "int", "int", "int", "block"],
    "summon":   ["entity", "int", "int", "int"],
    "give":     ["item", "int"],
}

# minecraft ids are lowercase, with an optional namespace: gold_block, minecraft:gold_block
# block ids can also have block states in [ ]: oak_leaves[persistent=true]
ID_PATTERN = re.compile(r"^([a-z0-9_.-]+:)?[a-z0-9_./-]+$")
BLOCK_PATTERN = re.compile(r"^([a-z0-9_.-]+:)?[a-z0-9_./-]+(\[[a-z0-9_]+=[a-z0-9_]+(,[a-z0-9_]+=[a-z0-9_]+)*\])?$")

# Minecraft refuses a /fill that covers more than this many blocks
FILL_LIMIT = 32768

MATH_OPS = {"+", "-", "*", "/", "%"}
ORDER_OPS = {"<", "<=", ">", ">="}
EQUALITY_OPS = {"==", "!="}
LOGIC_OPS = {"and", "or"}


class FnInfo:
    def __init__(self, node):
        self.node = node
        self.name = node.name
        self.params = node.params          # all parameters are int
        self.return_type = None            # "int", "bool" or "void", filled in when checked


class CheckResult:
    """What the later phases need to know after the check."""
    def __init__(self, functions, order, variables):
        self.functions = functions     # name -> FnInfo
        self.order = order             # function names, callees first
        self.variables = variables     # slot name -> type


def find_calls(node, out):
    """Collect every Call node inside a node or list of nodes."""
    if isinstance(node, list):
        for item in node:
            find_calls(item, out)
    elif hasattr(node, "__dataclass_fields__"):
        if isinstance(node, Call):
            out.append(node)
        for value in vars(node).values():
            find_calls(value, out)
    return out


def always_returns(stmts):
    """True if this list of statements returns on every path.
    One statement that always returns is enough: anything after it can't run."""
    for s in stmts:
        if isinstance(s, Return):
            return True
        if isinstance(s, If) and s.else_body:
            if always_returns(s.then_body) and always_returns(s.else_body):
                return True
    return False   # a while loop might run 0 times, so it doesn't count


class Checker:
    def __init__(self):
        self.functions = {}
        self.variables = {}
        self.scopes = []           # stack of {name: (type, slot, line)}
        self.prefix = ""           # slot prefix: "" for globals, "square." inside square, "load." in on load
        self.current_fn = None     # FnInfo while checking a function body
        self.returns = []          # (type, node) of every return in the current function
        self.in_global = False     # True while checking a global variable's value

    def error(self, msg, node):
        raise BlockyError("semantic", msg, node.line, node.col)

    # ---------- whole program ----------

    def check_program(self, prog):
        globals_ = [i for i in prog.items if isinstance(i, VarDecl)]
        fns = [i for i in prog.items if isinstance(i, FnDecl)]
        events = [i for i in prog.items if isinstance(i, Event)]

        # 1. collect functions
        for fn in fns:
            if fn.name in BUILTINS:
                self.error(f"'{fn.name}' is a built-in command, pick another function name", fn)
            if fn.name in self.functions:
                self.error(f"function '{fn.name}' is already defined "
                           f"(line {self.functions[fn.name].node.line})", fn)
            if len(set(fn.params)) != len(fn.params):
                self.error(f"function '{fn.name}' has two parameters with the same name", fn)
            self.functions[fn.name] = FnInfo(fn)

        # 2. call graph + recursion check
        order = self.call_order()

        # 3. globals, then functions (callees first), then events
        self.scopes = [{}]
        self.in_global = True
        for g in globals_:
            self.stmt(g)
        self.in_global = False

        for name in order:
            self.check_function(self.functions[name])

        for ev in events:
            self.check_event(ev)

        return CheckResult(self.functions, order, self.variables)

    def call_order(self):
        # graph: function name -> list of Call nodes to other user functions
        graph = {}
        for name, info in self.functions.items():
            calls = find_calls(info.node.body, [])
            graph[name] = [c for c in calls if c.name in self.functions]

        order = []
        state = {}   # name -> "visiting" (on the DFS path right now) or "done"

        def visit(name, path):
            state[name] = "visiting"
            for call in graph[name]:
                callee = call.name
                if state.get(callee) == "visiting":
                    # found a cycle: the part of the path from callee to here
                    cycle = path[path.index(callee):] + [callee]
                    self.error("recursion is not allowed (" + " -> ".join(cycle) + "). "
                               "Minecraft has no call stack, use a while loop instead", call)
                if callee not in state:
                    visit(callee, path + [callee])
            state[name] = "done"
            order.append(name)          # post-order: added after everything it calls

        for name in self.functions:
            if name not in state:
                visit(name, [name])
        return order

    def check_function(self, info):
        self.current_fn = info
        self.returns = []
        self.prefix = info.name + "."
        params = {}
        for p in info.params:
            slot = self.prefix + p
            params[p] = ("int", slot, info.node.line)
            self.variables[slot] = "int"
        self.scopes.append(params)
        self.block(info.node.body, new_scope=False)
        self.scopes.pop()

        # all returns must agree: all with an int, all with a bool, or all empty
        kinds = {t for t, _ in self.returns}
        if len(kinds) > 1:
            first_type = self.returns[0][0]
            for t, node in self.returns:
                if t != first_type:
                    self.error(f"function '{info.name}' returns {first_type} on line "
                               f"{self.returns[0][1].line} but {t} here", node)
        info.return_type = self.returns[0][0] if self.returns else "void"

        if info.return_type != "void" and not always_returns(info.node.body):
            self.error(f"function '{info.name}' doesn't return a value on every path", info.node)
        self.current_fn = None

    def check_event(self, ev):
        self.prefix = ev.kind + "."
        self.block(ev.body)

    # ---------- variables ----------

    def lookup(self, name, node):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        if name in self.functions or name in BUILTINS:
            self.error(f"'{name}' is a function, call it with ( )", node)
        self.error(f"'{name}' is not declared (use 'var {name} = ...' first)", node)

    def declare(self, name, type_, node):
        # no shadowing: a name can't be declared again while the old one is still visible
        for scope in self.scopes:
            if name in scope:
                self.error(f"'{name}' is already declared on line {scope[name][2]}", node)
        slot = self.prefix + name
        self.scopes[-1][name] = (type_, slot, node.line)
        self.variables[slot] = type_
        return slot

    # ---------- statements ----------

    def block(self, stmts, new_scope=True):
        if new_scope:
            self.scopes.append({})
        for s in stmts:
            self.stmt(s)
        if new_scope:
            self.scopes.pop()

    def stmt(self, s):
        if isinstance(s, VarDecl):
            t = self.expr(s.value)
            if t == "string":
                self.error("strings can't be stored in variables "
                           "(a scoreboard can only hold numbers)", s.value)
            s.slot = self.declare(s.name, t, s)

        elif isinstance(s, Assign):
            var_type, slot, _ = self.lookup(s.name, s)
            t = self.expr(s.value)
            if t != var_type:
                self.error(f"'{s.name}' is {var_type}, can't assign {t} to it", s.value)
            s.slot = slot

        elif isinstance(s, If):
            self.condition(s.cond, "if")
            self.block(s.then_body)
            self.block(s.else_body)

        elif isinstance(s, While):
            self.condition(s.cond, "while")
            self.block(s.body)

        elif isinstance(s, Return):
            if self.current_fn is None:
                self.error("'return' can only be used inside a function", s)
            t = "void" if s.value is None else self.expr(s.value)
            if t == "string":
                self.error("functions can't return strings", s.value)
            self.returns.append((t, s))

        elif isinstance(s, Call):
            self.call(s)     # a call used as a statement may return nothing

        else:
            self.error(f"unknown statement {type(s).__name__}", s)

    def condition(self, cond, keyword):
        t = self.expr(cond)
        if t != "bool":
            self.error(f"the condition of '{keyword}' must be true/false, got {t} "
                       f"(did you mean something like x > 0?)", cond)

    # ---------- expressions ----------

    def expr(self, e):
        t = self.expr_type(e)
        e.type = t
        return t

    def expr_type(self, e):
        if isinstance(e, Number):
            return "int"
        if isinstance(e, Bool):
            return "bool"
        if isinstance(e, String):
            return "string"

        if isinstance(e, Name):
            var_type, slot, _ = self.lookup(e.name, e)
            e.slot = slot
            return var_type

        if isinstance(e, Call):
            t = self.call(e)
            if t == "void":
                self.error(f"'{e.name}' doesn't return a value, so it can't be used here", e)
            return t

        if isinstance(e, UnaryOp):
            t = self.expr(e.operand)
            if e.op == "-":
                self.need(t, "int", "unary '-'", e.operand)
                return "int"
            self.need(t, "bool", "'not'", e.operand)
            return "bool"

        if isinstance(e, BinOp):
            lt = self.expr(e.left)
            rt = self.expr(e.right)
            if e.op in MATH_OPS:
                self.need(lt, "int", f"'{e.op}'", e.left)
                self.need(rt, "int", f"'{e.op}'", e.right)
                if e.op in ("/", "%") and isinstance(e.right, Number) and e.right.value == 0:
                    self.error("division by zero", e.right)
                return "int"
            if e.op in ORDER_OPS:
                self.need(lt, "int", f"'{e.op}'", e.left)
                self.need(rt, "int", f"'{e.op}'", e.right)
                return "bool"
            if e.op in EQUALITY_OPS:
                if lt == "string" or rt == "string":
                    self.error("strings can't be compared", e)
                if lt != rt:
                    self.error(f"can't compare {lt} with {rt}", e)
                return "bool"
            if e.op in LOGIC_OPS:
                self.need(lt, "bool", f"'{e.op}'", e.left)
                self.need(rt, "bool", f"'{e.op}'", e.right)
                return "bool"

        self.error(f"unknown expression {type(e).__name__}", e)

    def need(self, got, wanted, what, node):
        if got != wanted:
            self.error(f"{what} needs {wanted}, got {got}", node)

    # ---------- calls ----------

    def call(self, node):
        name = node.name
        args = node.args

        if self.in_global:
            self.error("a global variable can't call a function, "
                       "give it a simple value and set it in 'on load' instead", node)

        # say(...) takes any number of ints, bools and strings
        if name == "say":
            if not args:
                self.error("say() needs at least one thing to print", node)
            for a in args:
                self.expr(a)
            return "void"

        # other built-ins
        if name in BUILTINS:
            kinds = BUILTINS[name]
            self.arg_count(name, len(kinds), node)
            for i, (a, kind) in enumerate(zip(args, kinds), start=1):
                if kind == "int":
                    self.need(self.expr(a), "int", f"argument {i} of {name}()", a)
                else:
                    # block/entity/item ids must be written directly as a string
                    if not isinstance(a, String):
                        self.error(f"argument {i} of {name}() must be a {kind} id in quotes, "
                                   f'like "gold_block"', a)
                    pattern = BLOCK_PATTERN if kind == "block" else ID_PATTERN
                    if not pattern.match(a.value):
                        self.error(f"'{a.value}' is not a valid {kind} id "
                                   f"(ids are lowercase, like gold_block or minecraft:stone)", a)
                    a.type = "string"
            if name == "fill":
                self.check_fill_size(args)
            return "void"

        # user functions
        if name not in self.functions:
            self.error(f"unknown function '{name}'", node)
        fn = self.functions[name]
        self.arg_count(name, len(fn.params), node)
        for i, a in enumerate(args, start=1):
            self.need(self.expr(a), "int", f"argument {i} of {name}()", a)
        return fn.return_type

    def check_fill_size(self, args):
        # only possible when all 6 corners are plain numbers; if they are
        # computed, a too-big fill just does nothing in Minecraft
        corners = args[:6]
        if not all(isinstance(a, Number) for a in corners):
            return
        x1, y1, z1, x2, y2, z2 = (a.value for a in corners)
        size = (abs(x2 - x1) + 1) * (abs(y2 - y1) + 1) * (abs(z2 - z1) + 1)
        if size > FILL_LIMIT:
            self.error(f"fill() covers {size} blocks, Minecraft allows at most {FILL_LIMIT}", args[0])

    def arg_count(self, name, expected, node):
        if len(node.args) != expected:
            self.error(f"{name}() takes {expected} argument{'s' if expected != 1 else ''}, "
                       f"got {len(node.args)}", node)


def check(program):
    """Check a Program node. Returns a CheckResult, or raises BlockyError."""
    return Checker().check_program(program)


def show_result(result):
    """Text summary used by `python -m blocky check`."""
    lines = ["check passed", "", "functions (callees first):"]
    if not result.order:
        lines.append("  (none)")
    for name in result.order:
        fn = result.functions[name]
        params = ", ".join(p + ": int" for p in fn.params)
        lines.append(f"  {name}({params}) -> {fn.return_type}")
    lines.append("")
    lines.append("variables (scoreboard slot -> type):")
    for slot, t in result.variables.items():
        lines.append(f"  ${slot:<20} {t}")
    return "\n".join(lines)