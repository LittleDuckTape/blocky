# Blocky

A compiler from a small imperative language to Minecraft Java datapacks.
Compilation Techniques (COMP6062001) final project, class L5BC.

```
// a 16x16 black and white checkerboard floor
on load {
    var x = 0
    while x < 16 {
        var z = 0
        while z < 16 {
            if (x + z) % 2 == 0 {
                setblock(x - 30, -61, z, "black_concrete")
            } else {
                setblock(x - 30, -61, z, "white_concrete")
            }
            z = z + 1
        }
        x = x + 1
    }
}
```

The language is defined formally (token rules, grammar, type rules) in
[docs/LANGUAGE.md](docs/LANGUAGE.md).

<!-- Add screenshots here once you have them, for example:
![The maze in Minecraft](docs/images/maze.png)
-->

## Requirements

Python 3.10 or newer. No third-party packages.
Generated datapacks need Minecraft Java 1.21 or newer.

## Usage

```bash
python -m blocky tokens examples/pyramid.bk   # phase 1: print the token stream
python -m blocky parse examples/pyramid.bk    # phase 2: print the syntax tree
python -m blocky check examples/pyramid.bk    # phase 3: semantic check
python -m blocky ir examples/pyramid.bk       # phase 4: print the intermediate code
python -m blocky opt examples/pyramid.bk      # phase 5: print the optimized intermediate code
python -m blocky build examples/pyramid.bk    # phase 6: write the datapack to build/pyramid/
python -m blocky stats examples/pyramid.bk    # before/after numbers for the optimizer
python -m blocky run examples/pyramid.bk      # run the optimized code in the simulator
python -m blocky.ll1_check                    # FIRST/FOLLOW table + LL(1) proof
```

`run` and `stats` take an optional number of ticks to also run `on tick`
code, for example `python -m blocky run examples/maze.bk 101`.

## Examples

| File | Builds | Blocks | Minecraft commands run |
|---|---|---|---|
| `examples/pyramid.bk` | sandstone pyramid, 10 layers | 1,330 | 26,092 |
| `examples/dome.bk` | hollow glass half-sphere, radius 7 | 265 | 31,849 |
| `examples/checkerboard.bk` | 16x16 black and white floor | 256 | 5,002 |
| `examples/maze.bk` | 12x12 hedge maze with checkerboard gates | 5,770 | 12,258 |

`maze.bk` is generated with the sidewinder algorithm and a random number
generator written in Blocky itself, so changing `seed` gives a new maze. Enter
at the bottom-right gate and find the exit at the top-left;
`test_maze_has_a_way_out` checks there is always exactly one way through.
It uses `fill()`, which places a whole box in one command, and block states
(`"oak_leaves[persistent=true]"`) so the hedges don't decay.

The maze is built 5 seconds (100 ticks) after the world loads, from `on tick`,
not straight away in `on load`: when a world opens, the area around the maze
isn't loaded yet, and a `fill` fails if any part of its box isn't loaded.

All four build on the ground of a superflat world (y -60) and sit side by
side. The first lines of each file say where it builds and give a `/tp`
command to look at it. `tests/programs/` has smaller programs that the tests
use to cover the rest of the language (functions, `summon`, `give`, `on tick`).

## Error messages

`examples/errors/` has broken programs, one mistake each, to show what every
phase catches. The file name says which phase: `lex*` (lexer), `par*`
(parser), `sem*` (semantic check).

```
$ python -m blocky check examples/errors/par1.bk
examples/errors/par1.bk:3:13: parser error: expected '{', got end of line (put '{' on the same line)
        if x > 3
                ^
```

The compiler stops at the first error it finds.

## Try it in Minecraft

1. Make a world: Creative, Superflat, cheats on (Java 1.21 or newer).
2. `python -m blocky build examples/pyramid.bk`
3. Copy the folder `build/pyramid` into `.minecraft/saves/<your world>/datapacks/`.
4. In the world, `/reload` runs the program. Run it again any time with
   `/function pyramid:run`.
5. `/tp @s 9 -45 -20 facing 9 -55 9` to look at it.

`on load` also runs when the world opens, before you can see chat, so use
`/reload` once you are in. If you load several examples at once and one stops
halfway, run them one at a time with `/function <name>:run`: Minecraft stops
a run after 65,536 commands (gamerule `maxCommandChainLength`).

## Tests

```bash
python -m unittest discover tests
```

The tests run every program two ways and check that both give the same
world and chat output:

- `blocky/simulator.py` runs the intermediate code directly in Python.
- `tests/fake_minecraft.py` is a separate, small Minecraft that runs the
  generated `.mcfunction` files.

So a mistake in the code generator shows up as a different result.

## Pipeline

| # | Phase | Module |
|---|---|---|
| 1 | Lexer (hand-coded DFA, maximal munch, semicolon insertion) | `blocky/lexer.py` |
| 2 | Parser (recursive descent, LL(1)) to AST, plus LL(1) checker | `blocky/parser.py`, `blocky/nodes.py`, `blocky/ll1_check.py` |
| 3 | Semantic analysis (scopes, types, built-ins, no recursion) | `blocky/semantic.py` |
| 4 | Intermediate code (three-address code, basic blocks) + simulator | `blocky/ir.py`, `blocky/simulator.py` |
| 5 | Optimizer (9 passes to a fixed point) + before/after stats | `blocky/optimizer.py`, `blocky/stats.py` |
| 6 | Code generator (scoreboard commands, macros, datapack folder) | `blocky/codegen.py` |

## Limitations

- No recursion: every variable is one global scoreboard slot, and Minecraft
  has no call stack.
- Only `int` and `bool` variables; strings only inside `say()`; no arrays.
- `and` / `or` always evaluate both sides.
- Very big builds can hit Minecraft's 65,536-commands limit in one run.

## Team

- Irene Angelina (2802501060)
- Imanuel Sheva G Simanjuntak (2802499592)
- Farrell Raffelino Sunarman (2802503476)
- Prigorian Pahsya (2602186011)
- Heraisya Putri Thalib (2802536442)