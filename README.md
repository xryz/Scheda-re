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

All three backends implemented: Python (`emit_python.py`), Zig (`emit_zig.py`), C (`emit_c.py`),
each width-faithful and refusing `RERaw`. Differential verification exists for two of them:
C via `gcc` (`diff_harness.py`) and Zig via `zig 0.14.1` at `/opt/zig/zig` (`diff_harness_zig.py`).

**S3 (Zig) + S2 front-end growth — 2026-12-17.** Zig emitter uses `+% -% *%`, `@divTrunc`,
`@rem`, `@truncate/@intCast/@bitCast/@floatFromInt`, `@intFromBool` at C-int sites, `var`/`const`
chosen from a body scan and mutated parameters copied to locals. Front-end now parses casts
`(T)x`, compound assignments (`+= ^= <<= …`), `++`/`--` (statement position), `for`
(lowered to init + while with the step appended), `switch` (lowered to an if/else chain:
variable or literal discriminant, `break`/`return`-terminated cases, fallthrough refused) and
`break;` (`REBreak`), `struct` definitions with scalar fields — field read (`IRPropertyAccess`),
field store (`REFieldAssign`), zero-initialised locals (`REZero`), definitions emitted by all
three backends; constant-size local arrays with index read/write (`REIndex`, `REIndexAssign`), ternary
(`RETernary`), `do/while` (`REDoWhile`), positional braced initialiser lists for structs and
arrays (lowered to zero-init + per-field/index stores). Not lifted yet: pointers (refused with
a diagnostic), designated initialisers, struct params/returns. `REAssign` gained `declared` so a C emitter
declares only on the first store. Differential results: 11 examples, 0 mismatches on both
harnesses (60/60 add/div/mod/bits/logic/compound, 19/19 ifelse, 15/15 cast/wrapu, 18-19 fact/forloop
with one timeout-skip; div/mod by zero: C SIGFPE, Zig panic — both abort, counted equal).
43 tests green.

**S5 first slice — decompiler front-end (2026-12-17).** `from_decompiler.py` normalises
Ghidra-style output (comments, WARNING lines, calling-convention qualifiers, width aliases:
`undefined4 -> uint32_t`, `uint -> uint32_t`, `ulong -> uint64_t`, `byte -> uint8_t`, …) and
hands it to the C front-end. `python3 -m cleartext_re.cli from-decompiled examples/ghidra_sample.c
--emit python`. Two samples (`ghidra_sample.c`, `ghidra_alias.c`) pass the C and Zig differential
harnesses against their normalised C; pointers in decompiler output are still refused.
**Pointer slice (2026-12-17).** Pointers to scalars lift: `int *p; p = &x; *p = v; y = *p;` and
pointer parameters `void bump(int *p)`, including `&param` (`REAddressOf`, `REDeref`,
`REPointerAssign`). C emits native `&x`/`*p`; Zig emits `&x` and `p.*` with a scan that makes
address-taken locals/params `var`; Python boxes address-taken locals (and pointer-typed params)
in a `_Cell` object. Harness drivers pass pointer params by pointing at a temp and print the
temp after the call. `continue;` lifts in plain `while` loops (`REContinue`) and is refused inside the lowered
`for` (the step would be skipped) and `do/while`. Null-pointer tests lift too: `p == 0` / `p != 0` and same-typed pointer equality; assignment of
literal `0` to a pointer is null. Zig models pointers as optional `?*T` (`null`, `p.?.*`) so
null comparison is native there. Still refused: pointer-to-pointer, pointer casts, pointer
arithmetic. 53 tests green.

**C emitter (S4) — done 2026-12-16.** `emit_c.py` emits fixed-width C types (`int32_t` …) and
`diff_harness.py` compiles the original and the re-emission with `gcc -O0 -fwrapv`, runs the same
inputs for both and compares stdout + exit code. Original is the oracle:

```
python3 diff_harness.py examples/add.c examples/div.c examples/mod.c examples/wrapu.c \
    examples/bits.c examples/logic.c examples/ifelse.c
# 60/60 equal each on add, div, mod, bits, logic; 15/15 wrapu; 19/19 ifelse (harness exit 0)
# fact.c: 10/19 equal, 0 mismatch, 9 timeout-skipped (large n loops forever)
```

21 tests green (`python3 -m unittest discover -s tests`), including the differential harness.

## Rebased on the ClearText core IR (2026-12-16)

The IR is no longer a lookalike: it is the core's `cleartext.ir` envelope, extended only where the
core cannot carry the construct faithfully. The core checkout is read from `$CLEARTEXT_CORE_SRC`
or `/opt/cleartext-core/src` (Forgejo `forgejo_admin/cleartext` @ `96c7136`), imported never edited.

