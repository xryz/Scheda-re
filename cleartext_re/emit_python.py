"""Emit a clear-text-shaped Python function from the IR.

Widths are carried, not discarded: arithmetic on a 32-bit int is masked to 32 bits and
signed values are re-interpreted, because a reimplementation that lets Python widen to
arbitrary precision is a different program from the one being reverse-engineered.
"""
from __future__ import annotations

from .ir import Assign, BinOp, Call, Const, Function, If, Raw, Return, Stmt, UnsafeConstruct, UnOp, Var, While


def _mask(ty) -> str | None:
    if ty is None or ty.bits == 0 or ty.name.startswith("float"):
        return None
    if ty.signed:
        return f"(-{2 ** (ty.bits - 1)} <= {{v}} < {2 ** (ty.bits - 1)})"
    return f"(0 <= {{v}} < {2 ** ty.bits})"


def _wrap(expr: str, ty) -> str:
    if ty is None or ty.bits == 0 or ty.name.startswith("float"):
        return expr
    if ty.signed:
        half = 2 ** (ty.bits - 1)
        return f"((({expr}) + {half}) % {2 ** ty.bits} - {half})"
    return f"(({expr}) % {2 ** ty.bits})"


def expr(e, types) -> str:
    if isinstance(e, Const):
        return repr(e.value)
    if isinstance(e, Var):
        return e.name
    if isinstance(e, BinOp):
        op = {"&&": "and", "||": "or"}.get(e.op, e.op)
        return f"({expr(e.left, types)} {op} {expr(e.right, types)})"
    if isinstance(e, UnOp):
        return f"({e.op}{expr(e.operand, types)})"
    if isinstance(e, Call):
        return f"{e.name}({', '.join(expr(a, types) for a in e.args)})"
    if isinstance(e, Raw):
        raise UnsafeConstruct(e.why)
    raise UnsafeConstruct(f"unknown expr {type(e).__name__}")


def _stmts(body: list[Stmt], types, ind: int, ret=None) -> list[str]:
    pad = "    " * ind
    out: list[str] = []
    for s in body:
        if isinstance(s, Return):
            out.append(f"{pad}return {_wrap(expr(s.value, types), ret) if s.value is not None else 'None'}")
        elif isinstance(s, Assign):
            ty = s.type or types.get(s.name)
            out.append(f"{pad}{s.name} = {_wrap(expr(s.value, types), ty)}")
            types[s.name] = ty
        elif isinstance(s, If):
            out.append(f"{pad}if {expr(s.cond, types)}:")
            out += _stmts(s.then, types, ind + 1, ret) or [f"{pad}    pass"]
            if s.otherwise:
                out.append(f"{pad}else:")
                out += _stmts(s.otherwise, types, ind + 1, ret)
        elif isinstance(s, While):
            out.append(f"{pad}while {expr(s.cond, types)}:")
            out += _stmts(s.body, types, ind + 1, ret) or [f"{pad}    pass"]
        else:
            raise UnsafeConstruct(f"unknown stmt {type(s).__name__}")
    return out


def emit(fn: Function) -> str:
    types = {name: ty for name, ty in fn.params}
    args = ", ".join(name for name, _ in fn.params)
    lines = [f"def {fn.name}({args}):"]
    lines += _stmts(fn.body, types, 1, fn.ret) or ["    pass"]
    return "\n".join(lines) + "\n"
