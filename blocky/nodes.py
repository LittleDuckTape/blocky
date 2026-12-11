# Syntax tree (AST) nodes.
#
# The parser builds a tree out of these classes. Every node remembers the
# line and column where it started, so later phases (semantic check, code
# generator) can point to the right place when they report an error.

from dataclasses import dataclass, field


# ---------- top level ----------

@dataclass
class Program:
    items: list                 # VarDecl, FnDecl and Event nodes, in source order


@dataclass
class FnDecl:
    name: str
    params: list                # parameter names (strings)
    body: list                  # statements
    line: int = 0
    col: int = 0


@dataclass
class Event:
    kind: str                   # "load" or "tick"
    body: list
    line: int = 0
    col: int = 0


# ---------- statements ----------

@dataclass
class VarDecl:
    name: str
    value: object               # expression
    line: int = 0
    col: int = 0


@dataclass
class Assign:
    name: str
    value: object
    line: int = 0
    col: int = 0


@dataclass
class If:
    cond: object
    then_body: list
    else_body: list = field(default_factory=list)   # empty if there is no else; [If] for "else if"
    line: int = 0
    col: int = 0


@dataclass
class While:
    cond: object
    body: list
    line: int = 0
    col: int = 0


@dataclass
class Return:
    value: object               # expression, or None for a plain "return"
    line: int = 0
    col: int = 0


# A function call used as a statement, like say("hi"), is just a Call node.


# ---------- expressions ----------

@dataclass
class Number:
    value: int
    line: int = 0
    col: int = 0


@dataclass
class String:
    value: str
    line: int = 0
    col: int = 0


@dataclass
class Bool:
    value: bool
    line: int = 0
    col: int = 0


@dataclass
class Name:
    name: str                   # a variable being read
    line: int = 0
    col: int = 0


@dataclass
class Call:
    name: str
    args: list
    line: int = 0
    col: int = 0


@dataclass
class BinOp:
    op: str                     # "+", "-", "*", "/", "%", "==", "<", ..., "and", "or"
    left: object
    right: object
    line: int = 0
    col: int = 0


@dataclass
class UnaryOp:
    op: str                     # "-" or "not"
    operand: object
    line: int = 0
    col: int = 0


# ---------- printing the tree ----------

def show_tree(node, indent=0):
    """Return the tree as indented text (used by `python -m blocky parse`)."""
    pad = "  " * indent
    lines = []

    def body(label, stmts):
        lines.append(pad + "  " + label)
        for s in stmts:
            lines.append(show_tree(s, indent + 2))

    if isinstance(node, Program):
        lines.append(pad + "Program")
        for item in node.items:
            lines.append(show_tree(item, indent + 1))
    elif isinstance(node, FnDecl):
        lines.append(pad + f"FnDecl {node.name}({', '.join(node.params)})")
        for s in node.body:
            lines.append(show_tree(s, indent + 1))
    elif isinstance(node, Event):
        lines.append(pad + f"Event on {node.kind}")
        for s in node.body:
            lines.append(show_tree(s, indent + 1))
    elif isinstance(node, VarDecl):
        lines.append(pad + f"VarDecl {node.name}")
        lines.append(show_tree(node.value, indent + 1))
    elif isinstance(node, Assign):
        lines.append(pad + f"Assign {node.name}")
        lines.append(show_tree(node.value, indent + 1))
    elif isinstance(node, If):
        lines.append(pad + "If")
        lines.append(pad + "  cond:")
        lines.append(show_tree(node.cond, indent + 2))
        body("then:", node.then_body)
        if node.else_body:
            body("else:", node.else_body)
    elif isinstance(node, While):
        lines.append(pad + "While")
        lines.append(pad + "  cond:")
        lines.append(show_tree(node.cond, indent + 2))
        body("body:", node.body)
    elif isinstance(node, Return):
        lines.append(pad + "Return")
        if node.value is not None:
            lines.append(show_tree(node.value, indent + 1))
    elif isinstance(node, Call):
        lines.append(pad + f"Call {node.name}")
        for a in node.args:
            lines.append(show_tree(a, indent + 1))
    elif isinstance(node, BinOp):
        lines.append(pad + f"BinOp {node.op}")
        lines.append(show_tree(node.left, indent + 1))
        lines.append(show_tree(node.right, indent + 1))
    elif isinstance(node, UnaryOp):
        lines.append(pad + f"UnaryOp {node.op}")
        lines.append(show_tree(node.operand, indent + 1))
    elif isinstance(node, Number):
        lines.append(pad + f"Number {node.value}")
    elif isinstance(node, String):
        lines.append(pad + f'String "{node.value}"')
    elif isinstance(node, Bool):
        lines.append(pad + f"Bool {str(node.value).lower()}")
    elif isinstance(node, Name):
        lines.append(pad + f"Name {node.name}")
    else:
        lines.append(pad + f"??? {node!r}")

    return "\n".join(lines)