- **Imported from the core**: `IRNode` (every node has `span` + `node_id`), `SourceSpan`,
  `IRFunction`, `IRParameter`, `IRReturn`, `IRIf`, `IRInteger`, `IRFloat`, `IRBoolean`,
  `IRReference`, `IRBinary` (only for operators whose meaning is the same), and the
  `{"kind","node_id","span"}` serialization envelope (`serialize_function`).
- **RE extension nodes** (`REAssign` declared width, `REWhile`, `REBinary`, `REUnary`, `RECall`,
  `REReference`, `RERaw`, `REFunction` declared return type): what the core IR has no node for —
  widths (core `integer` does not wrap), `% & | ^ << >> != <= >= && ||`, `While` (core loops are
  `Repeat` over an iterable), typed return stores, and `Raw`.
- **C semantics kept in the Python emitter**: integer `/` truncates toward zero, `%` keeps the
  dividend's sign, logical operators yield int 0/1, comparisons yield int 0/1, and every
  width-bearing operation wraps to its type.

```
python3 -m unittest discover -s tests -v     # 16 tests
python3 -m cleartext_re.cli from-c examples/fact.c --emit python
```


## Target language: ClearText (`.ct`) — 2026-12-17 re-scope

Principal correction: the extension's output target is **`.ct` source** (ClearText Standard
dialect), and the extension itself should be written in `.ct` as far as the dialect allows;
the goal is a central repository of reusable `.ct` solutions.

`emit_ct.py` (target `ct`, also `--emit ct`) emits ClearText from the IR where the dialect can
say the same thing, and refuses the rest with `UnsafeConstruct`:

- types: signed C integers -> `integer` (ClearText integers are unbounded — the original width is
  recorded in the provenance record, not expressible in `.ct`); `float64` -> `number`;
  `boolean`, `string`
- ops: `+ - *`, `/` only on floats (ClearText `/` is float division), `==` `>` `<` as
  `is equal to` / `is greater than` / `is less than`
- statements: `Set x to e.`, `return e.`, `If` / `Otherwise`; `If 1:` synthetic wrappers flattened
- ClearText requires a top-level `return`, so early returns inside `If` are lowered to a
  single-exit `Set result to ...` + `return result.`
- no parentheses in ClearText: precedence is comparison < `+ -` < `* /`, left-assoc; trees that
  need parentheses in C are hoisted into `Set tmp_N to ...` statements
- refused: unsigned types, `%`, bitwise, shifts, `&& || !`, `!= <= >=`, integer division, casts,
  arrays, structs, pointers, `while`/`for`/`do` (only Repeat-for-each exists), `break`/`continue`,
  ternary, integer conditions

Verification: `diff_harness_ct.py` compiles the emitted `.ct` with the **ClearText core compiler**
(`cleartext compile --stdout`) and compares the compiled Python against the gcc-built original on
small inputs (no int32 overflow — ClearText integer is unbounded):

```
python3 diff_harness_ct.py examples/add.c examples/ifelse.c
# add.c: 60/60 equal, 0 mismatch; ifelse.c: 12/12 equal, 0 mismatch
```

58 tests green (5 new in `tests/test_ct_emitter.py`).


## Core library extension + `.ct` port (2026-12-17)

- **Core library `reverse`** (`/opt/cleartext-core/src/cleartext/libraries/schemas/reverse.toml`,
  core `main` `53fb67b`/`546463d`): C integer semantics (`remainder`, `integer divide`),
  bitwise/shift ops, `wrap signed`/`wrap unsigned`, boolean/comparison helpers, text/list/map
  accessors — the primitives ClearText lacks. `using reverse.` in any `.ct`.
- **`.ct` port** (`ct_port/`): extension logic rewritten as ClearText modules, verified by
  `ct_port_harness.py` which compiles the `.ct` through the core compiler and diffs against the
  Python implementation. First module `ct_port/syntax.ct`: operator phrase/level tables,
  `ct_type`, `ct_name` — 63/63 equal.
- Dialect facts measured while porting: call arguments cannot contain operators (set a temp
  first); recursion works; `range numbers` yields `number`; library `unknown` parameter type
  accepts anything while `object` does not accept iterables.

```
python3 ct_port_harness.py ct_port/syntax.ct
```

## `.ct` port: expression parser (2026-12-17)

- `ct_port/expr.ct` — C expression parser in ClearText: precedence climbing (`c precedence` 1..10),
  unary `- ! ~`, parens, literals (int/hex/float), identifiers, calls; emits a type-annotated
  S-expression `(<type> bin <op> <left> <right>)` etc. so the resolved type of every node is in the
  text. 25/25 expressions equal to the Python `P` parser (`ct_port_harness.py` `check_expr`).
