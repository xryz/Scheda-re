"""Tiny C front-end for the vertical slice, lowering into the core-envelope IR.

Recognises a small, honest subset: one function, scalar parameters and locals, integer and
float literals, + - * / % & | ^ << >> and comparisons, unary - ! ~, parentheses, calls,
if/else, while, return. Anything else raises ParseError rather than being approximated —
an RE front-end that quietly drops a construct is worse than one that refuses.

Every node carries a SourceSpan (line, column, length) from the token that starts it, and a
node_id in the core's scheme (`ir:<kind>:<line>:<col>:<len>:<n>`), because the rebased IR is
the core's `IRNode` envelope. Expression types are computed with C's usual arithmetic
conversions and stored on the node as `resolved_type` (`int32`, `uint32`, `float64` …).
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass

from .ir import (
    CORE_BINARY_OPS, C_TYPES, RECall, RECast, REAddressOf, REAssign, REBinary, REBreak,
    REContinue, REDeref, REDoWhile, REFieldAssign, REIndex, REIndexAssign, REPointerAssign,
    REReference,
    RERaw, REFunction, RETernary, REUnary, REWhile, REZero, Type, UNKNOWN_SPAN,
    assign_node_ids,
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRParameter, IRPropertyAccess, IRReturn,
    SourceSpan,
)


class ParseError(Exception):
    pass


@dataclass(frozen=True)
class Tok:
    text: str
    start: int


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>0[xX][0-9a-fA-F]+|\d+\.\d+|\d+)
  | (?P<ident>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<op><<|>>|<=|>=|==|!=|&&|\|\||[+\-*/%&|^~!<>=,;:?(){}\[\].])
""", re.X)


def tokenize(text: str) -> list[Tok]:
    out: list[Tok] = []
    i = 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if not m:
            raise ParseError(f"cannot tokenize at {text[i:i+12]!r}")
        if m.lastgroup != "ws":
            out.append(Tok(m.group(), m.start()))
        i = m.end()
    return out


# --------------------------------------- C usual arithmetic conversions (simplified)

_INT32 = Type("int32", 32)
_BOOL = Type("bool", 1)

_TYPE_WORDS = ("void", "bool", "_Bool", "char", "short", "int", "long", "unsigned", "signed",
               "float", "double", "size_t", "int8_t", "uint8_t", "int16_t", "uint16_t",
               "int32_t", "uint32_t", "int64_t", "uint64_t")

_KNOWN_TYPES = {
    "int8": Type("int8", 8), "uint8": Type("uint8", 8),
    "int16": Type("int16", 16), "uint16": Type("uint16", 16),
    "int32": Type("int32", 32), "uint32": Type("uint32", 32),
    "int64": Type("int64", 64), "uint64": Type("uint64", 64),
    "float32": Type("float32", 32), "float64": Type("float64", 64),
}


def _is_int(ty: Type) -> bool:
    return ty.bits > 0 and not ty.is_float and ty.name != "bool"


def promote(a: Type, b: Type) -> Type:
    """C usual arithmetic conversions for the two operand types (no rank subtleties)."""
    if a.is_float or b.is_float:
        return Type("float64", 64) if "float64" in (a.name, b.name) else Type("float32", 32)
    aw = a.bits or 32
    bw = b.bits or 32
    sa = a.signed or a.name == "bool"   # bool promotes to a signed int in C
    sb = b.signed or b.name == "bool"
    if aw == bw:
        return Type("int%d" % aw, aw) if (sa and sb) else Type("uint%d" % aw, aw)
    if aw > bw:
        return a if sa else Type("uint%d" % aw, aw)
    return b if sb else Type("uint%d" % bw, bw)


def _zero(ty: Type, span: SourceSpan):
    if ty.name.endswith("*"):
        return REZero(span=span, node_id="", resolved_type=ty.resolved_type)
    if ty.name.startswith("struct "):
        return REZero(span=span, node_id="", resolved_type=ty.resolved_type)
    if ty.name == "bool":
        return IRBoolean(span=span, node_id="", value=False, resolved_type="boolean")
    if ty.is_float:
        return IRFloat(span=span, node_id="", value=0.0, resolved_type=ty.resolved_type)
    if _is_int(ty):
        return IRInteger(span=span, node_id="", value=0, resolved_type=ty.resolved_type)
    return RERaw(span=span, node_id="", why=f"no zero literal for type {ty.name}")


