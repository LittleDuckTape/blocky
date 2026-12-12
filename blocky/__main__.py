# Run with:
#   python -m blocky tokens examples/squares.bk    (phase 1: show the tokens)
#   python -m blocky parse  examples/squares.bk    (phase 2: show the syntax tree)
#   python -m blocky check  examples/squares.bk    (phase 3: semantic check)
#   python -m blocky ir     examples/squares.bk    (phase 4: show the intermediate code)
#   python -m blocky opt    examples/squares.bk    (phase 6: show the optimized intermediate code)
#   python -m blocky stats  examples/squares.bk    (before/after numbers for the optimizer)
#   python -m blocky run    examples/squares.bk    (run the optimized code in the simulator)
#   python -m blocky build  examples/squares.bk    (phase 5: write the optimized datapack to build/squares/)
#   python -m blocky build  examples/squares.bk OUT_FOLDER

import os
import sys
from .errors import BlockyError
from .lexer import tokenize
from .parser import parse
from .nodes import show_tree
from .semantic import check, show_result
from .ir import build_ir, show_ir
from .simulator import Simulator, show_run
from .codegen import generate, namespace_for
from .optimizer import optimize
from .stats import measure, show_stats

COMMANDS = ["tokens", "parse", "check", "ir", "opt", "stats", "run", "build"]


def main():
    ok = len(sys.argv) == 3 or (len(sys.argv) == 4 and sys.argv[1] == "build")
    if not ok or sys.argv[1] not in COMMANDS:
        for c in COMMANDS:
            print(f"usage: python -m blocky {c} FILE.bk")
        print("       python -m blocky build FILE.bk OUT_FOLDER")
        return 1

    command = sys.argv[1]
    filename = sys.argv[2]
    with open(filename, encoding="utf-8") as f:
        source = f.read()

    try:
        tokens = tokenize(source)
        if command == "tokens":
            for tok in tokens:
                print(tok)
            return 0

        tree = parse(tokens)
        if command == "parse":
            print(show_tree(tree))
            return 0

        result = check(tree)
        if command == "check":
            print(show_result(result))
            return 0

        ir = build_ir(tree, result)
        if command == "ir":
            print(show_ir(ir))
            return 0

        optimized, rounds = optimize(ir)
        if command == "opt":
            print(show_ir(optimized))
        elif command == "stats":
            print(show_stats(measure(ir), measure(optimized), rounds))
        elif command == "run":
            print(show_run(Simulator(optimized).run()))
        else:
            ns = namespace_for(filename)
            out_dir = sys.argv[3] if len(sys.argv) == 4 else os.path.join("build", ns)
            pack = generate(optimized, ns)
            pack.write(out_dir, f"Made with Blocky from {os.path.basename(filename)}")
            print(f"wrote {out_dir}")
            print(f"  {len(pack.files)} .mcfunction files, {pack.command_count()} commands")
            print(f"copy the '{ns}' folder into .minecraft/saves/<world>/datapacks/, then:")
            print(f"  /reload               (runs 'on load' again)")
            print(f"  /function {ns}:run    (same thing, by hand)")
    except BlockyError as e:
        print(e.show(source, filename))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())