- Uses `reverse` `integer value`, `number value`, `map get`, record literals as nodes.
- Core commit `ba47630` (reverse: map put/has/get, error raise, integer/number value); RE `5fd33dc`.

## `.ct` port: type parser + signature (2026-12-17)

- `ct_port/types.ct` — C type parser and function-signature parser in ClearText: type word scanning,
  the C type table (`c type of key`), pointer suffix, parameter list with a `types` map
  (`map put`), signature (`parse signature text`). `ct_port_harness.py` `check_types`:
  **26/26 non-struct example files equal** to the Python `parse_function` signature; 5 struct
  files skipped (struct types not ported yet — raises in `.ct`).
- ClearText scoping fact measured: a variable `Set` inside an `If`/`Otherwise` branch does not
  escape the block in the type checker — initialise before the branch and assign inside it.

## `.ct` port: statement parser (2026-12-17)

- `ct_port/stmts.ct` — statements in ClearText: `return` (with/without value), `if`/`else` with
  block-or-single-statement bodies, `while`, scalar declarations (`T x;` zero-initialised,
  `T x = e;`), assignments (`x = e;`), blocks; statements serialised as S-expressions
  (`(if <cond> (block …) (block …))`, `(assign declared|store <type> <name> <val>)`).
  `ct_port_harness.py` `check_stmts`: **10/10 snippets equal** to the Python statement parser.
- Shared helper `ct_port/tokens.ct` (`token text`) because importing two modules that each define a
  same-named function is a name conflict in the compiler — one module per helper.
- Not ported yet: `for`/`switch`/`do`, `++`/`--`, compound assignment, arrays/structs, calls as
  statements (those raise in `.ct`).

## `.ct` port: `++`/`--` and compound assignment (2026-12-17)

- `ct_port/stmts.ct` extended: prefix `++x`/`--x`, postfix `x++`/`x--`, compound assignment
  `x op= e` (`<<= >>= += -= *= /= %= &= |= ^=`), all lowered through `incdec node` / `compound node`
  to the same `(assign store …)` S-expressions as the Python lowering. `check_stmts`: **18/18
  snippets equal**.
- Still not ported: `for`/`switch`/`do`, arrays/structs, call statements.

## `.ct` port: `for`, `do/while`, `switch`, `break` (2026-12-17)

- `ct_port/stmts.ct` extended: `do ... while (c);`, `for (init; cond; step) body` (lowered to
  `if (1) { init; while (cond) { body; step; } }` exactly like Python), `switch` with
  `case`/`default` labels (if/else chain over `==`, `break;` cases, fallthrough refused),
  `break;`. The statement parser now takes a terminator token so `for` steps parse without `;`.
  `check_stmts`: **26/26 snippets equal** to the Python parser (including a fallthrough
  refusal matched as error-on-both-sides).
- Still not ported: `continue`, arrays, structs, call statements.

## `.ct` port: function parser (2026-12-17)

- `ct_port/func.ct` — `parse function text`: tokenise, signature (`parse signature from`), `{`,
  statements, `}`, trailing-token check; emits `(fn <ret> <name> (params <t;t>) (block …))`.
  `ct_port_harness.py` `check_func`: **16/31 example functions equal** to the Python
  `parse_function`; the other 15 raise in `.ct` because they use the not-yet-ported constructs
  (pointers, casts, arrays, structs, ternary, `continue`). 0 mismatches.
- Core question answered: the ClearText core compiles **only to Python** (`PythonBackend`,
  `compile`, `transpile-python`; no C/Zig backend exists). `emit_c.py` / `emit_zig.py` live in
  cleartext-re against the RE-extended IR; C/Zig from the core IR would be a new extension.

## `.ct` port: casts and `continue` (2026-12-17)

- `ct_port/expr.ct`: casts `(T)x` (type parse from `types.ct`; pointer casts refused) —
  `check_expr` **30/30 equal**.
- `ct_port/stmts.ct`: `continue;` with the same refusals as Python (`for`-lowered and
  `do/while` refuse; plain `while` accepts) using reserved `__for` / `__do` depth keys in the
  `types` map — `check_stmts` **29/29 equal**.
- Still not ported: pointers, arrays, structs, ternary.

## `.ct` port: pointers (2026-12-17)

- `ct_port/expr.ct`: `&x` (`REAddressOf`, operand must be a ref), `*p` (`REDeref`, operand must be
  a pointer), pointer comparison rules in `make binary node` (same pointer type or literal `0`
  only; non-comparison ops refused), unary operators on pointers refused; `is pointer type`,
  `node kind`, `ends with text` helpers; `check_expr` **40/40 equal**.
