# Blocky language specification

This document is the formal basis of the compiler. Each section is
implemented by exactly one compiler phase, and the code refers back here by
section number.

| Section | Defines | Implemented in |
|---|---|---|
| 2 Lexical structure | token regular expressions, DFA | `blocky/lexer.py` |
| 3 Grammar | context-free grammar (EBNF) | `blocky/parser.py`, `blocky/ll1_check.py` |
| 4 Parsing strategy | why recursive descent / LL(1) | `blocky/parser.py` |
| 5 Static semantics | scopes, types, built-ins, no recursion | `blocky/semantic.py` |
| 6 Intermediate code | three-address code in basic blocks | `blocky/ir.py`, `blocky/simulator.py` |
| 7 Runtime model | how values live inside Minecraft | `blocky/codegen.py` |
| 8 Optimizer | passes that shrink the IR | `blocky/optimizer.py`, `blocky/stats.py` |

## 1. Scope decisions (after the milestone review)

* **No recursion.** A function may not call itself directly or indirectly.
  The semantic phase rejects call-graph cycles. Because of this, every
  function's parameters and locals can live in fixed scoreboard slots, so no
  runtime call stack is needed.
* **One loop construct: `while`.** It is the most general loop. Counted loops
  are written with a counter variable.
* **Runtime coordinates use function macros** (Minecraft Java 1.20.2+). The
  compiler copies computed values into command storage and calls a generated
  macro function that substitutes them into the command. Everything is still
  decided at compile time: which commands exist, in which files, in what
  order. Minecraft only fills in the numbers. So this is still a compiler,
  not an interpreter.
* **Integers only.** Scoreboards hold signed 32-bit integers, so `int` is the
  only numeric type. `/` is integer division, as in Minecraft.

## 2. Lexical structure

### 2.1 Token rules

Tokens are matched by **maximal munch**: at each position, the longest
string matching any rule wins. On a tie between an identifier and a keyword,
the keyword wins.

| Token | Regular expression | Notes |
|---|---|---|
| whitespace | `[ \t\r]+` | discarded |
| newline | `\n` | discarded, or turned into `;` (2.3) |
| comment | `//[^\n]*` | discarded |
| IDENT | `[A-Za-z_][A-Za-z0-9_]*` | unless it is a keyword |
| keyword | `var` \| `fn` \| `return` \| `if` \| `else` \| `while` \| `on` \| `load` \| `tick` \| `true` \| `false` \| `and` \| `or` \| `not` | reserved |
| INT | `[0-9]+` | value must be ≤ 2147483647 |
| STRING | `"([^"\\\n]` \| `\\.)*"` | escapes `\"` `\\` `\n` only |
| two-char operators | `==` \| `!=` \| `<=` \| `>=` | |
| one-char operators | `[-+*/%=<>(){},;]` | |

Anything else (for example `@`, `$`, `!` on its own) is a lexical error.

### 2.2 The DFA

The rules above were combined by hand into one DFA. `blocky/lexer.py`
codes it directly: the first character picks a branch of the `if/elif`
(the arrow out of the start state), and the `while` loop inside that branch
is the state's self-loop.

```mermaid
stateDiagram-v2
    [*] --> IDENT: letter or _
    IDENT --> IDENT: letter, digit, _
    [*] --> INT: digit
    INT --> INT: digit
    [*] --> SPACE: space, tab, CR
    SPACE --> SPACE: space, tab, CR
    [*] --> NEWLINE: \n
    [*] --> STR: "
    STR --> STR: any except " \\ \n
    STR --> STR_ESC: \\
    STR_ESC --> STR: any except \n
    STR --> STR_END: "
    [*] --> SLASH: /
    SLASH --> COMMENT: /
    COMMENT --> COMMENT: any except \n
    [*] --> ASSIGN: =
    ASSIGN --> EQ: =
    [*] --> BANG: !
    BANG --> NE: =
    [*] --> LT: <
    LT --> LE: =
    [*] --> GT: >
    GT --> GE: =
    [*] --> OP: one of + - * % ( ) { } , ;
```

