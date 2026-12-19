"""ClearText-RE IR — the ClearText core IR envelope, extended for reverse engineering.

Rebased 2026-12-16 on the core's own IR: `cleartext.ir` @ 96c7136.

Reused from the core (imported, not redefined):
  * `IRNode` — every node carries `span: SourceSpan` and `node_id: str`;
  * `SourceSpan` — the same span type the core's errors and formatter render;
  * node kinds and field shapes where the core's meaning is exact:
    `IRFunction`, `IRParameter`, `IRReturn`, `IRIf`, `IRInteger`, `IRFloat`, `IRBoolean`,
    `IRReference`, `IRBinary` (only for operators whose meaning is the same);
  * the serialization envelope `{"kind", "node_id", "span": {line, column, length}}`
    (core `cleartext.ir.serialize_program`).

Three things the core IR cannot carry, and which therefore are RE **extension nodes** in the
same envelope — never coerced into a core node that would change the program:

  1. **Widths.** The core's `integer` does not wrap; a reimplementation that widens an
     `int32` to Python's arbitrary precision is a different program. Widths travel as
     `resolved_type` strings outside the core's vocabulary (`int32`, `uint32`, `float32` …)
     — the core's own `"integer"` is never used for a width-bearing integer.
  2. **C operators whose meaning differs from the core's.** `cleartext.typesys` defines `/`
     as float division; C `/` on integers truncates toward zero. `%` is C's remainder.
     Bitwise/shift/logical/comparison operators are outside the core's `IRBinary` literal.
     Those become `REBinary` / `REUnary` (same fields, its own kind).
  3. **`Raw`** — a construct the front-end cannot lift faithfully (type punning, inline asm,
     unaligned read). An emitter must emit the target's unsafe form or raise
     `UnsafeConstruct`; it must never approximate.
  4. **`While`** — the core loops are `Repeat` over an iterable; a condition-driven C loop is
     a different construct.
  5. **`REAssign`** — a C declaration carries the variable's declared type (a narrowing or
     unsigned store is a truncation); the core's `IRAssign` infers its type instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ._core import IRNode, SourceSpan
from cleartext.ir import (  # noqa: E402  (path bootstrap happens in ._core)
    IRBinary,
    IRBoolean,
    IRFloat,
    IRFunction,
    IRIf,
    IRInteger,
    IRList,
    IRMap,
    IRParameter,
    IRPropertyAccess,
    IRString,
    IRPropertyAccess,
    IRReference,
    IRCallStatement,
    IRReturn,
    IRShow,
)


class UnsafeConstruct(Exception):
    """Raised by an emitter that will not approximate a Raw node."""


UNKNOWN_SPAN = SourceSpan(line=0, column=0, length=0)


# --------------------------------------------------------------------------- types


@dataclass(frozen=True)
class Type:
    """An RE type: an integer carries width and signedness; `bits == 0` is void.

    `resolved_type` is the string an IR node carries. Core names are used only where the
    core's type is exact (`boolean`); integers never map to the core's `integer`, which is
    unbounded.
    """

    name: str          # int8..int64, uint8..uint64, float32, float64, bool, void
    bits: int = 0      # 0 for void

    @property
    def signed(self) -> bool:
        return self.name.startswith("int")

    @property
    def is_float(self) -> bool:
        return self.name.startswith("float")

    @property
    def resolved_type(self) -> str:
        if self.name == "bool":
            return "boolean"
        return self.name


_TYPES = {
    "void": Type("void", 0),
    "bool": Type("bool", 1),
    "int8": Type("int8", 8), "uint8": Type("uint8", 8),
    "int16": Type("int16", 16), "uint16": Type("uint16", 16),
    "int32": Type("int32", 32), "uint32": Type("uint32", 32),
    "int64": Type("int64", 64), "uint64": Type("uint64", 64),
    "float32": Type("float32", 32), "float64": Type("float64", 64),
    "boolean": Type("bool", 1),
}


def type_from_resolved(resolved: str) -> Type | None:
    """Inverse of `Type.resolved_type`; None for the core's unbounded names."""
    return _TYPES.get(resolved)


# --------------------------------------------------------------- extension nodes


@dataclass(frozen=True)
class REFunction(IRFunction):
    """Core `IRFunction` plus the declared return type.

    The core leaves a function's return type to its type checker; a lifted C function has
    one written in the source, and a return stores through it (a `uint8` return truncates),
    so it has to travel on the node.
    """

    return_type: str = "unknown"
    structs: tuple = ()      # ((name, ((field, resolved_type), ...)), ...)


