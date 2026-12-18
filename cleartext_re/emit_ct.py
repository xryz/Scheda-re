"""Emit ClearText (.ct, Standard dialect) from the rebased IR — the RE target language.

ClearText is narrower than C, so this emitter *only* writes constructs the dialect can say
without changing the program, and refuses the rest with `UnsafeConstruct`:

  types   signed C integers (int8..int64) -> `integer` (ClearText integers are unbounded;
          the original C width is recorded by the caller, not expressible in the source)
          float64 -> `number`; boolean -> `boolean`; string -> `string`
  ops     `+ - *` on numbers, `/` only on floats (ClearText `/` is float division),
          `==`, `>`, `<` (phrases `is equal to`, `is greater than`, `is less than`)
  stmts   `Set x to e.`, `return e.`, `If c:` / `Otherwise:`

  lowered  ops with no core phrase come from the reverse library (header `using reverse.`):
           `!= <= >=` -> differs/at most/at least; `&& || !` -> conjunction/disjunction/negate
           (boolean, and `integer from boolean` when the IR type is an int); `& | ^ ~ << >>`
           -> bitwise and/or/xor/not, shift left/right; `%` -> remainder; integer `/` ->
           integer divide; unary `-` -> `0 minus x`; C int truthiness -> `x is equal to 0`.

  unsigned integer types map to `integer` and are wrapped: parameters at entry and every
           unsigned arithmetic result go through `wrap unsigned using x and <bits>`.
  casts  between integer/float/boolean types lower through the reverse library
           (`integer from number`, `number from integer`, `integer from boolean`, wrap signed/unsigned);
           pointer/array/struct casts are refused.
  refused  arrays, structs, pointers,
           `while`/`for`/`do` (ClearText has only Repeat-for-each), `break`/`continue`,
           ternary, zero-arg calls.

Precedence: ClearText has no parentheses. Its precedence is comparison < `+ -` < `* /`, left
associative. Where a C tree needs parentheses the emitter hoists the subexpression into a
`Set tmp_N to ...` statement, so the value order is the C order without a paren.

Synthetic always-true `If 1:` blocks produced by the front-end's lowering (switch, blocks)
are flattened; every other integer condition is refused because ClearText requires a boolean.
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass

from .ir import (
    REAddressOf, RECall, REAssign, REBinary, RECast, REBreak, REContinue, REDeref, REDoWhile,
    REFieldAssign, REIndex, REIndexAssign, REPointerAssign, RETernary,
    REReference, RERaw, REFunction, REUnary, REWhile, REZero,
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRPropertyAccess, IRReference, IRReturn,
    IRFunction,
    UnsafeConstruct,
)

_PHRASE = {
    "+": " plus ", "-": " minus ", "*": " times ", "/": " divided by ",
    "==": " is equal to ", ">": " is greater than ", "<": " is less than ",
}
# Operators ClearText core lacks phrases for, lowered through the reverse library.
_REVERSE_BIN = {
    "!=": "differs", "<=": "at most", ">=": "at least",
    "&&": "conjunction", "||": "disjunction",
    "&": "bitwise and", "|": "bitwise or", "^": "bitwise xor",
    "<<": "shift left", ">>": "shift right",
    "%": "remainder",
}
_REVERSE_UN = {"!": "negate", "~": "bitwise not"}
_LEVEL = {"==": 0, ">": 0, "<": 0, "+": 1, "-": 1, "*": 2, "/": 2}
_WORD = __import__("re").compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def ct_name(identifier: str) -> str:
    """C identifier -> ClearText word phrase (ClearText python_name turns spaces back to _)."""
    words = identifier.split("_")
    if all(_WORD.match(w) for w in words):
        return " ".join(words)
    return identifier


def ct_type(resolved: str) -> str:
    if resolved in ("int8", "int16", "int32", "int64",
                    "uint8", "uint16", "uint32", "uint64"):
        return "integer"
    if resolved == "float64":
        return "number"
    if resolved in ("bool", "boolean"):
        return "boolean"
    if resolved == "string":
        return "string"
    if resolved.startswith("struct "):
        return "object"
    if resolved.endswith("*"):
        return "integer"
    raise UnsafeConstruct(f"ClearText target cannot carry type {resolved!r}")


def _walk_nodes(node):
    if is_dataclass(node) and not isinstance(node, type):
        yield node
        for f in fields(node):
            if f.name in ("span", "node_id"):
                continue
            yield from _walk_nodes(getattr(node, f.name))
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_nodes(item)


class _CtEmitter:
    def __init__(self, fn: IRFunction):
        self.fn = fn
        self.out: list[str] = []
        self._pre: list[str] = []
        self._indent = 0
        self._tmp = 0
        self._reverse = False
        self.cells: set[str] = set()
        self.cell_mode = False
        for node in _walk_nodes(getattr(fn, "body", [])):
            if isinstance(node, REAddressOf) and isinstance(node.operand, REReference):
                self.cells.add(node.operand.name)
                self.cell_mode = True
            if isinstance(node, (REDeref, REPointerAssign)):
                self.cell_mode = True
        if fn is not None and (
                any(p.type_name.endswith("*") for p in getattr(fn, "parameters", []))
                or getattr(fn, "return_type", "").endswith("*")):
            self.cell_mode = True

    # ---------------------------------------------------------------- expressions
    def _hoist(self, node) -> str:
        self._tmp += 1
        name = f"tmp_{self._tmp}"
        text = self.expr(node, 0)
        self._pre.append(f"{'  ' * self._indent}Set {name} to {text}.")
        return name

    def _simple(self, node) -> str:
        """An operand that is a single word for a call argument (hoisted if it is an expression)."""
        if isinstance(node, (IRBinary, REBinary, REUnary, RECall)):
            return self._hoist(node)
        return self.expr(node, 0)

    def _hoist_text(self, text: str) -> str:
        self._tmp += 1
        name = f"tmp_{self._tmp}"
        self._pre.append(f"{'  ' * self._indent}Set {name} to {text}.")
        return name

    def _bool_simple(self, node) -> str:
        """A boolean operand for both/either/negate; non-boolean C ints become `x != 0`."""
        a = self._simple(node)
        t = getattr(node, "resolved_type", "")
        if t in ("boolean", "bool"):
            return a
        if isinstance(node, (IRBinary, REBinary)) and node.operator in (
                "==", ">", "<", "!=", "<=", ">=", "&&", "||"):
            return a
        if isinstance(node, REUnary) and node.operator == "!":
            return a
        self._reverse = True
        return self._hoist_text(f"differs using {a} and 0")

    def _wrap_uint(self, e, tmp: str) -> str:
        rt = getattr(e, "resolved_type", "")
        if not rt.startswith("uint"):
            return tmp
        self._reverse = True
        bits = rt[4:]
        return self._hoist_text(f"wrap unsigned using {tmp} and {bits}")

    def _ternary(self, e) -> str:
        cond = self._ensure_boolean_condition(e.condition)
        rt = getattr(e, "resolved_type", "")
        if rt in ("boolean", "bool"):
            init = "false"
        elif rt.startswith("float"):
            init = "0.0"
        elif rt == "string":
            init = '""'
        else:
            init = "0"
        self._tmp += 1
        tmp = f"tmp_{self._tmp}"
        pad = "  " * self._indent
        outer_indent = self._indent
        self._indent = outer_indent + 1
        start = len(self._pre)
        then_text = self.expr(e.then_expression, 0)
        then_lines = self._pre[start:]
        del self._pre[start:]
        start = len(self._pre)
        else_text = self.expr(e.otherwise_expression, 0)
        else_lines = self._pre[start:]
        del self._pre[start:]
        self._indent = outer_indent
        self._pre.append(f"{pad}Set {tmp} to {init}.")
        self._pre.append(f"{pad}If {cond}:")
        self._pre.extend(then_lines)
        self._pre.append(f"{pad}  Set {tmp} to {then_text}.")
        self._pre.append(f"{pad}Otherwise:")
        self._pre.extend(else_lines)
        self._pre.append(f"{pad}  Set {tmp} to {else_text}.")
        return tmp

    def _operand(self, node, need: int) -> str:
        if isinstance(node, (IRBinary, REBinary)):
            lvl = _LEVEL.get(node.operator)
            if lvl is None:
                raise UnsafeConstruct(f"operator {node.operator!r} is not ClearText")
            if lvl < need:
                return self._hoist(node)
        return self.expr(node, need)

    def expr(self, e, need: int = 0) -> str:
        if isinstance(e, IRInteger):
            return str(e.value)
        if isinstance(e, IRFloat):
            return repr(e.value)
        if isinstance(e, IRBoolean):
            return "true" if e.value else "false"
        if isinstance(e, REReference):
            if self.cell_mode and e.name in self.cells:
                return f'{e.name}["v"]'
            return e.name
        if isinstance(e, IRReference):
            return e.name
        if isinstance(e, RERaw):
            raise UnsafeConstruct(e.why)
        if isinstance(e, REAddressOf):
            if (self.cell_mode and isinstance(e.operand, REReference)
                    and e.operand.name in self.cells):
                return e.operand.name
            if self.cell_mode:
                raise UnsafeConstruct("address-of a non-cell has no ClearText form")
            return "1"
        if isinstance(e, REDeref):
            p = self._simple(e.pointer)
            return f'{p}["v"]'
        if isinstance(e, RETernary):
            return self._ternary(e)
        if isinstance(e, REUnary):
            if e.operator == "!":
                t = getattr(e.operand, "resolved_type", "")
                if t in ("boolean", "bool"):
                    self._reverse = True
                    a = self._simple(e.operand)
                    tmp = self._hoist_text(f"negate using {a}")
                else:
                    a = self._simple(e.operand)
                    tmp = self._hoist_text(f"{a} is equal to 0")
                rt = getattr(e, "resolved_type", "")
                if rt not in ("boolean", "bool"):
                    self._reverse = True
                    return self._hoist_text(f"integer from boolean using {tmp}")
                return tmp
            if e.operator == "~":
                self._reverse = True
                a = self._simple(e.operand)
                tmp = self._hoist_text(f"bitwise not using {a}")
                return self._wrap_uint(e, tmp)
            if e.operator == "-":
                a = self._simple(e.operand)
                rt = getattr(e, "resolved_type", "")
                zero = "0.0" if rt.startswith("float") else "0"
                tmp = self._hoist_text(f"{zero} minus {a}")
                return self._wrap_uint(e, tmp)
            raise UnsafeConstruct(f"unary {e.operator!r} has no ClearText form")
        if isinstance(e, RECast):
            rt = getattr(e, "resolved_type", "")
            ot = getattr(e.operand, "resolved_type", "")
            if ("*" in rt or "[" in rt or rt.startswith("struct ")
                    or rt in ("", "unknown")):
                raise UnsafeConstruct(f"casts to {rt!r} have no ClearText form")
            a = self._simple(e.operand)
            if rt == ot:
                return a
            if rt in ("boolean", "bool"):
                self._reverse = True
                return self._hoist_text(f"differs using {a} and 0")
            if rt.startswith("float"):
                self._reverse = True
                if ot in ("boolean", "bool"):
                    a = self._hoist_text(f"integer from boolean using {a}")
                return self._hoist_text(f"number from integer using {a}")
            if rt.startswith("uint"):
                self._reverse = True
                if ot.startswith("float"):
                    a = self._hoist_text(f"integer from number using {a}")
                elif ot in ("boolean", "bool"):
                    a = self._hoist_text(f"integer from boolean using {a}")
                return self._hoist_text(f"wrap unsigned using {a} and {rt[4:]}")
            if rt.startswith("int"):
                self._reverse = True
                if ot.startswith("float"):
                    a = self._hoist_text(f"integer from number using {a}")
                elif ot in ("boolean", "bool"):
                    a = self._hoist_text(f"integer from boolean using {a}")
                return self._hoist_text(f"wrap signed using {a} and {rt[3:]}")
            raise UnsafeConstruct(f"casts to {rt!r} have no ClearText form")
        if isinstance(e, IRPropertyAccess):
            coll = self._simple(e.collection)
            return f'{coll}["{e.property_name}"]'
        if isinstance(e, REIndex):
            coll = self._simple(e.collection)
            idx = self._simple(e.index)
            self._reverse = True
            return self._hoist_text(f"item at using {coll} and {idx}")
        if isinstance(e, REZero):
            rt = getattr(e, "resolved_type", "")
            if rt.endswith("*"):
                if self.cell_mode:
                    self._reverse = True
                    return "nil"
                return "0"
            if "[" in rt:
                base, rest = rt.split("[", 1)
                try:
                    n = int(rest.rstrip("]"))
                except ValueError:
                    raise UnsafeConstruct(f"unsized array zero {rt!r}")
                if n > 256:
                    raise UnsafeConstruct("array zero too large for a ClearText literal")
                if base in ("boolean", "bool"):
                    d = "false"
                elif base.startswith("float"):
                    d = "0.0"
                else:
                    d = "0"
                return "[" + ", ".join([d] * n) + "]"
            if rt.startswith("struct "):
                sname = rt.split(" ", 1)[1]
                fields = None
                for sn, fl in getattr(self.fn, "structs", ()):
                    if sn == sname:
                        fields = fl
                if not fields:
                    raise UnsafeConstruct(f"unknown struct {sname!r} for zero literal")
                parts = []
                for fname, ftype in fields:
                    if ftype in ("boolean", "bool"):
                        d = "false"
                    elif ftype.startswith("float"):
                        d = "0.0"
                    else:
                        d = "0"
                    parts.append(f'"{fname}": {d}')
                return "{" + ", ".join(parts) + "}"
            raise UnsafeConstruct(f"no ClearText zero for {rt!r}")
        if isinstance(e, RECall):
            if not e.args:
                return ct_name(e.name)
            args = " and ".join(self.expr(a, 0) for a in e.args)
            return f"{ct_name(e.name)} using {args}"
        if isinstance(e, (IRBinary, REBinary)):
            op = e.operator
            lt = getattr(e.left, "resolved_type", "")
            rt2 = getattr(e.right, "resolved_type", "")
            def _is_zero(n):
                if isinstance(n, REZero):
                    return True
                return isinstance(n, IRInteger) and n.value == 0
            pl = lt.endswith("*")
            pr = rt2.endswith("*")
            if op in ("==", "!=") and (
                    (pl and (pr or _is_zero(e.right)))
                    or (pr and _is_zero(e.left))):
                if self.cell_mode:
                    self._reverse = True
                    a = "nil" if _is_zero(e.left) else self._simple(e.left)
                    b = "nil" if _is_zero(e.right) else self._simple(e.right)
                    tmp = self._hoist_text(f"same cell using {a} and {b}")
                    if op == "==":
                        return tmp
                    return self._hoist_text(f"negate using {tmp}")
                if pl and pr and not (_is_zero(e.left) or _is_zero(e.right)):
                    raise UnsafeConstruct("pointer address comparison has no ClearText form")
            if op in ("&&", "||"):
                self._reverse = True
                a = self._bool_simple(e.left)
                b = self._bool_simple(e.right)
                tmp = self._hoist_text(f"{_REVERSE_BIN[op]} using {a} and {b}")
                rt = getattr(e, "resolved_type", "")
                if rt not in ("boolean", "bool"):
                    return self._hoist_text(f"integer from boolean using {tmp}")
                return tmp
            if op in _REVERSE_BIN:
                self._reverse = True
                a = self._simple(e.left)
                b = self._simple(e.right)
                tmp = self._hoist_text(f"{_REVERSE_BIN[op]} using {a} and {b}")
                return self._wrap_uint(e, tmp)
            if op == "/":
                rt = getattr(e, "resolved_type", "")
                if not rt.startswith("float"):
                    self._reverse = True
                    a = self._simple(e.left)
                    b = self._simple(e.right)
                    tmp = self._hoist_text(f"integer divide using {a} and {b}")
                    return self._wrap_uint(e, tmp)
            if op not in _PHRASE:
                raise UnsafeConstruct(f"operator {op!r} has no ClearText phrase")
            lvl = _LEVEL[op]
            if lvl < need:
                return self._hoist(e)
            left = self._operand(e.left, lvl)
            right = self._operand(e.right, lvl + 1)
            text = f"{left}{_PHRASE[op]}{right}"
            if getattr(e, "resolved_type", "").startswith("uint"):
                return self._wrap_uint(e, self._hoist_text(text))
            return text
        raise UnsafeConstruct(f"ClearText target cannot express {type(e).__name__}")

    # ----------------------------------------------------------------- statements
    def _ensure_boolean_condition(self, cond) -> str:
        if isinstance(cond, (IRBinary, REBinary)) and cond.operator in (
                "==", ">", "<", "!=", "<=", ">=", "&&", "||"):
            return self.expr(cond, 0)
        if isinstance(cond, REUnary) and cond.operator == "!":
            return self.expr(cond, 0)
        t = getattr(cond, "resolved_type", "")
        if t in ("boolean", "bool"):
            return self.expr(cond, 0)
        raise UnsafeConstruct("ClearText `If` requires a boolean condition")

    def _emit_body(self, body: list, indent: int) -> None:
        for s in body:
            self.emit_stmt(s, indent)

    def _has_continue(self, stmts) -> bool:
        for s in stmts:
            if isinstance(s, REContinue):
                return True
            if isinstance(s, IRIf):
                if self._has_continue(s.then_body) or self._has_continue(s.otherwise_body):
                    return True
            if isinstance(s, (REWhile, REDoWhile)):
                if self._has_continue(s.body):
                    return True
        return False

    def _loop_cond(self, cond, indent):
        """Condition text plus any hoisted pre lines at indent+1 (evaluated per iteration)."""
        saved_indent = self._indent
        self._indent = indent + 1
        self._pre = []
        text = self._ensure_boolean_condition(cond)
        pre = self._pre
        self._pre = []
        self._indent = saved_indent
        return text, pre

    def _body_lines(self, body, indent):
        before = len(self.out)
        self._emit_body(body, indent)
        lines = self.out[before:]
        del self.out[before:]
        return lines

    def emit_stmt(self, s, indent: int) -> None:
        pad = "  " * indent
        self._indent = indent
        self._pre = []
        if isinstance(s, IRIf):
            if isinstance(s.condition, IRInteger) and s.condition.value == 1:
                # synthetic always-true wrapper from the front-end (switch/block lowering)
                self._emit_body(s.then_body, indent)
                return
            cond = self._ensure_boolean_condition(s.condition)
            self.out.extend(self._pre)
            self.out.append(f"{pad}If {cond}:")
            if s.then_body:
                self._emit_body(s.then_body, indent + 1)
            else:
                raise UnsafeConstruct("empty If body has no ClearText form")
            if s.otherwise_body:
                self.out.append(f"{pad}Otherwise:")
                self._emit_body(s.otherwise_body, indent + 1)
            return
        if isinstance(s, IRReturn):
            if s.expression is None:
                raise UnsafeConstruct("`return;` has no ClearText form (return needs a value)")
            val = self.expr(s.expression, 0)
            self.out.extend(self._pre)
            self.out.append(f"{pad}return {val}.")
            return
        if isinstance(s, REWhile):
            cond, cond_pre = self._loop_cond(s.condition, indent)
            if not cond_pre:
                self.out.append(f"{pad}Repeat while {cond}:")
                if s.body:
                    self.out.extend(self._body_lines(s.body, indent + 1))
                else:
                    self.out.append(f"{pad}  continue.")
            else:
                self.out.append(f"{pad}Repeat while true:")
                self.out.extend(cond_pre)
                self.out.append(f"{pad}  If {cond}:")
                if s.body:
                    self.out.extend(self._body_lines(s.body, indent + 2))
                else:
                    self.out.append(f"{pad}    continue.")
                self.out.append(f"{pad}  Otherwise:")
                self.out.append(f"{pad}    break.")
            return
        if isinstance(s, REBreak):
            self.out.append(f"{pad}break.")
            return
        if isinstance(s, REContinue):
            self.out.append(f"{pad}continue.")
            return
        if isinstance(s, REDoWhile):
            if self._has_continue(s.body):
                self._reverse = True
                self._tmp += 1
                did = self._tmp
                first = f"__do_first_{did}"
                dcond = f"__do_cond_{did}"
                cond, cond_pre = self._loop_cond(s.condition, indent + 1)
                self.out.append(f"{pad}Set {first} to true.")
                self.out.append(f"{pad}Repeat while true:")
                self.out.append(f"{pad}  If negate using {first}:")
                self.out.extend(cond_pre)
                self.out.append(f"{pad}    Set {dcond} to {cond}.")
                self.out.append(f"{pad}    If negate using {dcond}:")
                self.out.append(f"{pad}      break.")
                self.out.append(f"{pad}  Set {first} to false.")
                self.out.extend(self._body_lines(s.body, indent + 1))
                return
            cond, cond_pre = self._loop_cond(s.condition, indent)
            self.out.append(f"{pad}Repeat while true:")
            self.out.extend(self._body_lines(s.body, indent + 1))
            self.out.extend(cond_pre)
            self.out.append(f"{pad}  If {cond}:")
            self.out.append(f"{pad}    continue.")
            self.out.append(f"{pad}  break.")
            return
        if isinstance(s, REAssign):
            if self.cell_mode and s.name in self.cells:
                self._reverse = True
                if s.declared:
                    self.out.extend(self._pre)
                    self._pre = []
                    self.out.append(f'{pad}Set {s.name} to {{"v": 0}}.')
                val = self._simple(s.value)
                self.out.extend(self._pre)
                self._pre = []
                self.out.append(f"{pad}Set {s.name} to set cell using {s.name} and {val}.")
                return
            tn = getattr(getattr(s, "type", None), "name", "")
            if (self.cell_mode and tn.endswith("*")
                    and (isinstance(s.value, REZero)
                         or (isinstance(s.value, IRInteger) and s.value.value == 0))):
                self._reverse = True
                self.out.extend(self._pre)
                self.out.append(f"{pad}Set {s.name} to nil.")
                return
            val = self.expr(s.value, 0)
            self.out.extend(self._pre)
            self.out.append(f"{pad}Set {s.name} to {val}.")
            return
        if isinstance(s, REPointerAssign):
            if not isinstance(s.pointer, REReference):
                raise UnsafeConstruct("pointer write through a non-name pointer")
            self._reverse = True
            val = self._simple(s.value)
            self.out.extend(self._pre)
            self._pre = []
            self.out.append(f"{pad}Set {s.pointer.name} to set cell using {s.pointer.name} and {val}.")
            return
        if isinstance(s, REFieldAssign):
            self._reverse = True
            coll = self._simple(s.collection)
            val = self._simple(s.value)
            self.out.extend(self._pre)
            self._pre = []
            self.out.append(f'{pad}Set {coll} to map put using {coll} and "{s.field}" and {val}.')
            return
        if isinstance(s, REIndexAssign):
            self._reverse = True
            coll = self._simple(s.collection)
            idx = self._simple(s.index)
            val = self._simple(s.value)
            self.out.extend(self._pre)
            self._pre = []
            self.out.append(f"{pad}Set {coll} to put item using {coll} and {idx} and {val}.")
            return
        raise UnsafeConstruct(f"ClearText target cannot express statement {type(s).__name__}")

    # ------------------------------------------------- single-exit normalisation
    # ClearText requires a top-level `return` in every function body, so early returns
    # inside If branches are lowered to `Set result to ...` with one final `return result.`.
    def _has_return(self, stmts) -> bool:
        for s in stmts:
            if isinstance(s, IRReturn):
                return True
            if isinstance(s, IRIf):
                if self._has_return(s.then_body) or self._has_return(s.otherwise_body):
                    return True
        return False

    def _terminates(self, stmts) -> bool:
        for s in stmts:
            if isinstance(s, IRReturn):
                return True
            if isinstance(s, IRIf):
                if isinstance(s.condition, IRInteger) and s.condition.value == 1:
                    if self._terminates(s.then_body):
                        return True
                elif (self._terminates(s.then_body)
                      and s.otherwise_body and self._terminates(s.otherwise_body)):
                    return True
        return False

    def _emit_tail(self, stmts, indent: int) -> bool:
        """Emit statements assigning `result`; True if some path falls off the end."""
        pad = "  " * indent
        for i, s in enumerate(stmts):
            if isinstance(s, IRReturn):
                if s.expression is None:
                    raise UnsafeConstruct("`return;` has no ClearText form (return needs a value)")
                self._indent, self._pre = indent, []
                val = self.expr(s.expression, 0)
                self.out.extend(self._pre)
                self.out.append(f"{pad}Set result to {val}.")
                return False
            if isinstance(s, IRIf):
                if isinstance(s.condition, IRInteger) and s.condition.value == 1:
                    if not self._emit_tail(s.then_body, indent):
                        return False
                    continue
                has = self._has_return(s.then_body) or self._has_return(s.otherwise_body)
                if not has:
                    self.emit_stmt(s, indent)
                    continue
                if not self._terminates(s.then_body):
                    raise UnsafeConstruct(
                        "If whose branch returns on some paths only has no single-exit ClearText form")
                rest = list(stmts[i + 1:])
                combined = list(s.otherwise_body) + rest
                if combined and not self._terminates(combined):
                    raise UnsafeConstruct(
                        "If whose fallthrough continues after a returning branch has no "
                        "single-exit ClearText form")
                self._indent, self._pre = indent, []
                cond = self._ensure_boolean_condition(s.condition)
                self.out.extend(self._pre)
                self.out.append(f"{pad}If {cond}:")
                self._emit_tail(s.then_body, indent + 1)
                if combined:
                    self.out.append(f"{pad}Otherwise:")
                    self._emit_tail(combined, indent + 1)
                return False
            self.emit_stmt(s, indent)
        return True

    # --------------------------------------------------------------------- emit
    def emit(self) -> str:
        for p in self.fn.parameters:
            if not p.type_name.endswith("*"):
                ct_type(p.type_name)      # validate every parameter type up front
        rtype = getattr(self.fn, "return_type", "int32")
        if rtype != "void":
            ct_type(rtype)
        self.out = ["using core.", "", f"To {ct_name(self.fn.source_name)}:"]
        for p in self.fn.parameters:
            if self.cell_mode and p.type_name.endswith("*"):
                pct = "object"
            else:
                pct = ct_type(p.type_name)
            self.out.append(f"  expect {p.name} as {pct}.")
        for p in self.fn.parameters:
            if self.cell_mode and p.name in self.cells:
                self.out.append(f'  Set {p.name} to {{"v": {p.name}}}.')
        for p in self.fn.parameters:
            if p.type_name.startswith("uint"):
                bits = p.type_name[4:]
                self.out.append(f"  Set {p.name} to wrap unsigned using {p.name} and {bits}.")
                self._reverse = True
        if self._has_return(self.fn.body) and any(
                isinstance(s, IRIf) for s in self.fn.body):
            init = {"integer": "0", "number": "0.0", "boolean": "false", "string": '""'}
            if self.cell_mode and getattr(self.fn, "return_type", "").endswith("*"):
                init_text = "nil"
                self._reverse = True
            else:
                init_text = init[ct_type(getattr(self.fn, "return_type", "int32"))]
            self.out.append(f"  Set result to {init_text}.")
            if self._emit_tail(self.fn.body, 1):
                raise UnsafeConstruct("function can fall off the end without returning")
            self.out.append("  return result.")
        else:
            for s in self.fn.body:
                self.emit_stmt(s, 1)
            if rtype == "void":
                self.out.append("  return 0.")
        if self._reverse:
            self.out.insert(1, "using reverse.")
        return "\n".join(self.out) + "\n"


def emit(fn: IRFunction) -> str:
    return _CtEmitter(fn).emit()
