# A tiny fake Minecraft, used only by the tests.
#
# It reads the generated .mcfunction files and runs them one command at a time,
# copying the real game's rules for the commands our code generator uses:
#   scoreboard, execute (if/unless/store), function (with macros),
#   return / return run, data modify storage, tellraw, setblock, fill, summon, give.
#
# The important rule (Minecraft 1.20.3+):
#   "return run function X" only stops the current file if X returned a value.
#   If X ended without a return, the current file just keeps going.
#
# Like the real game, it stops after 65536 commands (gamerule maxCommandChainLength).

import json
import os
import re
import sys
import threading

MAX_COMMANDS = 65536
FILL_LIMIT = 32768   # a /fill bigger than this fails in Minecraft


def fill_box(world, corners, block):
    # kept separate from blocky/simulator.py on purpose: the fake Minecraft
    # should not share code with the compiler it is testing
    x1, y1, z1, x2, y2, z2 = corners
    xs = range(min(x1, x2), max(x1, x2) + 1)
    ys = range(min(y1, y2), max(y1, y2) + 1)
    zs = range(min(z1, z2), max(z1, z2) + 1)
    if len(xs) * len(ys) * len(zs) > FILL_LIMIT:
        return
    for x in xs:
        for y in ys:
            for z in zs:
                world[(x, y, z)] = block

# Every loop iteration is one more nested function call (while_body calls
# while_cond calls while_body ...). Real Minecraft keeps these on its own heap,
# so the only limit there is MAX_COMMANDS. This fake one uses Python's call
# stack, which by default only allows about 1000 nested calls, so allow more.
sys.setrecursionlimit(200_000)


def wrap32(n):
    n &= 0xFFFFFFFF
    return n - 0x100000000 if n >= 0x80000000 else n