- `ct_port/stmts.ct`: `*p = expr;` (`REPointerAssign`, pointer-to-pointer refused), pointer
  declaration zero (`(T* zero)`), pointer types in `types` map — `check_stmts` **33/33 equal**;
  `check_func` **25/31 equal, 6 unported** (arrays, structs).
- Also this session: **Enhanced-CT** created (Forgejo `forgejo_admin/enhanced-ct`, `a188a372`) —
  readable dialect translated by `.ct`-written `enhanced/translate.ct`: `#` comments, `;`
  terminators, `(...)` expression grouping hoisted to `Set __pN to …`; `verify.py` 4/4 cases.


## `.ct` port: ternary + shared take token (2026-12-17)

- `ct_port/expr.ct`: ternary `c ? a : b` (`RETernary`, right-assoc through `expr loop`, type rule
  `ta == tb ? ta : promote(ta, tb)`) — `check_expr` **33/33 equal**.
- `take token` moved to `ct_port/tokens.ct` (shared; `expr.ct` cannot import `stmts.ct` without a
  cycle). `check_stmts` **31/31 equal**; `check_func` **20/31 equal, 11 unported** (pointers,
  arrays, structs).


## `.ct` port: arrays (2026-12-17)

- `ct_port/expr.ct`: postfix `[i]` indexing (`REIndex`), `a[0][1]` refused, non-array index refused —
  `check_expr` **40/40 equal**.
- `ct_port/stmts.ct`: array declarator `T xs[N]` (`declarator from`), array zero
  `(int32[4] zero)`, index store `xs[i] = e;` (`REIndexAssign`); initialiser lists still refused —
  `check_stmts` **35/35 equal**; `check_func` **26/31 equal, 5 unported** (structs only).
- Enhanced-CT: quote-aware paren scanning (`Show "(";` stays a string) — `verify.py` 5/5.


## `.ct` port: structs (2026-12-17)

- `ct_port/types.ct`: struct registry in the env map (`struct:Name` marker, `struct:Name.field` →
  type), `parse struct defs` / `parse struct fields from`, `parse type with env` (handles
  `struct Name`), `parse signature env` (signature parser now takes the env holding structs and
  parameter types).
- `ct_port/expr.ct`: field read `p.x` (`IRPropertyAccess`) in the postfix loop; types containing a
  space are encoded with `~` in the S-expression type slot (`struct~Point`) so `node type` parses.
- `ct_port/stmts.ct`: `struct Point p;` declaration zero `(struct~Point zero)`, field store
  `p.x = e;` (`REFieldAssign`). `check_stmts` **35/35**; `check_func` **29/31 equal, 2 unported**
  (only `initlist.c` and `initdesig.c` — braced initialiser lists — remain).


## `.ct` port: braced initialisers — full example parity (2026-12-17)

- `ct_port/stmts.ct`: `parse init list from` / `init items from` — positional, `.field` and
  `[i]` designated initialisers for structs and arrays; lowers to a flat multi-statement string
  (zero decl + per-element `(idxassign …)` / `(fieldassign …)`), matching Python's list-of-
  statements; bounds, unknown field, designator-mismatch and scalar refusals.
- `ct_port/types.ct`: struct field-name order stored as `struct:Name.n`.
- `ct_port_harness.py` `check_func`: **31/31 example functions equal, 0 unported** (was 29/31,
  2 unported). The `.ct` port of the front-end now matches the Python parser on every example
  function (lexer 32/32, syntax 63/63, expr 40/40, stmts 35/35, types 26/26 non-struct, func 31/31).


## `.ct` port: emit side — expression emitter (2026-12-17)

- `ct_port/emit_expr.ct` — ClearText emitter over the S-expression AST: S-expression tokeniser
  (`sexpr tokens`), `emit node from` (literals, refs, binaries with phrase/level tables, calls
  with `using … and …` and `ct_name`), `emit operand from` (precedence hoisting to `Set tmp_N to …`
  lines, counter and indent in a state map), `emit expr text` -> `{"pre", "text"}`.
  Refusals mirror `emit_ct`: unknown operator, integer `/`, zero-arg calls, unary/unsupported nodes.
- `ct_port_harness.py` `check_emit_expr`: **36/36 equal** to Python `_CtEmitter.expr` (pre lines
  and text, including refusal cases). 65 tests green.


## `.ct` port: emit side — statement emitter (2026-12-17)