def _rt(expr) -> Type:
    """Expression type recovered from its resolved_type string (unknown → int32)."""
    resolved = getattr(expr, "resolved_type", "int32")
    if resolved == "boolean":
        return _BOOL
    return _KNOWN_TYPES.get(resolved, _INT32)


class P:
    def __init__(self, src: str, toks: list[Tok]):
        self.src = src
        self.tokens = toks
        self.t = [tok.text for tok in toks]
        self.i = 0
        self.types: dict[str, Type] = {}
        self.structs: dict[str, list[tuple[str, Type]]] = {}
        self.for_depth = 0
        self.dowhile_depth = 0
        self._line_starts = [0]
        for idx, ch in enumerate(src):
            if ch == "\n":
                self._line_starts.append(idx + 1)

    # ---- positions
    def span(self, i: int | None = None) -> SourceSpan:
        i = self.i if i is None else i
        if i < 0 or i >= len(self.tokens):
            return UNKNOWN_SPAN
        tok = self.tokens[i]
        line = bisect_right(self._line_starts, tok.start)
        col = tok.start - self._line_starts[line - 1] + 1
        return SourceSpan(line=line, column=col, length=len(tok.text))

    def peek(self, k: int = 0) -> str:
        return self.t[self.i + k] if self.i + k < len(self.t) else ""

    def take(self, want: str | None = None) -> str:
        tok = self.peek()
        if want is not None and tok != want:
            raise ParseError(f"expected {want!r}, got {tok!r}")
        self.i += 1
        return tok

    # ---- types
    def is_type_start(self) -> bool:
        return self.peek() in ("void", "bool", "_Bool", "char", "short", "int", "long",
                               "unsigned", "signed", "float", "double", "size_t",
                               "int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t",
                               "uint32_t", "int64_t", "uint64_t", "struct")

    def parse_type(self) -> Type:
        if self.peek() == "struct":
            self.take()
            name = self.take()
            if name not in self.structs:
                raise ParseError(f"unknown struct {name!r}")
            return Type(f"struct {name}", 0)
        parts = []
        while self.peek() in ("unsigned", "signed", "char", "short", "int", "long",
                              "float", "double", "void", "bool", "_Bool", "size_t",
                              "int8_t", "uint8_t", "int16_t", "uint16_t",
                              "int32_t", "uint32_t", "int64_t", "uint64_t"):
            parts.append(self.take())
            if parts[-1] in ("int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t",
                             "uint32_t", "int64_t", "uint64_t", "size_t", "bool",
                             "_Bool", "float", "double", "void", "char"):
                break
        key = " ".join(parts)
        if key not in C_TYPES:
            raise ParseError(f"unsupported type {key!r}")
        ty = C_TYPES[key]
        if self.peek() == "*":
            self.take()
            if self.peek() == "*":
                raise ParseError("pointer-to-pointer is not lifted")
            return Type(f"{ty.resolved_type}*", 0)
        return ty

    # ---- expressions
    def expr(self):
        e = self.binary(0)
        while self.peek() == "?":
            qsp = self.span()
            self.take("?")
            a = self.expr()
            self.take(":")
            b = self.expr()
            ta = getattr(a, "resolved_type", "int32")
            tb = getattr(b, "resolved_type", "int32")
            if ta == tb:
                rt = ta
            elif ta == "boolean" and tb == "boolean":
                rt = "boolean"
            else:
                rt = promote(_rt(a), _rt(b)).resolved_type
            e = RETernary(span=qsp, node_id="", condition=e, then_expression=a,
                          otherwise_expression=b, resolved_type=rt)
        return e

    PREC = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6,
            "<": 7, ">": 7, "<=": 7, ">=": 7, "<<": 8, ">>": 8,
            "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}

    def binary(self, min_prec: int):
        left = self.unary()
        while True:
            op = self.peek()
            if op not in self.PREC or self.PREC[op] < min_prec:
                return left
            op_span = self.span()
            self.take()
            right = self.binary(self.PREC[op] + 1)
            left = self.make_binary(op, left, right, op_span)

    def make_binary(self, op: str, left, right, span: SourceSpan):
        lp = getattr(left, "resolved_type", "").endswith("*")
        rp = getattr(right, "resolved_type", "").endswith("*")
        if lp or rp:
            if op not in ("==", "!="):
                raise ParseError(f"pointer operand to {op!r} is not lifted")
            if lp and rp:
                if left.resolved_type != right.resolved_type:
                    raise ParseError("comparison of different pointer types is not lifted")
            else:
                other = right if lp else left
                if not (isinstance(other, IRInteger) and other.value == 0):
                    raise ParseError("pointer comparison is lifted only against the same "
                                     "pointer type or a literal 0")
            return IRBinary(span=span, node_id="", left=left, operator=op,
                            right=right, resolved_type="boolean")
        lt, rt = _rt(left), _rt(right)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            resolved = "boolean"
        elif op in ("&&", "||"):
            resolved = "int32"      # C: logical operators yield int 0/1
        elif op in ("+", "-", "*", "/", "%", "&", "|", "^"):
            resolved = promote(lt, rt).resolved_type
        elif op in ("<<", ">>"):
            resolved = promote(lt, _INT32).resolved_type   # promoted left operand
        else:
            raise ParseError(f"unsupported operator {op!r}")
        if op in CORE_BINARY_OPS:
            return IRBinary(span=span, node_id="", left=left, operator=op,
                            right=right, resolved_type=resolved)
        return REBinary(span=span, node_id="", left=left, operator=op,
                        right=right, resolved_type=resolved)

    def unary(self):
        tok = self.peek()
        if tok == "&":
            sp = self.span()
            self.take()
            operand = self.unary()
            if not isinstance(operand, REReference):
                raise ParseError("address-of is lifted only for a local variable")
            return REAddressOf(span=sp, node_id="", operand=operand,
                               resolved_type=f"{operand.resolved_type}*")
        if tok == "*":
            sp = self.span()
            self.take()
            operand = self.unary()
            rt = getattr(operand, "resolved_type", "")
            if not rt.endswith("*"):
                raise ParseError("dereference of a non-pointer")
            return REDeref(span=sp, node_id="", pointer=operand,
                           resolved_type=rt[:-1])
        if tok in ("-", "!", "~"):
            sp = self.span()
            self.take()
            operand = self.unary()
            if getattr(operand, "resolved_type", "").endswith("*"):
                raise ParseError(f"unary {tok!r} on a pointer is not lifted")
            if tok == "!":
                resolved = "int32"
            elif tok == "~":
                resolved = promote(_rt(operand), _INT32).resolved_type
            else:
                resolved = _rt(operand).resolved_type
            return REUnary(span=sp, node_id="", operator=tok, operand=operand,
                           resolved_type=resolved)
        return self.primary()

    def primary(self):
        return self.postfix(self.primary_base())

    def postfix(self, base):
        while True:
            if self.peek() == ".":
                self.take(".")
                fsp = self.span()
                field = self.take()
                rt = getattr(base, "resolved_type", "")
                if not rt.startswith("struct "):
                    raise ParseError(f"field access .{field} on non-struct type {rt!r}")
                fields = dict(self.structs.get(rt.split(" ", 1)[1], []))
                if field not in fields:
                    raise ParseError(f"unknown field {field!r} on {rt}")
                base = IRPropertyAccess(span=fsp, node_id="", collection=base,
                                        property_name=field,
                                        resolved_type=fields[field].resolved_type)
                continue
            if self.peek() == "[":
                isp = self.span()
                self.take("[")
                idx = self.expr()
                self.take("]")
                rt = getattr(base, "resolved_type", "")
                if "[" not in rt:
                    raise ParseError(f"indexing a non-array ({rt!r})")
                elem = rt.split("[", 1)[0]
                base = REIndex(span=isp, node_id="", collection=base, index=idx,
                               resolved_type=elem)
                continue
            return base

    def primary_base(self):
        sp = self.span()
        tok = self.take()
        if tok == "(":
            if self.peek() in _TYPE_WORDS:
                ty = self.parse_type()
                if ty.resolved_type.endswith("*"):
                    raise ParseError("pointer casts are not lifted")
                self.take(")")
                operand = self.unary()
                return RECast(span=sp, node_id="", operand=operand,
                              resolved_type=ty.resolved_type)
            e = self.expr()
            self.take(")")
            return e
        if re.match(r"^(0[xX][0-9a-fA-F]+|\d+\.\d+|\d+)$", tok):
            if "." in tok:
                return IRFloat(span=sp, node_id="", value=float(tok),
                               resolved_type="float64")
            return IRInteger(span=sp, node_id="", value=int(tok, 0),
                             resolved_type="int32")
        if re.match(r"^[A-Za-z_]", tok):
            if self.peek() == "(":
                self.take("(")
                args = []
                if self.peek() != ")":
                    args.append(self.expr())
                    while self.peek() == ",":
                        self.take(",")
                        args.append(self.expr())
                self.take(")")
                return RECall(span=sp, node_id="", name=tok, args=args,
                              resolved_type="unknown")
            ty = self.types.get(tok)
            return REReference(span=sp, node_id="", name=tok,
                               resolved_type=ty.resolved_type if ty else "unknown")
        raise ParseError(f"unexpected token {tok!r} in expression")


