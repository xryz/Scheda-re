"""C emitter — declared, not implemented.

Third in the order, and the one that matters for *verification*: a decompiler already speaks
C, so a C emitter gives a recompile-and-diff harness against the original function (compile
both, run the same inputs, compare return/calls/memory — the zword replay pattern).

Nothing here yet; the IR's Raw nodes are the reason this emitter will be the strictest:
a construct the front-end could not lift must become a diagnostic, not a cast.
"""
from __future__ import annotations

from .ir import REFunction as Function


def emit(fn: Function) -> str:
    raise NotImplementedError("c emitter not yet implemented — the verification backend")
