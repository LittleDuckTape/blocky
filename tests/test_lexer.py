# Lexer tests. Run with:  python -m unittest discover tests

import os
import unittest

from blocky.errors import BlockyError
from blocky.lexer import tokenize


def kinds(src):
    return [t.kind for t in tokenize(src)]


class TestLexer(unittest.TestCase):

    # --- basic tokens ---

    def test_keywords_and_identifiers(self):
        self.assertEqual(kinds("var whileLoop while _x9"),
                         ["var", "IDENT", "while", "IDENT", ";", "EOF"])

    def test_integer(self):
        tok = tokenize("2147483647")[0]
        self.assertEqual(tok.kind, "INT")
        self.assertEqual(tok.value, 2147483647)

    def test_string_escapes(self):
        tok = tokenize(r'"say \"hi\"\n"')[0]
        self.assertEqual(tok.value, 'say "hi"\n')

    # --- maximal munch ---

    def test_two_char_operators(self):
        self.assertEqual(kinds("a<=b==c!=d=e"),
                         ["IDENT", "<=", "IDENT", "==", "IDENT", "!=", "IDENT", "=", "IDENT", ";", "EOF"])

    def test_keyword_prefix_is_identifier(self):
        self.assertEqual(tokenize("while1")[0].kind, "IDENT")

    def test_divide_vs_comment(self):
        self.assertEqual(kinds("a / b // comment"), ["IDENT", "/", "IDENT", ";", "EOF"])

    # --- automatic semicolons ---

    def test_newline_ends_statement(self):
        self.assertEqual(kinds("x = 1\ny = 2"),
                         ["IDENT", "=", "INT", ";", "IDENT", "=", "INT", ";", "EOF"])

    def test_newline_after_operator_continues(self):
        self.assertEqual(kinds("x = 1 +\n2"), ["IDENT", "=", "INT", "+", "INT", ";", "EOF"])

    def test_newline_after_open_brace_ignored(self):
        self.assertEqual(kinds("on load {\n}"), ["on", "load", "{", "}", ";", "EOF"])

    def test_blank_lines_give_one_semicolon(self):
        self.assertEqual(kinds("x = 1 // hi\n\n\ny = 2").count(";"), 2)

    # --- positions ---

    def test_line_and_column(self):
        tok = [t for t in tokenize("var a = 1\n  a = a + 22") if t.text == "22"][0]
        self.assertEqual((tok.line, tok.col), (2, 11))

    # --- errors ---

    def check_error(self, src, msg, line, col):
        with self.assertRaises(BlockyError) as cm:
            tokenize(src)
        self.assertIn(msg, cm.exception.message)
        self.assertEqual((cm.exception.line, cm.exception.col), (line, col))

    def test_unexpected_character(self):
        self.check_error("x = 1\ny = @p", "unexpected character", 2, 5)

    def test_unterminated_string(self):
        self.check_error('say("hello)\n', "unterminated string", 1, 5)

    def test_lone_bang(self):
        self.check_error("if !x {}", "'!' must be followed by '='", 1, 4)

    def test_bad_escape(self):
        self.check_error(r'"a\tb"', "unknown escape", 1, 3)

    def test_integer_too_big(self):
        self.check_error("2147483648", "too big", 1, 1)

    # --- example programs ---

    def test_examples(self):
        folder = os.path.join(os.path.dirname(__file__), "..", "examples")
        for name in os.listdir(folder):
            if name.endswith(".bk"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    self.assertEqual(tokenize(f.read())[-1].kind, "EOF")


if __name__ == "__main__":
    unittest.main()