def parse_function(src: str) -> REFunction:
    p = P(src, tokenize(src))
    while p.peek() == "struct" and p.peek(2) == "{":
        p.take()
        sname = p.take()
        p.take("{")
        fields: list[tuple[str, Type]] = []
        while p.peek() != "}":
            fty = p.parse_type()
            fname = p.take()
            p.take(";")
            fields.append((fname, fty))
        p.take("}")
        p.take(";")
        p.structs[sname] = fields
    sp = p.span()
    ret = p.parse_type()
    name = p.take()
    p.take("(")
    params: list[IRParameter] = []
    ptypes: dict[str, Type] = {}
    if p.peek() != ")":
        while True:
            if p.peek() == "void" and p.peek(1) == ")":
                p.take()
                break
            pspan = p.span()
            ty = p.parse_type()
            pname = p.take()
            params.append(IRParameter(span=pspan, node_id="", name=pname,
                                      type_name=ty.resolved_type))
            ptypes[pname] = ty
            if p.peek() == ",":
                p.take()
                continue
            break
    p.take(")")
    p.types = ptypes
    p.take("{")
    body = stmts(p, until="}")
    p.take("}")
    fn = REFunction(
        span=sp,
        node_id="",
        source_name=name,
        symbol_name=name,
        function_id=f"re:{name}",
        parameters=params,
        body=body,
        return_type=ret.resolved_type,
        structs=tuple((sn, tuple((fn_, ft.resolved_type) for fn_, ft in fl))
                      for sn, fl in p.structs.items()),
    )
    return assign_node_ids(fn)


