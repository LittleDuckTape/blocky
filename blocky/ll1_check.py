# LL(1) checker for the Blocky grammar.
#
# Run with:  python -m blocky.ll1_check
#
# The grammar from docs/LANGUAGE.md section 3 is written below in plain BNF
# (repetitions { } and options [ ] turned into extra rules with an empty
# alternative). The script then:
#   1. computes FIRST of every rule  (which tokens a rule can start with)
#   2. computes FOLLOW of every rule (which tokens can come right after it)
#   3. checks the LL(1) condition: for every rule, the parser must be able to
#      pick the right alternative by looking at only the next token.
#      That means the FIRST sets of the alternatives don't overlap, and if an
#      alternative can be empty, its FOLLOW set doesn't overlap the others.
#
# If it prints "no conflicts", our recursive descent parser never has to
# guess or backtrack.

EPS = "ε"   # the empty string

# rule name -> list of alternatives, each alternative is a list of symbols.
# Lower-case names are rules (nonterminals); everything else is a token.
# An empty list [] means the empty alternative.
GRAMMAR = {
    "program":     [["top_list", "EOF"]],
    "top_list":    [["top_item", "top_sep"], []],
    "top_sep":     [[";", "top_list"], []],
    "top_item":    [["var_decl"], ["fn_decl"], ["event_decl"]],
    "var_decl":    [["var", "IDENT", "=", "expr"]],
    "fn_decl":     [["fn", "IDENT", "(", "params", ")", "block"]],
    "params":      [["IDENT", "params_rest"], []],
    "params_rest": [[",", "IDENT", "params_rest"], []],
    "event_decl":  [["on", "event_kind", "block"]],
    "event_kind":  [["load"], ["tick"]],

    "block":       [["{", "stmt_list", "}"]],
    "stmt_list":   [["stmt", "stmt_sep"], []],
    "stmt_sep":    [[";", "stmt_list"], []],
    "stmt":        [["var_decl"], ["if_stmt"], ["while_stmt"], ["return_stmt"],
                    ["IDENT", "ident_tail"]],
    "ident_tail":  [["=", "expr"], ["(", "args", ")"]],
    "if_stmt":     [["if", "expr", "block", "else_part"]],
    "else_part":   [["else", "else_tail"], []],
    "else_tail":   [["if_stmt"], ["block"]],
    "while_stmt":  [["while", "expr", "block"]],
    "return_stmt": [["return", "return_val"]],
    "return_val":  [["expr"], []],

    "expr":        [["or_expr"]],
    "or_expr":     [["and_expr", "or_rest"]],
    "or_rest":     [["or", "and_expr", "or_rest"], []],
    "and_expr":    [["not_expr", "and_rest"]],
    "and_rest":    [["and", "not_expr", "and_rest"], []],
    "not_expr":    [["not", "not_expr"], ["cmp_expr"]],
    "cmp_expr":    [["add_expr", "cmp_rest"]],
    "cmp_rest":    [["cmp_op", "add_expr"], []],
    "cmp_op":      [["=="], ["!="], ["<"], ["<="], [">"], [">="]],
    "add_expr":    [["mul_expr", "add_rest"]],
    "add_rest":    [["+", "mul_expr", "add_rest"], ["-", "mul_expr", "add_rest"], []],
    "mul_expr":    [["unary", "mul_rest"]],
    "mul_rest":    [["*", "unary", "mul_rest"], ["/", "unary", "mul_rest"],
                    ["%", "unary", "mul_rest"], []],
    "unary":       [["-", "unary"], ["primary"]],
    "primary":     [["INT"], ["STRING"], ["true"], ["false"],
                    ["IDENT", "call_opt"], ["(", "expr", ")"]],
    "call_opt":    [["(", "args", ")"], []],
    "args":        [["expr", "args_rest"], []],
    "args_rest":   [[",", "expr", "args_rest"], []],
}

START = "program"


def is_rule(sym):
    return sym in GRAMMAR


def first_of_sequence(symbols, first):
    """FIRST of a sequence of symbols, e.g. FIRST("add_expr cmp_rest")."""
    result = set()
    for sym in symbols:
        if not is_rule(sym):          # a token: it is the first, stop here
            result.add(sym)
            return result
        result |= first[sym] - {EPS}
        if EPS not in first[sym]:     # this rule can't be empty, so stop
            return result
    result.add(EPS)                   # every symbol could be empty
    return result


def compute_first():
    first = {rule: set() for rule in GRAMMAR}
    changed = True
    while changed:                    # repeat until nothing new is added
        changed = False
        for rule, alts in GRAMMAR.items():
            for alt in alts:
                new = first_of_sequence(alt, first)
                if not new <= first[rule]:
                    first[rule] |= new
                    changed = True
    return first


def compute_follow(first):
    follow = {rule: set() for rule in GRAMMAR}
    changed = True
    while changed:
        changed = False
        for rule, alts in GRAMMAR.items():
            for alt in alts:
                for i, sym in enumerate(alt):
                    if not is_rule(sym):
                        continue
                    # whatever can start the rest of the alternative follows sym
                    rest = first_of_sequence(alt[i + 1:], first)
                    new = rest - {EPS}
                    # if the rest can be empty, whatever follows `rule` also follows sym
                    if EPS in rest:
                        new |= follow[rule]
                    if not new <= follow[sym]:
                        follow[sym] |= new
                        changed = True
    return follow


def find_conflicts(first, follow):
    """Return a list of human-readable conflict descriptions (empty = LL(1))."""
    conflicts = []
    for rule, alts in GRAMMAR.items():
        # the set of lookahead tokens that select each alternative
        selects = []
        for alt in alts:
            s = first_of_sequence(alt, first)
            if EPS in s:
                s = (s - {EPS}) | follow[rule]
            selects.append(s)
        for i in range(len(alts)):
            for j in range(i + 1, len(alts)):
                both = selects[i] & selects[j]
                if both:
                    a = " ".join(alts[i]) or EPS
                    b = " ".join(alts[j]) or EPS
                    conflicts.append(f"{rule}: '{a}' and '{b}' both start with {sorted(both)}")
    return conflicts


def main():
    first = compute_first()
    follow = compute_follow(first)

    print(f"{'rule':<12} {'FIRST':<55} FOLLOW")
    print("-" * 110)
    for rule in GRAMMAR:
        f = " ".join(sorted(first[rule]))
        fo = " ".join(sorted(follow[rule]))
        print(f"{rule:<12} {f:<55} {fo}")
    print()

    conflicts = find_conflicts(first, follow)
    if conflicts:
        print("NOT LL(1):")
        for c in conflicts:
            print("  " + c)
        return 1
    print(f"{len(GRAMMAR)} rules, no conflicts: the grammar is LL(1).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())