- `ct_port/emit_stmt.ct` — statement emitter over the S-expression AST: `Set`/`return`/`If`-
  `Otherwise` emission, synthetic `If 1` flattening, boolean-condition check (`==` `>` `<` or
  boolean-typed condition), empty-If refusal, bare-return refusal, other statements refused;
  reuses `emit_node_from`/`sexpr tokens` from `emit_expr.ct` with a shared state map
  (`n` temp counter, `indent` pad).
- `ct_port_harness.py` `check_emit_stmt`: **82/82 equal** to Python `_CtEmitter.emit_stmt`
  over every statement of the STMT_CASES snippets. 66 tests green.
- Not yet ported: single-exit lowering (`_has_return`/`_terminates`/`_emit_tail`) and the `emit()`
  entry (function header + body).


## `.ct` port: single-exit lowering (2026-12-17)

- `ct_port/emit_stmt.ct` gained `stmt end from`, `has return *`, `terminates *`, `seq end from`,
  `tokens slice text`, `emit tail seq from` (single-exit `Set result to …` lowering with
  synthetic `If 1` flattening, combined `otherwise + rest` blocks, refusal of partial-return If),
  and entry `emit tail text`.
- `ct_port_harness.py` `check_emit_tail`: **29/29 example functions equal** to Python
  `_CtEmitter._emit_tail`; `check_emit_stmt` still 82/82. 67 tests green.


## `.ct` port: emit entry — emit_ct complete (2026-12-17)

- `ct_port/emit_stmt.ct` gained `emit function text` (and helpers `decode type token`,
  `any top if seq`): full `emit_ct` output in ClearText — `using core.` header, `To <name>:`,
  `expect … as <type>.` lines via `ct type`/`ct name`, return-type and parameter validation,
  init literal selection (`0`, `0.0`, `false`, `""`), tail vs direct path, trailing newline.
  `func.ct` now encodes parameter text with `~` so the S-expression is token-parseable.
- `ct_port_harness.py` `check_emit_func`: **29/29 example functions byte-identical** to Python
  `emit_ct.emit`. `check_emit_stmt` 82/82, `check_emit_tail` 29/29. **68 tests green**.
- The `.ct` port now covers the whole extension pipeline: lexer, expr, types, stmts, func,
  and the `.ct` emitter, each differentially checked against the Python implementation.


## `.ct` port: ClearText CLI runner (2026-12-17)

- Core stdlib (`82342d5`): `command line arguments` (`sys.argv[1:]`, dummy `string` arg like
  `describe screen size using "now"` because ClearText has no zero-arg call syntax) and
  `write text to file`.
- `ct_port/re_to_ct.ct` — the whole pipeline as a ClearText program: reads `argv[1]` with
  `read file as text`, `tokenize text` -> `parse function text` -> `emit function text`, writes
  `<name>.ct` with `write text to file`. Compiled by the core compiler and run with python3;
  output byte-identical to Python `emit_ct.emit` on add.c / ifelse.c / switch.c, and the emitted
  `.ct` compiles. Test `test_ct_cli_end_to_end`; 69 tests green.


## `.ct` port: Python backend expression emitter (2026-12-17)

- `ct_port/emit_py_expr.ct` — `emit_python` expression emitter in ClearText over the sexpr AST:
  literals, refs, calls, unary `- ~ !`, casts (float/bool/int rules), binaries with C semantics
  (`_cdiv`/`_crem` helper flags in a state map, `_wrap` to the operand width for signed/unsigned
  ints, comparisons/`&&`/`||` as int 0/1, float ops). Pointer binaries and other unported nodes
  refused. `check_emit_py_expr`: **30 matched, 6 unported, 0 mismatches** against Python
  `emit_python._Emitter.expr`.


## `.ct` port: Python backend statement emitter (2026-12-17)

- `ct_port/emit_py_stmt.ct` — `emit_python` statement/block emitter in ClearText: return (with
  `_store` width/wrap rules and int-literal range pass-through), assign (declared pointer null
  handling), if/otherwise, while, break, continue, fieldassign, idxassign, do-while (while True
  + break). `check_emit_py_stmt`: **68 matched, 14 unported, 0 mismatches** vs Python
  `_Emitter.block` (lines and helper flags). 71 tests green. Cells, struct types in statement
  tokens and ptrassign remain unported.


## `.ct` port: emit_python complete for non-struct functions (2026-12-17)

- Extensions: `field`/`index`/`ternary`/`zero`/`addr`/`deref` in `emit_py_expr.ct`; cells
  (address-taken locals detected from `addr ... ref name` tokens), `_Cell` boxing, cell stores,
  `ptrassign`, declaration/store null rules, and `emit py function text` (headers `_cdiv`/`_crem`,
  `_Cell` class, box lines, def line, body, trailing newline) in `emit_py_stmt.ct`.