Accepting: IDENT, INT, SPACE, NEWLINE, STR_END, SLASH, COMMENT, ASSIGN, EQ,
NE, LT, LE, GT, GE, OP. Not accepting: START, STR, STR_ESC, BANG.

**Algorithm.** From `START`, follow transitions while one exists, recording
the last accepting state passed. When stuck, emit the token for that state
and restart after it. If no accepting state was passed, report an error
whose message depends on the state reached (unterminated string, lone `!`,
unexpected character).

**Complexity.** Each character is read once. The only backtrack in this
automaton is one character after a lone `!`, which is an error. Lexing is
therefore **O(n)** in source length.

### 2.3 Automatic semicolon insertion

Statements are separated by `;`, but users can write a line break instead. After
scanning, a newline becomes a `;` token if the token before it is one of

    IDENT  INT  STRING  true  false  )  }  return

Otherwise the newline is dropped. End of file is treated the same way. This
is the rule Go uses, and it keeps the grammar free of newlines.

Consequences users need to know:

* A line ending in an operator continues on the next line: `x = 1 +` then
  `2` on the next line is one statement.
* Opening braces go on the same line: `fn f() {`, `while c {`, `} else {`.
  Writing `else` on its own line would insert `;` after the `}` before it.

## 3. Grammar

EBNF: `{ x }` means zero or more, `[ x ]` means optional, `|` is choice,
quoted text is a token. Statements are *separated* by `;` (usually a newline
turned into `;` by 2.3), so the last statement before `}` needs no `;` and
`{ say("hi") }` works on one line.

```ebnf
program     = top_list EOF ;
top_list    = [ top_item [ ";" top_list ] ] ;
top_item    = var_decl | fn_decl | event_decl ;

var_decl    = "var" IDENT "=" expr ;
fn_decl     = "fn" IDENT "(" [ IDENT { "," IDENT } ] ")" block ;
event_decl  = "on" ( "load" | "tick" ) block ;

block       = "{" stmt_list "}" ;
stmt_list   = [ stmt [ ";" stmt_list ] ] ;
stmt        = var_decl
            | if_stmt
            | while_stmt
            | return_stmt
            | IDENT ( "=" expr | "(" [ args ] ")" ) ;     (* assignment or call *)
if_stmt     = "if" expr block [ "else" ( if_stmt | block ) ] ;
while_stmt  = "while" expr block ;
return_stmt = "return" [ expr ] ;

expr        = or_expr ;
or_expr     = and_expr { "or" and_expr } ;
and_expr    = not_expr { "and" not_expr } ;
not_expr    = "not" not_expr | cmp_expr ;
cmp_expr    = add_expr [ cmp_op add_expr ] ;
cmp_op      = "==" | "!=" | "<" | "<=" | ">" | ">=" ;
add_expr    = mul_expr { ( "+" | "-" ) mul_expr } ;
mul_expr    = unary { ( "*" | "/" | "%" ) unary } ;
unary       = "-" unary | primary ;
primary     = INT | STRING | "true" | "false"
            | IDENT [ "(" [ args ] ")" ]
            | "(" expr ")" ;
args        = expr { "," expr } ;
```

The same grammar written out in plain BNF (39 rules, every `{ }` and `[ ]`
replaced by a helper rule with an empty alternative) is in
`blocky/ll1_check.py`.

### 3.1 Operator precedence (lowest to highest)

| Level | Operators | Associativity |
|---|---|---|
| 1 | `or` | left |
| 2 | `and` | left |
| 3 | `not` | prefix |
| 4 | `==` `!=` `<` `<=` `>` `>=` | none (`a < b < c` is a syntax error) |
| 5 | `+` `-` | left |
| 6 | `*` `/` `%` | left |
| 7 | unary `-` | prefix |

Precedence is encoded in the grammar itself: one nonterminal per level, each
built from the next-higher level. Comparisons are non-associative on purpose:
`a < b < c` almost always means something other than what it computes.

## 4. Parsing strategy: recursive descent, LL(1)

**Choice.** A hand-written recursive-descent parser with one token of
lookahead. Each nonterminal in section 3 becomes one function; each `{ }`
becomes a loop; each `|` becomes a branch on the current token.

**Why the grammar is LL(1).**

