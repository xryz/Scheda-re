"""The vertical slice: C -> IR -> python, executed and checked."""
import sys, unittest
sys.path.insert(0, "/opt/cleartext-re")
from cleartext_re import emit, parse_function


def run_py(src: str, fn_name: str, *args):
    ns = {}
    exec(emit(parse_function(src), "python"), ns)
    return ns[fn_name](*args)


ADD = "int add(int a, int b) { return a + b; }"
FACT = "int fact(int n) { int acc = 1; while (n > 1) { acc = acc * n; n = n - 1; } return acc; }"


class Slice(unittest.TestCase):
    def test_add(self):
        self.assertEqual(run_py(ADD, "add", 2, 3), 5)

    def test_factorial(self):
        self.assertEqual(run_py(FACT, "fact", 5), 120)

    def test_width_is_kept(self):
        # int32 wraps: 2147483647 + 1 -> -2147483648, not Python's unbounded 2147483648
        src = "int bump(int a) { return a + 1; }"
        self.assertEqual(run_py(src, "bump", 2147483647), -2147483648)

    def test_zig_declared_not_implemented(self):
        with self.assertRaises(NotImplementedError):
            emit(parse_function(ADD), "zig")


if __name__ == "__main__":
    unittest.main(verbosity=2)
