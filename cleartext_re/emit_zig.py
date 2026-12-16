"""Zig emitter — declared, not implemented.

The mapping is written down here because it is the design decision, and the second backend
in the principal's order (python > zig > c). Zig is picked for the readable reimplementation
because widths are explicit and overflow is a decision:

    int32   -> i32        unsigned int32 -> u32
    a + b   -> a +% b      (wrapping, matching C's two's-complement overflow)
    a * b   -> a *% b
    i32(x)  -> @intCast(x) / @truncate(x)  chosen by the IR's cast kind, never guessed
    struct  -> extern struct                (layout must match the original ABI)
    call    -> direct call; extern fn for anything outside the translation unit

Until that exists, asking for it raises rather than emitting something approximate.
"""
from __future__ import annotations

from .ir import REFunction as Function


def emit(fn: Function) -> str:
    raise NotImplementedError(
        "zig emitter not yet implemented: the IR is stable enough for python, and the "
        "wrapping/cast mapping above is the first thing to write next."
    )