- Statement sexprs now encode types (`~` for space, `-` for empty) in `stmts.ct` and the harness —
  `check_func` 31/31 on all examples including struct/array files.
- Verified against Python: expr 34/0 mismatches (2 unported), stmt 81/0 (1 unported, pointer
  comparison), func **23/0 (6 unported, structs)**. 72 tests green.


## `.ct` port: emit_python complete — 29/29 functions byte-identical (2026-12-17)

- Struct defs (`class Name:` / `__slots__` / `__init__` defaults) emitted from a `(structs …)`
  segment now appended to the fn sexpr (`func.ct` + harness `_structs_sx`); `types.ct` records
  struct order under `struct:order`. Multi-word parameter types (struct params) parsed by
  splitting on the last `~`.
- Pointer comparisons ported (`p == 0` → `p is None`, `p == q` → `p is q`, int-wrapped 0/1).
- Verified against Python: expr **36/36**, stmt **82/82**, func **29/29** — 0 mismatches,
  0 unported. 72 tests green.


## `.ct` port: emit_c complete — 29/29 functions byte-identical (2026-12-17)

- `ct_port/emit_c.ct`: the C backend in ClearText — fixed-width type map (`c type of`),
  expression emitter (casts, field/index/ternary/zero/addr/deref, binaries), statements
  (declared array/pointer/scalar forms, if/else, while, do-while, break, continue, field/
  index/pointer assignment), struct definitions from the `(structs …)` segment, and the
  `#include <stdint.h>` + def + body + `}` layout. Verified: **29/29 identical** to Python
  `emit_c.emit`, 0 unported. 73 tests green.


## `.ct` port: emit_zig complete — all four backends in ClearText (2026-12-17)

- `ct_port/emit_zig.ct`: the Zig backend in ClearText — `z type of` (optional pointers `?*T`,
  array type prefix, struct names, `iN`/`uN`/`fN`), assigned-name scan for `var` vs `const` and
  parameter copies (`arg_x`), wrap/div/rem/shift type rules, cast matrix, `.?.*` deref, truthy
  conversion, struct `extern struct` defs. Verified: **29/29 identical** to Python `emit_zig.emit`,
  0 unported. 74 tests green.
- The extension's four emitters (`ct`, `python`, `c`, `zig`) are now all written in `.ct` and
  differentially verified against the Python implementation.


## `.ct` port: four-target ClearText CLI (2026-12-17)

- `ct_port/re_cli.ct` — `re_cli.py <ct|python|c|zig> <file.c>`: the full front-end plus all four
  emitters selected by target, writing `<name>.ct/.py/.c/.zig`. Compiled by the core compiler and
  run with python3. Verified byte-identical to Python `emit` for all four targets across
  add/ifelse/struct/nullptr/arrays/div/mod/pointerparam2/switch/pointer (refuses exactly where
  Python refuses); the emitted C compiles with gcc, the Python runs (`add(2,3)=5`). Test
  `test_ct_cli_all_targets`; 75 tests green.


## Python front-end: Python -> RE IR -> .ct (2026-12-17)

- `cleartext_re/from_python.py` — `parse_python_function(src)` lifts a Python function (ast)
  into the same RE IR as the C front-end: annotated parameters/return/locals (`int->int32`,
  `float->float64`, `bool`, `str`, RE names accepted), constants, names, `+ - * /`
  (Python `/` is true division -> float64), unary `- !`, comparisons, calls to the function
  itself or `known_functions`, assignments (incl. annotated and `+= -= *=`), `return`,
  `if/elif/else`, `while`. Anything else raises `ParseError` (no `for`, `%`, `//`, bitwise,
  `and`/`or`, chained comparisons, closures, unannotated parameters).
- So a Python function can now be emitted to `.ct`, Python, C or Zig by the existing emitters.
  `tests/test_python_frontend.py`: Python -> `.ct` -> core compiler -> run equals the original
  Python function on add/clamp/scale/is_big/bump/half; Python-target roundtrip too; refusals
  and `while`-refused-for-ct asserted. 78 tests green.


## `.ct` emitter widened through the reverse library (2026-12-17)

- `emit_ct` lowers ops ClearText core has no phrase for via `using reverse.` +
  hoisted temps: `!= <= >=` (differs/at most/at least), `&& || !` (conjunction/disjunction/
  negate, with `integer from boolean` when the IR type is an int, C truthiness as
  `x is equal to 0`), `& | ^ ~ << >>` (bitwise/shift), `%` (remainder), integer `/`
  (integer divide), unary `-` (`0 minus x` / `0.0 minus x`).
- Core `reverse.toml` gained `integer from boolean`; `both`/`either` renamed
  `conjunction`/`disjunction` (avoided collision with C functions named `both` in logic.c).
  Core suite still 451 passed.