1. *No left recursion.* Left-associative operators are written as
   `add_expr = mul_expr { ("+" | "-") mul_expr }` instead of
   `add_expr = add_expr "+" mul_expr`. The parser loops and builds the tree
   leftwards, so associativity is still correct.
2. *Left-factored.* Assignment and call statements both start with IDENT,
   so they share the prefix and branch on the second token (`=` or `(`).
   The same applies to `primary` (variable vs call).
3. *Every choice can be made from the next token.* For each rule, the sets
   of tokens that select each alternative do not overlap. For an
   alternative that can be empty, its selecting set is the rule's FOLLOW
   set.

| Decision point | How the next token decides |
|---|---|
| `top_item` | `var` / `fn` / `on` |
| `top_list`, `stmt_list`: another item or stop? | FIRST(item) vs `EOF` / `}` |
| after an item: `;` or stop? | `;` vs `EOF` / `}` |
| `stmt` | `var` / `if` / `while` / `return` / IDENT |
| after IDENT in `stmt` | `=` (assignment) / `(` (call) |
| optional `else` | `else` vs FOLLOW(if_stmt) = { `;` `}` }: `else` is not in it, so there is no dangling-else problem |
| `else` branch | `if` / `{` |
| `return [expr]` | FIRST(expr) = { INT STRING `true` `false` IDENT `(` `-` `not` } vs FOLLOW = { `;` `}` } |
| `cmp_expr`: compare or not? | a comparison operator vs FOLLOW(cmp_expr), which has no comparison operator, so `a < b < c` is rejected |
| `unary` | `-` / FIRST(primary) |
| `primary` | INT / STRING / `true` / `false` / IDENT / `(` |
| after IDENT in `primary` | `(` (call) vs FOLLOW(primary), which never contains `(` |

**Checked by a program, not by hand.** `python -m blocky.ll1_check` computes
FIRST and FOLLOW for all 39 BNF rules by fixed-point iteration, prints them
as a table, and checks every pair of alternatives. It reports
*"39 rules, no conflicts: the grammar is LL(1)."* A unit test runs the same
check, so any grammar change that breaks LL(1) fails the test suite.

**Why not the alternatives.**

* *LR / LALR (yacc, PLY, Lark):* handles a larger class of grammars, but our
  grammar does not need it, and a generated table gives worse error messages
  ("unexpected token" rather than "expected `{` after while condition").
  Using a generator would also mean less of our own code.
* *Earley / GLR:* designed for ambiguous grammars; ours is unambiguous.
  Earley is O(n³) in the worst case for no benefit here.
* *Operator-precedence / Pratt parsing* for expressions would work equally
  well. We use plain grammar levels because they map one-to-one onto the
  EBNF the report shows.

**Complexity.** LL(1) recursive descent never backtracks: each token is
consumed once, and each function call either consumes a token or descends
one precedence level (a fixed depth of 8 methods, `expr` to `primary`). Parsing is **O(n)** in the number
of tokens. Recursion depth grows with nesting depth of blocks and
parentheses, not with program length.

## 5. Static semantics

Minecraft never reports a wrong command at runtime; it just does the wrong
thing. So every mistake that can be found before running has to be found
here. `python -m blocky check FILE.bk` runs this phase and prints the
function signatures and variable slots it worked out.

### 5.1 Algorithm

1. **Collect functions.** Duplicate names, names that clash with a built-in,
   and repeated parameter names are errors.
2. **Call graph and recursion check.** Each function is a node; each call to
   another user function is an edge. A depth-first search marks nodes as
   *visiting* while they are on the current path and *done* afterwards.
   Reaching a *visiting* node again means a cycle, which is reported with
   its path, e.g. `a -> b -> c -> a`. Cost: O(V + E).
3. **Callee-first order.** The same DFS appends each function after all the
   functions it calls (post-order), giving a topological order of the call
   graph. Functions are checked in this order, so a function's return type
   is always known before any call to it is checked. This only works
   *because* recursion is banned: with a cycle there would be no such order.
4. **Check bodies** in the order: global variables, functions (callee
   first), events. Each expression node is annotated with its `type`, and
   each variable reference with its scoreboard `slot` (section 7).