def stmts(p: P, until: str = "}") -> list:
    out = []
    while p.peek() and p.peek() != until:
        item = statement(p)
        if isinstance(item, list):
            out.extend(item)
        else:
            out.append(item)
    return out


def statement(p: P):
    sp = p.span()
    tok = p.peek()
    if tok == "return":
        p.take()
        if p.peek() == ";":
            p.take(";")
            # C `return;` carries no value. The core IRReturn annotation has no None; an
            # explicit None is the "no expression" state and emit_python writes `return None`.
            return IRReturn(span=sp, node_id="", expression=None)
        e = p.expr()
        p.take(";")
        return IRReturn(span=sp, node_id="", expression=e)
    if tok == "if":
        p.take()
        p.take("(")
        cond = p.expr()
        p.take(")")
        then = block_or_stmt(p)
        other: list = []
        if p.peek() == "else":
            p.take()
            other = block_or_stmt(p)
        return IRIf(span=sp, node_id="", condition=cond, then_body=then,
                    otherwise_body=other)
    if tok == "while":
        p.take()
        p.take("(")
        cond = p.expr()
        p.take(")")
        return REWhile(span=sp, node_id="", condition=cond, body=block_or_stmt(p))
    if tok == "*":
        # pointer store: *p = expr;
        p.take("*")
        name = p.take()
        ty = p.types.get(name)
        if ty is None or not ty.resolved_type.endswith("*"):
            raise ParseError(f"dereference store on non-pointer {name!r}")
        elem = ty.resolved_type[:-1]
        ety = _KNOWN_TYPES.get(elem)
        if ety is None:
            raise ParseError(f"pointer to {elem!r} is not lifted")
        p.take("=")
        rhs = p.expr()
        p.take(";")
        ref = REReference(span=sp, node_id="", name=name, resolved_type=ty.resolved_type)
        return REPointerAssign(span=sp, node_id="", pointer=ref, value=rhs, type=ety)
    if tok == "break":
        p.take()
        p.take(";")
        return REBreak(span=sp, node_id="")
    if tok == "continue":
        p.take()
        p.take(";")
        if p.for_depth:
            raise ParseError("`continue` inside a for-lowered loop is not lifted "
                             "(the step would be skipped)")
        if p.dowhile_depth:
            raise ParseError("`continue` inside do/while is not lifted")
        return REContinue(span=sp, node_id="")
    if tok == "do":
        p.take()
        p.dowhile_depth += 1
        body = block_or_stmt(p)
        p.dowhile_depth -= 1
        if p.peek() != "while":
            raise ParseError("expected `while` after a `do` body")
        p.take()
        p.take("(")
        cond = p.expr()
        p.take(")")
        p.take(";")
        return REDoWhile(span=sp, node_id="", condition=cond, body=body)
    if tok == "switch":
        return _switch(p, sp)
    if tok == "for":
        p.take()
        p.take("(")
        init = None
        if p.peek() == ";":
            p.take(";")
        elif p.is_type_start():
            init = _declaration(p)
        else:
            init = simple_statement(p, semi=True)
        cond = None
        if p.peek() != ";":
            cond = p.expr()
        p.take(";")
        step = None
        if p.peek() != ")":
            step = simple_statement(p, semi=False)
        p.take(")")
        p.for_depth += 1
        body = block_or_stmt(p)
        p.for_depth -= 1
        if cond is None:
            cond = IRInteger(span=sp, node_id="", value=1, resolved_type="int32")
        loop = REWhile(span=sp, node_id="", condition=cond,
                       body=body + ([step] if step is not None else []))
        always = IRInteger(span=sp, node_id="", value=1, resolved_type="int32")
        then = ([init] if init is not None else []) + [loop]
        # C `for` is lowered to init + while(cond){body; step}. The only semantic drift
        # is that a `for (int i …)` declaration is visible after the loop.
        return IRIf(span=sp, node_id="", condition=always, then_body=then,
                    otherwise_body=[])
    if tok == "{":
        p.take()
        body = stmts(p, until="}")
        p.take("}")
        # A bare block kept as an always-true If, as before, with a typed int32 literal.
        always = IRInteger(span=sp, node_id="", value=1, resolved_type="int32")
        return IRIf(span=sp, node_id="", condition=always, then_body=body,
                    otherwise_body=[])
    if p.is_type_start():
        return _declaration(p)
    return simple_statement(p, semi=True)


