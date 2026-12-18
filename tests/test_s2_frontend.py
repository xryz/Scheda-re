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

    def test_continue_in_while(self):
        src = open(os.path.join(EX, "continue.c")).read()
        self.assertEqual(run_py(src, "skip_three", 6), 12)

    def test_continue_refused_in_lowered_for_and_allowed_in_dowhile(self):
        from cleartext_re.from_c import ParseError
        with self.assertRaises(ParseError):
            parse_function("int f(int n) { for (int i = 0; i < n; i++) { if (i == 1) { continue; } } return n; }")
        src = ("int f(int n) { int c = 0; int i = 0; do { i++; "
               "if (i == 2) { continue; } c += i; } while (i < 4); return c; }")
        self.assertEqual(run_py(src, "f", 0), 8)

    def test_switch_and_break(self):
        sw = open(os.path.join(EX, "switch.c")).read()
        self.assertEqual(run_py(sw, "kind", 0), 10)
        self.assertEqual(run_py(sw, "kind", 1), 20)
        self.assertEqual(run_py(sw, "kind", 9), 30)
        pick = open(os.path.join(EX, "switchbreak.c")).read()
        self.assertEqual(run_py(pick, "pick", 2), 20)
        self.assertEqual(run_py(pick, "pick", 7), 30)
        brk = open(os.path.join(EX, "break.c")).read()
        self.assertEqual(run_py(brk, "first_over", 7), 7)
        self.assertEqual(run_py(brk, "first_over", 500), 100)

    def test_ternary(self):
        src = open(os.path.join(EX, "ternary.c")).read()
        self.assertEqual(run_py(src, "clamp3", 50), 50)
        self.assertEqual(run_py(src, "clamp3", 150), 100)
        self.assertEqual(run_py(src, "clamp3", -5), 0)

    def test_initialiser_lists(self):
        src = open(os.path.join(EX, "initlist.c")).read()
        self.assertEqual(run_py(src, "sum_pt", 5), 5 + 2 + 1 + 2 + 3)

    def test_designated_initialisers(self):
        src = open(os.path.join(EX, "initdesig.c")).read()
        self.assertEqual(run_py(src, "f", 2), 4 + 2 * 2)
        self.assertEqual(run_py(src, "f", -3), 4 + 2 * -3)

    def test_dowhile_runs_once(self):
        src = open(os.path.join(EX, "dowhile.c")).read()
        self.assertEqual(run_py(src, "countdown", 3), 3)
        self.assertEqual(run_py(src, "countdown", 0), 1)

    def test_array_index_read_write(self):
        src = open(os.path.join(EX, "arrays.c")).read()
        self.assertEqual(run_py(src, "arr_sum", 1, 2), 8)
        self.assertEqual(run_py(src, "arr_sum", -4, 10), 14)

    def test_pointer_to_local_lifts(self):
        src = open(os.path.join(EX, "pointer.c")).read()
        self.assertEqual(run_py(src, "ptr_swap_sum", 1, 2), 8)
        self.assertEqual(run_py(src, "ptr_swap_sum", 0, 0), 5)

    def test_pointer_params(self):
        src = open(os.path.join(EX, "pointerparam2.c")).read()
        ns = {}
        exec(emit(parse_function(src), "python"), ns)
        cell = ns["_Cell"](5)
        self.assertEqual(ns["add_to"](cell, 3), 8)
        self.assertEqual(cell.v, 8)
        src2 = open(os.path.join(EX, "pointeraddr.c")).read()
        ns2 = {}
        exec(emit(parse_function(src2), "python"), ns2)
        self.assertEqual(ns2["via_param_addr"](1), 5)

    def test_null_pointer_comparison(self):
        src = open(os.path.join(EX, "nullptr.c")).read()
        self.assertEqual(run_py(src, "check_null", 5), 1)

    def test_pointer_edges_refused(self):
        from cleartext_re.from_c import ParseError
        for src in ["int f(int a) { int **pp; return a; }",
                    "int f(int a) { int *p = &a; return *(int *)p; }",
                    "int f(int *p) { return *(p + 1); }"]:
            with self.assertRaises(ParseError):
                parse_function(src)

    def test_struct_param_and_return(self):
        ns = {}
        exec(emit(parse_function(open(os.path.join(EX, "structparam.c")).read()), "python"), ns)
        p = ns["Point"]()
        p.x, p.y = 3, 4
        self.assertEqual(ns["point_sum"](p), 7)
        ns2 = {}
        exec(emit(parse_function(open(os.path.join(EX, "structret.c")).read()), "python"), ns2)
        r = ns2["make_point"](3)
        self.assertEqual((r.x, r.y), (3, 6))

    def test_struct_field_read_write(self):
        src = open(os.path.join(EX, "struct.c")).read()
        self.assertEqual(run_py(src, "sum_fields", 3, 4), 8)

    def test_switch_fallthrough_refused(self):
        from cleartext_re.from_c import ParseError
        with self.assertRaises(ParseError):
            parse_function("int f(int x){ switch(x){ case 1: case 2: return 1; } return 0; }")

    @unittest.skipUnless(shutil.which("gcc"), "gcc not available")
    def test_differential_new_examples(self):
        for f in ["forloop.c", "cast.c", "castfloat.c", "compound.c",
                  "switch.c", "switchbreak.c", "break.c", "struct.c", "arrays.c",
                  "ternary.c", "initlist.c", "dowhile.c", "structparam.c", "structret.c",
                  "initdesig.c", "pointer.c", "pointerparam.c", "pointerparam2.c",
                  "pointeraddr.c", "continue.c", "nullptr.c"]:
            p, fl, sk, n = compare(os.path.join(EX, f))
            self.assertEqual(fl, 0, f)
            self.assertGreater(p, 0, f)


if __name__ == "__main__":
    unittest.main(verbosity=2)