@dataclass(frozen=True)
class REAssign(IRNode):
    """A C assignment with the variable's declared type kept (truncation is explicit).

    `declared` distinguishes a declaration (`int x = …;`) from a later store (`x = …;`)
    — a C emitter must only declare on the first; a Python emitter needs the type on both.
    """

    name: str
    value: "REExpression"
    type: Type | None = None
    declared: bool = False


@dataclass(frozen=True)
class REWhile(IRNode):
    condition: "REExpression"
    body: list["REStatement"] = field(default_factory=list)


@dataclass(frozen=True)
class REBreak(IRNode):
    """C `break;` inside a while loop or a switch case (no value, no label)."""


@dataclass(frozen=True)
class REContinue(IRNode):
    """C `continue;` inside a plain while loop (never in a lowered `for` or `do/while`)."""


@dataclass(frozen=True)
class REFieldAssign(IRNode):
    """C `s.f = value;` — a store into a struct field of a local struct value."""

    collection: "REExpression"
    field: str
    value: "REExpression"
    type: Type | None = None


@dataclass(frozen=True)
class REIndex(IRNode):
    """C `a[i]` — element read from a constant-size local array."""

    collection: "REExpression"
    index: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class REIndexAssign(IRNode):
    """C `a[i] = value;` — element store into a constant-size local array."""

    collection: "REExpression"
    index: "REExpression"
    value: "REExpression"
    type: Type | None = None


@dataclass(frozen=True)
class REAddressOf(IRNode):
    """C `&x` — address of a local scalar variable."""

    operand: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class REDeref(IRNode):
    """C `*p` — read the scalar through a pointer to a local variable."""

    pointer: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class REPointerAssign(IRNode):
    """C `*p = value;` — store through a pointer to a local variable."""

    pointer: "REExpression"
    value: "REExpression"
    type: Type | None = None


@dataclass(frozen=True)
class REZero(IRNode):
    """The zero value of a type (C `struct P p;` — no explicit initialiser in the source)."""

    resolved_type: str


@dataclass(frozen=True)
class REBinary(IRNode):
    """C operator the core `IRBinary` does not enumerate or defines differently."""

    left: "REExpression"
    operator: str      # / % & | ^ << >> != <= >= && ||
    right: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class RETernary(IRNode):
    """C `cond ? a : b` — both branches are evaluated lazily in every target."""

    condition: "REExpression"
    then_expression: "REExpression"
    otherwise_expression: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class REDoWhile(IRNode):
    """C `do { body } while (cond);` — body runs at least once."""

    condition: "REExpression"
    body: list["REStatement"] = field(default_factory=list)


@dataclass(frozen=True)
class RERaw(IRNode):
    """A construct the front-end cannot lift faithfully.

    An emitter must either emit its target's unsafe form or raise `UnsafeConstruct`.
    """

    why: str
    text: str = ""
    resolved_type: str = "unknown"


@dataclass(frozen=True)
class REReference(IRNode):
    """A variable reference with the width-bearing type attached (core `IRReference`
    carries only a resolved-type string in the core vocabulary)."""

    name: str
    resolved_type: str


@dataclass(frozen=True)
class RECall(IRNode):
    """A call to a C function with no ClearText library target to resolve."""

    name: str
    args: list["REExpression"] = field(default_factory=list)
    resolved_type: str = "unknown"


@dataclass(frozen=True)
class REUnary(IRNode):
    operator: str      # - ~ !
    operand: "REExpression"
    resolved_type: str


@dataclass(frozen=True)
class RECast(IRNode):
    """C `(type)expr` value conversion (truncation, sign change, int<->float).

    The target width is carried in resolved_type; the operand keeps its own type so an
    emitter can see both sides of the conversion and never silently reinterpret.
    """

    operand: "REExpression"
    resolved_type: str


REStatement = (
    REAssign
    | IRReturn
    | IRIf
    | REWhile
    | REBreak
    | REFieldAssign
    | REIndexAssign
    | REPointerAssign
    | REDoWhile
    | REContinue
    | IRFunction
)
REExpression = (
    IRInteger
    | IRFloat
    | IRBoolean
    | REReference
    | IRReference
    | IRBinary
    | REBinary
    | REUnary
    | RECast
    | RECall
    | RERaw
    | REZero
    | REIndex
    | RETernary
    | REAddressOf
    | REDeref
)


# ----------------------------------------------------------------- C type table