**Symbol table.** A stack of dictionaries, one per open block, mapping a name
to its type, slot and declaration line. Entering a block pushes a dictionary
and leaving it pops one. Lookup searches from the innermost block outwards:
O(nesting depth), so the whole phase is O(n) in program size.

### 5.2 Rules

**Scopes**
* Global `var`s are visible everywhere. A `var` inside a block is visible
  from its declaration to the end of that block.
* No shadowing: a name cannot be declared while another variable with that
  name is still visible (including globals). The same name may be reused in
  separate blocks, e.g. two sibling `if` bodies.
* A global's initial value may only use constants and earlier globals, not
  function calls (functions are set up after globals).

**Types:** `int`, `bool`, `string` (plus `void` for "no value")
* `+ - * / %` and unary `-` need `int` and give `int`. Dividing by the
  literal `0` is an error.
* `< <= > >=` need two `int`s; `== !=` need two values of the same type
  (`int` or `bool`). All comparisons give `bool`.
* `and or not` need `bool`. `if` and `while` conditions must be `bool`.
* Strings cannot be stored in variables, returned, compared or used in
  arithmetic (a scoreboard only holds numbers). They may only be passed to
  built-ins.

**Functions**
* All parameters are `int`.
* The return type is inferred from the `return` statements: all of them must
  return `int`, all `bool`, or all nothing (`void`).
