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


def _sexpr(n):
    from cleartext_re.ir import (IRBinary, IRBoolean, IRFloat, IRInteger, RECall,
                                 REBinary, REReference, REUnary)
    t = n.resolved_type.replace(" ", "~")
    if isinstance(n, IRBoolean):
        return f"({t} bool {'true' if n.value else 'false'})"
    if isinstance(n, IRInteger):
        return f"({t} int {n.value})"
    if isinstance(n, IRFloat):
        return f"({t} float {n.value})"
    if isinstance(n, REReference):
        return f"({t} ref {n.name})"
    if isinstance(n, REUnary):
        return f"({t} un {n.operator} {_sexpr(n.operand)})"
    from cleartext_re.ir import (IRPropertyAccess, REAddressOf, RECast, REDeref, REIndex, RETernary, REZero)
    if isinstance(n, RECast):
        return f"({t} cast {_sexpr(n.operand)})"
    if isinstance(n, REIndex):
        return f"({t} index {_sexpr(n.collection)} {_sexpr(n.index)})"
    if isinstance(n, IRPropertyAccess):
        return f"({t} field {_sexpr(n.collection)} {n.property_name})"
    if isinstance(n, REZero):
        return f"({t} zero)"
    if isinstance(n, REAddressOf):
        return f"({t} addr {_sexpr(n.operand)})"
    if isinstance(n, REDeref):
        return f"({t} deref {_sexpr(n.pointer)})"
    if isinstance(n, RETernary):
        return (f"({t} ternary {_sexpr(n.condition)} {_sexpr(n.then_expression)} "
                f"{_sexpr(n.otherwise_expression)})")
    if isinstance(n, (IRBinary, REBinary)):
        return f"({t} bin {n.operator} {_sexpr(n.left)} {_sexpr(n.right)})"
    if isinstance(n, RECall):
        return f"({t} call {n.name}" + "".join(" " + _sexpr(a) for a in n.args) + ")"
    raise TypeError(type(n))


EXPR_CASES = [
    ("1 + 2 * 3", {}), ("(1 + 2) * 3", {}), ("a - b - 1", None),
    ("a + b * 2 - 1", None), ("a < b", None), ("a == b && a != 0", None),
    ("a << 2 + 1", None), ("~a", None), ("-a", None), ("!a", None),
    ("a % 3 | b & 1 ^ 2", None), ("u + a", None), ("x * a + 1.5", None),
    ("f(a, b + 1, 2)", None), ("g(1)", None), ("g()", None), ("a", None),
    ("1.5", {}), ("0x1f + 1", {}), ("- -a", None), ("p", None),
    ("c + c", None), ("u + 1", None), ("flag", None), ("1 < 2 == 1", {}),
    ("(int)a + 1", None), ("(unsigned int)a << 1", None), ("(double)a + x", None),
    ("(char)a", None), ("(int *)a", None),
    ("&a", None), ("*p", None), ("p == 0", None), ("p == q", None), ("p + 1", None),
    ("&1", None), ("*a", None),
    ("a > 0 ? a : -a", None), ("a ? 1 : 2", {}), ("a ? b : (a ? 1 : 2)", None),
]
EXPR_ENV = {"a": "int32", "b": "int32", "u": "uint32", "x": "float64",
            "c": "int16", "flag": "boolean", "p": "int32*", "q": "int32*",
            "i": "int32", "xs": "int32[4]"}


