# Phase 5: Code generator
#
# Turns the intermediate code into a Minecraft datapack: a folder of
# .mcfunction files (one command per line) plus a pack.mcmeta file.
# The runtime model is in docs/LANGUAGE.md section 7.
#
# How each part of the IR becomes commands:
#
#   variables       every variable is a "fake player" on one scoreboard objective,
#                   e.g. load.i -> $load.i  (scoreboard players get $load.i squares)
#   d = a op b      copy a into d, then one scoreboard operation:
#                       d += b   d -= b   d *= b   d /= b   d %= b
#                   'and' / 'or' on 0/1 values are min / max:   d < b   d > b
#                   numbers on the right side of * / % need a scoreboard value,
#                   so they live in "constant" fake players like #c10
#   d = a < b       execute store success score d ... if score a < b
#                   (with a number: if score a matches ..9)
#   basic block     one .mcfunction file
#   goto L          return run function <L>
#   branch c ? T:F  execute if score c matches 1 run return run function <T>
#                   return run function <F>
#   branch a<b ? T:F  (made by the optimizer) the comparison goes straight into the execute:
#                   execute if score a < b run return run function <T>
#   return          return 1
#   call f          function <f's entry block>
#
#   Why "return run" everywhere: since Minecraft 1.20.3, "return run function X"
#   only stops the current file if X gives back a value. So every block ends
#   with a return: the last block of a function does "return 1", and every
#   jump passes that value back up. That way, after T has run, the rest of the
#   file (the jump to F) is skipped, like a real if/else.
#   say(...)        tellraw @a [...] with "score" parts, so numbers are read live
#   setblock with computed coordinates
#                   the values are copied into storage, then a MACRO function is
#                   called:   $setblock $(x) $(y) $(z) $(block)
#                   Minecraft fills in $(x)... when the line runs (1.20.2+).
#
# Every IR instruction becomes a fixed, small number of commands, so code
# generation is O(n) in the size of the IR.

import json
import os
import re

from .errors import BlockyError
from .ir import Copy, Compute, CallFn, Say, SetBlock, Fill, Summon, Give, Goto, Branch, BranchCmp, Ret

# Datapack version. 61 = Minecraft 1.21.4. The "supported" range makes the
# pack load without warnings on 1.21 (48) up to newer releases.
PACK_FORMAT = 61
MIN_FORMAT = 48
MAX_FORMAT = 999

SCRATCH = "$#scratch"          # spare variable for when d = a - d

ARITH = {"+": "+=", "-": "-=", "*": "*=", "/": "/=", "%": "%=",
         "and": "<", "or": ">"}            # min / max of two 0/1 values
COMPARE = {"<": "<", "<=": "<=", ">": ">", ">=": ">=", "==": "="}
FLIPPED = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}


def namespace_for(filename):
    # squares.bk -> "squares"  (namespaces can only use a-z 0-9 _ - .)
    stem = os.path.splitext(os.path.basename(filename))[0].lower()
    stem = re.sub(r"[^a-z0-9_.-]", "_", stem)
    return stem or "blocky"


