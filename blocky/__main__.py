# Run with:  python -m blocky tokens examples/squares.bk

import sys
from .errors import BlockyError
from .lexer import tokenize


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "tokens":
        print("usage: python -m blocky tokens FILE.bk")
        return 1

    filename = sys.argv[2]
    with open(filename, encoding="utf-8") as f:
        source = f.read()

    try:
        tokens = tokenize(source)
    except BlockyError as e:
        print(e.show(source, filename))
        return 1

    for tok in tokens:
        print(tok)
    return 0


if __name__ == "__main__":
    sys.exit(main())