class FakeMinecraft:
    def __init__(self, pack_dir, ns):
        self.dir = os.path.join(pack_dir, "data", ns, "function")
        self.ns = ns
        self.scores = {}        # (holder, objective) -> int
        self.storage = {}       # (storage id, key) -> value
        self.chat = []
        self.world = {}
        self.events = []
        self.commands_run = 0

    # ---------- files ----------

    def read_function(self, name):
        ns, path = name.split(":")
        with open(os.path.join(self.dir, path + ".mcfunction"), encoding="utf-8") as f:
            return [line.rstrip("\n") for line in f if line.strip()]

    def run_function(self, name, macro_args=None):
        """Run a function file. Returns its return value, or None if it didn't return."""
        for line in self.read_function(name):
            if line.startswith("$"):                    # macro line: fill in $(key)
                line = re.sub(r"\$\((\w+)\)", lambda m: str(macro_args[m.group(1)]), line[1:])
            result = self.run(line)
            if result is not None:
                return result
        return None

    # ---------- one command ----------
    # run() returns a value only when the command makes the function return

    def run(self, cmd):
        self.commands_run += 1
        if self.commands_run > MAX_COMMANDS:
            raise RuntimeError("maxCommandChainLength reached")
        w = cmd.split(" ")

        if w[0] == "return":
            if w[1] == "run":
                value = self.run_value(w[2:])
                return value             # None means "didn't return", keep going
            return int(w[1])

        if w[0] == "execute":
            return self.execute(w[1:])

        self.run_value(w)
        return None

    def run_value(self, w):
        """Run a non-return command. For 'function', give back the function's return value."""
        if w[0] == "function":
            args = None
            if len(w) > 2 and w[2] == "with":           # function x with storage ns:args
                store = w[4]
                args = {k: v for (s, k), v in self.storage.items() if s == store}
            return self.run_function(w[1], args)

        if w[0] == "scoreboard":
            self.scoreboard(w[1:])
        elif w[0] == "data":                            # data modify storage S K set value V
            self.storage[(w[3], w[4])] = json.loads(w[7]) if w[7].startswith('"') else int(w[7])
        elif w[0] == "tellraw":
            self.chat.append(self.text(json.loads(" ".join(w[2:]))))
        elif w[0] == "setblock":
            self.world[(int(w[1]), int(w[2]), int(w[3]))] = w[4]
        elif w[0] == "fill":
            fill_box(self.world, [int(v) for v in w[1:7]], w[7])
        elif w[0] == "summon":
            self.events.append(f"summon {w[1]} {w[2]} {w[3]} {w[4]}")
        elif w[0] == "give":
            self.events.append(f"give {w[2]} {w[3]}")
        else:
            raise ValueError("fake minecraft doesn't know: " + " ".join(w))
        return None

    def scoreboard(self, w):
        if w[0] == "objectives":
            return
        # players set|add|remove H O N    or    players operation H O OP H2 O2
        key = (w[2], w[3])
        if w[1] == "set":
            self.scores[key] = int(w[4])
        elif w[1] == "add":
            self.scores[key] = wrap32(self.scores.get(key, 0) + int(w[4]))
        elif w[1] == "remove":
            self.scores[key] = wrap32(self.scores.get(key, 0) - int(w[4]))
        elif w[1] == "operation":
            a = self.scores.get(key, 0)
            b = self.scores.get((w[5], w[6]), 0)
            op = w[4]
            if op == "=":    r = b
            elif op == "+=": r = wrap32(a + b)
            elif op == "-=": r = wrap32(a - b)
            elif op == "*=": r = wrap32(a * b)
            elif op == "/=": r = a if b == 0 else wrap32(a // b)   # divide by 0 fails
            elif op == "%=": r = a if b == 0 else a % b
            elif op == "<":  r = min(a, b)
            elif op == ">":  r = max(a, b)
            else: raise ValueError(op)
            self.scores[key] = r
        elif w[1] == "get":
            return self.scores.get(key, 0)

    def execute(self, w):
        store = None
        i = 0
        while i < len(w):
            if w[i] == "store":                 # store result|success score H O / storage S K int 1
                if w[i + 2] == "score":
                    store = (w[i + 1], "score", (w[i + 3], w[i + 4]))
                    i += 5
                else:
                    store = (w[i + 1], "storage", (w[i + 3], w[i + 4]))
                    i += 7
            elif w[i] in ("if", "unless"):      # if|unless score H O matches R / OP H2 O2
                word = w[i]
                a = self.scores.get((w[i + 2], w[i + 3]), 0)
                if w[i + 4] == "matches":
                    ok = self.matches(a, w[i + 5])
                    i += 6
                else:
                    b = self.scores.get((w[i + 5], w[i + 6]), 0)
                    ok = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "=": a == b}[w[i + 4]]
                    i += 7
                if word == "unless":
                    ok = not ok
                if not ok:
                    if store and store[0] == "success":
                        self.store(store, 0)
                    return None
                if i >= len(w):                 # condition was the last part
                    if store:
                        self.store(store, 1)
                    return None
            elif w[i] == "run":
                rest = w[i + 1:]
                if rest[0] == "return":
                    return self.run(" ".join(rest))
                value = self.run_value(rest)
                if rest[0] == "scoreboard" and rest[2] == "get":
                    value = self.scores.get((rest[3], rest[4]), 0)
                if store:
                    self.store(store, value if store[0] == "result" else 1)
                return None
            else:
                raise ValueError("fake minecraft: execute " + " ".join(w))
        return None

    def matches(self, value, r):
        if ".." not in r:
            return value == int(r)
        low, high = r.split("..")
        return (low == "" or value >= int(low)) and (high == "" or value <= int(high))

    def store(self, store, value):
        kind, where, key = store
        if where == "score":
            self.scores[key] = value
        else:
            self.storage[key] = value

    def text(self, parts):
        out = ""
        for p in parts:
            if isinstance(p, str):
                out += p
            elif "text" in p:
                out += p["text"]
            elif "score" in p:
                out += str(self.scores.get((p["score"]["name"], p["score"]["objective"]), 0))
            elif "nbt" in p:
                out += self.storage[(p["storage"], p["nbt"])]
        return out

    # ---------- like loading the world ----------

    def load(self, ticks=0):
        # run in a thread with a big stack (Windows gives Python a small one)
        errors = []

        def work():
            try:
                self.run_function(f"{self.ns}:run")
                for _ in range(ticks):
                    if os.path.exists(os.path.join(self.dir, "tick.mcfunction")):
                        self.commands_run = 0           # the limit is per tick
                        self.run_function(f"{self.ns}:tick")
            except Exception as e:
                errors.append(e)

        try:
            old_size = threading.stack_size(128 * 1024 * 1024)   # Windows allows at most 256 MB
        except ValueError:
            old_size = None                                       # keep the default size
        try:
            t = threading.Thread(target=work)
            t.start()
            t.join()
        finally:
            if old_size is not None:
                threading.stack_size(old_size)
        if errors:
            raise errors[0]
        return self