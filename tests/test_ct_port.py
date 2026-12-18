"""The `.ct` port: syntax.ct compiled by the core compiler must match the Python implementation."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ct_port_harness import (check_emit_c_func, check_emit_expr, check_emit_func,  # noqa: E402
                              check_emit_py_expr, check_emit_py_func, check_emit_py_stmt,
                              check_emit_stmt, check_emit_tail, check_emit_zig_func,
                              check_expr, check_func, check_lexer, check_stmts,
                              check_syntax, check_types)


class CtPort(unittest.TestCase):
    def test_syntax_matches_python(self):
        passed, failed = check_syntax(os.path.join(ROOT, "ct_port", "syntax.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_lexer_matches_python(self):
        passed, failed = check_lexer(os.path.join(ROOT, "ct_port", "lexer.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_expr_matches_python(self):
        passed, failed = check_expr(os.path.join(ROOT, "ct_port", "expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 20)

    def test_stmts_matches_python(self):
        passed, failed = check_stmts(os.path.join(ROOT, "ct_port", "stmts.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 9)

    def test_func_matches_python(self):
        matched, failed, unported = check_func(os.path.join(ROOT, "ct_port", "func.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(matched, 16)
        self.assertEqual(matched + unported, 31)

    def test_emit_expr_matches_python(self):
        passed, failed = check_emit_expr(os.path.join(ROOT, "ct_port", "emit_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_types_matches_python(self):
        passed, failed, _skipped = check_types(os.path.join(ROOT, "ct_port", "types.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 20)

    def test_stmts_matches_python(self):
        passed, failed = check_stmts(os.path.join(ROOT, "ct_port", "stmts.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 9)

    def test_func_matches_python(self):
        matched, failed, unported = check_func(os.path.join(ROOT, "ct_port", "func.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(matched, 16)
        self.assertEqual(matched + unported, 31)

    def test_emit_expr_matches_python(self):
        passed, failed = check_emit_expr(os.path.join(ROOT, "ct_port", "emit_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_py_expr_matches_python(self):
        matched, failed, unported = check_emit_py_expr(
            os.path.join(ROOT, "ct_port", "emit_py_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 36)

    def test_emit_py_stmt_matches_python(self):
        matched, failed, unported = check_emit_py_stmt(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 82)

    def test_emit_py_function_matches_python(self):
        matched, failed, unported = check_emit_py_func(
            os.path.join(ROOT, "ct_port", "emit_py_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_c_function_matches_python(self):
        matched, failed, unported = check_emit_c_func(
            os.path.join(ROOT, "ct_port", "emit_c.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_emit_zig_function_matches_python(self):
        matched, failed, unported = check_emit_zig_func(
            os.path.join(ROOT, "ct_port", "emit_zig.ct"))
        self.assertEqual(failed, 0)
        self.assertEqual(unported, 0)
        self.assertGreaterEqual(matched, 29)

    def test_ct_cli_all_targets(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC
        from cleartext_re import emit, parse_function
        from cleartext_re.ir import UnsafeConstruct
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_cli.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_cli.py")
            with open(script, "w") as fh:
                fh.write(r.stdout)
            with open(os.path.join(ROOT, "examples", "add.c")) as fh:
                src = fh.read()
            f = parse_function(src)
            for target, ext in (("ct", ".ct"), ("python", ".py"), ("c", ".c"), ("zig", ".zig")):
                d = os.path.join(td, target)
                os.makedirs(d)
                shutil.copy(os.path.join(ROOT, "examples", "add.c"), os.path.join(d, "add.c"))
                rr = subprocess.run([sys.executable, script, target, "add.c"],
                                    cwd=d, capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)
                with open(os.path.join(d, "add" + ext)) as fh:
                    got = fh.read()
                self.assertEqual(got, emit(f, target), target)
            with self.assertRaises(UnsafeConstruct):
                emit(parse_function(
                    "int f(int a, int b) { int x = a; int y = b; int *p = &x; "
                    "int *q = &y; return p == q ? 1 : 0; }"), "ct")

    def test_ct_cli_end_to_end(self):
        import shutil
        import subprocess
        import tempfile
        from diff_harness_ct import CORE_SRC, compile_ct
        from cleartext_re import emit, parse_function
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile",
                            os.path.join(ROOT, "ct_port", "re_to_ct.ct"), "--stdout"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = r.stdout
        with tempfile.TemporaryDirectory() as td:
            script = os.path.join(td, "re_to_ct.py")
            with open(script, "w") as fh:
                fh.write(py)
            src = os.path.join(td, "add.c")
            shutil.copy(os.path.join(ROOT, "examples", "add.c"), src)
            r = subprocess.run([sys.executable, script, src], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(td, "add.ct")) as fh:
                got = fh.read()
            with open(src) as fh:
                want = emit(parse_function(fh.read()), "ct")
            self.assertEqual(got, want)
            compile_ct(got, td)


if __name__ == "__main__":
    unittest.main()