* A function that returns a value must return on every path: one of its
  statements is a `return`, or an `if`/`else` whose both branches always
  return. (A `while` loop doesn't count; it might run zero times.) Code
  after such a statement can never run; the optimizer removes it.
* Calls must pass exactly as many arguments as there are parameters, all
  `int`. The result of a `void` function cannot be used as a value.
* `return` is only allowed inside a function.
* **No recursion**, direct or indirect (see 5.1).

**Built-ins**

| Built-in | Arguments | Minecraft command it becomes |
|---|---|---|
| `say(v, ...)` | one or more int, bool or string | `tellraw @a [...]` (numbers read from the scoreboard live) |
| `setblock(x, y, z, block)` | int, int, int, block id | `setblock x y z block` (macro if any coordinate is computed) |
| `fill(x1, y1, z1, x2, y2, z2, block)` | six ints, block id | `fill x1 y1 z1 x2 y2 z2 block` (macro if any corner is computed) |
| `summon(entity, x, y, z)` | entity id, int, int, int | `summon entity x y z` |
| `give(item, count)` | item id, int | `give @a item count` |

An id must be written as a string literal matching
`([a-z0-9_.-]+:)?[a-z0-9_./-]+`, for example `"gold_block"` or
`"minecraft:oak_planks"`. Uppercase letters and spaces are rejected,
because Minecraft would reject them. Block ids may also have block states
in square brackets, `name[key=value,...]`, for example
`"oak_leaves[persistent=true]"` (leaves that never decay).

`fill` covers the box between two corners, both included. Minecraft refuses a
fill of more than 32,768 blocks: when all six corners are plain numbers, the
checker reports it as an error; when they are computed, the fill does nothing
at runtime, in Minecraft and in the simulator alike.

## 6. Intermediate code

`python -m blocky ir FILE.bk` prints it; `python -m blocky run FILE.bk` runs
it in the simulator.

### 6.1 Three-address code

Each instruction does **at most one operation**, because one Minecraft
scoreboard command does exactly one operation. Operands are integer
constants or variable names.

| Instruction | Meaning |
|---|---|
| `d = a` | copy |
| `d = a op b` | `op` is one of `+ - * / % == != < <= > >= and or`; comparisons give 1 or 0 |
| `call f` | run function `f` (its parameters were copied in just before) |
| `say ...`, `setblock x y z b`, `fill x1 y1 z1 x2 y2 z2 b`, `summon e x y z`, `give i n` | built-in commands |
| `goto L` | continue at block `L` |
| `branch c ? L1 : L2` | continue at `L1` if `c` is 1, else at `L2` |
| `return` | go back to the caller |

### 6.2 Basic blocks

Instructions are grouped into basic blocks: straight-line code that always
runs top to bottom and ends with exactly one `goto`, `branch` or `return`.
Every function, every `on load` / `on tick` body, and the global variable
setup (`init`) is a *unit* made of blocks; its first block is `entry`.
Block labels are readable (`while_cond_1`, `if_else_3`) because each block
later becomes one `.mcfunction` file.

### 6.3 Translation scheme

One walk over the checked tree, O(n) in program size.

| Source | Intermediate code |
|---|---|
| `x = e` | code for `e`, then `x = result` |
| `a op b` | code for `a`, code for `b`, then `#tN = a op b` |
| `-a`, `not a` | `#tN = 0 - a`, `#tN = a == 0` |
| `true`, `false` | `1`, `0` |
| `if c { A } else { B }` | `branch c ? then : else`; `then: A; goto end`; `else: B; goto end`; `end:` |
| `while c { A }` | `goto cond`; `cond: branch c ? body : end`; `body: A; goto cond`; `end:` |
| `f(a, b)` | evaluate `a` and `b` first, then `f.a = a`, `f.b = b`, `call f`, `#tN = f.#ret` |
| `return v` | `f.#ret = v`, `return` |

Notes:

* Temporaries `#t0`, `#t1`, ... are numbered across the **whole program**.
  Every scoreboard value in Minecraft is global, so if two functions shared
  a temporary, a call could overwrite a value its caller still needed.
* All arguments are evaluated *before* any is copied into the parameter
  slots, so `f(f(1, 2), 3)` cannot overwrite `f`'s parameters halfway.
* `and` and `or` evaluate both sides (no short-circuit).
* Compiler-made names contain `#`, which identifiers cannot contain, so they
  never clash with user variables.
* Code after a `return` is put in an `after_return_N` block that nothing
  jumps to. The optimizer (step 6) removes such unreachable blocks.

### 6.4 Simulator

`blocky/simulator.py` runs the intermediate code with Minecraft's scoreboard
rules: 32-bit wrap-around, `/` rounding down and `%` taking the sign of the
right side (Java's `floorDiv`/`floorMod`), `a / 0` giving `a` (Minecraft
refuses to divide, so the copy of `a` made just before is kept), and unset variables reading as 0. It is used to test the
IR, and later as the reference the optimizer and the in-game tests are
compared against.

## 7. Runtime model

* Every variable is a fake player on one scoreboard objective named after
  the datapack (`pyramid.bk` gives the namespace and objective `pyramid`). The semantic phase picks the name (the *slot*): global `x` is
  `$x`, local `n` of function `square` is `$square.n`, and `i` declared in
  `on load` is `$load.i`. `bool`s are stored as 0 or 1. Temporaries are
  `#t0`, `#t1`, ... and a function's return value is `square.#ret`.
* Because recursion is banned, each function needs only one copy of its
  parameters and locals, so fixed slots work and no call stack is needed.
* Integer constants needed by `*=` `/=` `%=` live in fake players `#c5`,
  `#c10`, ... set once at load.
* Each basic block becomes its own `.mcfunction` file. `goto L` becomes
  `return run function L`, `branch` becomes
  `execute if score c matches 1 run return run function T` followed by
  `return run function F`, and `return` becomes `return 1`. A `while` loop
  is therefore a function that keeps calling itself while the condition
  holds.
* Every block file ends in a `return`, because since Minecraft 1.20.3
  `return run function X` only stops the current file if `X` returns a
  value. The last block of every chain returns 1 and each jump passes it
  back up, so after the `then` side of a branch has run, the jump to the
  `else` side is skipped.
* A computed coordinate is copied into storage with
  `execute store result storage blocky:args x int 1 run scoreboard players get $x blocky`,
  and the command runs from a generated macro function containing a line
  such as `$setblock $(x) $(y) $(z) minecraft:gold_block`.
* `<ns>:run` creates the objective, sets the `#c` constants, runs `init`
  and then every `on load` body. It is in the `minecraft:load` tag, so it
  runs on world load and on `/reload`. `<ns>:tick` runs every `on tick`
  body and is in the `minecraft:tick` tag.
* Layout: `data/<ns>/function/fn/<function>/<block>.mcfunction` for
  functions, `load/`, `tick/` and `init/` for the rest, and `macro/` for the
  macro functions. Function folders are lowercased, because Minecraft
  resource names must be lowercase.
* `pack.mcmeta` declares `pack_format` 61 (1.21.4) with `supported_formats`
  and `min_format`/`max_format` from 48 (1.21) upwards, so the pack loads on
  1.21 and on later releases.
* A long-running loop is limited by the gamerule `maxCommandChainLength`
  (65536 commands per run by default).

## 8. Optimizer

`python -m blocky opt FILE.bk` prints the optimized intermediate code and
`python -m blocky stats FILE.bk` prints before/after numbers. `build` always
uses the optimized code.

### 8.1 Passes

| # | Pass | Example |
|---|---|---|
| 1 | Constant folding and algebraic rules | `#t = 2 * 3` becomes `#t = 6`; `x * 1`, `x + 0`, `x / 1` become `x`; `x * 0` becomes `0` |
| 2 | Copy propagation (inside a block) | `#t2 = square.#ret` then `say #t2` becomes `say square.#ret` |
| 3 | Merging a computation with the copy after it | `#t3 = i + 1` then `i = #t3` becomes `i = i + 1` |
| 4 | Dead code elimination | `#t = ...` is removed if `#t` is never read (same for `f.#ret`) |
| 5 | Branch folding | `branch 1 ? A : B` becomes `goto A` |
| 6 | Unreachable block removal | blocks no jump reaches (e.g. after a `return`) are deleted |
| 7 | Jump threading | `goto L` where `L` is only `goto M` becomes `goto M`; where `L` is only `return`, it becomes `return` |
| 8 | Block merging | `A` ends in `goto B` and nothing else jumps to `B`: `B`'s code is appended to `A` |
| 9 | Compare-and-branch fusion | `#t = i <= 10` then `branch #t` becomes `branch i <= 10`, which is one `execute if score ... matches ..10 run return run function ...` command |

Passes 1 to 9 repeat until a whole round changes nothing (a fixed point).
Each round is O(n) in the size of the IR. One pass often creates work for
another: folding makes a temporary dead, and merging blocks lets propagation
see more instructions at once.

### 8.2 Why it is safe

* Only compiler-made names (`#t...`, `f.#ret`) are ever removed. User
  variables stay, because the player can see them with `/scoreboard`.
* Propagation is local to one basic block. A `call` can change any global,
  parameter or return slot, so after a call it forgets everything except
  facts about temporaries (temporaries are unique in the whole program, so a
  called function cannot touch them).
* Folding uses the simulator's own arithmetic (`compute` in
  `blocky/simulator.py`), so a folded result is exactly what Minecraft would
  have computed, including 32-bit wrap-around and division by zero.
