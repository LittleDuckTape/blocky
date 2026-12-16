# Code generator tests. Run with:  python -m unittest discover tests
#
# Main idea: build the datapack, run it in the fake Minecraft (fake_minecraft.py),
# and check it prints / builds EXACTLY what the IR simulator says it should.

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from fake_minecraft import FakeMinecraft
from bk_files import all_bk_files, read

from blocky.errors import BlockyError
from blocky.lexer import tokenize
from blocky.parser import parse
from blocky.semantic import check
from blocky.ir import build_ir
from blocky.codegen import generate
from blocky.simulator import Simulator

def in_load(body):
    return "on load {\n" + body + "\n}"


class CodegenTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, src, ns="test"):
        tree = parse(tokenize(src))
        ir = build_ir(tree, check(tree))
        pack = generate(ir, ns)
        pack.write(self.tmp, "test pack")
        return ir, pack

    def same_as_simulator(self, src, ticks=0):
        # run in both and compare everything the player could see
        ir, pack = self.build(src)
        sim = Simulator(ir).run(ticks)
        mc = FakeMinecraft(self.tmp, "test").load(ticks)
        self.assertEqual(mc.chat, sim.chat)
        self.assertEqual(mc.world, sim.world)
        self.assertEqual(mc.events, sim.events)
        return mc

    def read(self, path):
        with open(os.path.join(self.tmp, path), encoding="utf-8") as f:
            return f.read()


class TestSameAsSimulator(CodegenTest):

    def test_examples(self):
        for name, src in all_bk_files():
            with self.subTest(example=name):
                self.same_as_simulator(src, ticks=5)
                shutil.rmtree(self.tmp)
                self.tmp = tempfile.mkdtemp()

    def test_code_after_loop_runs_once(self):
        # regression test: before every block ended in "return", the code after a
        # loop ran once for every time the loop had run (it printed "done" 4 times)
        mc = self.same_as_simulator(in_load("var i = 0\nwhile i < 3 {\n i = i + 1\n}\nsay(\"done\")"))
        self.assertEqual(mc.chat, ["done"])

    def test_if_else_runs_one_side(self):
        src = in_load("var x = 5\nif x > 3 {\n say(\"big\")\n} else {\n say(\"small\")\n}\nsay(\"end\")")
        self.assertEqual(self.same_as_simulator(src).chat, ["big", "end"])

    def test_math(self):
        self.same_as_simulator(in_load(
            'var a = 17\nvar b = -5\nsay(a + b, " ", a - b, " ", a * b, " ", a / b, " ", a % b)\n'
            'say(a + 3, " ", a - 3, " ", a * 3, " ", a / 3, " ", a % 3, " ", -a)'))

    def test_right_side_is_the_destination(self):
        # x = 10 - x must not overwrite x before reading it
        mc = self.same_as_simulator(in_load("var x = 3\nx = 10 - x\nsay(x)"))
        self.assertEqual(mc.chat, ["7"])

    def test_comparisons(self):
        src = in_load('var a = 4\nvar b = 7\n'
                      'say(a < b, a <= b, a > b, a >= b, a == b, a != b)\n'
                      'say(a < 4, a <= 4, a > 4, a >= 4, a == 4, a != 4)\n'
                      'say(5 < a, 5 > a, 4 == a, 1 < 2)')
        mc = self.same_as_simulator(src)
        self.assertEqual(mc.chat[0], "truetruefalsefalsefalsetrue")

    def test_logic(self):
        self.same_as_simulator(in_load(
            "var t = true\nvar f = false\nsay(t and f, t or f, not t, t and true, f or false)"))

    def test_functions(self):
        self.same_as_simulator(
            "fn add(a, b) { return a + b }\n"
            "fn sq(n) { return n * n }\n"
            "fn hyp2(a, b) { return add(sq(a), sq(b)) }\n" +
            in_load("say(hyp2(3, 4), \" \", add(add(1, 2), add(3, 4)))"))

    def test_divide_by_zero(self):
        self.same_as_simulator(in_load("var z = 0\nvar a = 9\nsay(a / z, \" \", a % z)"))

    def test_builtins_with_computed_values(self):
        self.same_as_simulator(in_load(
            "var i = 2\nsetblock(i, 60 + i, -i, \"stone\")\n"
            "summon(\"pig\", i, 70, i * 3)\ngive(\"diamond\", i + 1)"))

    def test_fill_with_computed_values(self):
        self.same_as_simulator(in_load(
            "var h = 2\nvar i = 0\nwhile i < 3 {\n"
            "fill(i, 0, 0, i, h + i, 1, \"oak_leaves[persistent=true]\")\n i = i + 1\n}"))

    def test_fill_too_big_at_runtime_does_nothing(self):
        mc = self.same_as_simulator(in_load('var n = 100\nfill(0, 0, 0, n, n, n, "stone")\nsay("ok")'))
        self.assertEqual(mc.world, {})

    def test_tick(self):
        mc = self.same_as_simulator("var n = 0\non tick {\n n = n + 2\n}", ticks=4)
        self.assertEqual(mc.scores[("$n", "test")], 8)


