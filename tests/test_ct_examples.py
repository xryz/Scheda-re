import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, "/opt/cleartext-core/src")

from cleartext_re import emit  # noqa: E402
from cleartext_re.from_ct import parse_ct_function  # noqa: E402

EXAMPLES = ("checked_byte.ct", "record_return.ct", "string_match.ct")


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
