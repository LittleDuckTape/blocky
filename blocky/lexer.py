# Phase 1: Lexer
#
# Turns the source code into a list of tokens.
# The token rules (regex) are in docs/LANGUAGE.md section 2.
#
# How it works:
#   - We go through the source one character at a time.
#   - The first character tells us what kind of token it is
#     (letter -> identifier/keyword, digit -> number, " -> string, ...).
#   - Then we keep reading as long as the characters still fit that token.
#     This is "maximal munch": we always take the LONGEST match,
#     so "<=" is one token and "while1" is an identifier, not "while" + "1".
#   - Each branch of the if/elif below is one path in the DFA drawn in the docs.
#
# Every character is read once, so the lexer is O(n).

from .errors import BlockyError


class Token:
    def __init__(self, kind, text, value, line, col):
        self.kind = kind    # "IDENT", "INT", "STRING", a keyword like "while", or a symbol like "+"
        self.text = text    # the exact text from the source
        self.value = value  # number for INT, the real string for STRING, otherwise None
        self.line = line
        self.col = col

    def __repr__(self):
        return f"{self.line}:{self.col}\t{self.kind:<8}\t{self.text}"


KEYWORDS = {"var", "fn", "return", "if", "else", "while", "on", "load", "tick",
            "true", "false", "and", "or", "not"}

TWO_CHAR_OPS = {"==", "!=", "<=", ">="}
ONE_CHAR_OPS = set("+-*/%=<>(){},;")

# If a line ends with one of these tokens, the newline counts as a ";"
# (same idea as Go). So users don't have to type ";" at the end of every line.
ENDS_STATEMENT = {"IDENT", "INT", "STRING", "true", "false", ")", "}", "return"}

MAX_INT = 2147483647  # scoreboard values in Minecraft are 32-bit ints


def tokenize(src):
    tokens = []
    i = 0
    line = 1
    col = 1

    def error(msg):
        raise BlockyError("lexer", msg, line, col)

    def add(kind, text, value=None):
        tokens.append(Token(kind, text, value, line, col))

    def end_of_line():
        # automatic semicolon: only add ";" if the last token can end a statement
        if tokens and tokens[-1].kind in ENDS_STATEMENT:
            add(";", "<newline>")

    while i < len(src):
        c = src[i]
        start = i

        # newline -> maybe a ";"
        if c == "\n":
            end_of_line()
            i += 1
            line += 1
            col = 1
            continue

        # whitespace: [ \t\r]+  (skip)
        elif c in " \t\r":
            i += 1

        # comment: //[^\n]*  (skip until end of line)
        elif src.startswith("//", i):
            while i < len(src) and src[i] != "\n":
                i += 1

        # identifier or keyword: [A-Za-z_][A-Za-z0-9_]*
        elif c.isalpha() or c == "_":
            while i < len(src) and (src[i].isalnum() or src[i] == "_"):
                i += 1
            word = src[start:i]
            if word in KEYWORDS:
                add(word, word)
            else:
                add("IDENT", word)

        # integer: [0-9]+
        elif c.isdigit():
            while i < len(src) and src[i].isdigit():
                i += 1
            number = int(src[start:i])
            if number > MAX_INT:
                error(f"integer {number} is too big for a Minecraft scoreboard (max {MAX_INT})")
            add("INT", src[start:i], number)

        # string: "..." with escapes \" \\ \n, must close on the same line
        elif c == '"':
            i += 1
            value = ""
            while True:
                if i >= len(src) or src[i] == "\n":
                    error("unterminated string (strings must close on the same line)")
                if src[i] == '"':
                    i += 1
                    break
                if src[i] == "\\":
                    nxt = src[i + 1] if i + 1 < len(src) else ""
                    if nxt == "n":
                        value += "\n"
                    elif nxt in ('"', "\\"):
                        value += nxt
                    else:
                        raise BlockyError("lexer", f"unknown escape sequence '\\{nxt}'",
                                          line, col + (i - start))
                    i += 2
                else:
                    value += src[i]
                    i += 1
            add("STRING", src[start:i], value)

        # operators: check 2-char ones first (maximal munch)
        elif src[i:i + 2] in TWO_CHAR_OPS:
            add(src[i:i + 2], src[i:i + 2])
            i += 2
        elif c in ONE_CHAR_OPS:
            add(c, c)
            i += 1

        elif c == "!":
            error("'!' must be followed by '=' (use 'not' for logical negation)")
        else:
            error(f"unexpected character {c!r}")

        col += i - start

    end_of_line()           # the end of the file also ends the last statement
    add("EOF", "")
    return tokens