class TestFiles(CodegenTest):

    def test_pack_files(self):
        self.build(in_load("say(1)") + "\non tick { }")
        meta = json.loads(self.read("pack.mcmeta"))["pack"]
        self.assertIn("pack_format", meta)
        self.assertIn("min_format", meta)
        load = json.loads(self.read("data/minecraft/tags/function/load.json"))
        self.assertEqual(load["values"], ["test:run"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "data/minecraft/tags/function/tick.json")))

    def test_no_tick_tag_without_on_tick(self):
        self.build(in_load("say(1)"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data/minecraft/tags/function/tick.json")))

    def test_every_block_file_ends_with_return(self):
        ir, pack = self.build(read("features.bk"))
        for path, cmds in pack.files.items():
            if path in ("run", "tick") or path.startswith("macro/"):
                continue
            with self.subTest(file=path):
                self.assertTrue(cmds[-1].startswith("return"))

    def test_constant_coordinates_need_no_macro(self):
        ir, pack = self.build(in_load('setblock(1, 64, 2, "stone")'))
        self.assertIn("setblock 1 64 2 stone", pack.files["load/entry"])
        self.assertNotIn("macro/setblock", pack.files)

    def test_computed_coordinates_use_macro(self):
        ir, pack = self.build(in_load('var x = 5\nsetblock(x, 64, 0, "stone")'))
        self.assertEqual(pack.files["macro/setblock"], ["$setblock $(x) $(y) $(z) $(block)"])

    def test_constant_fill_needs_no_macro(self):
        ir, pack = self.build(in_load('fill(0, 64, 0, 2, 65, 2, "stone")'))
        self.assertIn("fill 0 64 0 2 65 2 stone", pack.files["load/entry"])
        self.assertNotIn("macro/fill", pack.files)

    def test_computed_fill_uses_macro(self):
        ir, pack = self.build(in_load('var i = 0\nwhile i < 2 {\nfill(i, 64, 0, i, 70, 0, "stone")\ni = i + 1\n}'))
        self.assertEqual(pack.files["macro/fill"], ["$fill $(x1) $(y1) $(z1) $(x2) $(y2) $(z2) $(block)"])

    def test_maze_waits_for_the_world_to_load(self):
        # nothing may be built in the first 99 ticks (the chunks might not be loaded yet)
        mc = self.same_as_simulator(read("maze.bk"), ticks=99)
        self.assertEqual(mc.world, {})

    def test_maze_has_a_way_out(self):
        # build examples/maze.bk, run it in the fake Minecraft, then walk the
        # maze with a breadth-first search from the entrance
        from collections import deque
        mc = self.same_as_simulator(read("maze.bk"), ticks=101)   # built on tick 100
        world, ground, size, oz = mc.world, -60, 25, 30   # maze corner is at x 0, z 30
        def is_path(x, z):
            return 0 <= x < size and oz <= z < oz + size and \
                not world.get((x, ground, z), "").startswith("oak_leaves")
        start, goal = (23, oz + 24), (1, oz)
        seen, todo = {start}, deque([start])
        while todo:
            x, z = todo.popleft()
            for nxt in ((x + 1, z), (x - 1, z), (x, z + 1), (x, z - 1)):
                if is_path(*nxt) and nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        self.assertIn(goal, seen)
        cells = {(2 * c + 1, oz + 2 * r + 1) for c in range(12) for r in range(12)}
        self.assertTrue(cells <= seen)                 # every cell can be reached
        paths = sum(1 for x in range(size) for z in range(oz, oz + size) if is_path(x, z))
        self.assertEqual(paths - len(cells) - 2, len(cells) - 1)   # perfect maze: no loops

    def test_constants_are_set_up(self):
        ir, pack = self.build(in_load("var a = 5\nsay(a * 10)"))
        self.assertIn("scoreboard players set #c10 test 10", pack.files["run"])

    def test_function_names_are_lowercased(self):
        ir, pack = self.build("fn DoIt() { say(1) }\n" + in_load("DoIt()"))
        self.assertIn("fn/doit/entry", pack.files)

    def test_function_names_that_clash(self):
        with self.assertRaises(BlockyError):
            self.build("fn go() { say(1) }\nfn GO() { say(2) }")


if __name__ == "__main__":
    unittest.main()