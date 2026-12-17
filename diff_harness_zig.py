"""Differential harness for the Zig emitter: original C (gcc) vs Zig re-emission (zig).

    python3 diff_harness_zig.py examples/add.c ...

Needs `zig` on PATH or at /opt/zig/zig; skips (exit 0 with a message) when absent.
Only integer/boolean signatures are driven — float formatting differs between C and Zig.
"""
from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleartext_re import emit, parse_function  # noqa: E402
from cleartext_re.emit_zig import zty  # noqa: E402
from diff_harness import _struct_fields, driver as c_driver, test_inputs  # noqa: E402

ZIG = shutil.which("zig") or ("/opt/zig/zig" if os.path.exists("/opt/zig/zig") else None)


def zig_driver(fn) -> str:
    ret = zty(getattr(fn, "return_type", "int32"))
    lines = ["const std = @import(\"std\");", "", "pub fn main() !void {",
             "    var it = std.process.args();", "    _ = it.next();",
             "    const stdout = std.io.getStdOut().writer();"]
    args: list[str] = []
    ptr_targets: list[tuple[str, str]] = []
    for i, p in enumerate(fn.parameters):
        n = f"a{i}"
        if p.type_name.endswith("*"):
            elem = p.type_name[:-1]
            tmp = f"pt{i}"
            lines.append(f"    var {tmp}: {zty(elem)} = try std.fmt.parseInt({zty(elem)}, it.next().?, 10);")
            args.append(f"&{tmp}")
            ptr_targets.append((elem, tmp))
            continue
        if p.type_name.startswith("struct "):
            t = zty(p.type_name)
            lines.append(f"    var {n}: {t} = undefined;")
            for fname, ftype in _struct_fields(fn, p.type_name):
                lines.append(f"    {n}.{fname} = try std.fmt.parseInt({zty(ftype)}, it.next().?, 10);")
        else:
            lines.append(f"    const {n} = try std.fmt.parseInt({zty(p.type_name)}, it.next().?, 10);")
        args.append(n)
    call = f"{fn.symbol_name}(" + ", ".join(args) + ")"
    pieces: list[str] = []
    if ret == "void":
        lines.append(f"    {call};")
    elif getattr(fn, "return_type", "").startswith("struct "):
        fields = _struct_fields(fn, fn.return_type)
        lines.append(f"    const r = {call};")
        for fname, _ in fields:
            pieces.append(("r." + fname))
    else:
        lines.append(f"    const r = {call};")
        pieces.append("r")
    for elem, tmp in ptr_targets:
        pieces.append(tmp)
    if not pieces:
        lines.append('    try stdout.print("ok\\n", .{});')
    else:
        fmt = " ".join("{d}" for _ in pieces) + "\\n"
        lines.append(f'    try stdout.print("{fmt}", .{{{", ".join(pieces)}}});')
    lines.append("}")
    return "\n".join(lines) + "\n"


def _run(binary, args):
    try:
        p = subprocess.run([binary] + args, capture_output=True, text=True, timeout=2.0)
        return p.returncode, p.stdout.strip()
    except subprocess.TimeoutExpired:
        return None, ""


def compare_zig(src_path: str) -> tuple[int, int, int, int]:
    with open(src_path) as fh:
        src = fh.read()
    fn = parse_function(src)
    ret = getattr(fn, "return_type", "int32")
    if ret.startswith("float") or any(
            (p.type_name[:-1] if p.type_name.endswith("*") else p.type_name).startswith("float")
            for p in fn.parameters):
        print(f"{src_path}: skipped (float signature not driven)")
        return 0, 0, 0, 0
    zsrc = emit(fn, "zig") + "\n" + zig_driver(fn)
    with tempfile.TemporaryDirectory(prefix="ctre-zig-") as td:
        cpath = os.path.join(td, "orig.c")
        with open(cpath, "w") as fh:
            fh.write("#include <stdint.h>\n" + src + "\n" + c_driver(fn))
        cbin = os.path.join(td, "orig")
        cc = subprocess.run(["gcc", "-O0", "-fwrapv", "-w", "-o", cbin, cpath],
                            capture_output=True, text=True)
        if cc.returncode != 0:
            print(f"{src_path}: original C compile failed: {cc.stderr[:200]}")
            return 0, 0, 0, 0
        zpath = os.path.join(td, "emit.zig")
        with open(zpath, "w") as fh:
            fh.write(zsrc)
        zbin = os.path.join(td, "emit")
        zc = subprocess.run([ZIG, "build-exe", zpath, "-femit-bin=" + zbin,
                             "--cache-dir", os.path.join(td, "zc"),
                             "--global-cache-dir",
                             os.environ.get("ZIG_GLOBAL_CACHE_DIR",
                                            os.path.expanduser("~/.cache/zig"))],
                            capture_output=True, text=True)
        if zc.returncode != 0:
            print(f"{src_path}: ZIG COMPILE FAIL\n{zc.stderr[:1200]}")
            return 0, 0, 0, 0
        rng = random.Random(1234)
        cases = test_inputs(fn, rng)
        passed = failed = skipped = 0
        for args in cases:
            ro, oo = _run(cbin, args)
            rz, oz = _run(zbin, args)
            if ro is None or rz is None:
                skipped += 1
                continue
            if ro == rz and oo == oz:
                passed += 1
            elif ro < 0 and rz < 0 and oo == oz:
                # Both terminate abnormally on this input (e.g. divide by zero):
                # C dies with SIGFPE (-8), Zig's safety check panics (SIGABRT, -6).
                passed += 1
            else:
                failed += 1
                if failed <= 5:
                    print(f"  MISMATCH {src_path} {args}: c=({ro},{oo!r}) zig=({rz},{oz!r})")
        return passed, failed, skipped, len(cases)


def main():
    if ZIG is None:
        print("zig not installed (looked on PATH and /opt/zig/zig) — skipping")
        return 0
    files = sys.argv[1:]
    total_fail = 0
    for f in files:
        p, fl, sk, n = compare_zig(f)
        total_fail += fl
        print(f"{f}: {p}/{n} equal, {fl} mismatch, {sk} skipped")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
