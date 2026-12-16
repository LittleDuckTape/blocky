# Phase 6: Optimizer
#
# Makes the intermediate code smaller WITHOUT changing what the program does.
# Fewer IR instructions -> fewer Minecraft commands -> the datapack runs faster
# and stays further away from Minecraft's 65536-commands-per-run limit.
#
# Passes (all standard textbook optimizations):
#
#   1. constant folding        #t1 = 2 * 3          ->  #t1 = 6
#      + algebraic rules       x * 1, x + 0, x / 1  ->  x        x * 0  ->  0
#   2. copy propagation        #t2 = square.#ret     \
#                              say #t2               ->  say square.#ret
#      (inside one block; a call can change any non-temporary variable,
#       so everything we know about those is forgotten after a call)
#   3. merging a computation   #t3 = load.i + 1      \
#      with the copy after it  load.i = #t3          ->  load.i = load.i + 1
#   4. dead code elimination   remove "#tN = ..." if #tN is never read
#                              (same for f.#ret if no caller reads it)
#   5. branch folding          branch 1 ? A : B      ->  goto A
#   6. unreachable blocks      blocks nothing jumps to are deleted
#   7. jump threading          goto L, where L is only "goto M"  -> goto M
#                              goto L, where L is only "return"  -> return
#   8. block merging           A ends with "goto B" and nothing else jumps to B
#                              -> put B's code at the end of A
#                              (one less .mcfunction file and function call)
#   9. compare-and-branch      #t1 = i <= 10          \
#      fusion                  branch #t1 ? A : B     ->  branch i <= 10 ? A : B
#                              Minecraft can test and jump in ONE command, so this
#                              saves a command every time a loop checks its condition
#
# One pass can create work for another (folding makes a temp dead, merging puts
# two blocks together so propagation can see more...), so we repeat all passes
# until nothing changes any more. Each round is O(n) in the size of the IR.

from .ir import (Copy, Compute, CallFn, Say, SetBlock, Fill, Summon, Give,
                 Goto, Branch, BranchCmp, Ret, Block, Unit, IRProgram)
from .simulator import compute

MAX_ROUNDS = 50
COMPARE_OPS = {"==", "!=", "<", "<=", ">", ">="}


def is_temp(name):
    return isinstance(name, str) and name.startswith("#t")


def is_removable(name):
    # compiler-made names: temporaries and return slots. User variables are never
    # removed, because the player can look at them with /scoreboard.
    return is_temp(name) or (isinstance(name, str) and name.endswith(".#ret"))


# ---------- what an instruction reads and writes ----------

def reads(ins):
    """Variable names (not numbers) that this instruction reads."""
    ops = []
    if isinstance(ins, Copy):
        ops = [ins.src]
    elif isinstance(ins, Compute):
        ops = [ins.a, ins.b]
    elif isinstance(ins, Say):
        ops = [v for kind, v in ins.parts if kind != "text"]
    elif isinstance(ins, SetBlock):
        ops = [ins.x, ins.y, ins.z]
    elif isinstance(ins, Fill):
        ops = ins.corners()
    elif isinstance(ins, Summon):
        ops = [ins.x, ins.y, ins.z]
    elif isinstance(ins, Give):
        ops = [ins.count]
    elif isinstance(ins, Branch):
        ops = [ins.cond]
    elif isinstance(ins, BranchCmp):
        ops = [ins.a, ins.b]
    return [o for o in ops if isinstance(o, str)]


def writes(ins):
    if isinstance(ins, (Copy, Compute)):
        return ins.dest
    return None


def replace_reads(ins, fix):
    """Return the instruction with every read operand passed through fix()."""
    if isinstance(ins, Copy):
        return Copy(ins.dest, fix(ins.src))
    if isinstance(ins, Compute):
        return Compute(ins.op, ins.dest, fix(ins.a), fix(ins.b))
    if isinstance(ins, Say):
        return Say([(k, v if k == "text" else fix(v)) for k, v in ins.parts])
    if isinstance(ins, SetBlock):
        return SetBlock(fix(ins.x), fix(ins.y), fix(ins.z), ins.block)
    if isinstance(ins, Fill):
        return Fill(*[fix(v) for v in ins.corners()], ins.block)
    if isinstance(ins, Summon):
        return Summon(ins.entity, fix(ins.x), fix(ins.y), fix(ins.z))
    if isinstance(ins, Give):
        return Give(ins.item, fix(ins.count))
    if isinstance(ins, Branch):
        return Branch(fix(ins.cond), ins.if_true, ins.if_false)
    if isinstance(ins, BranchCmp):
        return BranchCmp(ins.op, fix(ins.a), fix(ins.b), ins.if_true, ins.if_false)
    return ins


