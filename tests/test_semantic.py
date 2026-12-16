# Semantic check tests. Run with:  python -m unittest discover tests

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from bk_files import all_bk_files

from blocky.errors import BlockyError
from blocky.lexer import tokenize
from blocky.parser import parse
from blocky.semantic import check


def check_src(src):
    return check(parse(tokenize(src)))


def in_load(body):
    # put some statements inside "on load { }"
    return "on load {\n" + body + "\n}"


class TestValidPrograms(unittest.TestCase):

    def test_examples_pass(self):
        for name, src in all_bk_files():
            check_src(src)     # must not raise

    def test_callees_are_checked_first(self):
        # c calls b, b calls a, so the order must be a, b, c (even though c is written first)
        result = check_src("fn c() { return b() + 1 }\nfn b() { return a() }\nfn a() { return 1 }")
        self.assertEqual(result.order, ["a", "b", "c"])

    def test_return_types(self):
        result = check_src("fn f() { return 1 }\nfn g() { return true }\nfn h() { say(1) }")
        self.assertEqual(result.functions["f"].return_type, "int")
        self.assertEqual(result.functions["g"].return_type, "bool")
        self.assertEqual(result.functions["h"].return_type, "void")

    def test_slots(self):
        result = check_src("var g = 1\nfn f(n) { var t = n\n return t }\non load { var x = f(g) }")
        self.assertEqual(result.variables,
                         {"g": "int", "f.n": "int", "f.t": "int", "load.x": "int"})

    def test_types_are_stored_on_nodes(self):
        prog = parse(tokenize(in_load("var b = 1 < 2")))
        check(prog)
        self.assertEqual(prog.items[0].body[0].value.type, "bool")

    def test_same_name_in_separate_blocks_is_ok(self):
        check_src(in_load("if true { var a = 1 }\nif true { var a = 2 }"))

    def test_code_after_return_is_allowed(self):
        check_src("fn f() {\n return 1\n say(2)\n}")

    def test_return_in_if_else(self):
        check_src("fn sign(x) {\n if x < 0 { return -1 } else { return 1 }\n}")


class TestErrors(unittest.TestCase):

    def check_error(self, src, msg):
        with self.assertRaises(BlockyError) as cm:
            check_src(src)
        self.assertEqual(cm.exception.phase, "semantic")
        self.assertIn(msg, cm.exception.message)
        return cm.exception

    # --- variables ---

    def test_undeclared_variable(self):
        e = self.check_error(in_load("say(x)"), "'x' is not declared")
        self.assertEqual((e.line, e.col), (2, 5))

    def test_assign_to_undeclared(self):
        self.check_error(in_load("y = 3"), "'y' is not declared")

    def test_redeclared(self):
        self.check_error(in_load("var a = 1\nvar a = 2"), "already declared on line 2")

    def test_no_shadowing(self):
        self.check_error("var a = 1\n" + in_load("var a = 2"), "already declared")

    def test_variable_out_of_scope(self):
        self.check_error(in_load("if true { var a = 1 }\nsay(a)"), "'a' is not declared")

    def test_global_uses_later_global(self):
        self.check_error("var a = b\nvar b = 1", "'b' is not declared")

    def test_global_calls_function(self):
        self.check_error("fn f() { return 1 }\nvar a = f()", "can't call a function")

    # --- types ---

    def test_string_in_variable(self):
        self.check_error(in_load('var s = "hello"'), "strings can't be stored")

    def test_assign_wrong_type(self):
        self.check_error(in_load("var a = 1\na = true"), "'a' is int, can't assign bool")

    def test_math_on_bool(self):
        self.check_error(in_load("var a = true + 1"), "'+' needs int, got bool")

    def test_math_on_string(self):
        self.check_error(in_load('say("a" * 2)'), "'*' needs int, got string")

    def test_condition_must_be_bool(self):
        self.check_error(in_load("var x = 5\nwhile x { }"), "condition of 'while' must be true/false")

    def test_and_needs_bool(self):
        self.check_error(in_load("var a = 1 and true"), "'and' needs bool, got int")

    def test_compare_int_with_bool(self):
        self.check_error(in_load("var a = 1 == true"), "can't compare int with bool")

    def test_division_by_zero(self):
        self.check_error(in_load("var a = 5 / 0"), "division by zero")

    # --- functions ---

    def test_unknown_function(self):
        self.check_error(in_load("foo(1)"), "unknown function 'foo'")

    def test_wrong_argument_count(self):
        self.check_error("fn f(a, b) { }\n" + in_load("f(1)"), "f() takes 2 arguments, got 1")

    def test_wrong_argument_type(self):
        self.check_error("fn f(a) { }\n" + in_load("f(true)"), "argument 1 of f() needs int")

    def test_void_result_used(self):
        self.check_error("fn f() { say(1) }\n" + in_load("var a = f()"), "doesn't return a value")

    def test_direct_recursion(self):
        self.check_error("fn f(n) { return f(n) }", "recursion is not allowed (f -> f)")

    def test_indirect_recursion(self):
        self.check_error("fn a() { b() }\nfn b() { c() }\nfn c() { a() }",
                         "recursion is not allowed (a -> b -> c -> a)")

    def test_missing_return_path(self):
        self.check_error("fn f(x) {\n if x > 0 { return 1 }\n}", "doesn't return a value on every path")

    def test_mixed_return_types(self):
        self.check_error("fn f(x) {\n if x > 0 { return 1 }\n return true\n}", "returns int on line 2 but bool")

    def test_return_outside_function(self):
        self.check_error(in_load("return"), "only be used inside a function")

    def test_function_named_like_builtin(self):
        self.check_error("fn say() { }", "built-in command")

    def test_function_defined_twice(self):
        self.check_error("fn f() { }\nfn f() { }", "already defined")

    def test_function_used_as_variable(self):
        self.check_error("fn f() { return 1 }\n" + in_load("var a = f"), "is a function")

    # --- built-ins ---

    def test_say_needs_arguments(self):
        self.check_error(in_load("say()"), "needs at least one")

    def test_setblock_argument_count(self):
        self.check_error(in_load('setblock(1, 2, "stone")'), "setblock() takes 4 arguments")

    def test_setblock_needs_quoted_block(self):
        self.check_error(in_load("setblock(1, 2, 3, 4)"), "must be a block id in quotes")

    def test_invalid_block_id(self):
        self.check_error(in_load('setblock(1, 2, 3, "Gold Block")'), "not a valid block id")

    def test_setblock_coordinate_type(self):
        self.check_error(in_load('setblock(1, true, 3, "stone")'), "argument 2 of setblock() needs int")

    def test_block_states_are_allowed(self):
        check(parse(tokenize(in_load('setblock(1, 2, 3, "oak_leaves[persistent=true]")'))))

    def test_bad_block_states(self):
        self.check_error(in_load('setblock(1, 2, 3, "oak_leaves[persistent]")'), "not a valid block id")

    def test_block_states_only_for_blocks(self):
        self.check_error(in_load('summon("pig[age=1]", 1, 2, 3)'), "not a valid entity id")

    def test_fill_argument_count(self):
        self.check_error(in_load('fill(1, 2, 3, 4, 5, "stone")'), "fill() takes 7 arguments")

    def test_fill_coordinate_type(self):
        self.check_error(in_load('fill(1, 2, 3, 4, true, 6, "stone")'), "argument 5 of fill() needs int")

    def test_fill_too_big(self):
        self.check_error(in_load('fill(0, 0, 0, 100, 100, 100, "stone")'), "allows at most 32768")


if __name__ == "__main__":
    unittest.main()