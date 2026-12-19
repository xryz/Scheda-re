"""Emit C from the rebased IR — the verification backend.

Every reimplementation is compiled next to the original and run on the same inputs
(diff_harness.py); the original function is the oracle.

Types are emitted as fixed-width C types (`int32_t`, `uint32_t`, `double` …) rather
than as `int`, so the width the IR carries is the width C compiles. RERaw refuses:
a construct the front-end could not lift must become a diagnostic, not a cast.
"""
from __future__ import annotations

from .ir import (
    RECall, RECast, REAddressOf, REAssign, REBinary, REBreak, REContinue, REDeref, REDoWhile,
    REFieldAssign, REIndex, REIndexAssign, REPointerAssign, REReference, RERaw, RETernary,
    REUnary, REWhile, REZero, IRPropertyAccess,
    UnsafeConstruct,
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRList, IRMap, IRReference, IRReturn, IRShow, IRString, IRFunction, IRCallStatement,
)

_CTYPE = {
    "int8": "int8_t", "int16": "int16_t", "int32": "int32_t", "int64": "int64_t",
    "uint8": "uint8_t", "uint16": "uint16_t", "uint32": "uint32_t", "uint64": "uint64_t",
    "float32": "float", "float64": "double",
    "bool": "_Bool", "boolean": "_Bool", "void": "void",
    "string": "const char *",
    "byte": "uint8_t",
}


def ctype(resolved: str) -> str:
    if resolved.endswith("*"):
        return ctype(resolved[:-1]) + " *"
    if resolved.startswith("struct "):
        return resolved
    if resolved in _CTYPE:
        return _CTYPE[resolved]
    raise UnsafeConstruct(f"no C type for IR type {resolved!r}")