def count_reads(ir):
    counts = {}
    for u in ir.units:
        for b in u.blocks:
            for ins in b.instrs:
                for name in reads(ins):
                    counts[name] = counts.get(name, 0) + 1
    return counts


# ---------- 1 + 2: constant folding and copy propagation (one block) ----------

def simplify(ins):
    """Constant folding and algebraic rules for one Compute. Returns a new instruction."""
    if not isinstance(ins, Compute):
        return ins
    op, d, a, b = ins.op, ins.dest, ins.a, ins.b
    if isinstance(a, int) and isinstance(b, int):
        return Copy(d, compute(op, a, b))
    if op == "+" and b == 0 or op == "-" and b == 0 or op in ("*", "/") and b == 1:
        return Copy(d, a)
    if op in ("+", "*") and a == (0 if op == "+" else 1):
        return Copy(d, b)
    if op == "*" and (a == 0 or b == 0) or op == "%" and b == 1:
        return Copy(d, 0)
    if op == "and" and b == 1 or op == "or" and b == 0:
        return Copy(d, a)
    if op == "and" and a == 1 or op == "or" and a == 0:
        return Copy(d, b)
    if op == "and" and (a == 0 or b == 0):
        return Copy(d, 0)
    if op == "or" and (a == 1 or b == 1):
        return Copy(d, 1)
    return ins


def propagate_block(block):
    known = {}          # variable -> the value (number or other variable) it currently equals
    out = []

    def forget(name):
        # name just changed: forget what it equals, and forget anything that equals it
        known.pop(name, None)
        for k in [k for k, v in known.items() if v == name]:
            del known[k]

    for ins in block.instrs:
        ins = replace_reads(ins, lambda v: known.get(v, v))
        ins = simplify(ins)

        if isinstance(ins, Copy) and ins.dest == ins.src:
            continue                            # x = x does nothing

        if isinstance(ins, CallFn):
            # the function may change any global, parameter or return slot
            for k in list(known):
                if not is_temp(k) or not (isinstance(known[k], int) or is_temp(known[k])):
                    del known[k]

        d = writes(ins)
        if d is not None:
            forget(d)
            if isinstance(ins, Copy):
                known[d] = ins.src
        out.append(ins)

    changed = out != block.instrs
    block.instrs = out
    return changed


# ---------- 3: merge "t = a op b; x = t" into "x = a op b" ----------

def merge_compute_copy(block, read_count):
    changed = False
    out = []
    for ins in block.instrs:
        prev = out[-1] if out else None
        if (isinstance(ins, Copy) and isinstance(prev, (Compute, Copy)) and is_temp(prev.dest)
                and ins.src == prev.dest and read_count.get(prev.dest, 0) == 1):
            if isinstance(prev, Compute):
                out[-1] = Compute(prev.op, ins.dest, prev.a, prev.b)
            else:
                out[-1] = Copy(ins.dest, prev.src)
            changed = True
            continue
        out.append(ins)
    block.instrs = out
    return changed


# ---------- 4: dead code elimination ----------

def remove_dead(ir):
    read_count = count_reads(ir)
    changed = False
    for u in ir.units:
        for b in u.blocks:
            keep = [ins for ins in b.instrs
                    if not (writes(ins) and is_removable(ins.dest) and read_count.get(ins.dest, 0) == 0)]
            if len(keep) != len(b.instrs):
                b.instrs = keep
                changed = True
    return changed


# ---------- 5 - 8: control flow ----------

def fold_branches(unit):
    changed = False
    for b in unit.blocks:
        last = b.instrs[-1]
        if isinstance(last, Branch):
            target = None
            if isinstance(last.cond, int):
                target = last.if_true if last.cond == 1 else last.if_false
            elif last.if_true == last.if_false:
                target = last.if_true
            if target is not None:
                b.instrs[-1] = Goto(target)
                changed = True
        elif isinstance(last, BranchCmp):
            target = None
            if isinstance(last.a, int) and isinstance(last.b, int):
                ok = compute(last.op, last.a, last.b) == 1
                target = last.if_true if ok else last.if_false
            elif last.if_true == last.if_false:
                target = last.if_true
            if target is not None:
                b.instrs[-1] = Goto(target)
                changed = True
    return changed