- `from_python` now parses `and`/`or` (BoolOp). Differential oracle: mod/div/logic/switch/
  switchbreak emit to `.ct`, compile with the core compiler and equal the gcc original
  (60/60, 12/12, 0 mismatches). `tests/test_ct_ops.py` covers every lowered op + Python
  boolops through `.ct`; ct_port `.ct` port kept in parity (expr 36/36, stmt 82/82,
  tail 29/29, func 29/29). 80 tests green.


## `.ct` emitter: ternary (2026-12-17)

- `RETernary` lowers to a hoisted temp with an `If`/`Otherwise` block assigning it
  (`Set tmp to init.` / `If cond:` / `Set tmp to then.` / `Otherwise:` / `Set tmp to else.`);
  nested ternaries indent their own block. Verified: examples/ternary.c 12/12 equal gcc oracle;
  ct_port port in parity (expr 36/36, tail 29/29, func 29/29). 82 tests green.


## `.ct` emitter: unsigned integers (2026-12-17)

- `uint8/16/32/64` map to ClearText `integer`; unsigned parameters are wrapped at function
  entry (`Set a to wrap unsigned using a and 32.`) and every unsigned arithmetic/bitwise/shift
  result is wrapped at its width (`wrap unsigned using tmp and 32`). Verified via gcc oracle:
  bits.c 60/60, wrapu.c 12/12, compound.c 60/60, 0 mismatches. `ct_port/syntax.ct` accepts
  uint types; parity retained (expr 36/36, tail 29/29, func 29/29). 80 tests green.


## `.ct` emitter: casts (2026-12-17)

- `RECast` lowers: same type identity; to boolean via `differs using a and 0`; to float via
  `number from integer` (with `integer from boolean` when needed); to uintN via
  `integer from number`/`integer from boolean` then `wrap unsigned using a and N`; to signed via
  those then `wrap signed using a and N`. Pointer/array/struct casts stay refused.
  Core `reverse.toml` gained `integer from number` (`int(x)`) and `number from integer` (`float(x)`).
  Verified: cast.c 12/12, castfloat.c 5/5 vs gcc oracle; ct_port parity kept (31/31 etc). 80 tests.


## `.ct` emitter: arrays and structs (2026-12-17)

- `struct` values become ClearText record literals `{"x": 0, "y": 0}`; field read as
  `p["x"]`; field assign as `Set p to map put using p and "x" and v.`; array zero as a list
  literal `[0, 0, 0, 0]`; index read hoisted through `item at using xs and i`; index assign
  as `Set xs to put item using xs and i and v.` (new core reverse function `put item` —
  Python expression replaces the element; rebinding the name gives array semantics for
  unaliased locals, which is all the array subset has since pointer types stay refused).
- Verified via gcc oracle: struct.c 60/60, initlist.c 12/12, initdesig.c 12/12, 0 mismatches.
  `ct_port` parity: expr 36/36, stmt 82/82, tail 29/29, func 29/29. 81 tests green.


## `.ct` emitter: struct parameters and returns (2026-12-17)

- Struct types map to ClearText `object` for parameters (`expect p as object.`); struct
  returns return the record (single-exit init is `{}`). `ct_port` param parsing now handles
  multi-word types split on the last `~` (struct~Point~p). Verified: point_sum({x:2,y:5}) == 7,
  make_point(4) == {x:4, y:8}; func parity 29/29. 82 tests green.


## `.ct` emitter: null-only pointers (2026-12-17)

- Pointer values are modelled as `integer`: null is `0`, `&x` is the non-null sentinel `1`, so
  `p == 0` / `p != 0` are exact for null checks; pointer-address comparison (`p == q` between
  non-zero pointers) is refused because the model cannot distinguish addresses; deref/pointer
  writes remain refused. Pointer-typed parameters validate through `ct_type` as `integer`.
  Verified: nullptr.c 12/12 vs gcc oracle; new test covers null-check and address-compare refusal.
  83 tests green.


## `.ct` emitter: loops (2026-12-17)

