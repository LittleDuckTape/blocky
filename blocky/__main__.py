# Run with:
#   python -m blocky tokens examples/squares.bk    (phase 1: show the tokens)
#   python -m blocky parse  examples/squares.bk    (phase 2: show the syntax tree)
#   python -m blocky check  examples/squares.bk    (phase 3: semantic check)
#   python -m blocky ir     examples/squares.bk    (phase 4: show the intermediate code)
#   python -m blocky run    examples/squares.bk    (run the intermediate code in the simulator)

import sys
from .errors import BlockyError
from .lexer import tokenize
from .parser import parse
from .nodes import show_tree
from .semantic import check, show_result
from .ir import build_ir, show_ir
from .simulator import Simulator, show_run

COMMANDS = ["tokens", "parse", "check", "ir", "run"]


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in COMMANDS:
        for c in COMMANDS:
            print(f"usage: python -m blocky {c} FILE.bk")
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
        else:
            print(show_run(Simulator(ir).run()))
    except BlockyError as e:
        print(e.show(source, filename))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())