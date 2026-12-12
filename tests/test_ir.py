# Intermediate code tests. Run with:  python -m unittest discover tests
#
# Two kinds of tests:
#   - shape: the IR follows the basic-block rules (every block ends in one jump, ...)
#   - behaviour: running the IR in the simulator prints the right things

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from bk_files import all_bk_files, read

from blocky.lexer import tokenize
from blocky.parser import parse
from blocky.semantic import check
from blocky.ir import build_ir, Copy, Compute, CallFn, Goto, Branch, Ret, ENDS_BLOCK
from blocky.simulator import Simulator

def ir_of(src):
    tree = parse(tokenize(src))
    return build_ir(tree, check(tree))


def run(src, ticks=0):
    return Simulator(ir_of(src)).run(ticks)


def chat(src, ticks=0):
    return run(src, ticks).chat


def in_load(body):
    return "on load {\n" + body + "\n}"


def example_files():
    return all_bk_files()


class TestShape(unittest.TestCase):

    def test_every_block_ends_with_one_jump(self):
        for name, src in example_files():
            for unit in ir_of(src).units:
                for block in unit.blocks:
                    with self.subTest(file=name, block=f"{unit.name}/{block.label}"):
                        self.assertIsInstance(block.instrs[-1], ENDS_BLOCK)
                        for ins in block.instrs[:-1]:
                            self.assertNotIsInstance(ins, ENDS_BLOCK)

    def test_jump_targets_exist(self):
        for name, src in example_files():
            for unit in ir_of(src).units:
                labels = {b.label for b in unit.blocks}
                for block in unit.blocks:
                    last = block.instrs[-1]
                    targets = []
                    if isinstance(last, Goto):
                        targets = [last.target]
                    if isinstance(last, Branch):
                        targets = [last.if_true, last.if_false]
                    for t in targets:
                        self.assertIn(t, labels)

    def test_temps_are_assigned_once_in_whole_program(self):
        for name, src in example_files():
            assigned = []
            for unit in ir_of(src).units:
                for block in unit.blocks:
                    for ins in block.instrs:
                        if isinstance(ins, (Copy, Compute)) and ins.dest.startswith("#t"):
                            assigned.append(ins.dest)
            self.assertEqual(len(assigned), len(set(assigned)), name)

    def test_one_operation_per_instruction(self):
        # (a + b) * 2 needs two Compute instructions
        ir = ir_of(in_load("var a = 1\nvar b = 2\nvar x = (a + b) * 2"))
        computes = [i for i in ir.units[-1].blocks[0].instrs if isinstance(i, Compute)]
        self.assertEqual([c.op for c in computes], ["+", "*"])
        self.assertEqual(computes[1].a, computes[0].dest)   # the * uses the result of the +

    def test_while_shape(self):
        load = ir_of(in_load("var i = 0\nwhile i < 3 {\n i = i + 1\n}")).units[-1]
        labels = [b.label for b in load.blocks]
        self.assertEqual(labels, ["entry", "while_cond_1", "while_body_1", "while_end_1"])
        self.assertEqual(load.blocks[0].instrs[-1], Goto("while_cond_1"))
        self.assertIsInstance(load.blocks[1].instrs[-1], Branch)
        self.assertEqual(load.blocks[2].instrs[-1], Goto("while_cond_1"))   # loop back

    def test_call_copies_arguments_then_calls(self):
        ir = ir_of("fn add(a, b) { return a + b }\n" + in_load("var x = add(1, 2)"))
        instrs = ir.units[-1].blocks[0].instrs
        self.assertEqual(instrs[0], Copy("add.a", 1))
        self.assertEqual(instrs[1], Copy("add.b", 2))
        self.assertEqual(instrs[2], CallFn("add"))
        self.assertEqual(instrs[3].src, "add.#ret")

    def test_units_order(self):
        ir = ir_of("fn b() { a() }\nfn a() { say(1) }\n" + in_load("b()") + "\non tick { }")
        self.assertEqual([u.name for u in ir.units], ["init", "a", "b", "load", "tick"])

    def test_function_ends_with_return(self):
        ir = ir_of("fn f() { say(1) }")
        self.assertIsInstance(ir.units[1].blocks[-1].instrs[-1], Ret)


