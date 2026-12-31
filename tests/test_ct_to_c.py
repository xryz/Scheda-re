import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_SRC = os.environ.get("SCHEDA_CORE_SRC", "/opt/scheda-core/src")
sys.path.insert(0, ROOT)
sys.path.insert(0, CORE_SRC)

from scheda_re import emit  # noqa: E402
from scheda_re.from_c import ParseError  # noqa: E402
from scheda_re.from_ct import parse_ct_function  # noqa: E402


def core_python(src: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "prog.ct")
        with open(p, "w") as fh:
            fh.write(src)
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "scheda.cli", "compile", p, "--stdout"],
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

    def test_ct_strings_and_booleans(self):
        src = ("using core.\n"
               "To greet:\n"
               "  expect name as string.\n"
               "  Set msg to name.\n"
               "  If msg is equal to \"bob\":\n"
               "    return \"yes\".\n"
               "  return \"no\".\n")
        c_src = emit(parse_ct_function(src), "c")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            driver = ('#include <stdio.h>\nint main(int c, char **v) { '
                      'printf("%s\\n", greet(v[1])); return 0; }\n')
            open(p, "w").write(c_src + driver)
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            for arg, want in (("bob", "yes"), ("ann", "no")):
                out = subprocess.run([os.path.join(td, "t"), arg], capture_output=True,
                                     text=True).stdout.strip()
                self.assertEqual(out, want)
        src_b = ("using core.\n"
                 "To is big:\n"
                 "  expect a as integer.\n"
                 "  Set big to a is greater than 10.\n"
                 "  return big.\n")
        c_b = emit(parse_ct_function(src_b), "c")
        self.assertIn("_Bool is_big(", c_b)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            driver = ('#include <stdio.h>\n#include <stdlib.h>\nint main(int c, char **v) { '
                      'printf("%d\\n", (int)is_big(atoll(v[1]))); return 0; }\n')
            open(p, "w").write(c_b + driver)
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            for arg, want in ((5, "0"), (12, "1")):
                out = subprocess.run([os.path.join(td, "t"), str(arg)], capture_output=True,
                                     text=True).stdout.strip()
                self.assertEqual(out, want)

    def test_ct_map_literal_becomes_c_struct(self):
        src = ("using core.\n"
               "To make pair:\n"
               "  expect a as integer.\n"
               "  Set p to {\"x\": a, \"y\": 8}.\n"
               "  return p.\n")
        c_src = emit(parse_ct_function(src), "c")
        import re
        sname = re.search(r"struct (CT_Record_\w+)", c_src).group(1)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            driver = (f"#include <stdio.h>\n#include <stdlib.h>\nint main(int c, char **v) {{ "
                      f"struct {sname} r = make_pair(atoll(v[1])); "
                      f"printf(\"%lld %lld\\n\", (long long)r.x, (long long)r.y); return 0; }}\n")
            open(p, "w").write(c_src + driver)
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            out = subprocess.run([os.path.join(td, "t"), "4"], capture_output=True,
                                 text=True).stdout.strip()
            self.assertEqual(out, "4 8")
        ns = {}
        exec(compile(core_python(src), "<core>", "exec"), ns)
        self.assertEqual(ns["make_pair"](4), {"x": 4, "y": 8})

    def test_ct_show_and_nested_map(self):
        src = ("using core.\n"
               "using io.\n"
               "To talk:\n"
               "  expect a as integer.\n"
               "  Show a.\n"
               "  Show \"hi\".\n"
               "  return a.\n")
        c_src = emit(parse_ct_function(src), "c")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            open(p, "w").write(c_src + '#include <stdlib.h>\nint main(int c, char **v) { '
                                       'return (int)talk(atoll(v[1])); }\n')
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            out = subprocess.run([os.path.join(td, "t"), "3"], capture_output=True,
                                 text=True).stdout
            self.assertEqual(out, "3\nhi\n")
        src2 = ("using core.\n"
                "To mk:\n"
                "  expect a as integer.\n"
                "  Set p to {\"a\": {\"x\": a}}.\n"
                "  Set v to p[\"a\"][\"x\"].\n"
                "  return v.\n")
        c2 = emit(parse_ct_function(src2), "c")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            driver = ('#include <stdio.h>\n#include <stdlib.h>\nint main(int c, char **v) { '
                      'printf("%lld\\n", (long long)mk(atoll(v[1]))); return 0; }\n')
            open(p, "w").write(c2 + driver)
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            out = subprocess.run([os.path.join(td, "t"), "5"], capture_output=True,
                                 text=True).stdout.strip()
            self.assertEqual(out, "5")

    def test_ct_call_and_console_show(self):
        src = ("using core.\n"
               "using io.\n"
               "To count down:\n"
               "  expect n as integer.\n"
               "  If n is greater than 0:\n"
               "    Show n on console.\n"
               "    Set m to n minus 1.\n"
               "    Call count down using m.\n"
               "  return n.\n")
        c_src = emit(parse_ct_function(src), "c")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            open(p, "w").write(c_src + '#include <stdio.h>\n#include <stdlib.h>\n'
                                       'int main(int c, char **v) { '
                                       'printf("ret %lld\\n", (long long)count_down(atoll(v[1]))); '
                                       'return 0; }\n')
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            out = subprocess.run([os.path.join(td, "t"), "3"], capture_output=True,
                                 text=True).stdout
            self.assertEqual(out, "3\n2\n1\nret 3\n")

    def test_ct_byte_checked_type(self):
        src = ("using core.\n"
               "using io.\n"
               "To add byte:\n"
               "  expect b as byte.\n"
               "  Set b to b plus 10.\n"
               "  return b.\n")
        c_src = emit(parse_ct_function(src), "c")
        self.assertIn("uint8_t add_byte(int64_t b__ct_raw)", c_src)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.c")
            driver = ('#include <stdio.h>\n#include <stdlib.h>\nint main(int c, char **v) { '
                      'printf("%u\\n", (unsigned)add_byte(atoll(v[1]))); return 0; }\n')
            open(p, "w").write(c_src + driver)
            cc = subprocess.run(["gcc", "-O0", "-w", "-o", os.path.join(td, "t"), p],
                                capture_output=True, text=True)
            self.assertEqual(cc.returncode, 0, cc.stderr)
            ok = subprocess.run([os.path.join(td, "t"), "10"], capture_output=True, text=True)
            self.assertEqual((ok.returncode, ok.stdout.strip()), (0, "20"))
            for arg, line in (("250", 5), ("300", 4)):
                bad = subprocess.run([os.path.join(td, "t"), arg], capture_output=True, text=True)
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn(f"line {line}", bad.stderr)
                self.assertIn("not a byte", bad.stderr)
        ns = {}
        exec(compile(core_python(src), "<core>", "exec"), ns)
        self.assertEqual(ns["add_byte"](10), 20)
        with self.assertRaises(RuntimeError):
            ns["add_byte"](250)

    def test_ct_refuses_outside_subset(self):
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  Set p to {\"x\": 1}.\n  Set y to p[\"z\"].\n  return y.\n")
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  Set x to halt using \"stop\".\n  return 0.\n")
        with self.assertRaises(ParseError):
            parse_ct_function("using core.\nTo f:\n  Repeat for each x in \"abc\":\n    Set y to x.\n  return 0.\n")


if __name__ == "__main__":
    unittest.main()
