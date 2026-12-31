import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scheda_re import emit, parse_function  # noqa: E402

CORE_SRC = os.environ.get("SCHEDA_CORE_SRC", "/opt/scheda-core/src")


def compile_ct(src: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "p.ct")
        with open(p, "w") as fh:
            fh.write(src)
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "scheda.cli", "compile", p, "--stdout"],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise RuntimeError(r.stdout + r.stderr + "\n---\n" + src)
        return r.stdout


def load(src: str, name: str):
    ns = {}
    exec(compile(compile_ct(src), "<gen>", "exec"), ns)
    return ns[name]


def _mix_ref(a, b):
    m = 2 ** 32
    x = (a % m) ^ (b % m)
    x |= 3
    x = (x << 1) % m
    y = (b % m) >> 1
    return (x + y) % m


class CtOps(unittest.TestCase):
    STRUCT = ("struct Point { int x; int y; };\n"
              "int sum_fields(int a, int b) {\n"
              "    struct Point p;\n    p.x = a;\n    p.y = b;\n"
              "    p.x = p.x + 1;\n    return p.x + p.y;\n}\n")
    ARR = ("int pick(int a) {\n    int xs[3] = {1, 2, 3};\n"
           "    xs[1] = a;\n    return xs[0] + xs[1] + xs[2];\n}\n")

    CASES = [
        ("int le(int a, int b) { return a <= b; }", "le", [(1, 2), (2, 2), (3, 2)],
         lambda a, b: int(a <= b)),
        ("int ge(int a, int b) { return a >= b; }", "ge", [(1, 2), (2, 2), (3, 2)],
         lambda a, b: int(a >= b)),
        ("int ne(int a, int b) { return a != b; }", "ne", [(1, 2), (2, 2)],
         lambda a, b: int(a != b)),
        ("int andop(int a, int b) { return a && b; }", "andop", [(0, 1), (2, 3), (1, 0)],
         lambda a, b: int(bool(a) and bool(b))),
        ("int orop(int a, int b) { return a || b; }", "orop", [(0, 0), (0, 5), (5, 0)],
         lambda a, b: int(bool(a) or bool(b))),
        ("int notop(int a) { return !a; }", "notop", [(0,), (7,)], lambda a: int(not a)),
        ("int bnot(int a) { return ~a; }", "bnot", [(0,), (5,), (-3,)], lambda a: ~a),
        ("int band(int a, int b) { return a & b; }", "band", [(6, 3), (0, 5)],
         lambda a, b: a & b),
        ("int bor(int a, int b) { return a | b; }", "bor", [(6, 3), (0, 5)], lambda a, b: a | b),
        ("int bxor(int a, int b) { return a ^ b; }", "bxor", [(6, 3), (7, 7)],
         lambda a, b: a ^ b),
        ("int shl(int a, int b) { return a << b; }", "shl", [(1, 3), (5, 1)],
         lambda a, b: a << b),
        ("int shr(int a, int b) { return a >> b; }", "shr", [(16, 2), (-7, 1)],
         lambda a, b: a >> b),
        ("int rem3(int a) { return a % 3; }", "rem3", [(7,), (-7,), (0,)], lambda a: a - int(a / 3) * 3),
        ("int idiv(int a, int b) { return a / b; }", "idiv", [(7, 2), (-7, 2)],
         lambda a, b: int(a / b)),
        ("int neg(int a) { return -a; }", "neg", [(5,), (-4,)], lambda a: -a),
        ("int tern(int a) { return a > 5 ? a : -a; }", "tern", [(9,), (2,), (-3,)],
         lambda a: a if a > 5 else -a),
        ("int nest(int a) { return a > 100 ? 100 : (a < 0 ? 0 : a); }", "nest",
         [(200,), (50,), (-5,)], lambda a: 100 if a > 100 else (0 if a < 0 else a)),
        ("unsigned int wrapu(unsigned int a) { return a + 1; }", "wrapu",
         [(0,), (7,), (-1,)], lambda a: (a + 1) % 2 ** 32),
        ("unsigned int mix(unsigned int a, unsigned int b) { a ^= b; a |= 3; a <<= 1; b >>= 1; a += b; return a; }",
         "mix", [(0, -1), (5, 9)], None),
        ("int narrow(unsigned int a) { return (unsigned char)a; }", "narrow",
         [(0,), (300,), (256 + 7,)], lambda a: (a % 2 ** 32) % 256),
        ("int toi(double x) { return (int)x; }", "toi",
         [(2.9,), (-2.9,)], lambda x: int(x)),
    ]

    def test_ops_via_ct(self):
        for src, name, vectors, ref in self.CASES:
            fn = parse_function(src)
            ct = emit(fn, "ct")
            gen = load(ct, name)
            f = ref if ref is not None else (_mix_ref if name == "mix" else None)
            for args in vectors:
                self.assertEqual(gen(*args), f(*args), (name, args, ct))

    def test_struct_and_array_via_ct(self):
        f = parse_function(self.STRUCT)
        gen = load(emit(f, "ct"), "sum_fields")
        for a, b in ((1, 2), (5, 7), (-3, 4)):
            self.assertEqual(gen(a, b), a + 1 + b)
        f = parse_function(self.ARR)
        gen = load(emit(f, "ct"), "pick")
        for a in (10, -2):
            self.assertEqual(gen(a), 1 + a + 3)

    def test_struct_param_and_return(self):
        src = ("struct Point { int x; int y; };\n"
               "int point_sum(struct Point p) { return p.x + p.y; }\n")
        f = parse_function(src)
        gen = load(emit(f, "ct"), "point_sum")
        self.assertEqual(gen({"x": 2, "y": 5}), 7)
        src2 = ("struct Point { int x; int y; };\n"
                "struct Point make_point(int a) {\n"
                "    struct Point p;\n    p.x = a;\n    p.y = a * 2;\n    return p;\n}\n")
        f2 = parse_function(src2)
        gen2 = load(emit(f2, "ct"), "make_point")
        self.assertEqual(gen2(4), {"x": 4, "y": 8})

    def test_null_pointer_via_ct(self):
        src = ("int check_null(int a) {\n    int *p = 0;\n    int *q = 0;\n"
               "    p = 0;\n    q = &a;\n    if (p == 0) { return 1; }\n"
               "    if (q != 0) { return 2; }\n    return 3;\n}\n")
        gen = load(emit(parse_function(src), "ct"), "check_null")
        for a in (0, 5, -3):
            self.assertEqual(gen(a), 1)
        same_src = ("int same_addr(int a, int b) {\n    int x = a;\n    int y = b;\n"
                    "    int *p = &x;\n    int *q = &y;\n    if (p == q) { return 1; }\n"
                    "    if (p == &x) { return 2; }\n    return 0;\n}\n")
        same_gen = load(emit(parse_function(same_src), "ct"), "same_addr")
        self.assertEqual(same_gen(1, 2), 2)
        null_src = ("int null_cell(int a) {\n    int x = a;\n    int *p = &x;\n"
                    "    *p = a + 1;\n    if (p == 0) { return 0; }\n"
                    "    if (p != 0) { return x; }\n    return -1;\n}\n")
        null_gen = load(emit(parse_function(null_src), "ct"), "null_cell")
        self.assertEqual(null_gen(3), 4)
        setnull_src = ("int set_null(int a) {\n    int *p = &a;\n    p = 0;\n"
                       "    if (p == 0) { return 5; }\n    return 0;\n}\n")
        setnull_gen = load(emit(parse_function(setnull_src), "ct"), "set_null")
        self.assertEqual(setnull_gen(9), 5)

    def test_loops_via_ct(self):
        src = ("int skip(int n) {\n    int i = 0;\n    int total = 0;\n"
               "    while (i < n) { i++; if (i == 2) { continue; } total += i; }\n"
               "    return total;\n}\n")
        gen = load(emit(parse_function(src), "ct"), "skip")
        self.assertEqual(gen(5), 1 + 3 + 4 + 5)
        src2 = ("int stop(int n) {\n    int i = 0;\n"
                "    while (i < 100) { if (i >= n) { break; } i++; }\n"
                "    return i;\n}\n")
        gen2 = load(emit(parse_function(src2), "ct"), "stop")
        self.assertEqual(gen2(7), 7)
        src3 = ("int down(int n) {\n    int c = 0;\n"
                "    do { c++; n--; } while (n > 0);\n    return c;\n}\n")
        gen3 = load(emit(parse_function(src3), "ct"), "down")
        self.assertEqual(gen3(4), 4)
        self.assertEqual(gen3(0), 1)

    def test_pointers_as_cells_via_ct(self):
        src = ("int ptr_swap_sum(int a, int b) {\n    int x = a;\n    int y = b;\n"
               "    int *p;\n    int *q;\n    p = &x;\n    q = &y;\n"
               "    *p = *p + *q;\n    *q = 5;\n    return x + y;\n}\n")
        gen = load(emit(parse_function(src), "ct"), "ptr_swap_sum")
        for a, b in ((2, 3), (10, -4)):
            self.assertEqual(gen(a, b), (a + b) + 5)
        src2 = ("int via_param_addr(int a) {\n    int *p = &a;\n    *p = 5;\n"
                "    return a;\n}\n")
        gen2 = load(emit(parse_function(src2), "ct"), "via_param_addr")
        self.assertEqual(gen2(7), 5)
        same_src = ("int same(int a) {\n    int x = a;\n    int y = a;\n    int *p = &x;\n"
                    "    int *q = &y;\n    *p = a + 1;\n    if (p == q) { return 0; }\n"
                    "    if (p != q) { return x; }\n    return -1;\n}\n")
        gen_same = load(emit(parse_function(same_src), "ct"), "same")
        for a in (0, 3, 9):
            self.assertEqual(gen_same(a), a + 1)
        def _body(t):
            return "\n".join(l for l in t.splitlines()
                             if not l.startswith("using ")).strip()
        ans_ct = emit(parse_function("int answer() { return 42; }\n"), "ct")
        use_ct = emit(parse_function("int use() { return answer() + 1; }\n"), "ct")
        combo0 = ("using core.\n\n" + _body(ans_ct) + "\n\n" + _body(use_ct) + "\n")
        ns0 = {}
        exec(compile(compile_ct(combo0), "<zero>", "exec"), ns0)
        self.assertEqual((ns0["answer"](), ns0["use"]()), (42, 43))
        from scheda_re import parse_python_function
        pa = parse_python_function("def panswer() -> int:\n    return 5\n")
        pu = parse_python_function("def puse() -> int:\n    return panswer() * 2\n",
                                   known_functions={"panswer": "int32"})
        combo_py = ("using core.\n\n" + _body(emit(pa, "ct")) + "\n\n"
                    + _body(emit(pu, "ct")) + "\n")
        ns_py = {}
        exec(compile(compile_ct(combo_py), "<zeropy>", "exec"), ns_py)
        self.assertEqual(ns_py["puse"](), 10)
        empty_if_src = ("int f(int a) { int c = 0; if (a > 2) { } else { c = 1; } "
                        "return c + a; }\n")
        empty_if = load(emit(parse_function(empty_if_src), "ct"), "f")
        self.assertEqual((empty_if(1), empty_if(5)), (2, 5))
        dw_src = ("int f(int n) { int c = 0; int i = 0; do { i++; "
                  "if (i == 2) { continue; } c += i; } while (i < 4); return c; }\n")
        dw = load(emit(parse_function(dw_src), "ct"), "f")
        self.assertEqual(dw(0), 8)
        dw2_src = ("int g(int n) { int c = 0; do { c++; if (c == 2) { continue; } "
                   "n = n - 1; } while (n != 0); return c; }\n")
        dw2 = load(emit(parse_function(dw2_src), "ct"), "g")
        self.assertEqual(dw2(3), 4)
        wd_src = "int wait_down(int n) { while (n > 0) { } return n; }\n"
        wd = load(emit(parse_function(wd_src), "ct"), "wait_down")
        self.assertEqual((wd(0), wd(-3)), (0, -3))
        pick_src = ("int *pick(int *p, int *q, int which) {\n"
                    "    if (which != 0) { return p; }\n    return q;\n}\n")
        use_src = ("int use(int a, int b) {\n    int x = a;\n    int y = b;\n"
                   "    int *p = &x;\n    int *q = &y;\n"
                   "    int *r = pick(p, q, 0);\n    *r = 7;\n    return x + y;\n}\n")
        def _body(t):
            return "\n".join(l for l in t.splitlines()
                             if not l.startswith("using ")).strip()
        combo = ("using core.\nusing reverse.\n\n"
                 + _body(emit(parse_function(pick_src), "ct")) + "\n\n"
                 + _body(emit(parse_function(use_src), "ct")) + "\n")
        ns2 = {}
        exec(compile(compile_ct(combo), "<combo>", "exec"), ns2)
        self.assertEqual([ns2["use"](a, 5) for a in (0, 3)], [7, 10])
        src3 = "void bump(int *p) {\n    *p = *p + 1;\n}\n"
        gen3 = load(emit(parse_function(src3), "ct"), "bump")
        cell = {"v": 4}
        gen3(cell)
        self.assertEqual(cell, {"v": 5})
        src4 = ("int add_to(int *p, int v) {\n    *p = *p + v;\n    return *p;\n}\n")
        gen4 = load(emit(parse_function(src4), "ct"), "add_to")
        cell4 = {"v": 10}
        self.assertEqual(gen4(cell4, 7), 17)
        self.assertEqual(cell4, {"v": 17})

    def test_python_boolops(self):
        from scheda_re import parse_python_function
        src = ("def pick(a: int, b: int) -> int:\n"
               "    if a <= b and not a == 0:\n        return 1\n    return 0\n")
        fn = parse_python_function(src)
        ct = emit(fn, "ct")
        gen = load(ct, "pick")
        ns = {}
        exec(src, ns)
        for args in ((0, 5), (1, 5), (5, 2), (2, 2)):
            self.assertEqual(gen(*args), ns["pick"](*args), (args, ct))


if __name__ == "__main__":
    unittest.main()
