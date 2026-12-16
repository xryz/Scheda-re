# ClearText-RE

An extension of ClearText for **reverse engineering**: take a decompiled function (C today,
other front-ends later), lift it to a ClearText-shaped IR, and emit a working reimplementation
in a target language.

## Why this is an extension, not a feature

The ClearText roadmap puts *reverse transpilation* out of scope for the core path — the Standard
syntax stays stable, and 1.0 is gated on contributor feedback rather than feature volume. ClearText-RE
is therefore a separate project that reuses the core's IR and type machinery, adds the RE front-end,
and keeps the backends behind one interface.

## Backend order (principal, 2026-12-16): Python → Zig → C

- **Python** first: the fastest path to a runnable artefact, and the one that proves the IR and the
  front-end without also solving codegen.
- **Zig** second: explicit integer widths, `@intCast`/`@truncate`, `extern struct` layout, C ABI,
  `@cImport` FFI — the closest "C without the footguns" for a reimplementation you intend to keep.
- **C** third, and the one that matters for *verification*: every decompiler emits C, so a C emitter
  gives a recompile-and-diff harness against the original (the zword replay pattern).

## What the first slice is

A vertical slice, tiny on purpose: parse a three-line C function into IR, emit Python, execute it,
and check the answer. If that path works end to end, the IR is real enough to grow.

```
python3 -m cleartext_re.cli from-c examples/add.c --emit python
python3 -m unittest discover -s tests -v
```

## The constraint that decides the design

Decompiled code contains things a high-level language refuses to say: type punning, unaligned reads,
wrapping signed overflow, specific calling conventions. A compiler that silently normalises those
changes behaviour and produces a "working" reimplementation that is wrong. So the IR has to carry an
explicit **raw** escape — either the emitter emits an unsafe construct (`@intCast`, `unsafe`, C) or it
**refuses** the site with a diagnostic. Never guess.

## Status

Skeleton + one vertical slice (C subset → IR → Python). Zig and C emitters are declared and raise
`NotImplementedError` with the intended mapping noted; no binary front-end yet.
