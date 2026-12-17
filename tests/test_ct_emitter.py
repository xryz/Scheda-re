"""ClearText (.ct) emitter: IR -> Standard-dialect ClearText, compiled by the core compiler."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cleartext_re import emit, parse_function  # noqa: E402
from cleartext_re.ir import UnsafeConstruct  # noqa: E402
from diff_harness_ct import compare, compile_ct  # noqa: E402

EX = os.path.join(ROOT, "examples")


def _read(*parts):
    with open(os.path.join(EX, *parts)) as fh:
        return fh.read()


def run_ct(src: str, name: str, *args):
    """Emit .ct, compile it with the ClearText core compiler, run the resulting Python."""
    ct = emit(parse_function(src), "ct")
    with tempfile.TemporaryDirectory(prefix="ct-test-") as td:
        py = compile_ct(ct, td)
    ns: dict = {}
    exec(compile(py, "<ct>", "exec"), ns)
    return ct, ns[name](*args)


class ClearTextEmitter(unittest.TestCase):
    def test_add_exact_ct(self):
        ct, v = run_ct(_read("add.c"), "add", 2, 3)
        self.assertEqual(v, 5)
        self.assertIn("To add:", ct)
        self.assertIn("  expect a as integer.", ct)
        self.assertIn("  return a plus b.", ct)

    def test_clamp_single_exit(self):
        ct, v = run_ct(_read("ifelse.c"), "clamp", -5)
        self.assertEqual(v, 0)
        self.assertIn("Set result to 0.", ct)
        self.assertIn("If a is less than 0:", ct)
        self.assertIn("return result.", ct)
        _, v2 = run_ct(_read("ifelse.c"), "clamp", 50)
        _, v3 = run_ct(_read("ifelse.c"), "clamp", 200)
        self.assertEqual((v2, v3), (50, 100))

    def test_precedence_hoist(self):
        src = "int scale(int a, int b, int c) { return (a + b) * c; }"
        ct, v = run_ct(src, "scale", 2, 3, 4)
        self.assertEqual(v, 20)
        self.assertIn("Set tmp_1 to a plus b.", ct)
        self.assertIn("return tmp_1 times c.", ct)

    def test_refusals(self):
        refusals = [
            "int d(int a, int b) { return a / b; }",            # integer division
            "int m(int a, int b) { return a % b; }",            # modulo
            "int b(int a) { return a & 1; }",                   # bitwise
            "unsigned int u(unsigned int a) { return a + 1; }", # unsigned width
            "int w(int n) { int s = 0; while (n > 0) { s += n; n--; } return s; }",  # while
            "int t(int a) { if (a) { return 1; } return 0; }",  # integer condition
            "int p(int a) { int *q = &a; return *q; }",         # pointer
            "int g(int a, int b) { return a != b; }",           # !=
            "int l(int a, int b) { return a <= b; }",           # <=
        ]
        for src in refusals:
            with self.subTest(src=src):
                with self.assertRaises(UnsafeConstruct):
                    emit(parse_function(src), "ct")

    def test_diff_harness_ct(self):
        p, fl, sk, n = compare(os.path.join(EX, "add.c"))
        self.assertEqual(fl, 0)
        self.assertEqual(p, n)


if __name__ == "__main__":
    unittest.main()
