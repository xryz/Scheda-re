import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, "/opt/cleartext-core/src")

from cleartext_re import emit  # noqa: E402
from cleartext_re.from_c import ParseError  # noqa: E402
from cleartext_re.from_ct import parse_ct_function  # noqa: E402


def core_python(src: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "prog.ct")
        with open(p, "w") as fh:
            fh.write(src)
        env = dict(os.environ, PYTHONPATH="/opt/cleartext-core/src")
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile", p, "--stdout"],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise RuntimeError(r.stdout + r.stderr)
        return r.stdout


def run_c(c_src: str, symbol: str, args, ret_c="long long", fmt="%lld"):
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "t.c")
        driver = (
            "#include <stdio.h>\n#include <stdlib.h>\n"
            f"int main(int argc, char **argv) {{ printf(\"{fmt}\\n\", ({ret_c})"
            f"{symbol}(atoll(argv[1]))); return 0; }}\n"
        )
        with open(p, "w") as fh:
            fh.write(c_src + driver)
        exe = os.path.join(td, "t")
        cc = subprocess.run(["gcc", "-O0", "-w", "-o", exe, p],
                            capture_output=True, text=True)
        if cc.returncode != 0:
            raise RuntimeError(cc.stderr)
        return subprocess.run([exe, str(args)], capture_output=True, text=True).stdout.strip()


def int_python_run(src: str, name: str, arg: int) -> int:
    ns = {}
    exec(compile(core_python(src), "<core>", "exec"), ns)
    return ns[name](arg)


class CtToC(unittest.TestCase):
    def test_ct_while_sum_to_c_matches_core_python(self):
        src = (
            "using core.\n"
            "To sum to:\n"
            "  expect n as integer.\n"
            "  Set total to 0.\n"
            "  Set i to 0.\n"
            "  Repeat while i is less than n:\n"
            "    Set i to i plus 1.\n"
            "    Set total to total plus i.\n"
            "  return total.\n"
        )
        fn = parse_ct_function(src)
        c_src = emit(fn, "c")
        self.assertIn("int64_t sum_to(", c_src)
        for n in (0, 1, 5, 10):
            self.assertEqual(int(run_c(c_src, "sum_to", n)), int_python_run(src, "sum_to", n))

    def test_ct_if_else_and_break(self):
        src = (
            "using core.\n"
            "To first over:\n"
            "  expect n as integer.\n"
            "  Set i to 0.\n"
            "  Repeat while i is less than 100:\n"
            "    If i is greater than n:\n"
            "      break.\n"
            "    Set i to i plus 1.\n"
            "  return i.\n"
        )
        fn = parse_ct_function(src)
        c_src = emit(fn, "c")
        for n in (0, 3, 10):
            self.assertEqual(int(run_c(c_src, "first_over", n)),
                             int_python_run(src, "first_over", n))

    def test_ct_self_recursion_fact_matches_python(self):
        src = (
            "using core.\n"
            "To fact:\n"
            "  expect n as integer.\n"
            "  If n is less than 2:\n"
            "    return 1.\n"
            "  Set prev to n minus 1.\n"
            "  Set p to fact using prev.\n"
            "  return n times p.\n"
        )
        c_src = emit(parse_ct_function(src), "c")
        for n in (0, 1, 5, 10):
            self.assertEqual(int(run_c(c_src, "fact", n)), int_python_run(src, "fact", n))

    def test_ct_repeat_for_each_range_and_list(self):
        src = (
            "using core.\n"
            "To sum range:\n"
            "  expect n as integer.\n"
            "  Set total to 0.\n"
            "  Repeat for each i in range numbers using 1 and n:\n"
            "    Set total to total plus i.\n"
            "  return total.\n"
        )
        c_src = emit(parse_ct_function(src), "c")
        for n in (0, 1, 5, 10):
            self.assertEqual(int(run_c(c_src, "sum_range", n)),
                             int_python_run(src, "sum_range", n))
        src2 = (
            "using core.\n"
            "To sum list:\n"
            "  expect n as integer.\n"
            "  Set total to 0.\n"
            "  Repeat for each x in [1, 2, 3, 4]:\n"
            "    Set total to total plus x.\n"
            "  return total.\n"
        )
        c_src2 = emit(parse_ct_function(src2), "c")
        self.assertIn("int64_t __ct_array_", c_src2)
        self.assertEqual(int(run_c(c_src2, "sum_list", 0)),
                         int_python_run(src2, "sum_list", 0))

    def test_ct_refuses_outside_subset(self):
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  expect a as string.\n  return a.\n")
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  Set x to halt using \"stop\".\n  return 0.\n")
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  Repeat for each x in \"abc\":\n    Set y to x.\n  return 0.\n")


if __name__ == "__main__":
    unittest.main()
