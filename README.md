# Blocky

A compiler from a small imperative language to Minecraft Java datapacks.
Compilation Techniques (COMP6062001) final project.

```
fn square(n) {
    return n * n
}

on load {
    var x = 0
    while x <= 20 {
        setblock(x, 64, square(x) / 10, "gold_block")
        x = x + 1
    }
}
```

The language is defined formally in [docs/LANGUAGE.md](docs/LANGUAGE.md).

## Requirements

Python 3.10 or newer. No third-party packages.
Generated datapacks target Minecraft Java 1.20.2+ (function macros).

## Usage

```bash
python -m blocky tokens examples/squares.bk   # phase 1: print the token stream
python -m blocky parse examples/squares.bk    # phase 2: print the syntax tree
python -m blocky check examples/squares.bk    # phase 3: semantic check
python -m blocky ir examples/squares.bk       # phase 4: print the intermediate code
python -m blocky run examples/squares.bk      # run the intermediate code in the simulator
python -m blocky.ll1_check                    # FIRST/FOLLOW table + LL(1) proof
```

## Tests

```bash
python -m unittest discover tests
```

## Pipeline and progress

| # | Phase | Module | Status |
|---|---|---|---|
| 1 | Lexer (hand-coded DFA, maximal munch, semicolon insertion) | `blocky/lexer.py` | done |
| 2 | Parser (recursive descent, LL(1)) to AST, plus LL(1) checker | `blocky/parser.py`, `blocky/nodes.py`, `blocky/ll1_check.py` | done |
| 3 | Semantic analysis (scopes, types, built-ins, no recursion) | `blocky/semantic.py` | done |
| 4 | Intermediate code (three-address code, basic blocks) + simulator | `blocky/ir.py`, `blocky/simulator.py` | done |
| 5 | Code generator (scoreboard commands, macros, datapack folder) | `blocky/codegen.py` | next |
| 6 | Optimizer (constant folding, copy propagation, dead code) | `blocky/optimizer.py` | |
| 7 | Reference interpreter and in-game test harness | `tests/` | |