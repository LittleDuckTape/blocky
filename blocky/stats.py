# Before/after numbers for the optimizer (used by `python -m blocky stats FILE.bk`).
#
# Static numbers  : how big the code is (IR instructions, blocks, files, commands).
# Dynamic numbers : how much work it does when it runs 'on load' (and 'on tick'
#                   `ticks` times, if asked)
#   - IR instructions run     counted by the simulator
#   - Minecraft commands run  each IR instruction that ran, times the number of
#                             commands the code generator made for it (+1 for the
#                             line inside a macro function), plus the setup in run.mcfunction

from .codegen import generate
from .simulator import Simulator

ROWS = [
    ("ir_instructions", "IR instructions"),
    ("blocks", "basic blocks"),
    ("files", ".mcfunction files"),
    ("commands", "commands in the datapack"),
    ("ir_run", "IR instructions run"),
    ("commands_run", "Minecraft commands run"),
]


def measure(ir, ns="stats", ticks=0):
    pack = generate(ir, ns)
    sim = Simulator(ir).run(ticks)

    commands_run = len(pack.files["run"])
    for u in ir.units:
        for b in u.blocks:
            for ins in b.instrs:
                times = sim.executed.get(id(ins), 0)
                if times:
                    cmds = pack.instr(ins, u)
                    cost = len(cmds) + (1 if any(" with storage " in c for c in cmds) else 0)
                    commands_run += times * cost

    return {
        "ir_instructions": ir.instr_count(),
        "blocks": sum(len(u.blocks) for u in ir.units),
        "files": len(pack.files),
        "commands": pack.command_count(),
        "ir_run": sim.steps,
        "commands_run": commands_run,
    }


def show_stats(before, after, rounds):
    lines = [f"{'':28}{'before':>8}{'after':>8}{'saved':>8}"]
    for key, label in ROWS:
        b, a = before[key], after[key]
        saved = f"{(b - a) * 100 // b}%" if b else "-"
        lines.append(f"{label:28}{b:>8}{a:>8}{saved:>8}")
    lines.append(f"(optimizer finished after {rounds} rounds)")
    return "\n".join(lines)