def _declaration(p: P):
    sp = p.span()
    ty = p.parse_type()
    name = p.take()
    if p.peek() == "[":
        p.take("[")
        size = p.take()
        if not size.isdigit():
            raise ParseError("array size must be an integer literal")
        p.take("]")
        ty = Type(f"{ty.resolved_type}[{size}]", 0)
        p.types[name] = ty
        if p.peek() == "=":
            p.take()
            if p.peek() != "{":
                raise ParseError("an array must be initialised with a braced list")
            return _init_list(p, sp, ty, name)
        p.take(";")
        return REAssign(span=sp, node_id="", name=name,
                        value=REZero(span=sp, node_id="", resolved_type=ty.resolved_type),
                        type=ty, declared=True)
    p.types[name] = ty
    if p.peek() == "=":
        p.take()
        if p.peek() == "{":
            return _init_list(p, sp, ty, name)
        val = p.expr()
        p.take(";")
        return REAssign(span=sp, node_id="", name=name, value=val, type=ty,
                        declared=True)
    p.take(";")
    return REAssign(span=sp, node_id="", name=name, value=_zero(ty, sp), type=ty,
                    declared=True)


def _init_list(p: P, sp, ty: Type, name: str):
    """C braced initialiser lowered to zero-init + per-field / per-index stores.

    Supports positional entries and designated ones (`.field = v`, `[i] = v`), mixed as in
    C; a short list zero-fills the rest (C's rule), and a later store overrides an earlier
    one. Nested brace lists are refused.
    """
    p.take("{")
    items = []
    while p.peek() != "}":
        if p.peek() == ".":
            p.take(".")
            field = p.take()
            p.take("=")
            items.append(("field", field, p.expr()))
        elif p.peek() == "[":
            p.take("[")
            idx_tok = p.take()
            if not idx_tok.isdigit():
                raise ParseError("array designator must be an integer literal")
            p.take("]")
            p.take("=")
            items.append(("index", int(idx_tok), p.expr()))
        else:
            if p.peek() == "{":
                raise ParseError("nested brace initialiser is not lifted")
            items.append(("pos", None, p.expr()))
        if p.peek() == ",":
            p.take(",")
            continue
        break
    p.take("}")
    p.take(";")
    ref = REReference(span=sp, node_id="", name=name, resolved_type=ty.resolved_type)
    out = [REAssign(span=sp, node_id="", name=name,
                    value=REZero(span=sp, node_id="", resolved_type=ty.resolved_type),
                    type=ty, declared=True)]
    rt = ty.resolved_type
    if "[" in rt:
        elem = rt.split("[", 1)[0]
        n = int(rt.split("[", 1)[1].rstrip("]"))
        ety = _KNOWN_TYPES.get(elem, _INT32)
        pos = 0
        for kind, key, item in items:
            if kind == "pos":
                idx = pos
                pos += 1
            elif kind == "index":
                idx = key
            else:
                raise ParseError("field designator on an array initialiser")
            if idx >= n:
                raise ParseError("array initialiser out of bounds")
            out.append(REIndexAssign(
                span=sp, node_id="", collection=ref,
                index=IRInteger(span=sp, node_id="", value=idx, resolved_type="int32"),
                value=item, type=ety))
    elif rt.startswith("struct "):
        fields = p.structs.get(rt.split(" ", 1)[1], [])
        names = [f for f, _ in fields]
        pos = 0
        for kind, key, item in items:
            if kind == "pos":
                if pos >= len(fields):
                    raise ParseError("too many initialisers for struct")
                fname, ftype = fields[pos]
                pos += 1
            elif kind == "field":
                if key not in names:
                    raise ParseError(f"unknown field {key!r} in initialiser")
                fname, ftype = fields[names.index(key)]
            else:
                raise ParseError("index designator on a struct initialiser")
            out.append(REFieldAssign(span=sp, node_id="", collection=ref,
                                     field=fname, value=item, type=ftype))
    else:
        raise ParseError("braced initialiser list on a scalar")
    return out