def check_expr(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re.from_c import P, tokenize
    from cleartext_re.ir import Type, type_from_resolved
    ns = load_ct_module(ct_path)
    fn = ns["parse_expr_text"]
    env = EXPR_ENV
    passed = failed = 0
    for expr, case_env in EXPR_CASES:
        e_env = env if case_env is None else case_env
        toks = " ".join(tok.text for tok in tokenize(expr))
        p = P(expr, tokenize(expr))
        p.types = {k: (type_from_resolved(v) or Type(v, 0)) for k, v in e_env.items()}
        try:
            want = _sexpr(p.expr())
        except Exception as exc:  # noqa: BLE001
            want = "ERR"
        try:
            got = fn(toks, dict(e_env))
        except Exception as exc:  # noqa: BLE001
            got = "ERR"
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH expr {expr!r}: ct={got!r} py={want!r}")
    return passed, failed


def check_types(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from cleartext_re import parse_function
    from cleartext_re.from_c import tokenize
    ns = load_ct_module(ct_path)
    fn = ns["parse_signature_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    passed = failed = skipped = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            py = parse_function(src)
            want = (py.return_type, py.source_name,
                    ";".join(f"{p.type_name} {p.name}" for p in py.parameters))
        except Exception:  # noqa: BLE001
            want = None
        toks = " ".join(tok.text for tok in tokenize(src))
        try:
            r = fn(toks)
            got = (r["return_type"], r["name"], r["params"])
        except Exception:  # noqa: BLE001
            got = None
        if got == want:
            passed += 1
        elif got is None and want is not None and "struct" in src:
            skipped += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH types {name}: ct={got!r} py={want!r}")
    return passed, failed, skipped


STMT_CASES = [
    "return a + b;",
    "return;",
    "int x = 1 + 2; return x;",
    "int x; return x;",
    "double d; return 1;",
    "int x = 1; x = x + 2; return x;",
    "if (a < 0) return 0; return a;",
    "if (a < 0) { return 0; } else { return 1; }",
    "if (a) { if (b) { return 1; } } return 0;",
    "while (a > 0) { a = a - 1; } return a;",
    "int x = 1; x++; return x;",
    "int x = 1; ++x; return x;",
    "int x = 5; x--; return x;",
    "int x = 5; --x; return x;",
    "int x = 2; x += 3; return x;",
    "int x = 2; x <<= 3; return x;",
    "int x = 7; x ^= 2; x |= 1; return x;",
    "int x = 9; x /= 2; x %= 4; return x;",
    "int i = 0; do { i++; } while (i < 3); return i;",
    "int i = 0; for (i = 0; i < 3; i++) { } return i;",
    "int s = 0; for (int i = 0; i < 5; i++) { s += i; } return s;",
    "int x = 0; switch (a) { case 1: x = 10; break; case 2: x = 20; break; default: x = 30; } return x;",
    "int x = 0; switch (a) { case 1: return 5; default: return 6; }",
    "int x = 0; switch (a) { case 1: return 5; } return x;",
    "while (a > 0) { break; } return a;",
    "int x = 0; switch (a) { case 1: x = 1; case 2: x = 2; } return x;",
    "int i = 0; while (i < 5) { i++; if (i == 3) { continue; } } return i;",
    "int s = 0; for (int i = 0; i < 5; i++) { if (i == 2) { continue; } s += i; } return s;",
    "int i = 0; do { i++; if (i == 1) { continue; } } while (i < 3); return i;",
    "return a > 0 ? a : 0;",
    "int x = 1; x = a ? x : 2; return x;",
    "int x = 1; int *p = &x; *p = 5; return x;",
    "int *p; return p == 0;",
    "int xs[4]; xs[0] = 3; xs[1] = xs[0] + xs[2]; return xs[1];",
    "int xs[4]; return xs[0];",
]


def _stmt_block_sx(body):
    if not body:
        return "(block)"
    return "(block " + " ".join(_stmt_sx(s) for s in body) + ")"


def _structs_sx(f):
    parts = []
    for sn, fl in getattr(f, "structs", ()):
        fp = " ".join(f"{fn}:{ty.replace(' ', '~')}" for fn, ty in fl)
        parts.append(f"({sn} {fp})" if fp else f"({sn})")
    return "(structs" + (" " + " ".join(parts) if parts else "") + ")"


def _stmt_sx(s):
    from cleartext_re.ir import (IRIf, IRReturn, REAssign, REBreak, REContinue, REDoWhile,
                                 REFieldAssign, REIndexAssign, REPointerAssign, REWhile)
    def _ety(t):
        return t.replace(" ", "~") if t else "-"
    if isinstance(s, REFieldAssign):
        ty = _ety(s.type.resolved_type if s.type else "")
        return f"(fieldassign {ty} {s.collection.name} {s.field} {_sexpr(s.value)})"
    if isinstance(s, REIndexAssign):
        ty = _ety(s.type.resolved_type if s.type else "")
        return f"(idxassign {ty} {s.collection.name} {_sexpr(s.index)} {_sexpr(s.value)})"
    if isinstance(s, REPointerAssign):
        ty = _ety(s.type.resolved_type if s.type else "")
        return f"(ptrassign {ty} {s.pointer.name} {_sexpr(s.value)})"
    if isinstance(s, REBreak):
        return "(break)"
    if isinstance(s, REContinue):
        return "(continue)"
    if isinstance(s, REDoWhile):
        return f"(do {_sexpr(s.condition)} {_stmt_block_sx(s.body)})"
    if isinstance(s, IRReturn):
        return "(return)" if s.expression is None else f"(return {_sexpr(s.expression)})"
    if isinstance(s, IRIf):
        return (f"(if {_sexpr(s.condition)} {_stmt_block_sx(s.then_body)} "
                f"{_stmt_block_sx(s.otherwise_body)})")
    if isinstance(s, REWhile):
        return f"(while {_sexpr(s.condition)} {_stmt_block_sx(s.body)})"
    if isinstance(s, REAssign):
        ty = _ety(s.type.resolved_type if s.type else "")
        mode = "declared" if s.declared else "store"
        return f"(assign {mode} {ty} {s.name} {_sexpr(s.value)})"
    raise TypeError(type(s))


def check_stmts(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re.from_c import P, tokenize, stmts as parse_stmts
    ns = load_ct_module(ct_path)
    fn = ns["parse_stmts_text"]
    passed = failed = 0
    for sn in STMT_CASES:
        toks = [tok.text for tok in tokenize(sn)]
        p = P(sn, tokenize(sn))
        p.types = {}
        try:
            want = _stmt_block_sx(parse_stmts(p, until=""))
        except Exception as exc:  # noqa: BLE001
            want = "ERR"
        try:
            got = fn(" ".join(toks), {})
        except Exception as exc:  # noqa: BLE001
            got = "ERR"
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH stmt {sn!r}: ct={got!r} py={want!r}")
    return passed, failed


def check_func(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from cleartext_re import parse_function
    from cleartext_re.from_c import tokenize, ParseError
    ns = load_ct_module(ct_path)
    fn = ns["parse_function_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    matched = unported = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()

        def fn_sx(f):
            params = ";".join(f"{p.type_name} {p.name}" for p in f.parameters)
            if params:
                params = params.replace(" ", "~")
            part = f"(params {params})" if params else "(params)"
            return f"(fn {f.return_type.replace(' ', '~')} {f.source_name} {part} {_stmt_block_sx(f.body)} {_structs_sx(f)})"

        try:
            want = fn_sx(parse_function(src))
        except ParseError:
            want = "ERR"
        except TypeError:
            want = None      # node not encodable by the harness: unported construct
        toks = " ".join(tok.text for tok in tokenize(src))
        try:
            got = fn(toks)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if want is None:
            if got == "ERR":
                unported += 1
            else:
                failed += 1
                if verbose or failed <= 5:
                    print(f"  MISMATCH func {name}: ct accepted a construct the harness cannot encode")
        elif got == want:
            matched += 1
        elif got == "ERR" and want != "ERR":
            unported += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH func {name}: ct={got[:200]!r} py={want[:200]!r}")
    return matched, failed, unported


def check_emit_expr(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re.emit_ct import _CtEmitter
    from cleartext_re.from_c import P, tokenize
    from cleartext_re.ir import Type, UnsafeConstruct, type_from_resolved
    ns = load_ct_module(ct_path)
    fn = ns["emit_expr_text"]
    env = EXPR_ENV
    passed = failed = 0
    for expr, case_env in EXPR_CASES:
        e_env = env if case_env is None else case_env
        p = P(expr, tokenize(expr))
        p.types = {k: (type_from_resolved(v) or Type(v, 0)) for k, v in e_env.items()}
        try:
            node = p.expr()
            sexpr = _sexpr(node)
        except Exception:  # noqa: BLE001 - parser refuses the source expression
            continue
        try:
            em = _CtEmitter(None)
            em._indent = 0
            em._pre = []
            text = em.expr(node, 0)
            want = ("\n".join(em._pre), text)
        except UnsafeConstruct:
            want = "ERR"
        try:
            r = fn(sexpr, "")
            got = (r["pre"], r["text"])
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH emit {expr!r}: ct={got!r} py={want!r}")
    return passed, failed


def check_emit_stmt(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re.emit_ct import _CtEmitter
    from cleartext_re.from_c import P, tokenize, stmts as parse_stmts
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn = ns["emit_stmt_text"]
    passed = failed = 0
    for sn in STMT_CASES:
        p = P(sn, tokenize(sn))
        p.types = {}
        try:
            body = parse_stmts(p, until="")
        except Exception:  # noqa: BLE001
            continue
        for st in body:
            try:
                sexpr = _stmt_sx(st)
            except Exception:  # noqa: BLE001
                continue
            try:
                em = _CtEmitter(None)
                em.out = []
                em.emit_stmt(st, 1)
                want = "\n".join(em.out)
            except UnsafeConstruct:
                want = "ERR"
            try:
                got = fn(sexpr, "  ")
            except Exception:  # noqa: BLE001
                got = "ERR"
            if got == want:
                passed += 1
            else:
                failed += 1
                if verbose or failed <= 5:
                    print(f"  MISMATCH emit_stmt {sn!r} [{sexpr[:60]}]: ct={got!r} py={want!r}")
    return passed, failed


def check_emit_tail(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re import parse_function
    from cleartext_re.emit_ct import _CtEmitter, ct_type
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn = ns["emit_tail_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    passed = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            f = parse_function(src)
            sexpr = _stmt_block_sx(f.body)
            structs_sx = _structs_sx(f)
        except Exception:  # noqa: BLE001
            continue
        try:
            em = _CtEmitter(f)
            em.out = []
            em._emit_tail(f.body, 1)
            want = "\n".join(em.out)
        except UnsafeConstruct:
            want = "ERR"
        try:
            got = fn(sexpr, "  ", structs_sx)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH tail {name}: ct={got!r} py={want!r}")
    return passed, failed


def check_emit_func(ct_path: str, verbose: bool = False) -> tuple[int, int]:
    from cleartext_re import parse_function
    from cleartext_re import emit as emit_ct_entry
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_function_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    passed = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            f = parse_function(src)
        except Exception:  # noqa: BLE001
            continue
        params = ";".join(f"{p.type_name} {p.name}" for p in f.parameters)
        if params:
            params = params.replace(" ", "~")
        part = f"(params {params})" if params else "(params)"
        fn_sexpr = (f"(fn {f.return_type.replace(' ', '~')} {f.source_name} {part} "
                    f"{_stmt_block_sx(f.body)} {_structs_sx(f)})")
        try:
            want = emit_ct_entry(f, "ct")
        except UnsafeConstruct:
            want = "ERR"
        try:
            got = fn_ct(fn_sexpr)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            passed += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH emit_fn {name}: ct={got!r} py={want!r}")
    return passed, failed


def check_emit_py_expr(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from types import SimpleNamespace
    from cleartext_re.emit_python import _Emitter
    from cleartext_re.from_c import P, tokenize
    from cleartext_re.ir import Type, UnsafeConstruct, type_from_resolved
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_py_expr_text"]
    env = EXPR_ENV
    matched = unported = failed = 0
    for expr, case_env in EXPR_CASES:
        e_env = env if case_env is None else case_env
        p = P(expr, tokenize(expr))
        p.types = {k: (type_from_resolved(v) or Type(v, 0)) for k, v in e_env.items()}
        try:
            node = p.expr()
            sexpr = _sexpr(node)
        except Exception:  # noqa: BLE001
            continue
        try:
            fake = SimpleNamespace(return_type="int32", body=[], parameters=[],
                                    symbol_name="f", structs=())
            em = _Emitter(fake)
            text = em.expr(node)
            want = (text, " ".join(em.helpers))
        except UnsafeConstruct:
            want = "ERR"
        try:
            r = fn_ct(sexpr)
            got = (r["text"], r["helpers"])
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            matched += 1
        elif got == "ERR" and want != "ERR":
            unported += 1
        else:
            failed += 1
            if verbose or failed <= 5:
                print(f"  MISMATCH py expr {expr!r}: ct={got!r} py={want!r}")
    return matched, failed, unported


def check_emit_py_stmt(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from types import SimpleNamespace
    from cleartext_re.emit_python import _Emitter
    from cleartext_re.from_c import P, tokenize, stmts as parse_stmts
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_py_stmt_text"]
    matched = unported = failed = 0
    for sn in STMT_CASES:
        p = P(sn, tokenize(sn))
        p.types = {}
        try:
            body = parse_stmts(p, until="")
        except Exception:  # noqa: BLE001
            continue
        for st in body:
            try:
                sexpr = _stmt_sx(st)
            except Exception:  # noqa: BLE001
                continue
            try:
                fake = SimpleNamespace(return_type=None, body=[st], parameters=[],
                                        symbol_name="f", structs=())
                em = _Emitter(fake)
                lines = em.block([st], 1)
                want = ("\n".join(lines), " ".join(em.helpers))
            except UnsafeConstruct:
                want = "ERR"
            try:
                r = fn_ct(sexpr, 1)
                got = (r["out"], r["helpers"])
            except Exception:  # noqa: BLE001
                got = "ERR"
            if got == want:
                matched += 1
            elif got == "ERR" and want != "ERR":
                unported += 1
            else:
                failed += 1
                if verbose or failed <= 5:
                    print(f"  MISMATCH py stmt {sn!r} [{sexpr[:70]}]: ct={got!r} py={want!r}")
    return matched, failed, unported


def check_emit_py_func(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from cleartext_re import parse_function
    from cleartext_re import emit as emit_entry
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_py_function_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    matched = unported = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            f = parse_function(src)
        except Exception:  # noqa: BLE001
            continue
        params = ";".join(f"{p.type_name} {p.name}" for p in f.parameters)
        if params:
            params = params.replace(" ", "~")
        part = f"(params {params})" if params else "(params)"
        fn_sexpr = (f"(fn {f.return_type.replace(' ', '~')} {f.source_name} {part} "
                    f"{_stmt_block_sx(f.body)} {_structs_sx(f)})")
        try:
            want = emit_entry(f, "python")
        except UnsafeConstruct:
            want = "ERR"
        try:
            got = fn_ct(fn_sexpr)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            matched += 1
        elif got == "ERR" and want != "ERR":
            unported += 1
        else:
            failed += 1
            if verbose or failed <= 3:
                print(f"  MISMATCH py_fn {name}:")
                print("   ct:", repr(got[:400]))
                print("   py:", repr(want[:400]))
    return matched, failed, unported


def check_emit_c_func(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from cleartext_re import parse_function
    from cleartext_re import emit as emit_entry
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_c_function_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    matched = unported = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            f = parse_function(src)
        except Exception:  # noqa: BLE001
            continue
        params = ";".join(f"{p.type_name} {p.name}" for p in f.parameters)
        if params:
            params = params.replace(" ", "~")
        part = f"(params {params})" if params else "(params)"
        fn_sexpr = (f"(fn {f.return_type.replace(' ', '~')} {f.source_name} {part} "
                    f"{_stmt_block_sx(f.body)} {_structs_sx(f)})")
        try:
            want = emit_entry(f, "c")
        except UnsafeConstruct:
            want = "ERR"
        try:
            got = fn_ct(fn_sexpr)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            matched += 1
        elif got == "ERR" and want != "ERR":
            unported += 1
        else:
            failed += 1
            if verbose or failed <= 3:
                print(f"  MISMATCH c_fn {name}:")
                print("   ct:", repr(got[:400]))
                print("   py:", repr(want[:400]))
    return matched, failed, unported


def check_emit_zig_func(ct_path: str, verbose: bool = False) -> tuple[int, int, int]:
    from cleartext_re import parse_function
    from cleartext_re import emit as emit_entry
    from cleartext_re.ir import UnsafeConstruct
    ns = load_ct_module(ct_path)
    fn_ct = ns["emit_zig_function_text"]
    ex_dir = os.path.join(HERE, "examples")
    files = sorted(f for f in os.listdir(ex_dir) if f.endswith(".c"))
    matched = unported = failed = 0
    for name in files:
        with open(os.path.join(ex_dir, name)) as fh:
            src = fh.read()
        try:
            f = parse_function(src)
        except Exception:  # noqa: BLE001
            continue
        params = ";".join(f"{p.type_name} {p.name}" for p in f.parameters)
        if params:
            params = params.replace(" ", "~")
        part = f"(params {params})" if params else "(params)"
        fn_sexpr = (f"(fn {f.return_type.replace(' ', '~')} {f.source_name} {part} "
                    f"{_stmt_block_sx(f.body)} {_structs_sx(f)})")
        try:
            want = emit_entry(f, "zig")
        except UnsafeConstruct:
            want = "ERR"
        try:
            got = fn_ct(fn_sexpr)
        except Exception:  # noqa: BLE001
            got = "ERR"
        if got == want:
            matched += 1
        elif got == "ERR" and want != "ERR":
            unported += 1
        else:
            failed += 1
            if verbose or failed <= 3:
                print(f"  MISMATCH zig_fn {name}:")
                print("   ct:", repr(got[:400]))
                print("   py:", repr(want[:400]))
    return matched, failed, unported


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
