"""Emit Zig from the rebased IR — the readable-reimplementation backend.

The mapping (declared in the original stub, now implemented):

    int32 -> i32, uint32 -> u32, float64 -> f64, bool -> bool
    a + b, a - b, a * b  ->  a +% b, a -% b, a *% b   (wrapping, C's two's-complement)
    a / b (int)          ->  @divTrunc(a, b)           (toward zero)
    a % b                ->  @rem(a, b)                (dividend sign)
    a << b               ->  a << @as(u5, @intCast(b)) (shift amount is its own type)
    (T)x                 ->  @truncate / @intCast / @bitCast / @intFromFloat / …
    C int 0/1            ->  @intFromBool(...) at the store site
    `int x` (mutated)    ->  var x: i32 = …;  ; never-mutated -> const
    assigned parameter   ->  copied at entry: var p: T = arg_p;

Zig is strict about types and about unused or never-mutated locals, so the emitter
scans the body for assignments before choosing `var` vs `const`, and copies only the
parameters the body assigns.
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass

from .ir import (
    RECall, RECast, REAddressOf, REAssign, REBinary, REBreak, REContinue, REDeref, REDoWhile,
    REFieldAssign, REIndex, REIndexAssign, REPointerAssign, REReference, RERaw, RETernary,
    REUnary, REWhile, REZero, IRPropertyAccess,
    UnsafeConstruct, type_from_resolved,
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRReference, IRReturn, IRFunction,
)


def zty(resolved: str) -> str:
    if resolved.endswith("*"):
        return "?*" + zty(resolved[:-1])
    if resolved in ("boolean", "bool"):
        return "bool"
    if resolved in ("unknown", ""):
        return "i32"
    if resolved == "void":
        return "void"
    if resolved.startswith("struct "):
        return resolved.split(" ", 1)[1]
    if "[" in resolved:
        base, rest = resolved.split("[", 1)
        return f"[{rest.rstrip(']')}]{zty(base)}"
    t = type_from_resolved(resolved)
    if t is None:
        raise UnsafeConstruct(f"no Zig type for IR type {resolved!r}")
    if t.name == "bool":
        return "bool"
    if t.is_float:
        return f"f{t.bits}"
    return ("i" if t.signed else "u") + str(t.bits)


def _ty(n) -> str:
    return getattr(n, "resolved_type", "")


def _shift_bits(bits: int) -> int:
    # Zig shift-amount type: u3 for 8-bit, u4 for 16, u5 for 32, u6 for 64.
    return {8: 3, 16: 4, 32: 5, 64: 6}.get(bits, 5)


class _ZigEmitter:
    def __init__(self, fn: IRFunction):
        self.fn = fn
        self.return_type = getattr(fn, "return_type", "int32")
        self.assigned: set[str] = set()
        self._scan(fn.body)
        self.param_names = [p.name for p in fn.parameters]
        self.copy_params = self.assigned & set(self.param_names)
        self.mutated_locals = self.assigned - set(self.param_names)

    def _scan(self, node):
        if isinstance(node, REAssign) and not node.declared:
            self.assigned.add(node.name)
        elif isinstance(node, (REFieldAssign, REIndexAssign)):
            if isinstance(node.collection, REReference):
                self.assigned.add(node.collection.name)
        elif isinstance(node, REAddressOf) and isinstance(node.operand, REReference):
            self.assigned.add(node.operand.name)
        if is_dataclass(node):
            for f in fields(node):
                if f.name in ("span", "node_id"):
                    continue
                self._scan(getattr(node, f.name))
        elif isinstance(node, (list, tuple)):
            for item in node:
                self._scan(item)

    # ------------------------------------------------------------------- conversion
    def as_int(self, target: str, value: str) -> str:
        return value if target == "bool" else f"@as({target}, @intFromBool({value}))"

    def truthy(self, node, s: str) -> str:
        t = zty(_ty(node))
        if t == "bool":
            return s
        if t.startswith("?*"):
            return f"({s} != null)"
        return f"({s} != 0)"

    def store(self, node, target: str) -> str:
        s = self.expr(node)
        src = zty(_ty(node))
        if target == "bool":
            return self.truthy(node, s)
        if src == "bool":
            return self.as_int(target, s)
        if (src != target and len(src) > 1 and src[1:].isdigit()
                and len(target) > 1 and target[1:].isdigit()
                and src[0] in "iu" and target[0] in "iu"):
            sb, tb = int(src[1:]), int(target[1:])
            if sb == tb:
                return f"@as({target}, @bitCast({s}))"
            if tb < sb:
                return f"@as({target}, @truncate({s}))"
            return f"@as({target}, @intCast({s}))"
        return s

    # ------------------------------------------------------------------ expressions
    def expr(self, e) -> str:
        if isinstance(e, IRInteger):
            return str(e.value)
        if isinstance(e, IRFloat):
            return repr(e.value)
        if isinstance(e, IRBoolean):
            return "true" if e.value else "false"
        if isinstance(e, (REReference, IRReference)):
            return e.name
        if isinstance(e, RERaw):
            raise UnsafeConstruct(e.why)
        if isinstance(e, RECall):
            return f"{e.name}({', '.join(self.expr(a) for a in e.args)})"
        if isinstance(e, REUnary):
            return self._unary(e)
        if isinstance(e, RECast):
            return self._cast(e)
        if isinstance(e, IRPropertyAccess):
            return f"{self.expr(e.collection)}.{e.property_name}"
        if isinstance(e, REIndex):
            coll = self.expr(e.collection)
            if isinstance(e.index, IRInteger):
                return f"{coll}[{e.index.value}]"
            return f"{coll}[@as(usize, @intCast({self.expr(e.index)}))]"
        if isinstance(e, RETernary):
            cond = self.truthy(e.condition, self.expr(e.condition))
            return (f"(if ({cond}) {self.expr(e.then_expression)} "
                    f"else {self.expr(e.otherwise_expression)})")
        if isinstance(e, REZero):
            if e.resolved_type.endswith("*"):
                return "null"
            return f"std.mem.zeroes({zty(e.resolved_type)})"
        if isinstance(e, REAddressOf):
            return f"(&{self.expr(e.operand)})"
        if isinstance(e, REDeref):
            return f"({self.expr(e.pointer)}).?.*"
        if isinstance(e, (IRBinary, REBinary)):
            return self._binary(e)
        raise UnsafeConstruct(f"unknown expr {type(e).__name__}")

    def _unary(self, e: REUnary) -> str:
        a = self.expr(e.operand)
        ty = zty(_ty(e))
        if e.operator == "!":
            return self.as_int(ty, f"!{self.truthy(e.operand, a)}")
        if e.operator == "~":
            return f"(~{a})"
        if e.operator == "-":
            if ty.startswith("u"):
                return f"(@as({ty}, 0) -% {a})"
            if ty.startswith("f"):
                return f"(-{a})"
            return f"(-%{a})"
        raise UnsafeConstruct(f"unknown unary operator {e.operator!r}")

    def _binary(self, e) -> str:
        op = e.operator
        lp = _ty(e.left).endswith("*")
        rp = _ty(e.right).endswith("*")
        if lp or rp:
            ptr, other = (e.left, e.right) if lp else (e.right, e.left)
            ps = self.expr(ptr)
            if isinstance(other, IRInteger) and other.value == 0:
                return f"({ps} == null)" if op == "==" else f"({ps} != null)"
            return f"({self.expr(e.left)} {op} {self.expr(e.right)})"
        a = self.expr(e.left)
        b = self.expr(e.right)
        ty = zty(_ty(e))
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return f"({a} {op} {b})"
        if op == "&&":
            return self.as_int(ty, f"({self.truthy(e.left, a)} and {self.truthy(e.right, b)})")
        if op == "||":
            return self.as_int(ty, f"({self.truthy(e.left, a)} or {self.truthy(e.right, b)})")
        if ty.startswith("f"):
            if op in ("+", "-", "*", "/"):
                return f"({a} {op} {b})"
            raise UnsafeConstruct(f"float operator {op!r} is not in the slice")
        if op in ("+", "-", "*"):
            return f"({a} {op}% {b})"
        if op == "/":
            return f"@divTrunc({a}, {b})"
        if op == "%":
            return f"@rem({a}, {b})"
        if op in ("&", "|", "^"):
            return f"({a} {op} {b})"
        if op in ("<<", ">>"):
            if isinstance(e.right, IRInteger):
                return f"({a} {op} {b})"
            bits = int(ty[1:])
            return f"({a} {op} @as(u{_shift_bits(bits)}, @intCast({b})))"
        raise UnsafeConstruct(f"unknown binary operator {op!r}")

    def _cast(self, e: RECast) -> str:
        inner = self.expr(e.operand)
        tgt = zty(e.resolved_type)
        src = zty(_ty(e.operand))
        if tgt == src:
            return inner
        if tgt == "bool":
            return f"({inner} != 0)"
        if tgt.startswith("f"):
            if src.startswith("f"):
                return f"@as({tgt}, @floatCast({inner}))"
            if src == "bool":
                return f"@as({tgt}, @floatCast(@as(u1, @intFromBool({inner}))))"
            return f"@as({tgt}, @floatFromInt({inner}))"
        if src.startswith("f"):
            return f"@as({tgt}, @intFromFloat({inner}))"
        if src == "bool":
            return f"@as({tgt}, @intCast(@intFromBool({inner})))"
        sb, tb = int(src[1:]), int(tgt[1:])
        if sb == tb:
            return f"@as({tgt}, @bitCast({inner}))"
        if tb < sb:
            return f"@as({tgt}, @truncate({inner}))"
        return f"@as({tgt}, @intCast({inner}))"

    # ------------------------------------------------------------------- statements
    def block(self, body: list, ind: int) -> list[str]:
        pad = "    " * ind
        out: list[str] = []
        for s in body:
            if isinstance(s, IRReturn):
                if s.expression is None:
                    out.append(f"{pad}return;")
                else:
                    out.append(f"{pad}return {self.store(s.expression, zty(self.return_type))};")
            elif isinstance(s, REAssign):
                ty = zty(s.type.resolved_type) if s.type is not None else "i32"
                if (s.type is not None and s.type.resolved_type.endswith("*")
                        and isinstance(s.value, IRInteger) and s.value.value == 0):
                    val = "null"
                else:
                    val = self.store(s.value, ty)
                if s.declared:
                    kw = "var" if s.name in self.mutated_locals else "const"
                    out.append(f"{pad}{kw} {s.name}: {ty} = {val};")
                else:
                    out.append(f"{pad}{s.name} = {val};")
            elif isinstance(s, IRIf):
                out.append(f"{pad}if ({self.truthy(s.condition, self.expr(s.condition))}) {{")
                out += self.block(s.then_body, ind + 1)
                out.append(f"{pad}}}")
                if s.otherwise_body:
                    out.append(f"{pad}else {{")
                    out += self.block(s.otherwise_body, ind + 1)
                    out.append(f"{pad}}}")
            elif isinstance(s, REWhile):
                out.append(f"{pad}while ({self.truthy(s.condition, self.expr(s.condition))}) {{")
                out += self.block(s.body, ind + 1)
                out.append(f"{pad}}}")
            elif isinstance(s, REBreak):
                out.append(f"{pad}break;")
            elif isinstance(s, REContinue):
                out.append(f"{pad}continue;")
            elif isinstance(s, REFieldAssign):
                ty = zty(s.type.resolved_type) if s.type is not None else "i32"
                out.append(f"{pad}{self.expr(s.collection)}.{s.field} = "
                           f"{self.store(s.value, ty)};")
            elif isinstance(s, REIndexAssign):
                ty = zty(s.type.resolved_type) if s.type is not None else "i32"
                coll = self.expr(s.collection)
                idx = (f"{s.index.value}" if isinstance(s.index, IRInteger)
                       else f"@as(usize, @intCast({self.expr(s.index)}))")
                out.append(f"{pad}{coll}[{idx}] = {self.store(s.value, ty)};")
            elif isinstance(s, REPointerAssign):
                ty = zty(s.type.resolved_type) if s.type is not None else "i32"
                out.append(f"{pad}({self.expr(s.pointer)}).?.* = {self.store(s.value, ty)};")
            elif isinstance(s, REDoWhile):
                out.append(f"{pad}while (true) {{")
                out += self.block(s.body, ind + 1)
                cond = self.truthy(s.condition, self.expr(s.condition))
                out.append(f"{pad}    if (!({cond})) break;")
                out.append(f"{pad}}}")
            else:
                raise UnsafeConstruct(f"unknown stmt {type(s).__name__}")
        return out

    def struct_defs(self) -> list[str]:
        out: list[str] = []
        for sname, fields in getattr(self.fn, "structs", ()):
            out.append(f"const {sname} = extern struct {{")
            for f, t in fields:
                out.append(f"    {f}: {zty(t)},")
            out.append("};")
            out.append("")
        return out

    def emit(self) -> str:
        params = []
        for p in self.fn.parameters:
            name = f"arg_{p.name}" if p.name in self.copy_params else p.name
            params.append(f"{name}: {zty(p.type_name)}")
        lines = self.struct_defs() + [f"fn {self.fn.symbol_name}({', '.join(params)}) {zty(self.return_type)} {{"]
        for p in self.fn.parameters:
            if p.name in self.copy_params:
                lines.append(f"    var {p.name}: {zty(p.type_name)} = arg_{p.name};")
        lines += self.block(self.fn.body, 1)
        lines.append("}")
        return "\n".join(lines) + "\n"


def emit(fn: IRFunction) -> str:
    return _ZigEmitter(fn).emit()
