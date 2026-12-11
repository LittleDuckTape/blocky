# Parser tests. Run with:  python -m unittest discover tests

import os
import unittest

from blocky.errors import BlockyError
from blocky.lexer import tokenize
from blocky.parser import parse
from blocky.nodes import (Program, FnDecl, Event, VarDecl, Assign, If, While, Return,
                          Number, Name, Call, BinOp, UnaryOp)
from blocky import ll1_check


def parse_src(src):
    return parse(tokenize(src))


def parse_expr(text):
    # wrap an expression in a program so we can parse it on its own
    return parse_src(f"var x = {text}").items[0].value


def as_text(e):
    # turn an expression tree back into fully bracketed text, e.g. (1 + (2 * 3))
    if isinstance(e, Number):
        return str(e.value)
    if isinstance(e, Name):
        return e.name
    if isinstance(e, BinOp):
        return f"({as_text(e.left)} {e.op} {as_text(e.right)})"
    if isinstance(e, UnaryOp):
        return f"({e.op} {as_text(e.operand)})"
    if isinstance(e, Call):
        return f"{e.name}({', '.join(as_text(a) for a in e.args)})"
    return "?"


class TestExpressions(unittest.TestCase):

    def test_precedence(self):
        self.assertEqual(as_text(parse_expr("1 + 2 * 3")), "(1 + (2 * 3))")
        self.assertEqual(as_text(parse_expr("(1 + 2) * 3")), "((1 + 2) * 3)")

    def test_left_associative(self):
        self.assertEqual(as_text(parse_expr("10 - 3 - 2")), "((10 - 3) - 2)")
        self.assertEqual(as_text(parse_expr("100 / 10 / 2")), "((100 / 10) / 2)")

    def test_unary_minus(self):
        self.assertEqual(as_text(parse_expr("-a * 2")), "((- a) * 2)")

    def test_logic_precedence(self):
        self.assertEqual(as_text(parse_expr("a < 1 or b > 2 and not c == 3")),
                         "((a < 1) or ((b > 2) and (not (c == 3))))")

    def test_call_in_expression(self):
        self.assertEqual(as_text(parse_expr("square(x + 1) / 10")), "(square((x + 1)) / 10)")

    def test_expression_over_two_lines(self):
        self.assertEqual(as_text(parse_expr("1 +\n 2")), "(1 + 2)")


class TestStatements(unittest.TestCase):

    def test_top_level_items(self):
        prog = parse_src("var a = 1\nfn f(x, y) {\n}\non tick {\n}")
        self.assertIsInstance(prog, Program)
        self.assertEqual([type(i) for i in prog.items], [VarDecl, FnDecl, Event])
        self.assertEqual(prog.items[1].params, ["x", "y"])
        self.assertEqual(prog.items[2].kind, "tick")

    def test_statement_kinds(self):
        body = parse_src("""
on load {
    var i = 0
    i = i + 1
    say("hi", i)
    while i < 10 {
        i = i + 1
    }
}
""").items[0].body
        self.assertEqual([type(s) for s in body], [VarDecl, Assign, Call, While])

    def test_else_if(self):
        stmt = parse_src("on load {\n if a { } else if b { } else { say(1) }\n}").items[0].body[0]
        self.assertIsInstance(stmt, If)
        inner = stmt.else_body[0]
        self.assertIsInstance(inner, If)
        self.assertIsInstance(inner.else_body[0], Call)

    def test_one_line_block(self):
        body = parse_src("on load { say(1); say(2) }").items[0].body
        self.assertEqual(len(body), 2)

    def test_return_with_and_without_value(self):
        fn = parse_src("fn f() {\n return 1\n}\nfn g() { return }").items
        self.assertIsInstance(fn[0].body[0].value, Number)
        self.assertIsNone(fn[1].body[0].value)

    def test_positions_are_kept(self):
        stmt = parse_src("on load {\n    x = 5\n}").items[0].body[0]
        self.assertEqual((stmt.line, stmt.col), (2, 5))


class TestErrors(unittest.TestCase):

    def check_error(self, src, msg):
        with self.assertRaises(BlockyError) as cm:
            parse_src(src)
        self.assertEqual(cm.exception.phase, "parser")
        self.assertIn(msg, cm.exception.message)
        return cm.exception

    def test_chained_comparison(self):
        self.check_error("var x = 1 < 2 < 3", "can't be chained")

    def test_missing_closing_brace(self):
        self.check_error("on load {\n say(1)\n", "missing '}'")

    def test_brace_on_next_line(self):
        self.check_error("fn f()\n{\n}", "put '{' on the same line")

    def test_else_on_next_line(self):
        self.check_error("on load {\n if a {\n }\n else {\n }\n}", "'else' must be on the same line")

    def test_statement_at_top_level(self):
        self.check_error('say("hi")', "inside 'on load")

    def test_two_statements_on_one_line(self):
        self.check_error("on load { say(1) say(2) }", "expected end of line")

    def test_bad_name_statement(self):
        self.check_error("on load { x + 1 }", "expected '=' or '('")

    def test_missing_value(self):
        e = self.check_error("var x = ", "expected a value, got end of file")
        self.assertEqual(e.line, 1)


class TestGrammar(unittest.TestCase):

    def test_grammar_is_ll1(self):
        first = ll1_check.compute_first()
        follow = ll1_check.compute_follow(first)
        self.assertEqual(ll1_check.find_conflicts(first, follow), [])

    def test_examples_parse(self):
        folder = os.path.join(os.path.dirname(__file__), "..", "examples")
        for name in os.listdir(folder):
            if name.endswith(".bk"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    self.assertIsInstance(parse_src(f.read()), Program)


if __name__ == "__main__":
    unittest.main()