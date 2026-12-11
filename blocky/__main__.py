# Run with:
#   python -m blocky tokens examples/squares.bk    (phase 1: show the tokens)
#   python -m blocky parse  examples/squares.bk    (phase 2: show the syntax tree)

import sys
from .errors import BlockyError
from .lexer import tokenize
from .parser import parse
from .nodes import show_tree


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("tokens", "parse"):
        print("usage: python -m blocky tokens FILE.bk")
        print("       python -m blocky parse FILE.bk")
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
        else:
            print(show_tree(parse(tokens)))
    except BlockyError as e:
        print(e.show(source, filename))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())