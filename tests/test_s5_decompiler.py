"""S5: Ghidra-style decompiler output normalised and parsed through the C front-end."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cleartext_re import emit
from cleartext_re.from_c import ParseError
from cleartext_re.from_decompiler import normalize, parse_decompiled_function
from diff_harness import compare

EX = os.path.join(ROOT, "examples")


def _temp_normalised(name):
    with open(os.path.join(EX, name)) as fh:
        src = fh.read()
    tf = tempfile.NamedTemporaryFile("w", suffix=".c", delete=False)
    tf.write(normalize(src))
    tf.close()
    return tf.name


class Decompiler(unittest.TestCase):
    def test_normalise_strips_noise_and_maps_widths(self):
        src = open(os.path.join(EX, "ghidra_alias.c")).read()
        out = normalize(src)
        self.assertNotIn("WARNING", out)
        self.assertNotIn("__thiscall", out)
        self.assertIn("uint32_t FUN_00402000", out)
        self.assertIn("uint32_t uVar1", out)

    def test_sample_function_runs(self):
        src = open(os.path.join(EX, "ghidra_sample.c")).read()
        fn = parse_decompiled_function(src)
        self.assertEqual(fn.symbol_name, "FUN_00401234")
        self.assertEqual(fn.return_type, "int32")
        ns = {}
        exec(emit(fn, "python"), ns)
        self.assertEqual(ns["FUN_00401234"](-3), 6)
        self.assertEqual(ns["FUN_00401234"](4), 8)

    def test_alias_types_keep_width(self):
        src = open(os.path.join(EX, "ghidra_alias.c")).read()
        fn = parse_decompiled_function(src)
        self.assertEqual(fn.return_type, "uint32")
        ns = {}
        exec(emit(fn, "python"), ns)
        self.assertEqual(ns["FUN_00402000"](5, 3), 6)
        self.assertEqual(ns["FUN_00402000"](9, 1), 9)

    def test_pointers_in_decompiler_output_still_refused(self):
        src = ("undefined4 FUN_0(int param_1) { int iVar1; iVar1 = *(int *)(param_1 + 4); "
               "return iVar1; }")
        with self.assertRaises(ParseError):
            parse_decompiled_function(src)

    @unittest.skipUnless(shutil.which("gcc"), "gcc not available")
    def test_differential_against_normalised_c(self):
        for f in ["ghidra_sample.c", "ghidra_alias.c"]:
            tmp = _temp_normalised(f)
            try:
                p, fl, sk, n = compare(tmp)
                self.assertEqual(fl, 0, f)
                self.assertGreater(p, 0, f)
            finally:
                os.unlink(tmp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