class _Emitter:
    def __init__(self, fn: IRFunction):
        self.fn = fn
        self.return_type = getattr(fn, "return_type", "int32")
        self.uses_show = False
        self.uses_concat = False
        self.uses_byte = self.return_type == "byte"
        self.byte_vars: set[str] = set()

    def expr(self, e) -> str:
        if isinstance(e, IRInteger):
            return str(e.value)
        if isinstance(e, IRFloat):
            return repr(e.value)
        if isinstance(e, IRBoolean):
            return "1" if e.value else "0"
        if isinstance(e, IRList):
            return "{" + ", ".join(self.expr(item) for item in e.items) + "}"
        if isinstance(e, IRString):
            import json as _json
            return _json.dumps(e.value, ensure_ascii=False)
        if isinstance(e, IRMap):
            ctype_name = ctype(e.resolved_type)
            fields = ", ".join(
                f".{key} = {self.expr(value)}" for key, value in e.entries
            )
            return f"(({ctype_name}){{ {fields} }})"
        if isinstance(e, (REReference, IRReference)):
            return e.name
        if isinstance(e, RERaw):
            raise UnsafeConstruct(e.why)
        if isinstance(e, RECall):
            if e.name == "_ct_text_together":
                self.uses_concat = True
            return f"{e.name}({', '.join(self.expr(a) for a in e.args)})"
        if isinstance(e, REUnary):
            return f"({e.operator}{self.expr(e.operand)})"
        if isinstance(e, RECast):
            return f"(({ctype(e.resolved_type)})({self.expr(e.operand)}))"
        if isinstance(e, IRPropertyAccess):
            return f"(({self.expr(e.collection)}).{e.property_name})"
        if isinstance(e, REIndex):
            return f"({self.expr(e.collection)}[{self.expr(e.index)}])"
        if isinstance(e, RETernary):
            return (f"(({self.expr(e.condition)}) ? ({self.expr(e.then_expression)}) "
                    f": ({self.expr(e.otherwise_expression)}))")
        if isinstance(e, REZero):
            return "{0}"
        if isinstance(e, REAddressOf):
            return f"(&({self.expr(e.operand)}))"
        if isinstance(e, REDeref):
            return f"(*( {self.expr(e.pointer)} ))"
        if isinstance(e, (IRBinary, REBinary)):
            lt = getattr(e.left, "resolved_type", "")
            rt = getattr(e.right, "resolved_type", "")
            if lt == "string" or rt == "string":
                if e.operator == "==":
                    return f"(strcmp({self.expr(e.left)}, {self.expr(e.right)}) == 0)"
                raise UnsafeConstruct(
                    f"operator {e.operator!r} is not supported on strings in the C emitter")
            return f"({self.expr(e.left)} {e.operator} {self.expr(e.right)})"
        raise UnsafeConstruct(f"unknown expr {type(e).__name__}")

    def block(self, body: list, ind: int) -> list[str]:
        pad = "    " * ind
        out: list[str] = []
        for s in body:
            if isinstance(s, IRReturn):
                if s.expression is None:
                    out.append(f"{pad}return;")
                else:
                    value = self.expr(s.expression)
                    if self.return_type == "byte":
                        self.uses_byte = True
                        value = (f"_ct_byte_checked((int64_t)({value}), \"return\", "
                                 f"{s.span.line})")
                    out.append(f"{pad}return {value};")
            elif isinstance(s, IRCallStatement):
                out.append(f"{pad}{self.expr(s.expression)};")
            elif isinstance(s, IRShow):
                self.uses_show = True
                if s.destination is not None:
                    raise UnsafeConstruct("Show to a destination is not supported in the C emitter")
                t = getattr(s.expression, "resolved_type", "")
                if t in ("int64", "byte"):
                    out.append(f'{pad}printf("%lld\\n", (long long)({self.expr(s.expression)}));')
                elif t == "string":
                    out.append(f'{pad}printf("%s\\n", {self.expr(s.expression)});')
                elif t in ("bool", "boolean"):
                    out.append(f'{pad}printf("%s\\n", ({self.expr(s.expression)}) ? "True" : "False");')
                else:
                    raise UnsafeConstruct(f"Show of type {t!r} is not supported in the C emitter")
            elif isinstance(s, REAssign):
                t = s.type.resolved_type if s.type is not None else ""
                is_byte = t == "byte" or s.name in self.byte_vars
                if is_byte:
                    self.uses_byte = True
                    self.byte_vars.add(s.name)
                    value = (f"_ct_byte_checked((int64_t)({self.expr(s.value)}), "
                             f"\"{s.name}\", {s.span.line})")
                    if s.declared:
                        out.append(f"{pad}uint8_t {s.name} = {value};")
                    else:
                        out.append(f"{pad}{s.name} = {value};")
                elif s.declared and s.type is not None:
                    t = s.type.resolved_type
                    if "[" in t:
                        base, rest = t.split("[", 1)
                        n = rest.rstrip("]")
                        out.append(f"{pad}{ctype(base)} {s.name}[{n}] = {self.expr(s.value)};")
                    else:
                        out.append(f"{pad}{ctype(t)} {s.name} = {self.expr(s.value)};")
                else:
                    out.append(f"{pad}{s.name} = {self.expr(s.value)};")
            elif isinstance(s, IRIf):
                out.append(f"{pad}if ({self.expr(s.condition)}) {{")
                out += self.block(s.then_body, ind + 1)
                out.append(f"{pad}}}")
                if s.otherwise_body:
                    out.append(f"{pad}else {{")
                    out += self.block(s.otherwise_body, ind + 1)
                    out.append(f"{pad}}}")
            elif isinstance(s, REWhile):
                out.append(f"{pad}while ({self.expr(s.condition)}) {{")
                out += self.block(s.body, ind + 1)
                out.append(f"{pad}}}")
            elif isinstance(s, REBreak):
                out.append(f"{pad}break;")
            elif isinstance(s, REContinue):
                out.append(f"{pad}continue;")
            elif isinstance(s, REFieldAssign):
                out.append(f"{pad}{self.expr(s.collection)}.{s.field} = {self.expr(s.value)};")
            elif isinstance(s, REIndexAssign):
                out.append(f"{pad}{self.expr(s.collection)}[{self.expr(s.index)}] = "
                           f"{self.expr(s.value)};")
            elif isinstance(s, REPointerAssign):
                out.append(f"{pad}*({self.expr(s.pointer)}) = {self.expr(s.value)};")
            elif isinstance(s, REDoWhile):
                out.append(f"{pad}do {{")
                out += self.block(s.body, ind + 1)
                out.append(f"{pad}}} while ({self.expr(s.condition)});")
            else:
                raise UnsafeConstruct(f"unknown stmt {type(s).__name__}")
        return out

    def struct_defs(self) -> list[str]:
        out: list[str] = []
        for sname, fields in getattr(self.fn, "structs", ()):
            out.append(f"struct {sname} {{")
            for f, t in fields:
                out.append(f"    {ctype(t)} {f};")
            out.append("};")
            out.append("")
        return out

    def emit(self) -> str:
        byte_params = [p for p in self.fn.parameters if p.type_name == "byte"]
        if byte_params:
            self.uses_byte = True
        self.byte_vars = {p.name for p in byte_params}
        params = ", ".join(
            f"int64_t {p.name}__ct_raw" if p.type_name == "byte"
            else f"{ctype(p.type_name)} {p.name}"
            for p in self.fn.parameters
        )
        head = f"{ctype(self.return_type)} {self.fn.symbol_name}({params}) {{"
        prologue = [
            f"    uint8_t {p.name} = _ct_byte_checked({p.name}__ct_raw, \"{p.name}\", "
            f"{p.span.line});"
            for p in byte_params
        ]
        body = self.block(self.fn.body, 1)
        includes = ["#include <stdint.h>", "#include <string.h>"]
        if self.uses_show or self.uses_byte:
            includes.append("#include <stdio.h>")
        if self.uses_byte or self.uses_concat:
            includes.append("#include <stdlib.h>")
        helper = []
        if self.uses_concat:
            helper = [
                "static char *_ct_text_together(const char *a, const char *b) {",
                "    size_t la = strlen(a), lb = strlen(b);",
                "    char *out = malloc(la + lb + 1);",
                "    if (!out) abort();",
                "    memcpy(out, a, la);",
                "    memcpy(out + la, b, lb + 1);",
                "    return out;",
                "}",
                "",
            ]
        if self.uses_byte:
            helper = [
                "static uint8_t _ct_byte_checked(int64_t value, const char *name, int line) {",
                "    if (value < 0 || value > 255) {",
                '        fprintf(stderr, "ClearText runtime error at line %d: `%s` value %lld is not a byte (0..255)\\n", line, name, (long long)value);',
                "        abort();",
                "    }",
                "    return (uint8_t)value;",
                "}",
                "",
            ]
        return "\n".join(includes + [""] + helper + self.struct_defs()
                         + [head] + prologue + body + ["}", ""])


def emit(fn: IRFunction) -> str:
    return _Emitter(fn).emit()
