# Phase 2: Parser
#
# Turns the list of tokens from the lexer into a syntax tree (see nodes.py).
# The grammar is in docs/LANGUAGE.md section 3.
#
# How it works: recursive descent with one token of lookahead (LL(1)).
#   - Every rule in the grammar is one method here, with the same name.
#   - A choice ( a | b ) is an if/elif on the current token.
#   - A repetition { ... } is a while loop.
#   - We never go back: we only ever look at the current token to decide
#     what to do. tools/ll1_check.py proves that this is always enough
#     for our grammar.
#
# Operator precedence comes from the order the expression methods call each
# other: or_expr -> and_expr -> not_expr -> cmp_expr -> add_expr -> mul_expr
# -> unary -> primary. The deeper the method, the tighter the operator binds,
# so 1 + 2 * 3 is parsed as 1 + (2 * 3).
#
# Each token is consumed once, so parsing is O(n) in the number of tokens.

from .errors import BlockyError
from .nodes import (Program, FnDecl, Event, VarDecl, Assign, If, While, Return,
                    Number, String, Bool, Name, Call, BinOp, UnaryOp)

COMPARISON_OPS = {"==", "!=", "<", "<=", ">", ">="}


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    # ---------- helpers ----------

    def peek(self):
        return self.tokens[self.pos]

    def check(self, kind):
        return self.peek().kind == kind

    def advance(self):
        tok = self.tokens[self.pos]
        if tok.kind != "EOF":
            self.pos += 1
        return tok

    def error(self, msg, tok=None):
        tok = tok or self.peek()
        raise BlockyError("parser", msg, tok.line, tok.col)

    def describe(self, tok):
        # how to show a token in an error message
        if tok.kind == "EOF":
            return "end of file"
        if tok.kind == ";" and tok.text == "<newline>":
            return "end of line"
        return f"'{tok.text}'"

    def expect(self, kind, what=None):
        # consume a token of this kind, or stop with an error
        if self.check(kind):
            return self.advance()
        what = what or f"'{kind}'"
        msg = f"expected {what}, got {self.describe(self.peek())}"
        # common mistake: putting { on the next line (the newline becomes ";")
        if kind == "{" and self.peek().text == "<newline>":
            msg += " (put '{' on the same line)"
        self.error(msg)

    # ---------- top level ----------
    # program  = top_list EOF
    # top_list = [ top_item [ ";" top_list ] ]

    def program(self):
        items = []
        while not self.check("EOF"):
            items.append(self.top_item())
            # after each item we need a newline/";" or the end of the file
            if self.check(";"):
                self.advance()
            elif not self.check("EOF"):
                self.error(f"expected end of line after declaration, got {self.describe(self.peek())}")
        return Program(items)

    # top_item = var_decl | fn_decl | event_decl
    def top_item(self):
        if self.check("var"):
            return self.var_decl()
        if self.check("fn"):
            return self.fn_decl()
        if self.check("on"):
            return self.event_decl()
        self.error(f"expected 'var', 'fn' or 'on' at the top level, got {self.describe(self.peek())}"
                   " (statements must be inside 'on load { ... }' or a function)")

    # var_decl = "var" IDENT "=" expr
    def var_decl(self):
        start = self.expect("var")
        name = self.expect("IDENT", "a variable name").text
        self.expect("=")
        value = self.expr()
        return VarDecl(name, value, start.line, start.col)

    # fn_decl = "fn" IDENT "(" [ IDENT { "," IDENT } ] ")" block
    def fn_decl(self):
        start = self.expect("fn")
        name = self.expect("IDENT", "a function name").text
        self.expect("(")
        params = []
        if self.check("IDENT"):
            params.append(self.advance().text)
            while self.check(","):
                self.advance()
                params.append(self.expect("IDENT", "a parameter name").text)
        self.expect(")")
        body = self.block()
        return FnDecl(name, params, body, start.line, start.col)

    # event_decl = "on" ( "load" | "tick" ) block
    def event_decl(self):
        start = self.expect("on")
        if self.check("load") or self.check("tick"):
            kind = self.advance().kind
        else:
            self.error(f"expected 'load' or 'tick' after 'on', got {self.describe(self.peek())}")
        body = self.block()
        return Event(kind, body, start.line, start.col)

    # ---------- statements ----------
    # block     = "{" stmt_list "}"
    # stmt_list = [ stmt [ ";" stmt_list ] ]

    def block(self):
        self.expect("{")
        stmts = []
        while not self.check("}"):
            if self.check("EOF"):
                self.error("missing '}' (reached end of file)")
            stmts.append(self.stmt())
            # statements are separated by a newline/";", the last one can be followed by "}"
            if self.check(";"):
                self.advance()
            elif not self.check("}"):
                self.error(f"expected end of line after statement, got {self.describe(self.peek())}")
        self.expect("}")
        return stmts

    # stmt = var_decl | if_stmt | while_stmt | return_stmt
    #      | IDENT ( "=" expr | "(" [ args ] ")" )
    def stmt(self):
        tok = self.peek()
        if tok.kind == "var":
            return self.var_decl()
        if tok.kind == "if":
            return self.if_stmt()
        if tok.kind == "while":
            return self.while_stmt()
        if tok.kind == "return":
            return self.return_stmt()
        if tok.kind == "IDENT":
            # assignment and call both start with a name, the NEXT token decides
            name = self.advance()
            if self.check("="):
                self.advance()
                return Assign(name.text, self.expr(), name.line, name.col)
            if self.check("("):
                return self.call_rest(name)
            self.error(f"expected '=' or '(' after '{name.text}', got {self.describe(self.peek())}")
        if tok.kind == "else":
            self.error("'else' must be on the same line as the '}' before it")
        self.error(f"expected a statement, got {self.describe(tok)}")

    # if_stmt = "if" expr block [ "else" ( if_stmt | block ) ]
    def if_stmt(self):
        start = self.expect("if")
        cond = self.expr()
        then_body = self.block()
        else_body = []
        if self.check("else"):
            self.advance()
            if self.check("if"):
                else_body = [self.if_stmt()]     # else if ... is just an if inside the else
            else:
                else_body = self.block()
        return If(cond, then_body, else_body, start.line, start.col)

    # while_stmt = "while" expr block
    def while_stmt(self):
        start = self.expect("while")
        cond = self.expr()
        body = self.block()
        return While(cond, body, start.line, start.col)

    # return_stmt = "return" [ expr ]
    def return_stmt(self):
        start = self.expect("return")
        value = None
        if not (self.check(";") or self.check("}")):
            value = self.expr()
        return Return(value, start.line, start.col)

    # ---------- expressions (lowest precedence first) ----------

    def expr(self):
        return self.or_expr()

    # or_expr = and_expr { "or" and_expr }
    def or_expr(self):
        left = self.and_expr()
        while self.check("or"):
            op = self.advance()
            left = BinOp("or", left, self.and_expr(), op.line, op.col)
        return left

    # and_expr = not_expr { "and" not_expr }
    def and_expr(self):
        left = self.not_expr()
        while self.check("and"):
            op = self.advance()
            left = BinOp("and", left, self.not_expr(), op.line, op.col)
        return left

    # not_expr = "not" not_expr | cmp_expr
    def not_expr(self):
        if self.check("not"):
            op = self.advance()
            return UnaryOp("not", self.not_expr(), op.line, op.col)
        return self.cmp_expr()

    # cmp_expr = add_expr [ cmp_op add_expr ]     (no chaining: a < b < c is an error)
    def cmp_expr(self):
        left = self.add_expr()
        if self.peek().kind in COMPARISON_OPS:
            op = self.advance()
            left = BinOp(op.kind, left, self.add_expr(), op.line, op.col)
            if self.peek().kind in COMPARISON_OPS:
                self.error("comparisons can't be chained, use 'and' (e.g. a < b and b < c)")
        return left

    # add_expr = mul_expr { ( "+" | "-" ) mul_expr }
    def add_expr(self):
        left = self.mul_expr()
        while self.check("+") or self.check("-"):
            op = self.advance()
            left = BinOp(op.kind, left, self.mul_expr(), op.line, op.col)
        return left

    # mul_expr = unary { ( "*" | "/" | "%" ) unary }
    def mul_expr(self):
        left = self.unary()
        while self.check("*") or self.check("/") or self.check("%"):
            op = self.advance()
            left = BinOp(op.kind, left, self.unary(), op.line, op.col)
        return left

    # unary = "-" unary | primary
    def unary(self):
        if self.check("-"):
            op = self.advance()
            return UnaryOp("-", self.unary(), op.line, op.col)
        return self.primary()

    # primary = INT | STRING | "true" | "false" | IDENT [ "(" [ args ] ")" ] | "(" expr ")"
    def primary(self):
        tok = self.peek()
        if tok.kind == "INT":
            self.advance()
            return Number(tok.value, tok.line, tok.col)
        if tok.kind == "STRING":
            self.advance()
            return String(tok.value, tok.line, tok.col)
        if tok.kind in ("true", "false"):
            self.advance()
            return Bool(tok.kind == "true", tok.line, tok.col)
        if tok.kind == "IDENT":
            self.advance()
            if self.check("("):
                return self.call_rest(tok)
            return Name(tok.text, tok.line, tok.col)
        if tok.kind == "(":
            self.advance()
            inner = self.expr()
            self.expect(")")
            return inner
        self.error(f"expected a value, got {self.describe(tok)}")

    # the "(" [ args ] ")" part of a call; args = expr { "," expr }
    def call_rest(self, name_tok):
        self.expect("(")
        args = []
        if not self.check(")"):
            args.append(self.expr())
            while self.check(","):
                self.advance()
                args.append(self.expr())
        self.expect(")")
        return Call(name_tok.text, args, name_tok.line, name_tok.col)


def parse(tokens):
    """Tokens (from lexer.tokenize) -> Program node."""
    return Parser(tokens).program()