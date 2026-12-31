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
from scheda_re.from_ct import parse_ct_function  # noqa: E402

EXAMPLES = ("checked_byte.ct", "record_return.ct", "string_match.ct", "reverse_ops.ct", "string_ops.ct")


class CtExamples(unittest.TestCase):
    def test_ct_examples_emit_valid_c(self):
        for name in EXAMPLES:
            path = os.path.join(ROOT, "examples", "ct", name)
            with open(path, encoding="utf-8") as fh:
                fn = parse_ct_function(fh.read())
            c_src = emit(fn, "c")
            with tempfile.TemporaryDirectory() as td:
                c_path = os.path.join(td, "out.c")
                with open(c_path, "w", encoding="utf-8") as fh:
                    fh.write(c_src)
                r = subprocess.run(["gcc", "-c", "-o", os.path.join(td, "out.o"), c_path],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")


class CtReverseOpsExample(unittest.TestCase):
    def test_reverse_ops_runs(self):
        path = os.path.join(ROOT, "examples", "ct", "reverse_ops.ct")
        with open(path, encoding="utf-8") as fh:
            c_src = emit(parse_ct_function(fh.read()), "c")
        driver = ('#include <stdio.h>\n#include <stdlib.h>\n'
                  'int main(int c, char **v) { printf("%lld\\n", '
                  '(long long)reverse_ops(atoll(v[1]), atoll(v[2]))); return 0; }\n')
        with tempfile.TemporaryDirectory() as td:
            c_path = os.path.join(td, "out.c")
            with open(c_path, "w", encoding="utf-8") as fh:
                fh.write(c_src + driver)
            exe = os.path.join(td, "out")
            r = subprocess.run(["gcc", "-O0", "-w", "-o", exe, c_path],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            for a, b, want in (("1", "2", "4"), ("5", "2", "7")):
                out = subprocess.run([exe, a, b], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout.strip(), want)


class CtStringOpsExample(unittest.TestCase):
    def test_string_ops_runs(self):
        path = os.path.join(ROOT, "examples", "ct", "string_ops.ct")
        with open(path, encoding="utf-8") as fh:
            c_src = emit(parse_ct_function(fh.read()), "c")
        driver = ('#include <stdio.h>\n'
                  'int main(int c, char **v) { printf("%s\\n", string_ops(v[1])); return 0; }\n')
        with tempfile.TemporaryDirectory() as td:
            c_path = os.path.join(td, "out.c")
            with open(c_path, "w", encoding="utf-8") as fh:
                fh.write(c_src + driver)
            exe = os.path.join(td, "out")
            r = subprocess.run(["gcc", "-O0", "-w", "-o", exe, c_path],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            for value, want in (("clear text", "clear text!"), ("other", "other")):
                out = subprocess.run([exe, value], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout.strip(), want)
