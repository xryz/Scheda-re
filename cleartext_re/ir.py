"""Minimal ClearText-shaped IR for reverse-engineered functions.

Deliberately tiny: enough to carry a C subset through to an emitter. Two rules that come
from the RE problem rather than from language design:

  * every integer carries its width, because a reimplementation that widens an `int32`
    to Python's arbitrary precision is not the same program;
  * anything the target language cannot express is a `Raw` node, never a silent coercion —
    an emitter either emits an unsafe construct for it or refuses.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Type:
    name: str          # int8..int64, uint8..uint64, float32, float64, bool, void
    bits: int = 0      # 0 for void/bool

    @property
    def signed(self) -> bool:
        return self.name.startswith("int") or self.name in ("int",)


@dataclass
class Expr:
    pass


@dataclass
class Const(Expr):
    value: int | float
    type: Type


@dataclass
class Var(Expr):
    name: str
    type: Type | None = None


@dataclass
class BinOp(Expr):
    op: str            # + - * / % & | ^ << >> == != < <= > >=
    left: Expr
    right: Expr


@dataclass
class UnOp(Expr):
    op: str            # - ~ !
    operand: Expr


@dataclass
class Call(Expr):
    name: str
    args: list[Expr] = field(default_factory=list)


@dataclass
class Raw(Expr):
    """A construct the front-end cannot lift faithfully (type punning, inline asm, …).

    An emitter must either emit its target's unsafe form or raise UnsafeConstruct;
    it must never approximate this.
    """
    why: str
    text: str = ""


@dataclass
class Stmt:
    pass


@dataclass
class Return(Stmt):
    value: Expr | None


@dataclass
class Assign(Stmt):
    name: str
    value: Expr
    type: Type | None = None


@dataclass
class If(Stmt):
    cond: Expr
    then: list[Stmt] = field(default_factory=list)
    otherwise: list[Stmt] = field(default_factory=list)


@dataclass
class While(Stmt):
    cond: Expr
    body: list[Stmt] = field(default_factory=list)


@dataclass
class Function:
    name: str
    params: list[tuple[str, Type]]
    ret: Type
    body: list[Stmt] = field(default_factory=list)


class UnsafeConstruct(Exception):
    """Raised by an emitter that will not approximate a Raw node."""


# C spelling → portable width. Only the widths needed by the slice; extend as the front-end grows.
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
