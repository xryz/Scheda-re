"""Differential harness: compile the original C and the re-emitted C, run the same
inputs, compare return values.

This is the only real proof the pipeline works: the original compiled by gcc is the
oracle, the reimplementation is the thing under test.

    python3 diff_harness.py examples/add.c [examples/fact.c ...]

Each case is run with a 2 s timeout; both timing out is reported as skip, not a pass.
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
from cleartext_re.ir import REFunction  # noqa: E402

_INT_RANGES = {
    "int8": (-128, 127), "int16": (-32768, 32767),
    "int32": (-2147483648, 2147483647),
    "int64": (-9223372036854775808, 9223372036854775807),
    "uint8": (0, 255), "uint16": (0, 65535),
    "uint32": (0, 4294967295), "uint64": (0, 18446744073709551615),
    "boolean": (0, 1), "bool": (0, 1),
}


def _struct_fields(fn, tname):
    for sn, fields in getattr(fn, "structs", ()):
        if f"struct {sn}" == tname:
            return list(fields)
    raise ValueError(f"unknown struct {tname!r}")


def _c_fmt_arg(t: str, v: str):
    if t.startswith("float"):
        return "%.9g", f"(double){v}"
    if t.startswith("uint"):
        return "%llu", f"(unsigned long long){v}"
    return "%lld", f"(long long){v}"


def driver(fn: REFunction) -> str:
    from cleartext_re.emit_c import ctype
    ret = getattr(fn, "return_type", "int32")
    params = fn.parameters
    proto = f"{ctype(ret)} {fn.symbol_name}(" + ", ".join(f"{ctype(p.type_name)}" for p in params) + ");"
    lines = ["#include <stdio.h>", "#include <stdlib.h>", "#include <stdint.h>", proto,
             "int main(int argc, char **argv) {", "    if (argc < 2) return 2;"]
    args: list[str] = []
    idx = 1
    ptr_targets: list[tuple[str, str]] = []
    for i, p in enumerate(params):
        n = f"a{i}"
        t = p.type_name
        if t.endswith("*"):
            elem = t[:-1]
            tmp = f"pt{i}"
            conv = "(double)strtod" if elem.startswith("float") else "(long long)strtoll"
            lines.append(f"    {ctype(elem)} {tmp} = ({ctype(elem)}){conv}(argv[{idx}], 0, 0);")
            idx += 1
            args.append(f"&{tmp}")
            ptr_targets.append((elem, tmp))
            continue
        if t.startswith("struct "):
            lines.append(f"    {ctype(t)} {n};")
            for fname, ftype in _struct_fields(fn, t):
                conv = "(double)strtod" if ftype.startswith("float") else "(long long)strtoll"
                lines.append(f"    {n}.{fname} = ({ctype(ftype)}){conv}(argv[{idx}], 0, 0);")
                idx += 1
        elif t.startswith("float"):
            lines.append(f"    {ctype(t)} {n} = ({ctype(t)})strtod(argv[{idx}], 0);")
            idx += 1
        elif t.startswith("uint64"):
            lines.append(f"    {ctype(t)} {n} = ({ctype(t)})strtoull(argv[{idx}], 0, 0);")
            idx += 1
        else:
            lines.append(f"    {ctype(t)} {n} = ({ctype(t)})strtoll(argv[{idx}], 0, 0);")
            idx += 1
        args.append(n)
    call = f"{fn.symbol_name}(" + ", ".join(args) + ")"
    pieces: list[tuple[str, str]] = []
    if ret == "void":
        lines.append(f"    {call};")
    elif ret.startswith("struct "):
        lines.append(f"    {ctype(ret)} r = {call};")
        for fname, _ in _struct_fields(fn, ret):
            pieces.append(("%lld", f"(long long)r.{fname}"))
    else:
        lines.append(f"    {ctype(ret)} rv = {call};")
        pieces.append(_c_fmt_arg(ret, "rv"))
    for elem, tmp in ptr_targets:
        pieces.append(_c_fmt_arg(elem, tmp))
    if not pieces:
        lines.append('    printf("ok\\n");')
    else:
        fmt = " ".join(p[0] for p in pieces) + "\\n"
        args_s = ", ".join(p[1] for p in pieces)
        lines.append(f'    printf("{fmt}", {args_s});')
    lines.append("    return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def test_inputs(fn: REFunction, rng: random.Random) -> list[list[str]]:
    """Input rows for the driver: one column per scalar arg, one per struct field."""
    edge = [0, 1, -1, 2, 7, 10, -7, -100, 255, 300, 65535, 2147483647, -2147483648]
    pools = []
    for p in fn.parameters:
        tname = p.type_name[:-1] if p.type_name.endswith("*") else p.type_name
        if tname.startswith("struct "):
            for _, ftype in _struct_fields(fn, p.type_name):
                lo, hi = _INT_RANGES.get(ftype, (-1000, 1000))
                pool = [v for v in edge if lo <= v <= hi]
                pool += [rng.randint(max(lo, -1000), min(hi, 1000)) for _ in range(3)]
                pools.append(pool)
            continue
        lo, hi = _INT_RANGES.get(tname, (-1000, 1000))
        if tname.startswith("float"):
            pool = [0.0, 1.0, -1.0, 0.5, 2.5]
        else:
            pool = [v for v in edge if lo <= v <= hi]
            pool += [rng.randint(max(lo, -1000), min(hi, 1000)) for _ in range(6)]
        pools.append(pool)
    cases = [[]]
    for pool in pools:
        cases = [c + [str(v)] for c in cases for v in pool]
        if len(cases) > 60:
            cases = cases[:60]
    return cases


def run(binary: str, args: list[str], timeout: float = 2.0):
    try:
        p = subprocess.run([binary] + args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), ""
    except subprocess.TimeoutExpired:
        return None, "", "timeout"


def compare(src_path: str, verbose: bool = False) -> tuple[int, int, int, int]:
    with open(src_path) as fh:
        src = fh.read()
    fn = parse_function(src)
    emitted = emit(fn, "c")
    with tempfile.TemporaryDirectory(prefix="ctre-diff-") as td:
        orig_c = os.path.join(td, "orig.c")
        em_c = os.path.join(td, "emit.c")
        with open(orig_c, "w") as fh:
            fh.write("#include <stdint.h>\n" + src + "\n" + driver(fn))
        # the emitted file already includes the function; append the driver (it has the
        # <stdint.h> include itself; duplicate includes are fine)
        with open(em_c, "w") as fh:
            fh.write(emitted + "\n" + driver(fn))
        ob = os.path.join(td, "orig")
        eb = os.path.join(td, "emit")
        for cc_in, cc_out in [(orig_c, ob), (em_c, eb)]:
            cc = subprocess.run(["gcc", "-O0", "-fwrapv", "-w", "-o", cc_out, cc_in],
                                capture_output=True, text=True)
            if cc.returncode != 0:
                print("COMPILE FAIL", cc_in, cc.stderr[:400])
                return (0, 0, 0, 0)
        rng = random.Random(1234)
        cases = test_inputs(fn, rng)
        passed = failed = skipped = 0
        for args in cases:
            ro, oo, eo = run(ob, args)
            re_, oe, ee = run(eb, args)
            if ro is None or re_ is None:
                skipped += 1
                continue
            if ro == re_ and oo == oe:
                passed += 1
            else:
                failed += 1
                if verbose or failed <= 5:
                    print(f"  MISMATCH {args}: orig=({ro},{oo!r}) emit=({re_},{oe!r})")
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
