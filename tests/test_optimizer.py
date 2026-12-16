# Optimizer tests. Run with:  python -m unittest discover tests
#
# The most important rule: the optimized program must do EXACTLY the same thing
# as the original one. So most tests run both versions and compare.

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from fake_minecraft import FakeMinecraft
from bk_files import all_bk_files, read

from blocky.lexer import tokenize
from blocky.parser import parse
from blocky.semantic import check
from blocky.ir import build_ir, Copy, Compute, Branch, BranchCmp, ENDS_BLOCK
from blocky.optimizer import optimize
from blocky.simulator import Simulator
from blocky.codegen import generate
from blocky.stats import measure

def ir_of(src):
    tree = parse(tokenize(src))
    return build_ir(tree, check(tree))


def in_load(body):
    return "on load {\n" + body + "\n}"


def user_scores(sim):
    # only the user's variables: temporaries and return slots may differ
    return {k: v for k, v in sim.scores.items() if "#" not in k}


# programs that use every feature, used for the "same behaviour" tests
PROGRAMS = {
    "math": in_load('var a = 17\nvar b = -5\nsay(a + b, a - b, a * b, a / b, a % b, -a)\n'
                    'say(2 * 3 + 1, 10 / 3, 7 % 2, 2147483647 + 1, (1 + 2) * (3 + 4))'),
    "identities": in_load('var x = 9\nsay(x * 1, x + 0, x - 0, x / 1, 0 + x, 1 * x, x * 0, x % 1)'),
    "logic": in_load('var t = true\nvar f = false\nsay(t and f, t or f, not t, t and true, f or false,'
                     ' true and t, false or t, f and false, t or true)'),
    "compare": in_load('var a = 4\nvar b = 7\nsay(a < b, a <= b, a > b, a >= b, a == b, a != b)\n'
                       'say(5 < a, 4 == a, 1 < 2, 3 != 3)'),
    "if_else": in_load('var x = 5\nif x > 3 {\n say("big")\n} else {\n say("small")\n}\n'
                       'if true {\n say("always")\n}\nif false {\n say("never")\n}\nsay("end")'),
    "loops": in_load('var n = 0\nvar i = 0\nwhile i < 4 {\n var j = 0\n while j < 5 {\n'
                     '  n = n + 1\n  j = j + 1\n }\n i = i + 1\n}\nsay(n)'),
    "while_false": in_load('while false {\n say("no")\n}\nsay("done")'),
    "functions": "fn add(a, b) { return a + b }\nfn sq(n) { return n * n }\n"
                 "fn hyp2(a, b) { return add(sq(a), sq(b)) }\n"
                 "fn sign(x) {\n if x < 0 { return -1 } else if x == 0 { return 0 }\n return 1\n}\n" +
                 in_load('say(hyp2(3, 4), add(add(1, 2), add(3, 4)), sign(-5), sign(0), sign(9))'),
    "call_changes_global": "var g = 1\nfn bump() {\n g = g + 1\n}\n" +
                           in_load('var a = g\nbump()\nsay(a, " ", g)\nvar t = g + 0\nbump()\nsay(t, " ", g)'),
    "dead_code": "fn f(x) {\n return x\n say(\"unreachable\")\n}\n" +
                 in_load('f(1)\nvar unused = 3 * 4\nsay(f(2))'),
    "divide_by_zero": in_load('var z = 0\nvar a = 9\nsay(a / z, " ", a % z)'),
    "right_side_is_dest": in_load('var x = 3\nx = 10 - x\nx = x * x\nsay(x)'),
    "builtins": in_load('var i = 2\nsetblock(i, 60 + i * 1, -i, "stone")\nsetblock(1 + 1, 64, 0, "dirt")\n'
                        'summon("pig", i, 70, i * 3)\ngive("diamond", i + 1)'),
}


def all_programs():
    for name, src in PROGRAMS.items():
        yield name, src
    for name, src in all_bk_files():
        yield name, src


class TestSameBehaviour(unittest.TestCase):

    def test_simulator_gives_same_results(self):
        for name, src in all_programs():
            with self.subTest(program=name):
                ir = ir_of(src)
                before = Simulator(ir).run(ticks=3)
                after = Simulator(optimize(ir)[0]).run(ticks=3)
                self.assertEqual(after.chat, before.chat)
                self.assertEqual(after.world, before.world)
                self.assertEqual(after.events, before.events)
                self.assertEqual(user_scores(after), user_scores(before))

    def test_optimized_datapack_in_fake_minecraft(self):
        for name, src in all_programs():
            with self.subTest(program=name):
                tmp = tempfile.mkdtemp()
                try:
                    ir = ir_of(src)
                    optimized = optimize(ir)[0]
                    generate(optimized, "t").write(tmp, "test")
                    mc = FakeMinecraft(tmp, "t").load()
                    sim = Simulator(ir).run()
                    self.assertEqual(mc.chat, sim.chat)
                    self.assertEqual(mc.world, sim.world)
                    self.assertEqual(mc.events, sim.events)
                    # the "commands run" number in stats must match a real count
                    self.assertEqual(measure(optimized)["commands_run"], mc.commands_run)
                finally:
                    shutil.rmtree(tmp)

    def test_call_does_not_keep_old_global_value(self):
        # propagation must forget g after bump() changes it
        sim = Simulator(optimize(ir_of(PROGRAMS["call_changes_global"]))[0]).run()
        self.assertEqual(sim.chat, ["1 2", "2 3"])


