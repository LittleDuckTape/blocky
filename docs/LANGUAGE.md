# Blocky language specification

This document is the formal basis of the compiler. Each section is
implemented by exactly one compiler phase, and the code refers back here by
section number.

| Section | Defines | Implemented in |
|---|---|---|
| 2 Lexical structure | token regular expressions, DFA | `blocky/lexer.py` |
| 3 Grammar | context-free grammar (EBNF) | `blocky/parser.py`, `blocky/ll1_check.py` |
| 4 Parsing strategy | why recursive descent / LL(1) | `blocky/parser.py` |
| 5 Static semantics | scopes, types, built-ins, no recursion | `blocky/semantic.py` (step 3) |
| 6 Runtime model | how values live inside Minecraft | IR + code generator (steps 4-5) |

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

## 5. Static semantics (implemented in step 3)

* **Scopes.** Global `var`s are visible everywhere. A `var` inside a block is
  visible from its declaration to the end of that block. Redeclaring a name
  in the same scope is an error. Function parameters are locals of the
  function.
* **Types.** `int`, `bool`, `string`. Arithmetic needs `int`; `and`, `or`,
  `not`, and `if`/`while` conditions need `bool`; comparisons take two `int`s
  (or two `bool`s for `==`/`!=`) and give `bool`. Strings are only allowed as
  arguments to built-ins that accept them (they cannot be stored in
  variables: a scoreboard cannot hold text).
* **Functions.** Called with exactly as many arguments as parameters. All
  `return`s in a function either have a value or all lack one. Using the
  result of a function that returns nothing is an error.
* **No recursion.** The call graph must be acyclic (checked with a
  depth-first search; a cycle is reported with its path, e.g.
  `a -> b -> a`).
* **Built-ins.**

| Built-in | Arguments | Minecraft command it becomes |
|---|---|---|
| `say(v, ...)` | any number of int, bool or string | `tellraw @a [...]` (numbers read from the scoreboard live) |
| `setblock(x, y, z, block)` | int, int, int, string | `setblock x y z block` (macro if any coordinate is computed) |
| `summon(entity, x, y, z)` | string, int, int, int | `summon entity x y z` |
| `give(item, count)` | string, int | `give @a item count` |

## 6. Runtime model (implemented in steps 4-5)

* Every variable is a fake player on one scoreboard objective named
  `blocky`. Global `x` is `$x`; local `n` of function `square` is
  `$square.n`. Temporaries are `$t0`, `$t1`, ...
* Integer constants needed by `*=` `/=` `%=` live in fake players `#c5`,
  `#c10`, ... set once at load.
* Each `if`, `else` and `while` body becomes its own `.mcfunction` file.
  A `while` loop is a function that runs its body and then calls itself
  while the condition still holds.
* A computed coordinate is copied into storage with
  `execute store result storage blocky:args x int 1 run scoreboard players get $x blocky`,
  and the command runs from a generated macro function containing a line
  such as `$setblock $(x) $(y) $(z) minecraft:gold_block`.
* `on load` bodies run from `minecraft:load`; `on tick` bodies from
  `minecraft:tick`.