def fuse_compare_branch(block, read_count):
    # "#t = a < b" right before "branch #t" (and #t not used anywhere else)
    if len(block.instrs) < 2:
        return False
    prev, last = block.instrs[-2], block.instrs[-1]
    if (isinstance(last, Branch) and isinstance(prev, Compute) and prev.op in COMPARE_OPS
            and last.cond == prev.dest and is_temp(prev.dest)
            and read_count.get(prev.dest, 0) == 1):
        block.instrs[-2:] = [BranchCmp(prev.op, prev.a, prev.b, last.if_true, last.if_false)]
        return True
    return False


def targets(block):
    last = block.instrs[-1]
    if isinstance(last, Goto):
        return [last.target]
    if isinstance(last, (Branch, BranchCmp)):
        return [last.if_true, last.if_false]
    return []


def remove_unreachable(unit):
    by_label = {b.label: b for b in unit.blocks}
    seen = set()
    todo = [unit.blocks[0].label]
    while todo:                                 # search from the entry block
        label = todo.pop()
        if label in seen:
            continue
        seen.add(label)
        todo += targets(by_label[label])
    keep = [b for b in unit.blocks if b.label in seen]
    changed = len(keep) != len(unit.blocks)
    unit.blocks = keep
    return changed


def thread_jumps(unit):
    by_label = {b.label: b for b in unit.blocks}

    def final_target(label):
        # follow blocks that only say "goto X" (stop if we go round in a circle)
        seen = set()
        while label not in seen:
            seen.add(label)
            block = by_label[label]
            if len(block.instrs) == 1 and isinstance(block.instrs[0], Goto):
                label = block.instrs[0].target
            else:
                break
        return label

    changed = False
    for b in unit.blocks:
        last = b.instrs[-1]
        if isinstance(last, Goto):
            t = final_target(last.target)
            if by_label[t].instrs == [Ret()]:
                b.instrs[-1] = Ret()            # jumping to a plain "return" = return here
                changed = True
            elif t != last.target and t != b.label:
                b.instrs[-1] = Goto(t)
                changed = True
        elif isinstance(last, (Branch, BranchCmp)):
            t, f = final_target(last.if_true), final_target(last.if_false)
            if (t, f) != (last.if_true, last.if_false):
                last = Branch(last.cond, t, f) if isinstance(last, Branch) else \
                    BranchCmp(last.op, last.a, last.b, t, f)
                b.instrs[-1] = last
                changed = True
    return changed


def merge_blocks(unit):
    changed = False
    while True:
        preds = {}
        for b in unit.blocks:
            for t in targets(b):
                preds[t] = preds.get(t, 0) + 1
        entry = unit.blocks[0].label
        by_label = {b.label: b for b in unit.blocks}
        for a in unit.blocks:
            last = a.instrs[-1]
            if (isinstance(last, Goto) and last.target != entry and last.target != a.label
                    and preds.get(last.target) == 1):
                b = by_label[last.target]
                a.instrs = a.instrs[:-1] + b.instrs
                unit.blocks.remove(b)
                changed = True
                break                           # the graph changed, count again
        else:
            return changed


# ---------- driver ----------

def copy_ir(ir):
    # work on a copy, so the unoptimized IR can still be printed / compared
    units = []
    for u in ir.units:
        blocks = [Block(b.label, list(b.instrs)) for b in u.blocks]
        units.append(Unit(u.name, u.kind, list(u.params), blocks, u.returns))
    return IRProgram(units)


def optimize(ir):
    """Return an optimized copy of the IR, and how many rounds it took."""
    ir = copy_ir(ir)
    for rounds in range(1, MAX_ROUNDS + 1):
        changed = False
        for u in ir.units:
            changed |= fold_branches(u)
            changed |= remove_unreachable(u)
            changed |= thread_jumps(u)
            changed |= remove_unreachable(u)
            changed |= merge_blocks(u)
            for b in u.blocks:
                changed |= propagate_block(b)
        read_count = count_reads(ir)
        for u in ir.units:
            for b in u.blocks:
                changed |= merge_compute_copy(b, read_count)
                changed |= fuse_compare_branch(b, read_count)
        changed |= remove_dead(ir)
        if not changed:
            return ir, rounds
    return ir, MAX_ROUNDS