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
Generated datapacks need Minecraft Java 1.21 or newer.

## Usage

```bash
python -m blocky tokens examples/squares.bk   # phase 1: print the token stream
python -m blocky parse examples/squares.bk    # phase 2: print the syntax tree
python -m blocky check examples/squares.bk    # phase 3: semantic check
python -m blocky ir examples/squares.bk       # phase 4: print the intermediate code
python -m blocky opt examples/squares.bk      # phase 6: print the optimized intermediate code
python -m blocky stats examples/squares.bk    # before/after numbers for the optimizer
python -m blocky run examples/squares.bk      # run the optimized code in the simulator
python -m blocky build examples/squares.bk    # phase 5: write the (optimized) datapack to build/squares/
python -m blocky.ll1_check                    # FIRST/FOLLOW table + LL(1) proof
```

## Try it in Minecraft

1. `python -m blocky build examples/squares.bk`
2. Copy the folder `build/squares` into `.minecraft/saves/<your world>/datapacks/`.
3. In the world, stand near where the program builds (squares builds around
   x 0-20, y 64, z 0-40), e.g. `/tp @s 10 70 -5`.
4. `/reload` runs the program. You can also run it again with `/function squares:run`.

`on load` also runs when the world opens, before you can see chat, so use
`/reload` once you are in.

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
| 5 | Code generator (scoreboard commands, macros, datapack folder) | `blocky/codegen.py` | done |
| 6 | Optimizer (9 passes to a fixed point) + before/after stats | `blocky/optimizer.py`, `blocky/stats.py` | done |
| 7 | Reference interpreter and in-game test harness | `tests/` (simulator and fake Minecraft started) | next |