C_TYPES = {
    "void": Type("void", 0),
    "bool": Type("bool", 1),
    "_Bool": Type("bool", 1),
    "char": Type("int8", 8),
    "signed char": Type("int8", 8),
    "unsigned char": Type("uint8", 8),
    "short": Type("int16", 16),
    "unsigned short": Type("uint16", 16),
    "int": Type("int32", 32),
    "unsigned int": Type("uint32", 32),
    "unsigned": Type("uint32", 32),
    "long": Type("int64", 64),
    "unsigned long": Type("uint64", 64),
    "long long": Type("int64", 64),
    "unsigned long long": Type("uint64", 64),
    "float": Type("float32", 32),
    "double": Type("float64", 64),
    "size_t": Type("uint64", 64),
    "int64_t": Type("int64", 64),
    "uint64_t": Type("uint64", 64),
    "int32_t": Type("int32", 32),
    "uint32_t": Type("uint32", 32),
    "int16_t": Type("int16", 16),
    "uint16_t": Type("uint16", 16),
    "int8_t": Type("int8", 8),
    "uint8_t": Type("uint8", 8),
}

# Operators whose meaning in the core IR is the same as in C, with widths carried on
# resolved_type. Everything else with two operands goes to REBinary.
CORE_BINARY_OPS = {"+", "-", "*", "==", "<", ">"}


# ------------------------------------------------------------- node-id numbering


def _kind(node: IRNode) -> str:
    return type(node).__name__


def assign_node_ids(node):
    """Fill empty `node_id`s in the core's scheme: ir:<kind>:<line>:<col>:<len>:<n>.

    Returns a new tree; already-set ids are preserved. Deterministic for a given tree.
    """
    from dataclasses import replace

    counter = {"n": 0}

    def go(value):
        if isinstance(value, list):
            return [go(item) for item in value]
        if isinstance(value, tuple):
            return tuple(go(item) for item in value)
        if not isinstance(value, IRNode):
            return value
        fields = {}
        for f in value.__dataclass_fields__:
            if f in ("span", "node_id"):
                continue
            fields[f] = go(getattr(value, f))
        span = value.span
        if value.node_id:
            nid = value.node_id
        else:
            counter["n"] += 1
            nid = f"ir:{_kind(value)}:{span.line}:{span.column}:{span.length}:{counter['n']}"
        return replace(value, node_id=nid, **fields)

    return go(node)


# ---------------------------------------------------------------- serialization


def _span_payload(span: SourceSpan) -> dict:
    return {"line": span.line, "column": span.column, "length": span.length}


def _base(node: IRNode, kind: str) -> dict:
    return {"kind": kind, "node_id": node.node_id, "span": _span_payload(node.span)}


def serialize_function(fn: IRFunction) -> dict:
    """Serialize to the core's IR dict shape (`cleartext.ir.serialize_program`)."""
    payload = _base(fn, "function")
    payload["source_name"] = fn.source_name
    payload["symbol_name"] = fn.symbol_name
    payload["function_id"] = fn.function_id
    if isinstance(fn, REFunction):
        payload["return_type"] = fn.return_type
    if getattr(fn, "structs", ()):
        payload["structs"] = [
            {"name": sn, "fields": [{"name": f, "type": t} for f, t in fl]}
            for sn, fl in fn.structs
        ]
    payload["parameters"] = [
        {
            **_base(p, "parameter"),
            "name": p.name,
            "type_name": p.type_name,
        }
        for p in fn.parameters
    ]
    payload["body"] = [_serialize_statement(s) for s in fn.body]
    return payload


def _serialize_statement(node) -> dict:
    if isinstance(node, REAssign):
        payload = _base(node, "re_assign")
        payload["name"] = node.name
        payload["expression"] = _serialize_expression(node.value)
        if node.type is not None:
            payload["type"] = node.type.resolved_type
        if node.declared:
            payload["declared"] = True
        return payload
    if isinstance(node, IRReturn):
        payload = _base(node, "return")
        payload["expression"] = _serialize_expression(node.expression)
        return payload
    if isinstance(node, IRIf):
        payload = _base(node, "if")
        payload["condition"] = _serialize_expression(node.condition)
        payload["then_body"] = [_serialize_statement(s) for s in node.then_body]
        payload["otherwise_body"] = [_serialize_statement(s) for s in node.otherwise_body]
        return payload
    if isinstance(node, REWhile):
        payload = _base(node, "re_while")
        payload["condition"] = _serialize_expression(node.condition)
        payload["body"] = [_serialize_statement(s) for s in node.body]
        return payload
    if isinstance(node, REBreak):
        return _base(node, "re_break")
    if isinstance(node, REContinue):
        return _base(node, "re_continue")
    if isinstance(node, REPointerAssign):
        payload = _base(node, "re_pointer_assign")
        payload["pointer"] = _serialize_expression(node.pointer)
        payload["expression"] = _serialize_expression(node.value)
        if node.type is not None:
            payload["type"] = node.type.resolved_type
        return payload
    if isinstance(node, REDoWhile):
        payload = _base(node, "re_do_while")
        payload["condition"] = _serialize_expression(node.condition)
        payload["body"] = [_serialize_statement(s) for s in node.body]
        return payload
    if isinstance(node, REIndexAssign):
        payload = _base(node, "re_index_assign")
        payload["collection"] = _serialize_expression(node.collection)
        payload["index"] = _serialize_expression(node.index)
        payload["expression"] = _serialize_expression(node.value)
        if node.type is not None:
            payload["type"] = node.type.resolved_type
        return payload
    if isinstance(node, REFieldAssign):
        payload = _base(node, "re_field_assign")
        payload["collection"] = _serialize_expression(node.collection)
        payload["field"] = node.field
        payload["expression"] = _serialize_expression(node.value)
        if node.type is not None:
            payload["type"] = node.type.resolved_type
        return payload
    if isinstance(node, IRFunction):
        return serialize_function(node)
    raise AssertionError(f"Unhandled IR statement: {node!r}")


