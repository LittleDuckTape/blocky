# IR simulator
#
# Runs the intermediate code directly in Python, without Minecraft.
# We use it to check that the IR (and later the optimized IR) does the right
# thing: it prints what say() would print and remembers which blocks were placed.
# Later, the in-game tests compare Minecraft's output with this.
#
# It copies Minecraft's scoreboard rules:
#   - values are 32-bit ints and wrap around on overflow
#   - "/" rounds down and "%" takes the sign of the right side
#     (Java's floorDiv/floorMod, which happen to be Python's // and %)
#   - d = a / 0 gives a: the generated code copies a into d first, then the
#     divide command fails and leaves d as it is
#   - a variable that was never set reads as 0

from .ir import Copy, Compute, CallFn, Say, SetBlock, Fill, Summon, Give, Goto, Branch, BranchCmp, Ret

FILL_LIMIT = 32768      # Minecraft refuses a /fill bigger than this


def fill_box(world, corners, block):
    """Fill the box between two corners (both included). Like Minecraft, a
    fill over FILL_LIMIT blocks does nothing. Returns True if it filled."""
    x1, y1, z1, x2, y2, z2 = corners
    xs = range(min(x1, x2), max(x1, x2) + 1)
    ys = range(min(y1, y2), max(y1, y2) + 1)
    zs = range(min(z1, z2), max(z1, z2) + 1)
    if len(xs) * len(ys) * len(zs) > FILL_LIMIT:
        return False
    for x in xs:
        for y in ys:
            for z in zs:
                world[(x, y, z)] = block
    return True


MAX_STEPS = 1_000_000   # stop runaway loops (Minecraft would also stop eventually)


def wrap32(n):
    # keep a number inside the signed 32-bit range like Java does
    n &= 0xFFFFFFFF
    return n - 0x100000000 if n >= 0x80000000 else n


def compute(op, a, b):
    """Result of a op b with Minecraft's rules (also used by the optimizer to fold constants)."""
    if op == "+":   return wrap32(a + b)
    if op == "-":   return wrap32(a - b)
    if op == "*":   return wrap32(a * b)
    if op == "/":   return a if b == 0 else wrap32(a // b)    # divide by 0: d = a stays
    if op == "%":   return a if b == 0 else a % b
    if op == "==":  return int(a == b)
    if op == "!=":  return int(a != b)
    if op == "<":   return int(a < b)
    if op == "<=":  return int(a <= b)
    if op == ">":   return int(a > b)
    if op == ">=":  return int(a >= b)
    if op == "and": return int(a == 1 and b == 1)
    if op == "or":  return int(a == 1 or b == 1)
    raise ValueError(op)


class Simulator:
    def __init__(self, ir):
        self.units = {u.name: u for u in ir.units}
        self.ir = ir
        self.scores = {}        # variable name -> int
        self.chat = []          # lines printed by say()
        self.world = {}         # (x, y, z) -> block id
        self.events = []        # summon / give, as text
        self.steps = 0          # how many instructions ran
        self.executed = {}      # id(instruction) -> how many times it ran (used by stats)

    def get(self, operand):
        if isinstance(operand, int):
            return operand
        return self.scores.get(operand, 0)


    def run_unit(self, name):
        unit = self.units[name]
        blocks = {b.label: b for b in unit.blocks}
        block = unit.blocks[0]

        while True:
            for ins in block.instrs:
                self.steps += 1
                self.executed[id(ins)] = self.executed.get(id(ins), 0) + 1
                if self.steps > MAX_STEPS:
                    raise RuntimeError(f"stopped after {MAX_STEPS} steps (infinite loop?)")

                if isinstance(ins, Copy):
                    self.scores[ins.dest] = self.get(ins.src)
                elif isinstance(ins, Compute):
                    self.scores[ins.dest] = compute(ins.op, self.get(ins.a), self.get(ins.b))
                elif isinstance(ins, CallFn):
                    self.run_unit(ins.name)
                elif isinstance(ins, Say):
                    text = ""
                    for kind, value in ins.parts:
                        if kind == "text":
                            text += value
                        elif kind == "bool":
                            text += "true" if self.get(value) == 1 else "false"
                        else:
                            text += str(self.get(value))
                    self.chat.append(text)
                elif isinstance(ins, SetBlock):
                    pos = (self.get(ins.x), self.get(ins.y), self.get(ins.z))
                    self.world[pos] = ins.block
                elif isinstance(ins, Fill):
                    fill_box(self.world, [self.get(v) for v in ins.corners()], ins.block)
                elif isinstance(ins, Summon):
                    self.events.append(f"summon {ins.entity} {self.get(ins.x)} "
                                       f"{self.get(ins.y)} {self.get(ins.z)}")
                elif isinstance(ins, Give):
                    self.events.append(f"give {ins.item} {self.get(ins.count)}")
                elif isinstance(ins, Goto):
                    block = blocks[ins.target]
                    break
                elif isinstance(ins, Branch):
                    block = blocks[ins.if_true if self.get(ins.cond) == 1 else ins.if_false]
                    break
                elif isinstance(ins, BranchCmp):
                    ok = compute(ins.op, self.get(ins.a), self.get(ins.b)) == 1
                    block = blocks[ins.if_true if ok else ins.if_false]
                    break
                elif isinstance(ins, Ret):
                    return

    def run(self, ticks=0):
        """Run like Minecraft would: init and every 'on load', then 'on tick' `ticks` times."""
        for u in self.ir.units:
            if u.kind in ("init", "load"):
                self.run_unit(u.name)
        for _ in range(ticks):
            for u in self.ir.units:
                if u.kind == "tick":
                    self.run_unit(u.name)
        return self


def show_run(sim):
    lines = ["chat:"]
    lines += ["  " + line for line in sim.chat] or ["  (nothing)"]
    lines.append(f"blocks placed: {len(sim.world)}")
    for e in sim.events:
        lines.append("  " + e)
    lines.append(f"instructions run: {sim.steps}")
    return "\n".join(lines)