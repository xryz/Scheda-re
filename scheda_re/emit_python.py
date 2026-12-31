"""Emit Python from the rebased (core-envelope) IR.

Widths are carried, not discarded: arithmetic on a 32-bit int is wrapped to 32 bits and
signed values are re-interpreted, because a reimplementation that lets Python widen to
arbitrary precision is a different program from the one being reverse-engineered.

C semantics the core's Python mapping would otherwise silently change, handled explicitly:

  * `/` on integers truncates toward zero (C), not floor division (Python) — `_cdiv`;
  * `%` keeps the sign of the dividend (C99), not of the divisor (Python) — `_crem`;
  * comparisons, `&&`, `||` and `!` produce int 0/1, not Python bools;
  * `&`, `|`, `^`, `~`, `<<`, `>>` are wrapped to the operand's width so negative values
    behave as two's complement of that width (signed `<<` overflow is UB in C; it wraps
    here and that is stated, not hidden).
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass

from .ir import (
    RECall, RECast, REAddressOf, REAssign, REBinary, REBreak, REContinue, REDeref, REDoWhile,
    REFieldAssign, REIndex, REIndexAssign, REPointerAssign, REReference, RERaw, RETernary,
    REUnary, REWhile, REZero, IRPropertyAccess,
    Type, UnsafeConstruct, type_from_resolved,
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRReference, IRReturn, IRFunction,
)

_HELPERS = {
    "cdiv": (
        "def _cdiv(a, b):\n"
        "    q = abs(a) // abs(b)\n"
        "    return -q if (a < 0) != (b < 0) else q\n"
    ),
    "crem": (
        "def _crem(a, b):\n"
        "    return a - _cdiv(a, b) * b\n"
    ),
}


def _wrap(expr: str, ty: Type | None) -> str:
    if ty is None or ty.bits == 0 or ty.is_float or ty.name == "bool":
        return expr
    if ty.signed:
        half = 2 ** (ty.bits - 1)
        return f"((({expr}) + {half}) % {2 ** ty.bits} - {half})"
    return f"(({expr}) % {2 ** ty.bits})"


def _ty(node) -> Type | None:
    return type_from_resolved(getattr(node, "resolved_type", ""))


def _py_default(t: str) -> str:
    if t == "boolean":
        return "False"
    if t.startswith("float"):
        return "0.0"
    return "0"


class _Emitter:
    def __init__(self, fn: IRFunction):
        self.fn = fn
        self.helpers: list[str] = []
        rtype = getattr(fn, "return_type", None)
        self.return_type = type_from_resolved(rtype) if rtype else None
        self.cells: set[str] = set()
        self._collect_cells(fn.body)

    def _collect_cells(self, node) -> None:
        if isinstance(node, REAddressOf) and isinstance(node.operand, REReference):
            self.cells.add(node.operand.name)
        if is_dataclass(node):
            for f in fields(node):
                if f.name in ("span", "node_id"):
                    continue
                self._collect_cells(getattr(node, f.name))
        elif isinstance(node, (list, tuple)):
            for item in node:
                self._collect_cells(item)

    def need(self, name: str) -> None:
        if name not in self.helpers:
            self.helpers.append(name)

    # ------------------------------------------------------------------ expressions
    def expr(self, e) -> str:
        if isinstance(e, (IRInteger, IRFloat)):
            return repr(e.value)
        if isinstance(e, IRBoolean):
            return "True" if e.value else "False"
        if isinstance(e, REReference):
            return f"{e.name}.v" if e.name in self.cells else e.name
        if isinstance(e, IRReference):
            return e.name
        if isinstance(e, RERaw):
            raise UnsafeConstruct(e.why)
        if isinstance(e, RECall):
            return f"{e.name}({', '.join(self.expr(a) for a in e.args)})"
        if isinstance(e, REUnary):
            a = self.expr(e.operand)
            ty = _ty(e)
            if e.operator == "-":
                return _wrap(f"(-{a})", ty)
            if e.operator == "~":
                return _wrap(f"(~{a})", ty)
            if e.operator == "!":
                return f"(1 if not ({a}) else 0)"
            raise UnsafeConstruct(f"unknown unary operator {e.operator!r}")
        if isinstance(e, RECast):
            return self._cast(e)
        if isinstance(e, IRPropertyAccess):
            return f"{self.expr(e.collection)}.{e.property_name}"
        if isinstance(e, REIndex):
            return f"{self.expr(e.collection)}[{self.expr(e.index)}]"
        if isinstance(e, RETernary):
            return (f"({self.expr(e.then_expression)} if {self.expr(e.condition)} "
                    f"else {self.expr(e.otherwise_expression)})")
        if isinstance(e, REAddressOf):
            if isinstance(e.operand, REReference) and e.operand.name in self.cells:
                return e.operand.name
            raise UnsafeConstruct("address-of on a non-cell")
        if isinstance(e, REDeref):
            return f"{self.expr(e.pointer)}.v"
        if isinstance(e, REZero):
            if e.resolved_type.endswith("*"):
                return "None"
            if "[" in e.resolved_type:
                elem, rest = e.resolved_type.split("[", 1)
                n = rest.rstrip("]")
                return f"[{_py_default(elem)}] * {n}"
            if e.resolved_type.startswith("struct "):
                return f"{e.resolved_type.split(' ', 1)[1]}()"
            raise UnsafeConstruct(f"no Python zero for {e.resolved_type!r}")
        if isinstance(e, (IRBinary, REBinary)):
            return self._binary(e)
        raise UnsafeConstruct(f"unknown expr {type(e).__name__}")

    def _binary(self, e) -> str:
        op = e.operator
        lp = (getattr(e.left, "resolved_type", "") or "").endswith("*")
        rp = (getattr(e.right, "resolved_type", "") or "").endswith("*")
        if lp or rp:
            ptr, other = (e.left, e.right) if lp else (e.right, e.left)
            ps = self.expr(ptr)
            if isinstance(other, IRInteger) and other.value == 0:
                cmp = f"{ps} is None" if op == "==" else f"{ps} is not None"
            else:
                os_ = self.expr(other)
                cmp = f"{ps} is {os_}" if op == "==" else f"{ps} is not {os_}"
            return f"(1 if ({cmp}) else 0)"
        a = self.expr(e.left)
        b = self.expr(e.right)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return f"(1 if ({a} {op} {b}) else 0)"
        if op == "&&":
            return f"(1 if (({a}) and ({b})) else 0)"
        if op == "||":
            return f"(1 if (({a}) or ({b})) else 0)"
        ty = _ty(e)
        if ty is not None and ty.is_float:
            if op in ("+", "-", "*", "/"):
                return f"({a} {op} {b})"
            raise UnsafeConstruct(f"float operator {op!r} is not in the slice")
        if op == "/":
            self.need("cdiv")
            return _wrap(f"_cdiv({a}, {b})", ty)
        if op == "%":
            self.need("cdiv")
            self.need("crem")
            return _wrap(f"_crem({a}, {b})", ty)
        if op in ("+", "-", "*", "&", "|", "^", "<<", ">>"):
            return _wrap(f"({a} {op} {b})", ty)
        raise UnsafeConstruct(f"unknown binary operator {op!r}")

    # ------------------------------------------------------------------- statements
    def _cast(self, e) -> str:
        inner = self.expr(e.operand)
        ty = _ty(e)
        src = _ty(e.operand)
        if ty is None:
            raise UnsafeConstruct(f"unknown cast target {getattr(e, 'resolved_type', '')!r}")
        if ty.is_float:
            if src is not None and src.is_float and src.name == ty.name:
                return inner
            return f"float({inner})"
        if ty.name == "bool":
            return f"(1 if ({inner}) else 0)"
        if src is not None and src.is_float:
            inner = f"int({inner})"    # C truncates toward zero; Python int() does too
        return _wrap(inner, ty)

    def _store(self, node, target_ty):
        """Expression string stored through `target_ty`, without a double wrap when the
        expression already carries exactly that type (arithmetic nodes wrap themselves)."""
        if isinstance(node, IRInteger) and target_ty is not None and target_ty.bits \
                and not target_ty.is_float and target_ty.name != "bool":
            v = node.value
            lo = -(1 << (target_ty.bits - 1)) if target_ty.signed else 0
            hi = (1 << (target_ty.bits - 1)) - 1 if target_ty.signed else (1 << target_ty.bits) - 1
            if lo <= v <= hi:
                return repr(v)
        s = self.expr(node)
        nty = _ty(node)
        if (nty is not None and target_ty is not None and nty == target_ty
                and isinstance(node, (IRBinary, REBinary, REUnary))):
            return s
        return _wrap(s, target_ty)

    def block(self, body: list, ind: int) -> list[str]:
        pad = "    " * ind
        out: list[str] = []
        for s in body:
            if isinstance(s, IRReturn):
                if s.expression is None:
                    out.append(f"{pad}return None")
                else:
                    ty = self.return_type or _ty(s.expression)
                    out.append(f"{pad}return {self._store(s.expression, ty)}")
            elif isinstance(s, REAssign):
                if s.declared and s.name in self.cells:
                    out.append(f"{pad}{s.name} = _Cell({self._store(s.value, s.type)})")
                elif (s.declared and s.type is not None
                      and s.type.resolved_type.endswith("*")):
                    is_null = isinstance(s.value, REZero) or (
                        isinstance(s.value, IRInteger) and s.value.value == 0)
                    val = "None" if is_null else self.expr(s.value)
                    out.append(f"{pad}{s.name} = {val}")
                elif s.name in self.cells:
                    out.append(f"{pad}{s.name}.v = {self._store(s.value, s.type)}")
                elif (s.type is not None and s.type.resolved_type.endswith("*")
                      and isinstance(s.value, IRInteger) and s.value.value == 0):
                    out.append(f"{pad}{s.name} = None")
                else:
                    out.append(f"{pad}{s.name} = {self._store(s.value, s.type)}")
            elif isinstance(s, IRIf):
                out.append(f"{pad}if {self.expr(s.condition)}:")
                out += self.block(s.then_body, ind + 1) or [f"{pad}    pass"]
                if s.otherwise_body:
                    out.append(f"{pad}else:")
                    out += self.block(s.otherwise_body, ind + 1)
            elif isinstance(s, REWhile):
                out.append(f"{pad}while {self.expr(s.condition)}:")
                out += self.block(s.body, ind + 1) or [f"{pad}    pass"]
            elif isinstance(s, REBreak):
                out.append(f"{pad}break")
            elif isinstance(s, REContinue):
                out.append(f"{pad}continue")
            elif isinstance(s, REFieldAssign):
                out.append(f"{pad}{self.expr(s.collection)}.{s.field} = "
                           f"{self._store(s.value, s.type)}")
            elif isinstance(s, REIndexAssign):
                out.append(f"{pad}{self.expr(s.collection)}[{self.expr(s.index)}] = "
                           f"{self._store(s.value, s.type)}")
            elif isinstance(s, REPointerAssign):
                out.append(f"{pad}{self.expr(s.pointer)}.v = "
                           f"{self._store(s.value, s.type)}")
            elif isinstance(s, REDoWhile):
                out.append(f"{pad}while True:")
                out += self.block(s.body, ind + 1) or [f"{pad}    pass"]
                out.append(f"{pad}    if not ({self.expr(s.condition)}):")
                out.append(f"{pad}        break")
            else:
                raise UnsafeConstruct(f"unknown stmt {type(s).__name__}")
        return out

    def struct_defs(self) -> list[str]:
        out: list[str] = []
        for sname, fields in getattr(self.fn, "structs", ()):
            names = ", ".join(f for f, _ in fields)
            slots = ", ".join(repr(f) for f, _ in fields)
            defaults = ", ".join(f"{f}={_py_default(t)}" for f, t in fields)
            out.append(f"class {sname}:")
            out.append(f"    __slots__ = ({slots},)")
            out.append(f"    def __init__(self{', ' + defaults if fields else ''}):")
            if fields:
                for f, _ in fields:
                    out.append(f"        self.{f} = {f}")
            else:
                out.append("        pass")
            out.append("")
        return out

    def emit(self) -> str:
        args = ", ".join(p.name for p in self.fn.parameters)
        body = self.block(self.fn.body, 1) or ["    pass"]
        cell_def = []
        has_ptr_param = any(p.type_name.endswith("*") for p in self.fn.parameters)
        if self.cells or has_ptr_param:
            cell_def = ["class _Cell:", "    __slots__ = ('v',)",
                        "    def __init__(self, v=0):", "        self.v = v", ""]
        box = [f"    {p.name} = _Cell({p.name})"
               for p in self.fn.parameters if p.name in self.cells]
        lines = cell_def + self.struct_defs() + [f"def {self.fn.symbol_name}({args}):"] + box + body
        header: list[str] = []
        for name in self.helpers:
            header.append(_HELPERS[name])
        return "\n".join(header + lines) + "\n"


def emit(fn: IRFunction) -> str:
    return _Emitter(fn).emit()
