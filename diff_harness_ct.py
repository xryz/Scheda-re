"""Differential harness: original C (gcc oracle) vs the ClearText `.ct` emitted from the IR.

The `.ct` source is compiled by the ClearText core compiler itself (`cleartext compile --stdout`
-> Python) and the resulting Python function is run on the same inputs as the gcc binary.

ClearText `integer` is unbounded, so the input pool is restricted to small values: a C int32
overflow is not representable in ClearText and is not silently compared.

    python3 diff_harness_ct.py examples/add.c [examples/ifelse.c ...]
"""
from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleartext_re import emit, parse_function  # noqa: E402
from diff_harness import driver, run, test_inputs  # noqa: E402

CORE_SRC = os.environ.get("CLEARTEXT_CORE_SRC", "/opt/cleartext-core/src")


def compile_ct(ct_source: str, td: str) -> str:
    ct_path = os.path.join(td, "lifted.ct")
    with open(ct_path, "w") as fh:
        fh.write(ct_source)
    env = dict(os.environ, PYTHONPATH=CORE_SRC)
    r = subprocess.run([sys.executable, "-m", "cleartext.cli", "compile", ct_path, "--stdout"],
                       capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"cleartext compile failed:\n{r.stdout}{r.stderr}")
    return r.stdout


def small_inputs(fn, rng) -> list[list[str]]:
    pool = [0, 1, -1, 2, 7, 10, -7, 255, 300]
    cases = [[]]
    for p in fn.parameters:
        tname = p.type_name
        if tname.startswith("float"):
            vals = [0.0, 1.0, -1.0, 0.5, 2.5]
        else:
            vals = pool + [rng.randint(-50, 50) for _ in range(3)]
        cases = [c + [str(v)] for c in cases for v in vals]
        if len(cases) > 60:
            cases = cases[:60]
    return cases


def _fmt(ret: str, v) -> str:
    if ret.startswith("float"):
        return f"{float(v):.9g}"
    return str(int(v))


def compare(src_path: str, verbose: bool = False) -> tuple[int, int, int, int]:
    with open(src_path) as fh:
        src = fh.read()
    fn = parse_function(src)
    ct = emit(fn, "ct")
    ret = getattr(fn, "return_type", "int32")
    with tempfile.TemporaryDirectory(prefix="ctre-ct-") as td:
        orig_c = os.path.join(td, "orig.c")
        with open(orig_c, "w") as fh:
            fh.write("#include <stdint.h>\n" + src + "\n" + driver(fn))
        ob = os.path.join(td, "orig")
        cc = subprocess.run(["gcc", "-O0", "-fwrapv", "-w", "-o", ob, orig_c],
                            capture_output=True, text=True)
        if cc.returncode != 0:
            print("COMPILE FAIL", orig_c, cc.stderr[:400])
            return (0, 0, 0, 0)
        py_src = compile_ct(ct, td)
        ns: dict = {}
        exec(compile(py_src, "<ct>", "exec"), ns)
        target = ns[fn.symbol_name]
        rng = random.Random(1234)
        cases = small_inputs(fn, rng)
        passed = failed = skipped = 0
        for args in cases:
            ro, oo, _ = run(ob, args)
            if ro is None:
                skipped += 1
                continue
            call_args = []
            for p, a in zip(fn.parameters, args):
                call_args.append(float(a) if p.type_name.startswith("float") else int(a))
            try:
                v = target(*call_args)
            except Exception as exc:  # noqa: BLE001
                if ro != 0:
                    # the original died too (e.g. division by zero): both refuse
                    passed += 1
                    continue
                failed += 1
                if verbose or failed <= 5:
                    print(f"  RAISED {args}: {type(exc).__name__}: {exc} (orig {oo!r})")
                continue
            got = _fmt(ret, v)
            if got == oo:
                passed += 1
            else:
                failed += 1
                if verbose or failed <= 5:
                    print(f"  MISMATCH {args}: orig={oo!r} ct={got!r}")
        return passed, failed, skipped, len(cases)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    total_fail = 0
    for f in a.files:
        p, fl, sk, n = compare(f, a.verbose)
        total_fail += fl
        print(f"{f}: {p}/{n} equal, {fl} mismatch, {sk} skipped")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