class TestBehaviour(unittest.TestCase):

    def test_squares_example(self):
        sim = run(read("squares.bk"))
        self.assertEqual(sim.chat[0], "square of 1 is 1")
        self.assertEqual(sim.chat[-1], "square of 10 is 100")
        self.assertEqual(len(sim.world), 21)
        self.assertEqual(sim.world[(20, 64, 40)], "gold_block")   # 20*20/10 = 40

    def test_staircase_example(self):
        sim = run(read("staircase.bk"))
        self.assertEqual(len(sim.world), 55)     # 1 + 2 + ... + 10

    def test_pyramid_example(self):
        sim = run(read("pyramid.bk"))
        # layers of 19x19, 17x17, ..., 1x1
        self.assertEqual(len(sim.world), sum(n * n for n in range(1, 20, 2)))
        self.assertEqual(sim.world[(9, -51, 9)], "sandstone")       # the top block
        self.assertEqual(sim.chat, ["pyramid done"])

    def test_dome_example(self):
        sim = run(read("dome.bk"))
        for (x, y, z) in sim.world:
            d = (x - 30) ** 2 + (y + 60) ** 2 + z ** 2
            self.assertTrue(36 < d <= 49)         # every block is on the shell
        self.assertEqual(len(sim.world), 265)

    def test_checkerboard_example(self):
        sim = run(read("checkerboard.bk"))
        self.assertEqual(len(sim.world), 256)
        self.assertEqual(sim.world[(-30, -61, 0)], "black_concrete")
        self.assertEqual(sim.world[(-29, -61, 0)], "white_concrete")

    def test_precedence(self):
        self.assertEqual(chat(in_load("say(1 + 2 * 3, \" \", (1 + 2) * 3)")), ["7 9"])

    def test_division_like_minecraft(self):
        # rounds down (not toward zero), % has the sign of the right side
        self.assertEqual(chat(in_load('var a = -7\nsay(a / 2, " ", a % 3)')), ["-4 2"])

    def test_divide_by_zero_at_runtime_gives_left_side(self):
        self.assertEqual(chat(in_load("var z = 0\nvar a = 5\na = a / z\nsay(a)")), ["5"])

    def test_overflow_wraps(self):
        self.assertEqual(chat(in_load("var a = 2147483647\nsay(a + 1)")), ["-2147483648"])

    def test_bools(self):
        src = in_load("var t = true\nsay(t, \" \", not t, \" \", t and 1 > 2, \" \", t or false)")
        self.assertEqual(chat(src), ["true false false true"])

    def test_unary_minus(self):
        self.assertEqual(chat(in_load("var a = 5\nsay(-a, \" \", - -a)")), ["-5 5"])

    def test_if_else_if(self):
        src = """
fn grade(s) {
    if s >= 90 { return 1 } else if s >= 50 { return 2 } else { return 3 }
}
on load { say(grade(95), grade(70), grade(10)) }
"""
        self.assertEqual(chat(src), ["123"])

    def test_nested_calls(self):
        src = "fn add(a, b) { return a + b }\n" + in_load("say(add(add(1, 2), add(3, 4)))")
        self.assertEqual(chat(src), ["10"])

    def test_function_calling_function(self):
        src = "fn sq(n) { return n * n }\nfn sum_sq(a, b) { return sq(a) + sq(b) }\n" + \
              in_load("say(sum_sq(3, 4))")
        self.assertEqual(chat(src), ["25"])

    def test_globals_and_tick(self):
        src = "var count = 10\non tick {\n count = count + 1\n}\n" + in_load('say("start ", count)')
        sim = run(src, ticks=3)
        self.assertEqual(sim.chat, ["start 10"])
        self.assertEqual(sim.scores["count"], 13)

    def test_nested_loops(self):
        src = in_load("var n = 0\nvar i = 0\nwhile i < 4 {\n var j = 0\n while j < 5 {\n"
                      "  n = n + 1\n  j = j + 1\n }\n i = i + 1\n}\nsay(n)")
        self.assertEqual(chat(src), ["20"])

    def test_infinite_loop_is_stopped(self):
        with self.assertRaises(RuntimeError):
            run(in_load("while true { }"))


if __name__ == "__main__":
    unittest.main()