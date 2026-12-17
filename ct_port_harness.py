"""Differential harness for the `.ct` port of the extension.

Compiles a `.ct` module with the ClearText core compiler and compares the compiled Python
functions against the Python implementation they port (so the port cannot drift).

    python3 ct_port_harness.py [ct_port/syntax.ct]
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cleartext_re import emit_ct  # noqa: E402
from cleartext_re.ir import UnsafeConstruct  # noqa: E402

CORE_SRC = os.environ.get("CLEARTEXT_CORE_SRC", "/opt/cleartext-core/src")


def load_ct_module(ct_path: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="ct-port-") as td:
        env = dict(os.environ, PYTHONPATH=CORE_SRC)
        r = subprocess.run(
            [sys.executable, "-m", "cleartext.cli", "compile", ct_path, "--stdout"],
            capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise RuntimeError(f"cleartext compile failed:\n{r.stdout}{r.stderr}")
        py = r.stdout
    ns: dict = {}
    exec(compile(py, ct_path, "exec"), ns)
    return ns


def check_syntax(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    ns = load_ct_module(ct_path)
    passed = failed = 0

    def expect(label, got, want):
        nonlocal passed, failed
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH {label}: ct={got!r} py={want!r}")

    ops = list(emit_ct._PHRASE) + ["!=", "&", "?", ""]
    for op in ops:
        expect(f"phrase({op!r})", ns["phrase_for_operator"](op), emit_ct._PHRASE.get(op, ""))
        expect(f"level({op!r})", ns["level_of_operator"](op), emit_ct._LEVEL.get(op, 99))

    types = ["int8", "int16", "int32", "int64", "float64", "bool", "boolean", "string",
             "uint32", "float32", "double", "int128", ""]
    for t in types:
        try:
            want = emit_ct.ct_type(t)
        except UnsafeConstruct:
            want = "unsupported"
        expect(f"ct_type({t!r})", ns["ct_type"](t), want)

    names = ["add", "sum_fields", "FUN_00401234", "wrap_signed32", "a__b", "_leading",
             "x", "long_name_1", "9bad", ""]
    for n in names:
        expect(f"ct_name({n!r})", ns["ct_name"](n), emit_ct.ct_name(n))

    for code, want in [(48, True), (57, True), (58, False), (65, True), (90, True),
                       (91, False), (95, False), (97, True), (122, True), (123, False)]:
        expect(f"is_alnum_code({code})", ns["is_alnum_code"](code), want)
    for code, want in [(64, False), (65, True), (90, True), (91, False),
                       (96, False), (97, True), (122, True), (123, False)]:
        expect(f"is_letter_code({code})", ns["is_letter_code"](code), want)
    return passed, failed


def check_lexer(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re.from_c import tokenize, ParseError
    ns = load_ct_module(ct_path)
    fn = ns["tokenize_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    passed = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            want = " ".join(tok.text for tok in tokenize(src))
        except ParseError:
            want = "!ERROR"
        got = fn(src)
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 3:
                print(f"  MISMATCH lexer {name}: ct={got[:120]!r} py={want[:120]!r}")
    return passed, failed


def main() -> int:
    paths = sys.argv[1:] or [os.path.join(HERE, "ct_port", "syntax.ct")]
    total_fail = 0
    for p in paths:
        passed, failed = check_syntax(p, verbose=True)
        total_fail += failed
        print(f"{p}: {passed}/{passed + failed} equal, {failed} mismatch")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
