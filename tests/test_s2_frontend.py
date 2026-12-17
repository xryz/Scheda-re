"""S2 front-end growth: casts, compound assignment, ++/--, for loops."""
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cleartext_re import emit, parse_function
from diff_harness import compare

EX = os.path.join(ROOT, "examples")


def run_py(src, name, *args):
    ns = {}
    exec(emit(parse_function(src), "python"), ns)
    return ns[name](*args)


class Frontend(unittest.TestCase):
    def test_for_loop(self):
        src = ("int sum(int n) { int acc = 0; for (int i = 0; i < n; i++) { acc += i; } "
               "return acc; }")
        self.assertEqual(run_py(src, "sum", 5), 10)
        self.assertEqual(run_py(src, "sum", 0), 0)

    def test_compound_assign_exact(self):
        src = ("unsigned int mix(unsigned int a, unsigned int b) { a ^= b; a |= 3; a <<= 1; "
               "b >>= 1; a += b; return a; }")
        a, b = 12, 5
        a ^= b; a |= 3; a = (a << 1) & 0xFFFFFFFF; b >>= 1; a = (a + b) & 0xFFFFFFFF
        self.assertEqual(run_py(src, "mix", 12, 5), a)

    def test_cast_narrow(self):
        src = "int narrow(unsigned int a) { return (unsigned char)a; }"
        self.assertEqual(run_py(src, "narrow", 300), 44)

    def test_cast_float_to_int_truncates_toward_zero(self):
        src = "int toi(double x) { return (int)x; }"
        self.assertEqual(run_py(src, "toi", 2.5), 2)
        self.assertEqual(run_py(src, "toi", -2.5), -2)

    def test_inc_dec_statements(self):
        src = "int f(int a) { a++; ++a; a--; return a; }"
        self.assertEqual(run_py(src, "f", 5), 6)

    @unittest.skipUnless(shutil.which("gcc"), "gcc not available")
    def test_differential_new_examples(self):
        for f in ["forloop.c", "cast.c", "castfloat.c", "compound.c"]:
            p, fl, sk, n = compare(os.path.join(EX, f))
            self.assertEqual(fl, 0, f)
            self.assertGreater(p, 0, f)


if __name__ == "__main__":
    unittest.main(verbosity=2)
