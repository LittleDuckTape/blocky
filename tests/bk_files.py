# Finds the .bk programs the tests use:
#   examples/        the demo builds (pyramid, dome, checkerboard)
#   tests/programs/  small programs that cover the rest of the language
#                    (functions, summon, give, on tick, ...)

import os

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDERS = [os.path.join(HERE, "..", "examples"), os.path.join(HERE, "programs")]


def all_bk_files():
    """List of (file name, source code) for every .bk file in both folders."""
    out = []
    for folder in FOLDERS:
        for name in sorted(os.listdir(folder)):
            if name.endswith(".bk"):
                out.append((name, read(name)))
    return out


def read(name):
    for folder in FOLDERS:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read()
    raise FileNotFoundError(name)