def _incdec(p: P, name: str, op: str, sp):
    ty = p.types.get(name)
    ref = REReference(span=sp, node_id="", name=name,
                      resolved_type=ty.resolved_type if ty else "unknown")
    one = IRInteger(span=sp, node_id="", value=1, resolved_type="int32")
    val = p.make_binary(op, ref, one, sp)
    return REAssign(span=sp, node_id="", name=name, value=val, type=ty)


def _compound(p: P, name: str, op: str, rhs, sp):
    ty = p.types.get(name)
    ref = REReference(span=sp, node_id="", name=name,
                      resolved_type=ty.resolved_type if ty else "unknown")
    val = p.make_binary(op, ref, rhs, sp)
    return REAssign(span=sp, node_id="", name=name, value=val, type=ty)


def simple_statement(p: P, semi: bool = True):
    """Assignment, compound assignment, ++/-- (statement position only)."""
    sp = p.span()
    tok = p.peek()
    # prefix ++x / --x
    if tok in ("+", "-") and p.peek(1) == tok:
        p.take()
        p.take()
        name = p.take()
        if semi:
            p.take(";")
        return _incdec(p, name, tok, sp)
    if not re.match(r"^[A-Za-z_]", tok):
        raise ParseError(f"unsupported statement starting at {tok!r}")
    name = tok
    n1, n2, n3 = p.peek(1), p.peek(2), p.peek(3)
    # array element store: a[i] = expr;
    if n1 == "[":
        p.take()
        p.take("[")
        idx = p.expr()
        p.take("]")
        p.take("=")
        rhs = p.expr()
        if semi:
            p.take(";")
        ty = p.types.get(name)
        if ty is None or "[" not in ty.resolved_type:
            raise ParseError(f"indexed store on non-array {name!r}")
        elem = ty.resolved_type.split("[", 1)[0]
        ref = REReference(span=sp, node_id="", name=name, resolved_type=ty.resolved_type)
        ety = _KNOWN_TYPES.get(elem) or _INT32
        return REIndexAssign(span=sp, node_id="", collection=ref, index=idx,
                             value=rhs, type=ety)
    # struct field store: s.f = expr;
    if n1 == ".":
        p.take()
        p.take(".")
        field = p.take()
        p.take("=")
        rhs = p.expr()
        if semi:
            p.take(";")
        ty = p.types.get(name)
        ftype = None
        if ty is not None and ty.name.startswith("struct "):
            ftype = dict(p.structs.get(ty.name.split(" ", 1)[1], [])).get(field)
        if ftype is None:
            raise ParseError(f"field store on non-struct or unknown field: {name}.{field}")
        ref = REReference(span=sp, node_id="", name=name,
                          resolved_type=ty.resolved_type if ty else "unknown")
        return REFieldAssign(span=sp, node_id="", collection=ref, field=field,
                             value=rhs, type=ftype)
    # postfix x++ / x--
    if n1 in ("+", "-") and n2 == n1:
        p.take()
        p.take()
        p.take()
        if semi:
            p.take(";")
        return _incdec(p, name, n1, sp)
    # compound assignment x op= expr (and <<= >>=)
    if n1 in ("<<", ">>") and n2 == "=":
        p.take(); p.take(); p.take()
        rhs = p.expr()
        if semi:
            p.take(";")
        return _compound(p, name, n1, rhs, sp)
    if n1 in ("+", "-", "*", "/", "%", "&", "|", "^") and n2 == "=":
        p.take(); p.take(); p.take()
        rhs = p.expr()
        if semi:
            p.take(";")
        return _compound(p, name, n1, rhs, sp)
    if n1 == "=":
        p.take()
        p.take()
        rhs = p.expr()
        if semi:
            p.take(";")
        return REAssign(span=sp, node_id="", name=name, value=rhs,
                        type=p.types.get(name))
    raise ParseError(f"unsupported statement starting at {tok!r}")