- `REWhile` -> `Repeat while <cond>:`; when the condition needs hoisted pre lines (lowered
  `!=`, `&&`, `!`, etc.) it becomes `Repeat while true:` with the pre + `If cond:` body wrapper
  and an `Otherwise: break.` so the condition re-evaluates each iteration. `REBreak` ->
  `break.`, `REContinue` -> `continue.`. `REDoWhile` -> `Repeat while true:` + body +
  `If cond: continue.` / `break.`; a do-while whose body contains continue is refused
  (continue must jump to the condition test). `.ct` port parity kept (including an If next-offset
  fix in the port's statement block emitter). Oracle: break/continue/dowhile/forloop 12/12,
  arrays 60/60; fact 9/12 — the 3 misses are C int32 overflow inputs (255!, 300!, 49!) where
  ClearText's unbounded `integer` stays exact (known width limitation). 84 tests green.


## `.ct` emitter: references as cells (2026-12-17)

- Functions that dereference (`REDeref`/`REPointerAssign`) use a cell model: address-taken
  locals/parameters become ClearText records `{"v": value}` (`Set x to {"v": 0}.` then
  `Set x to set cell using x and v.`); `&x` yields the cell itself; `*p` reads `p["v"]`;
  `*p = v` is `Set p to set cell using p and v.`; pointer params are `expect p as object.`
  and callee mutation is visible to the caller. New core reverse function `set cell`
  (`dict.__setitem__("v", v) or dict`). `void` returns emit `return 0.` (ClearText requires a
  return). Functions with pointers but no deref keep the null-only integer model.
- Pointer identity: in cell mode `p == q` becomes `same cell using p and q` (new reverse library
  function, Python `is`), `p != q` its negation; null-only mode still refuses.
- Verified: pointer.c 60/60, pointeraddr.c 12/12 vs gcc oracle; pointerparam/pointerparam2 cell
  behaviour checked; ct_port parity kept (expr 36/36, stmt 82/82, tail 29/29, func 29/29).


## Python for-range support (2026-12-18)

- `for i in range(stop)` / `range(start, stop)` / `range(start, stop, 1|-1)` lift to an
  explicit counter `__for_cur_<i>`: `Set i to start.`, `Set __for_cur_i to start.`, then
  `Repeat while __for_cur_i < stop: Set i to __for_cur_i. Set __for_cur_i to __for_cur_i plus 1.
  <body>`. Advance-before-body means `continue` and body reassignment of the loop variable
  both match Python; `break` exits directly. Difference: `i` is defined as `start` even when
  the loop runs zero times (Python would raise UnboundLocalError).
- `ast.Break`/`ast.Continue` lift to `REBreak`/`REContinue`.


## ClearText -> IR -> C front-end (2026-12-18)

- `cleartext_re/from_ct.py`: `parse_ct_function(src)` parses one core ClearText function with
  the core parser and lifts it into the RE IR subset (integer -> int64 width choice, number ->
  float64, boolean; local `Set`, `If/Otherwise`, `Repeat while`, `break./continue.`, `return`;
  `+ - * /` with `/` as float64 division; comparisons; string literals and `==` via `strcmp`;
  booleans; self-recursive calls; `Repeat for each` over `range numbers using a and b`
  (inclusive) or a numeric list literal, lowered to a C array/index loop; map literals with
  identifier keys become C structs/records (read-only fields, nested maps, local/return);
  `Show` of integer/string/boolean prints with printf (`on console`/`on terminal` allowed);
  `Call` of the function itself emits a C call statement; `byte` maps to `uint8_t` with a
  runtime 0..255 check (abort with message on overflow). Existing `emit(..., "c")` then
  produces C. Refused honestly: non-core library calls, Try/With, file Show destinations,
  Show of floats. Core syntax has no map mutation (`Set` assigns names only).
- Verified: `sum_to` and `first_over` compile to C and match the core Python compiler on
  inputs; tests in `tests/test_ct_to_c.py` (3 tests).


## `.ct`-to-C example programs

`examples/ct/` holds ClearText functions exercised through `from_ct.parse_ct_function` and the C emitter:
`checked_byte.ct` (byte range checks -> `uint8_t`), `record_return.ct` (map literal -> C struct), and
`string_match.ct` (string equality -> `strcmp`), and `reverse_ops.ct` (reverse bitwise/compare/wrap/conversion helpers -> C operators), and `string_ops.ct` (string `length of` -> `strlen`, `text contains` -> `strstr`, `text together`/`+` -> malloc-backed concat). `tests/test_ct_examples.py` lifts each example, compiles with `gcc`, and runs `reverse_ops.ct` and `string_ops.ct`.

## Update 2026-12-25 — living evidence and roadmap

The core now runs internal ClearText tools daily in the cabinet (`cleartext-tools`: PKB date
auditor, harness dashboard, daily planner renderer, homelab health board) with a pinned software
stack, measurement harness and runnable paper (`PAPER.md`). ClearText-RE remains an extension:
the core path stays on Python emission, and reverse transpilation keeps its own roadmap —
front-end coverage for pointers/structs and the three backends (Python/Zig/C) with differential
harnesses. Public release of the core is gated on living internal usage and the compiler gaps it
exposes; the RE examples and 30-solution catalogue are inputs to that, not a substitute for it.