class CodeGen:
    def __init__(self, ir, ns):
        self.ir = ir
        self.ns = ns                # namespace, also used as the objective name
        self.obj = ns
        self.files = {}             # path inside data/<ns>/function/ -> list of commands
        self.constants = set()      # numbers that need a #c<n> fake player
        self.macros_used = set()
        self.unit_paths = {}        # unit name -> folder, e.g. "square" -> "fn/square"
        self.say_count = 0

        for u in ir.units:
            if u.kind == "function":
                path = "fn/" + u.name.lower()     # function paths must be lowercase
            else:
                path = u.name                     # init, load, load_2, tick
            if path in self.unit_paths.values():
                raise BlockyError("codegen", f"function names '{u.name}' clash after "
                                  "making them lowercase, please rename one", 0, 0)
            self.unit_paths[u.name] = path

    # ---------- small helpers ----------

    def holder(self, operand):
        # IR variable name -> scoreboard fake player
        return "$" + operand

    def func(self, unit_name, label):
        return f"{self.ns}:{self.unit_paths[unit_name]}/{label}"

    def const_holder(self, n):
        self.constants.add(n)
        return f"#c{n}"

    def score(self, name):
        return f"{name} {self.obj}"           # "$load.i squares"

    # ---------- whole datapack ----------

    def generate(self):
        for unit in self.ir.units:
            for block in unit.blocks:
                path = f"{self.unit_paths[unit.name]}/{block.label}"
                cmds = []
                for ins in block.instrs:
                    cmds += self.instr(ins, unit)
                self.files[path] = cmds

        # run.mcfunction: set up the scoreboard, then init and every 'on load'
        # (runs automatically on /reload, or by hand with /function <ns>:run)
        setup = [f"scoreboard objectives add {self.obj} dummy"]
        for n in sorted(self.constants):
            setup.append(f"scoreboard players set #c{n} {self.obj} {n}")
        for u in self.ir.units:
            if u.kind in ("init", "load"):
                setup.append(f"function {self.func(u.name, 'entry')}")
        self.files["run"] = setup

        ticks = [f"function {self.func(u.name, 'entry')}"
                 for u in self.ir.units if u.kind == "tick"]
        if ticks:
            self.files["tick"] = ticks

        macro_lines = {
            "setblock": "$setblock $(x) $(y) $(z) $(block)",
            "fill": "$fill $(x1) $(y1) $(z1) $(x2) $(y2) $(z2) $(block)",
            "summon": "$summon $(entity) $(x) $(y) $(z)",
            "give": "$give @a $(item) $(count)",
        }
        for m in sorted(self.macros_used):
            self.files["macro/" + m] = [macro_lines[m]]
        return self

    # ---------- instructions ----------

    def instr(self, ins, unit):
        if isinstance(ins, Copy):
            return self.load(self.holder(ins.dest), ins.src)

        if isinstance(ins, Compute):
            if ins.op in COMPARE or ins.op == "!=":
                return self.compare(ins.op, self.holder(ins.dest), ins.a, ins.b)
            return self.arith(ins.op, self.holder(ins.dest), ins.a, ins.b)

        if isinstance(ins, CallFn):
            return [f"function {self.func(ins.name, 'entry')}"]

        if isinstance(ins, Say):
            return self.say(ins)

        if isinstance(ins, SetBlock):
            if all(isinstance(v, int) for v in (ins.x, ins.y, ins.z)):
                return [f"setblock {ins.x} {ins.y} {ins.z} {ins.block}"]
            return self.macro("setblock", [("x", ins.x), ("y", ins.y), ("z", ins.z)],
                              [("block", ins.block)])

        if isinstance(ins, Fill):
            corners = ins.corners()
            if all(isinstance(v, int) for v in corners):
                return ["fill " + " ".join(str(v) for v in corners) + f" {ins.block}"]
            keys = ["x1", "y1", "z1", "x2", "y2", "z2"]
            return self.macro("fill", list(zip(keys, corners)), [("block", ins.block)])

        if isinstance(ins, Summon):
            if all(isinstance(v, int) for v in (ins.x, ins.y, ins.z)):
                return [f"summon {ins.entity} {ins.x} {ins.y} {ins.z}"]
            return self.macro("summon", [("x", ins.x), ("y", ins.y), ("z", ins.z)],
                              [("entity", ins.entity)])

        if isinstance(ins, Give):
            if isinstance(ins.count, int):
                return [f"give @a {ins.item} {ins.count}"]
            return self.macro("give", [("count", ins.count)], [("item", ins.item)])

        if isinstance(ins, Goto):
            return [f"return run function {self.func(unit.name, ins.target)}"]

        if isinstance(ins, Branch):
            t = self.func(unit.name, ins.if_true)
            f = self.func(unit.name, ins.if_false)
            if isinstance(ins.cond, int):          # condition already known
                return [f"return run function {t if ins.cond == 1 else f}"]
            c = self.score(self.holder(ins.cond))
            return [f"execute if score {c} matches 1 run return run function {t}",
                    f"return run function {f}"]

        if isinstance(ins, BranchCmp):
            t = self.func(unit.name, ins.if_true)
            f = self.func(unit.name, ins.if_false)
            cond = self.condition(ins.op, ins.a, ins.b)
            if isinstance(cond, bool):
                return [f"return run function {t if cond else f}"]
            return [f"execute {cond} run return run function {t}",
                    f"return run function {f}"]

        if isinstance(ins, Ret):
            return ["return 1"]

        raise ValueError(f"can't generate {ins}")

    def load(self, dest, src):
        """dest = src, where src is a number or a variable."""
        if isinstance(src, int):
            return [f"scoreboard players set {self.score(dest)} {src}"]
        if self.holder(src) == dest:
            return []
        return [f"scoreboard players operation {self.score(dest)} = {self.score(self.holder(src))}"]

    def arith(self, op, dest, a, b):
        # if b is the same variable as dest (like x = 10 - x), copying a into dest
        # first would destroy b, so work in a scratch variable instead
        target = dest
        if not isinstance(b, int) and self.holder(b) == dest and a != b:
            target = SCRATCH

        cmds = self.load(target, a)
        t = self.score(target)
        if isinstance(b, int) and op in ("+", "-"):
            n = b if op == "+" else -b
            if n > 0:
                cmds.append(f"scoreboard players add {t} {n}")
            elif n < 0:
                cmds.append(f"scoreboard players remove {t} {-n}")
        else:
            right = self.const_holder(b) if isinstance(b, int) else self.holder(b)
            cmds.append(f"scoreboard players operation {t} {ARITH[op]} {self.score(right)}")

        if target != dest:
            cmds.append(f"scoreboard players operation {self.score(dest)} = {t}")
        return cmds

    def condition(self, op, a, b):
        """The 'if score ...' part of an execute command for a op b
        (or just True/False if both sides are numbers)."""
        if isinstance(a, int) and isinstance(b, int):
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b,
                    "==": a == b, "!=": a != b}[op]

        if isinstance(a, int):                     # 5 < x  is the same as  x > 5
            a, b, op = b, a, FLIPPED[op]
        left = self.score(self.holder(a))
        word = "unless" if op == "!=" else "if"

        if isinstance(b, int):                     # compare with a number: use "matches"
            ranges = {"<": f"..{b - 1}", "<=": f"..{b}", ">": f"{b + 1}..",
                      ">=": f"{b}..", "==": f"{b}", "!=": f"{b}"}
            return f"{word} score {left} matches {ranges[op]}"

        right = self.score(self.holder(b))
        return f"{word} score {left} {COMPARE.get(op, '=')} {right}"

    def compare(self, op, dest, a, b):
        cond = self.condition(op, a, b)
        if isinstance(cond, bool):
            return [f"scoreboard players set {self.score(dest)} {int(cond)}"]
        return [f"execute store success score {self.score(dest)} {cond}"]

    def say(self, ins):
        cmds = []
        parts = [""]
        for kind, value in ins.parts:
            if kind == "text":
                parts.append({"text": value})
            elif isinstance(value, int):
                text = str(value) if kind == "int" else ("true" if value == 1 else "false")
                parts.append({"text": text})
            elif kind == "int":
                parts.append({"score": {"name": self.holder(value), "objective": self.obj}})
            else:
                # bool: put the word "true" or "false" in storage and print that
                key = f"b{self.say_count}"
                self.say_count += 1
                store = f"storage {self.ns}:say {key}"
                cmds.append(f'data modify {store} set value "false"')
                cmds.append(f"execute if score {self.score(self.holder(value))} matches 1 "
                            f'run data modify {store} set value "true"')
                parts.append({"nbt": key, "storage": f"{self.ns}:say"})
        cmds.append("tellraw @a " + json.dumps(parts, ensure_ascii=False))
        return cmds

    def macro(self, name, numbers, words):
        # copy every argument into storage <ns>:args, then call the macro function with it
        self.macros_used.add(name)
        store = f"storage {self.ns}:args"
        cmds = []
        for key, value in numbers:
            if isinstance(value, int):
                cmds.append(f"data modify {store} {key} set value {value}")
            else:
                cmds.append(f"execute store result {store} {key} int 1 run "
                            f"scoreboard players get {self.score(self.holder(value))}")
        for key, word in words:
            cmds.append(f'data modify {store} {key} set value "{word}"')
        cmds.append(f"function {self.ns}:macro/{name} with {store}")
        return cmds

    # ---------- writing the folder ----------

    def pack_mcmeta(self, description):
        return {"pack": {
            "description": description,
            "pack_format": PACK_FORMAT,
            "supported_formats": [MIN_FORMAT, MAX_FORMAT],
            "min_format": MIN_FORMAT,
            "max_format": MAX_FORMAT,
        }}

    def write(self, out_dir, description):
        def write_file(path, text):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

        write_file(os.path.join(out_dir, "pack.mcmeta"),
                   json.dumps(self.pack_mcmeta(description), indent=2) + "\n")

        func_dir = os.path.join(out_dir, "data", self.ns, "function")
        for path, cmds in self.files.items():
            write_file(os.path.join(func_dir, path + ".mcfunction"),
                       "".join(c + "\n" for c in cmds))

        tags = os.path.join(out_dir, "data", "minecraft", "tags", "function")
        write_file(os.path.join(tags, "load.json"),
                   json.dumps({"values": [f"{self.ns}:run"]}, indent=2) + "\n")
        if "tick" in self.files:
            write_file(os.path.join(tags, "tick.json"),
                       json.dumps({"values": [f"{self.ns}:tick"]}, indent=2) + "\n")

    def command_count(self):
        return sum(len(cmds) for cmds in self.files.values())


def generate(ir, ns):
    """IRProgram -> CodeGen with .files filled in (nothing written to disk yet)."""
    return CodeGen(ir, ns).generate()