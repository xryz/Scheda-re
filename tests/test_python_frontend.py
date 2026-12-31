import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scheda_re import emit, parse_python_function  # noqa: E402
from scheda_re.from_c import ParseError  # noqa: E402


CASES = [
    ("def skip_evens(n: int) -> int:\n    total: int = 0\n    for i in range(n):\n        if i < 2:\n            continue\n        total += i\n    return total\n",
     "skip_evens", [(0,), (5,), (10,)]),
    ("def override_target() -> int:\n    last: int = 0\n    for i in range(4):\n        i = i + 10\n        last = i\n    return last\n",
     "override_target", [()]),
    ("def sum_to(n: int) -> int:\n    total: int = 0\n    for i in range(n):\n        total += i\n    return total\n",
     "sum_to", [(0,), (1,), (5,)]),
    ("def countdown(n: int) -> int:\n    total: int = 0\n    for i in range(n, 0, -1):\n        total += i\n    return total\n",
     "countdown", [(0,), (4,)]),
    ("def first_over(limit: int) -> int:\n    found: int = -1\n    for i in range(0, 100):\n        if i * i > limit:\n            found = i\n            break\n    return found\n",
     "first_over", [(10,), (30,), (0,)]),
    ("def add(a: int, b: int) -> int:\n    return a + b\n", "add",
     [(2, 3), (-5, 7), (0, 0)]),
    ("def clamp(a: int) -> int:\n    if a < 0:\n        return 0\n    elif a > 100:\n        return 100\n    return a\n",
     "clamp", [(-5,), (0,), (50,), (100,), (101,)]),
    ("def scale(a: float, k: float) -> float:\n    return a * k\n", "scale",
     [(2.5, 4.0), (-1.5, 2.0)]),
    ("def is_big(a: int, b: int) -> bool:\n    return a > b\n", "is_big",
     [(1, 2), (5, 2)]),
    ("def bump(a: int) -> int:\n    x: int = a\n    x += 2\n    return x\n", "bump",
     [(0,), (7,)]),
    ("def half(a: int) -> float:\n    return a / 2\n", "half", [(3,), (4,)]),
]


def compile_ct(src: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "prog.ct")
        with open(path, "w") as fh:
            fh.write(src)
        core_src = os.environ.get("SCHEDA_CORE_SRC", "/opt/scheda-core/src")
        env = dict(os.environ, PYTHONPATH=core_src)
        r = subprocess.run([sys.executable, "-m", "scheda.cli", "compile", path,
                            "--stdout"], capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise RuntimeError(r.stdout + r.stderr + "\n---\n" + src)
        return r.stdout


def load_fn(py_src: str, name: str):
    ns = {}
    exec(compile(py_src, "<gen>", "exec"), ns)
    return ns[name]


class PythonFrontend(unittest.TestCase):
    def test_python_to_ct_roundtrip(self):
        for src, name, vectors in CASES:
            fn = parse_python_function(src)
            ns = {}
            exec(src, ns)
            orig = ns[name]
            ct = emit(fn, "ct")
            compiled = compile_ct(ct)
            gen = load_fn(compiled, name)
            for args in vectors:
                self.assertEqual(gen(*args), orig(*args), (name, args, ct))
            cns = {}
            exec(compile(emit(fn, "c"), "gen.c", "exec"), {}) if False else None
            pns = {}
            exec(compile(emit(fn, "python"), "gen.py", "exec"), pns)
            for args in vectors:
                self.assertEqual(pns[name](*args), orig(*args), (name, args))

    def test_refusals(self):
        with self.assertRaises(ParseError):
            parse_python_function("def f(a):\n    return a\n")
        with self.assertRaises(ParseError):
            parse_python_function("def f(a: int) -> int:\n    for i in [1, 2]:\n        pass\n    return a\n")
        with self.assertRaises(ParseError):
            parse_python_function("def f(a: int) -> int:\n    return a % 2\n")

    def test_while_emits_to_ct(self):
        fn = parse_python_function(
            "def down(a: int) -> int:\n    while a > 0:\n        a -= 1\n    return a\n")
        ct = emit(fn, "ct")
        self.assertIn("Repeat while", ct)
        gen = load_fn(compile_ct(ct), "down")
        for a in (0, 3, 7):
            self.assertEqual(gen(a), 0)


if __name__ == "__main__":
    unittest.main()