* The tests run every example and test program before and after
  optimization, in the simulator and as a datapack in the fake Minecraft,
  and require identical chat output, blocks, summons/gives and user
  variables.

### 8.3 Results

| Program | Datapack commands (before → after) | Minecraft commands run (before → after) |
|---|---|---|
| `examples/pyramid.bk` | 57 → 46 (−19%) | 30,525 → 26,092 (−14%) |
| `examples/dome.bk` | 80 → 57 (−28%) | 38,042 → 31,849 (−16%) |
| `examples/checkerboard.bk` | 52 → 41 (−21%) | 6,603 → 5,002 (−24%) |
| `tests/programs/squares.bk` | 44 → 34 (−22%) | 628 → 471 (−25%) |
| `tests/programs/staircase.bk` | 33 → 27 (−18%) | 957 → 751 (−21%) |
| `tests/programs/features.bk` | 94 → 76 (−19%) | 642 → 496 (−22%) |

The dome shows why the command count matters. A first version that worked
out `x*x + y*y + z*z` for every block needed 103,792 commands unoptimized
and 77,927 optimized: both over the 65,536 limit, so Minecraft would stop
it halfway. Computing `x*x + y*y` once per row brought it to 31,849 with the
same 265 blocks. A test checks that every example stays under the limit.

"Commands run" counts every command Minecraft executes for `on load`. A
test checks that it equals the count from actually running the datapack in
`tests/fake_minecraft.py`.