class TestShape(unittest.TestCase):

    def test_blocks_still_end_with_one_jump(self):
        for name, src in all_programs():
            for unit in optimize(ir_of(src))[0].units:
                labels = {b.label for b in unit.blocks}
                self.assertEqual(unit.blocks[0].label, "entry")
                for block in unit.blocks:
                    with self.subTest(program=name, block=f"{unit.name}/{block.label}"):
                        self.assertIsInstance(block.instrs[-1], ENDS_BLOCK)
                        for ins in block.instrs[:-1]:
                            self.assertNotIsInstance(ins, ENDS_BLOCK)
                        last = block.instrs[-1]
                        for t in [getattr(last, a, None) for a in ("target", "if_true", "if_false")]:
                            if t:
                                self.assertIn(t, labels)

    def test_never_makes_code_bigger(self):
        for name, src in all_programs():
            ir = ir_of(src)
            self.assertLessEqual(optimize(ir)[0].instr_count(), ir.instr_count(), name)

    def test_running_twice_changes_nothing(self):
        for name, src in all_programs():
            once = optimize(ir_of(src))[0]
            self.assertEqual(optimize(once)[0].instr_count(), once.instr_count(), name)

    def test_original_ir_is_not_changed(self):
        ir = ir_of(PROGRAMS["math"])
        count = ir.instr_count()
        optimize(ir)
        self.assertEqual(ir.instr_count(), count)


class TestPasses(unittest.TestCase):

    def load_instrs(self, src):
        ir = optimize(ir_of(src))[0]
        unit = [u for u in ir.units if u.name == "load"][0]
        return [i for b in unit.blocks for i in b.instrs]

    def test_constant_folding(self):
        instrs = self.load_instrs(in_load("var x = 2 * 3 + 1"))
        self.assertIn(Copy("load.x", 7), instrs)
        self.assertFalse(any(isinstance(i, Compute) for i in instrs))

    def test_algebraic_rules(self):
        instrs = self.load_instrs(in_load("var a = 5\nvar b = 0\nb = a\nvar x = b * 1 + 0"))
        self.assertFalse(any(isinstance(i, Compute) for i in instrs))

    def test_compute_and_copy_are_merged(self):
        # inside a loop, so the optimizer can't know i's value
        instrs = self.load_instrs(in_load("var i = 0\nwhile i < 3 {\n i = i + 1\n}"))
        self.assertIn(Compute("+", "load.i", "load.i", 1), instrs)

    def test_dead_temporaries_removed(self):
        instrs = self.load_instrs(in_load("var a = 1\nsay(a)"))
        for i in instrs:
            if isinstance(i, (Copy, Compute)):
                self.assertFalse(i.dest.startswith("#t"))

    def test_unreachable_block_removed(self):
        ir = optimize(ir_of("fn f() {\n return 1\n say(2)\n}"))[0]
        labels = [b.label for u in ir.units for b in u.blocks]
        self.assertFalse(any(l.startswith("after_return") for l in labels))

    def test_if_true_becomes_straight_code(self):
        ir = optimize(ir_of(in_load('if true {\n say("yes")\n} else {\n say("no")\n}')))[0]
        load = [u for u in ir.units if u.name == "load"][0]
        self.assertEqual(len(load.blocks), 1)                # everything merged into entry
        self.assertNotIn("no", str(load.blocks[0].instrs))   # the else side is gone

    def test_compare_and_branch_fused(self):
        instrs = self.load_instrs(in_load("var i = 0\nwhile i < 3 {\n i = i + 1\n}"))
        self.assertTrue(any(isinstance(i, BranchCmp) for i in instrs))
        self.assertFalse(any(isinstance(i, Branch) for i in instrs))

    def test_examples_get_smaller(self):
        for name, src in all_bk_files():
            ir = ir_of(src)
            # 101 ticks so programs that build from 'on tick' (maze.bk) are measured too
            before, after = measure(ir, ticks=101), measure(optimize(ir)[0], ticks=101)
            self.assertLess(after["commands"], before["commands"], name)
            self.assertLess(after["commands_run"], before["commands_run"], name)

    def test_examples_fit_in_minecraft_limit(self):
        # Minecraft stops a run after 65536 commands (gamerule maxCommandChainLength)
        for name, src in all_bk_files():
            self.assertLess(measure(optimize(ir_of(src))[0])["commands_run"], 65536, name)


if __name__ == "__main__":
    unittest.main()