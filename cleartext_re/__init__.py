"""ClearText-RE: lift a decompiled function to the core's IR envelope, extended for RE,
and emit a reimplementation."""
from __future__ import annotations

from .ir import REFunction, Type, UnsafeConstruct, serialize_function
from .from_c import parse_function, ParseError
from .from_python import parse_python_function, ParseError as PyParseError
from .from_ct import parse_ct_function

# `Function` kept as the short name for the lifted function node (REFunction ⊂ IRFunction).
Function = REFunction

__all__ = [
    "Function", "REFunction", "Type", "UnsafeConstruct", "parse_function", "ParseError", "parse_python_function", "PyParseError", "parse_ct_function",
    "emit", "serialize_function",
]

_EMITTERS = {}


def emit(fn: Function, target: str) -> str:
    if target == "python":
        from . import emit_python
        return emit_python.emit(fn)
    if target == "zig":
        from . import emit_zig
        return emit_zig.emit(fn)
    if target == "c":
        from . import emit_c
        return emit_c.emit(fn)
    if target == "ct":
        from . import emit_ct
        return emit_ct.emit(fn)
    raise ValueError(f"unknown target {target!r} (ct, python, zig, c)")