def _serialize_expression(node) -> dict:
    if isinstance(node, IRInteger):
        return {**_base(node, "integer"), "value": node.value,
                "resolved_type": node.resolved_type}
    if isinstance(node, IRFloat):
        return {**_base(node, "float"), "value": node.value,
                "resolved_type": node.resolved_type}
    if isinstance(node, IRBoolean):
        return {**_base(node, "boolean"), "value": node.value,
                "resolved_type": node.resolved_type}
    if isinstance(node, REReference):
        return {**_base(node, "reference"), "name": node.name,
                "resolved_type": node.resolved_type}
    if isinstance(node, IRReference):
        return {**_base(node, "reference"), "name": node.name,
                "resolved_type": node.resolved_type}
    if isinstance(node, IRBinary):
        return {**_base(node, "binary"), "operator": node.operator,
                "resolved_type": node.resolved_type,
                "left": _serialize_expression(node.left),
                "right": _serialize_expression(node.right)}
    if isinstance(node, REBinary):
        return {**_base(node, "re_binary"), "operator": node.operator,
                "resolved_type": node.resolved_type,
                "left": _serialize_expression(node.left),
                "right": _serialize_expression(node.right)}
    if isinstance(node, REUnary):
        return {**_base(node, "re_unary"), "operator": node.operator,
                "resolved_type": node.resolved_type,
                "operand": _serialize_expression(node.operand)}
    if isinstance(node, RECast):
        return {**_base(node, "re_cast"), "resolved_type": node.resolved_type,
                "operand": _serialize_expression(node.operand)}
    if isinstance(node, RECall):
        return {**_base(node, "re_call"), "name": node.name,
                "resolved_type": node.resolved_type,
                "arguments": [_serialize_expression(a) for a in node.args]}
    if isinstance(node, RERaw):
        return {**_base(node, "raw"), "why": node.why, "text": node.text,
                "resolved_type": node.resolved_type}
    if isinstance(node, REZero):
        return {**_base(node, "re_zero"), "resolved_type": node.resolved_type}
    if isinstance(node, REAddressOf):
        return {**_base(node, "re_address_of"), "resolved_type": node.resolved_type,
                "operand": _serialize_expression(node.operand)}
    if isinstance(node, REDeref):
        return {**_base(node, "re_deref"), "resolved_type": node.resolved_type,
                "pointer": _serialize_expression(node.pointer)}
    if isinstance(node, RETernary):
        return {**_base(node, "re_ternary"), "resolved_type": node.resolved_type,
                "condition": _serialize_expression(node.condition),
                "then_expression": _serialize_expression(node.then_expression),
                "otherwise_expression": _serialize_expression(node.otherwise_expression)}
    if isinstance(node, REIndex):
        return {**_base(node, "re_index"), "resolved_type": node.resolved_type,
                "collection": _serialize_expression(node.collection),
                "index": _serialize_expression(node.index)}
    raise AssertionError(f"Unhandled IR expression: {node!r}")


__all__ = [
    "C_TYPES", "CORE_BINARY_OPS", "RECall", "RECast", "REAssign", "REBinary", "RERaw",
    "REReference", "REFunction", "REBreak", "REFieldAssign", "REIndex", "REIndexAssign",
    "RETernary", "REDoWhile", "REContinue", "REAddressOf", "REDeref", "REPointerAssign",
    "REZero",
    "REStatement",
    "REExpression", "REUnary", "REWhile", "Type",
    "UNKNOWN_SPAN", "UnsafeConstruct", "assign_node_ids", "serialize_function",
    "type_from_resolved",
    "IRBinary", "IRBoolean", "IRFloat", "IRFunction", "IRIf", "IRInteger",
    "IRNode", "IRParameter", "IRPropertyAccess", "IRReference", "IRReturn", "SourceSpan",
]