def _switch(p: P, sp):
    """C switch lowered to an if/else chain over the discriminant.

    Accepted: a variable or literal discriminant (C evaluates it once; repeating the
    comparison is only equivalent then), and case bodies that terminate with `break;`
    or `return`. Fallthrough (empty case, or a body that can flow into the next label)
    is refused rather than approximated.
    """
    p.take("switch")
    p.take("(")
    disc = p.expr()
    p.take(")")
    if not isinstance(disc, (REReference, IRInteger)):
        raise ParseError("switch discriminant must be a variable or literal")
    p.take("{")
    cases = []
    while p.peek() and p.peek() != "}":
        if p.peek() == "case":
            p.take()
            val = p.expr()
            p.take(":")
            body = _case_body(p)
            cases.append((val, body))
        elif p.peek() == "default":
            p.take()
            p.take(":")
            body = _case_body(p)
            cases.append((None, body))
        else:
            raise ParseError(f"expected case/default in switch, got {p.peek()!r}")
    p.take("}")
    if not cases:
        raise ParseError("empty switch is not lifted")
    chain: list = []
    for val, body in reversed(cases):
        if val is None:
            chain = body
            continue
        cond = p.make_binary("==", disc, val, sp)
        chain = [IRIf(span=sp, node_id="", condition=cond, then_body=body,
                      otherwise_body=chain)]
    always = IRInteger(span=sp, node_id="", value=1, resolved_type="int32")
    return IRIf(span=sp, node_id="", condition=always, then_body=chain,
                otherwise_body=[])


def _case_body(p: P):
    body = []
    saw_break = False
    while p.peek() and p.peek() not in ("case", "default", "}"):
        if p.peek() == "break":
            p.take()
            p.take(";")
            saw_break = True
            if p.peek() not in ("case", "default", "}"):
                raise ParseError("statement after break in switch case")
            break
        body.append(statement(p))
    if not body and not saw_break:
        raise ParseError("empty switch case falls through; not lifted")
    if (not saw_break and body and not isinstance(body[-1], IRReturn)
            and p.peek() in ("case", "default")):
        raise ParseError("switch fallthrough is not lifted")
    return body


def block_or_stmt(p: P) -> list:
    if p.peek() == "{":
        p.take()
        body = stmts(p, until="}")
        p.take("}")
        return body
    item = statement(p)
    return item if isinstance(item, list) else [item]
