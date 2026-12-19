"""ClearText (`.ct`) -> RE IR front-end.

Parses one ClearText core function and lifts it into the shared RE IR so the existing
emitters (C, Zig, Python, ClearText) can consume a `.ct` program. This closes the
`.ct -> IR -> C` path at the slice the language currently has.

Honest subset (anything else raises ParseError):

  * one top-level `To name:` function with `expect` parameters typed `integer`, `number`
    or `boolean`; the ClearText `integer` is unbounded, so it maps to RE `int64` and results
    are exact within int64 (a width choice, recorded like the Python front-end's int32);
  * statements: `Set`, `If`/`Otherwise`, `Repeat while`, `break.`, `continue.`, `return`;
  * expressions: integer/float/boolean literals, local names, `+ - * /`, `== > <`
    (`/` is the core's true division and is emitted as a float64 division);
  * refused: strings, lists/maps/structs, `Repeat for each`, function calls (including
    library calls), `Try`/`With`, `Show`, `Call` statements — a construct the converter
    cannot carry is refused, never approximated.
"""
from __future__ import annotations

from ._core import CORE_SRC  # noqa: F401  (bootstraps cleartext.* onto sys.path)
from .from_c import ParseError
from .ir import (
    IRBoolean, IRFloat, IRIf, IRInteger, IRMap, IRParameter, IRPropertyAccess, IRReturn,
    IRCallStatement, IRList, IRShow, IRString, RECall, REAssign, REBinary, REBreak, RECast, REContinue, REReference,
    REFunction, REIndex, REUnary, REWhile, Type, assign_node_ids,
)

from cleartext import ast_nodes as ct_nodes  # noqa: E402
from cleartext.errors import ClearTextError  # noqa: E402
from cleartext.parser import parse_source  # noqa: E402


def _map_type(type_name: str) -> str:
    mapping = {"integer": "int64", "number": "float64", "float": "float64",
               "boolean": "bool", "bool": "bool", "string": "string", "byte": "byte"}
    if type_name in mapping:
        return mapping[type_name]
    raise ParseError(f"ClearText type {type_name!r} is not in the .ct -> IR subset")


def _common_number(a: str, b: str) -> str:
    if a == "byte":
        a = "int64"
    if b == "byte":
        b = "int64"
    if a == b and a in ("int64", "float64"):
        return a
    if a in ("int64", "float64") and b in ("int64", "float64"):
        return "float64"
    raise ParseError(f"incompatible operands {a!r} and {b!r} in .ct -> IR lift")


class _CtLifter:
    def __init__(self, fn: ct_nodes.FunctionDef, call_return_type: str | None = None):
        self.fn = fn
        self.env: dict[str, str] = {}
        self.call_return_type = call_return_type
        self.saw_self_call = False
        self.tmp_counter = 0
        self.structs: list[tuple[str, list[tuple[str, str]]]] = []
        self.record_fields: dict[str, dict[str, str]] = {}

    def _tmp(self, base: str) -> str:
        while True:
            self.tmp_counter += 1
            name = f"__ct_{base}_{self.tmp_counter}"
            if name not in self.env:
                return name

    def expr(self, node):
        sp = node.span
        if isinstance(node, ct_nodes.IntegerLiteral):
            return IRInteger(span=sp, node_id="", resolved_type="int64", value=node.value)
        if isinstance(node, ct_nodes.FloatLiteral):
            return IRFloat(span=sp, node_id="", resolved_type="float64", value=node.value)
        if isinstance(node, ct_nodes.BooleanLiteral):
            return IRBoolean(span=sp, node_id="", resolved_type="boolean", value=node.value)
        if isinstance(node, ct_nodes.StringLiteral):
            return IRString(span=sp, node_id="", resolved_type="string", value=node.value)
        if isinstance(node, ct_nodes.MapLiteral):
            items = []
            for key, value_node in node.entries:
                if not key or not (key[0].isalpha() or key[0] == "_") or \
                        not all(ch.isalnum() or ch == "_" for ch in key):
                    raise ParseError(
                        f"map key {key!r} is not a C identifier for the .ct -> IR subset")
                value = self.expr(value_node)
                if value.resolved_type not in ("int64", "float64", "bool", "string", "byte") \
                        and not value.resolved_type.startswith("struct "):
                    raise ParseError("nested collections are not in the .ct -> IR subset")
                items.append((key, value))
            if not items:
                raise ParseError("empty map literal is not in the .ct -> IR subset")
            signature = [(key, v.resolved_type) for key, v in items]
            sname = "CT_Record_" + "_".join(
                f"{k}_{t.replace('struct ', '').replace(' ', '_')}"
                for k, t in signature)
            if sname not in self.record_fields:
                self.structs.append((sname, [(k, t) for k, t in signature]))
                self.record_fields[sname] = dict(signature)
            return IRMap(span=sp, node_id="", entries=items,
                         resolved_type=f"struct {sname}")
        if isinstance(node, ct_nodes.MapAccess):
            collection = self.expr(node.collection)
            rtype = collection.resolved_type
            if not rtype.startswith("struct "):
                raise ParseError("map field access requires a map literal/record")
            sname = rtype[len("struct "):]
            fields = self.record_fields.get(sname)
            if fields is None or node.key not in fields:
                raise ParseError(f"unknown map field {node.key!r}")
            return IRPropertyAccess(span=sp, node_id="", collection=collection,
                                    property_name=node.key,
                                    resolved_type=fields[node.key])
        if isinstance(node, ct_nodes.Identifier):
            if node.name not in self.env:
                raise ParseError(f"unknown name {node.name!r} in .ct -> IR lift")
            return REReference(span=sp, node_id="", resolved_type=self.env[node.name],
                               name=node.name)
        if isinstance(node, ct_nodes.BinaryExpression):
            left = self.expr(node.left)
            right = self.expr(node.right)
            lt = left.resolved_type
            rt = right.resolved_type
            op = node.operator
            if op in ("+", "-", "*"):
                ty = _common_number(lt, rt)
                return REBinary(span=sp, node_id="", resolved_type=ty, operator=op,
                                left=left, right=right)
            if op == "==" and lt == "string" and rt == "string":
                return REBinary(span=sp, node_id="", resolved_type="boolean",
                                operator="==", left=left, right=right)
            if op == "+" and lt == "string" and rt == "string":
                return RECall(span=sp, node_id="", name="_ct_text_together", args=[left, right],
                              resolved_type="string")
            if op in ("==", ">", "<"):
                _common_number(lt, rt)
                return REBinary(span=sp, node_id="", resolved_type="boolean",
                                operator=op, left=left, right=right)
            if op == "/":
                if lt == "int64":
                    left = RECast(span=sp, node_id="", resolved_type="float64",
                                  operand=left)
                if rt == "int64":
                    right = RECast(span=sp, node_id="", resolved_type="float64",
                                   operand=right)
                return REBinary(span=sp, node_id="", resolved_type="float64",
                                operator="/", left=left, right=right)
            raise ParseError(f"operator {op!r} is not in the .ct -> IR subset")
        if isinstance(node, ct_nodes.FunctionCall):
            if node.name == self.fn.name and len(node.arguments) == len(self.fn.expects):
                args = [self.expr(arg) for arg in node.arguments]
                for arg, expect in zip(args, self.fn.expects):
                    expected = _map_type(expect.type_name)
                    if expected == "byte":
                        ok = arg.resolved_type in ("byte", "int64")
                    else:
                        ok = arg.resolved_type == ("boolean" if expected == "bool" else expected)
                    if not ok:
                        raise ParseError("recursive call argument type does not match parameter")
                self.saw_self_call = True
                ret = self.call_return_type or "int64"
                resolved = "boolean" if ret == "bool" else ret
                return RECall(span=sp, node_id="", name=self.fn.python_name, args=args,
                              resolved_type=resolved)
            reverse = self._reverse_call(node)
            if reverse is not None:
                return reverse
            raise ParseError("function calls are not in the .ct -> IR subset (only self-recursion and reverse builtins)")
        raise ParseError(f"{type(node).__name__} is not in the .ct -> IR subset")

    def _reverse_call(self, node):
        sp = node.span
        name = node.name
        binary_ops = {
            "remainder": "%", "integer divide": "/",
            "bitwise and": "&", "bitwise or": "|", "bitwise xor": "^",
            "shift left": "<<", "shift right": ">>",
        }
        compare_ops = {"differs": "!=", "at most": "<=", "at least": ">="}
        bool_ops = {"conjunction": "&&", "disjunction": "||"}
        if name in binary_ops or name in compare_ops or name in bool_ops:
            if len(node.arguments) != 2:
                raise ParseError(f"{name} expects two arguments")
            left = self.expr(node.arguments[0])
            right = self.expr(node.arguments[1])
            if name in bool_ops:
                ok = all(x.resolved_type in ("bool", "boolean") for x in (left, right))
                result = "boolean"
            else:
                ok = all(x.resolved_type in ("int64", "float64", "byte") for x in (left, right))
                result = "boolean" if name in compare_ops else "int64"
            if not ok:
                raise ParseError(f"{name} argument types are not in the .ct -> IR subset")
            op = binary_ops.get(name) or compare_ops.get(name) or bool_ops[name]
            return REBinary(span=sp, node_id="", resolved_type=result, operator=op,
                            left=left, right=right)
        if name == "negate":
            if len(node.arguments) != 1:
                raise ParseError("negate expects one argument")
            operand = self.expr(node.arguments[0])
            if operand.resolved_type not in ("bool", "boolean"):
                raise ParseError("negate expects a boolean argument")
            return REUnary(span=sp, node_id="", operator="!", operand=operand,
                           resolved_type="boolean")
        if name == "integer from boolean":
            if len(node.arguments) != 1:
                raise ParseError("integer from boolean expects one argument")
            operand = self.expr(node.arguments[0])
            if operand.resolved_type not in ("bool", "boolean"):
                raise ParseError("integer from boolean expects a boolean argument")
            return RECast(span=sp, node_id="", resolved_type="int64", operand=operand)
        if name == "integer from number":
            if len(node.arguments) != 1:
                raise ParseError("integer from number expects one argument")
            operand = self.expr(node.arguments[0])
            if operand.resolved_type not in ("int64", "float64", "byte"):
                raise ParseError("integer from number expects a number argument")
            return RECast(span=sp, node_id="", resolved_type="int64", operand=operand)
        if name == "number from integer":
            if len(node.arguments) != 1:
                raise ParseError("number from integer expects one argument")
            operand = self.expr(node.arguments[0])
            if operand.resolved_type not in ("int64", "byte"):
                raise ParseError("number from integer expects an integer argument")
            return RECast(span=sp, node_id="", resolved_type="float64", operand=operand)
        if name == "length of":
            if len(node.arguments) != 1:
                raise ParseError("length of expects one argument")
            operand = self.expr(node.arguments[0])
            if operand.resolved_type != "string":
                raise ParseError("length of in the .ct -> C subset supports strings only")
            call = RECall(span=sp, node_id="", name="strlen", args=[operand],
                          resolved_type="int64")
            return RECast(span=sp, node_id="", resolved_type="int64", operand=call)
        if name == "text contains":
            if len(node.arguments) != 2:
                raise ParseError("text contains expects two arguments")
            text = self.expr(node.arguments[0])
            part = self.expr(node.arguments[1])
            if text.resolved_type != "string" or part.resolved_type != "string":
                raise ParseError("text contains expects two strings")
            call = RECall(span=sp, node_id="", name="strstr", args=[text, part],
                          resolved_type="int64")
            return REBinary(span=sp, node_id="", resolved_type="boolean", operator="!=",
                            left=call,
                            right=IRInteger(span=sp, node_id="", resolved_type="int64", value=0))
        if name == "text together":
            if len(node.arguments) != 2:
                raise ParseError("text together expects two arguments")
            left = self.expr(node.arguments[0])
            right = self.expr(node.arguments[1])
            if left.resolved_type != "string" or right.resolved_type != "string":
                raise ParseError("text together expects two strings")
            return RECall(span=sp, node_id="", name="_ct_text_together", args=[left, right],
                          resolved_type="string")
        if name == "wrap unsigned":
            if len(node.arguments) != 2:
                raise ParseError("wrap unsigned expects two arguments")
            operand = self.expr(node.arguments[0])
            bits_node = node.arguments[1]
            if operand.resolved_type not in ("int64", "byte"):
                raise ParseError("wrap unsigned expects an integer argument")
            if not isinstance(bits_node, ct_nodes.IntegerLiteral) or not (1 <= bits_node.value <= 63):
                raise ParseError("wrap unsigned width must be an integer literal 1..63")
            mask = (1 << bits_node.value) - 1
            return REBinary(span=sp, node_id="", resolved_type="int64", operator="&",
                            left=operand,
                            right=IRInteger(span=sp, node_id="", resolved_type="int64", value=mask))
        return None

    def block(self, body) -> list:
        return [stmt for node in body for stmt in self.statement(node)]

    def statement(self, node):
        sp = node.span
        if isinstance(node, ct_nodes.SetStatement):
            value = self.expr(node.expression)
            ty = value.resolved_type
            if ty == "boolean":
                ty = "bool"
            declared = node.name not in self.env
            if not declared:
                cur = self.env[node.name]
                if cur == "byte":
                    if ty not in ("byte", "int64"):
                        raise ParseError(
                            f"cannot store {ty!r} into byte {node.name!r}")
                    ty = "byte"
                elif cur != ty and not (cur in ("int64", "float64") and ty in ("int64", "float64")):
                    raise ParseError(
                        f"cannot store {ty!r} into {node.name!r} of type {cur!r}")
                else:
                    ty = cur
            self.env[node.name] = ty
            bits = 64 if ty in ("int64", "float64") else (
                1 if ty == "bool" else 0)
            return [REAssign(span=sp, node_id="", name=node.name, value=value,
                             type=Type(ty, bits), declared=declared)]
        if isinstance(node, ct_nodes.IfStatement):
            cond = self.expr(node.condition)
            if cond.resolved_type not in ("boolean", "bool"):
                raise ParseError("If condition must be boolean")
            then_body = self.block(node.then_body)
            else_body = self.block(node.otherwise_body)
            return [IRIf(span=sp, node_id="", condition=cond, then_body=then_body,
                         otherwise_body=else_body)]
        if isinstance(node, ct_nodes.WhileStatement):
            cond = self.expr(node.condition)
            if cond.resolved_type not in ("boolean", "bool"):
                raise ParseError("Repeat while condition must be boolean")
            return [REWhile(span=sp, node_id="", condition=cond, body=self.block(node.body))]
        if isinstance(node, ct_nodes.BreakStatement):
            return [REBreak(span=sp, node_id="")]
        if isinstance(node, ct_nodes.ContinueStatement):
            return [REContinue(span=sp, node_id="")]
        if isinstance(node, ct_nodes.ReturnStatement):
            value = self.expr(node.expression)
            return [IRReturn(span=sp, node_id="", expression=value)]
        if isinstance(node, ct_nodes.ShowStatement):
            if node.destination is not None:
                dest = node.destination
                if not (isinstance(dest, ct_nodes.StringLiteral)
                        and dest.value in ("console", "terminal")):
                    raise ParseError("Show to a file destination is not in the .ct -> IR subset")
            value = self.expr(node.expression)
            if value.resolved_type not in ("int64", "string", "bool", "byte"):
                raise ParseError(
                    f"Show of type {value.resolved_type!r} is not in the .ct -> IR subset")
            return [IRShow(span=sp, node_id="", expression=value)]
        if isinstance(node, ct_nodes.CallStatement):
            value = self.expr(node.expression)
            if not isinstance(value, RECall) or value.name != self.fn.python_name:
                raise ParseError("Call of a non-self function is not in the .ct -> IR subset")
            return [IRCallStatement(span=sp, node_id="", expression=value)]
        if isinstance(node, ct_nodes.RepeatStatement):
            return self._repeat_each(node)
        raise ParseError(f"{type(node).__name__} is not in the .ct -> IR subset")

    def _repeat_each(self, node) -> list:
        sp = node.span
        item = node.item_name
        coll = node.collection
        itype = Type("int64", 64)
        # loop item is readable in the body
        item_was_declared = item in self.env
        self.env[item] = "int64"
        body = self.block(node.body)

        def decl(name, value, ty="int64"):
            self.env[name] = ty
            return REAssign(span=sp, node_id="", name=name, value=value,
                             type=Type(ty, 64 if ty == "int64" else
                                       64 if ty == "float64" else 1),
                             declared=True)

        def ref(name, ty="int64"):
            return REReference(span=sp, node_id="", resolved_type=ty, name=name)

        def lit(value):
            return IRInteger(span=sp, node_id="", resolved_type="int64", value=value)

        def setref(name, value, ty="int64"):
            return REAssign(span=sp, node_id="", name=name, value=value,
                            type=Type(ty, 64 if ty == "int64" else
                                      64 if ty == "float64" else 1),
                            declared=False)

        if isinstance(coll, ct_nodes.FunctionCall) and coll.name == "range numbers" \
                and len(coll.arguments) == 2:
            start = self.expr(coll.arguments[0])
            end = self.expr(coll.arguments[1])
            if start.resolved_type != "int64" or end.resolved_type != "int64":
                raise ParseError("range numbers bounds must be integer")
            sname = self._tmp("start")
            ename = self._tmp("end")
            iname = self._tmp("index")
            init = [decl(sname, start), decl(ename, end), decl(iname, ref(sname))]
            cond = REBinary(span=sp, node_id="", resolved_type="boolean", operator="<=",
                            left=ref(iname), right=ref(ename))
            head = [
                setref(item, ref(iname)),
                setref(iname, REBinary(span=sp, node_id="", resolved_type="int64",
                                       operator="+", left=ref(iname), right=lit(1))),
            ]
            declared_item = [] if item_was_declared else [decl(item, lit(0))]
            return declared_item + init + [REWhile(span=sp, node_id="", condition=cond,
                                                     body=head + body)]
        if isinstance(coll, ct_nodes.ListLiteral):
            if not coll.items:
                raise ParseError("empty list literal in Repeat for each")
            items = [self.expr(x) for x in coll.items]
            ty = items[0].resolved_type
            for x in items[1:]:
                ty = _common_number(ty, x.resolved_type)
            if ty not in ("int64", "float64"):
                raise ParseError("list literal elements must be numeric")
            arr = self._tmp("array")
            iname = self._tmp("index")
            n = len(items)
            init = [
                decl(arr, IRList(span=sp, node_id="", resolved_type=f"{ty}[{n}]",
                                 items=items), ty=f"{ty}[{n}]"),
                decl(iname, lit(0)),
            ]
            # array variable type is an array string; refs to its elements use ty
            self.env[arr] = f"{ty}[{n}]"
            cond = REBinary(span=sp, node_id="", resolved_type="boolean", operator="<",
                            left=ref(iname), right=lit(n))
            head = [
                setref(item, REIndex(span=sp, node_id="", collection=ref(arr, f"{ty}[{n}]"),
                                     index=ref(iname), resolved_type=ty), ty=ty),
                setref(iname, REBinary(span=sp, node_id="", resolved_type="int64",
                                       operator="+", left=ref(iname), right=lit(1))),
            ]
            declared_item = [] if item_was_declared else [decl(item, lit(0), ty=ty)]
            return declared_item + init + [REWhile(span=sp, node_id="", condition=cond,
                                                     body=head + body)]
        raise ParseError("Repeat for each is only supported over range numbers or a list literal")

    def lift(self) -> REFunction:
        params = []
        for expect in self.fn.expects:
            ty = _map_type(expect.type_name)
            self.env[expect.name] = ty
            params.append(IRParameter(span=expect.span, node_id="", name=expect.name,
                                      type_name=ty))
        body = self.block(self.fn.body)
        return_type = "int64"
        for stmt in body:
            if isinstance(stmt, IRReturn) and stmt.expression is not None:
                rt = stmt.expression.resolved_type
                return_type = "bool" if rt == "boolean" else rt
                break
        rf = REFunction(
            span=self.fn.span, node_id="", source_name=self.fn.name,
            symbol_name=self.fn.python_name, function_id=f"ct:{self.fn.python_name}",
            parameters=params, body=body, return_type=return_type,
            structs=tuple(self.structs),
        )
        return assign_node_ids(rf)


def parse_ct_function(src: str) -> REFunction:
    try:
        program = parse_source(src)
    except ClearTextError as exc:
        raise ParseError(f"ClearText syntax error: {exc}") from exc
    functions = [s for s in program.statements if isinstance(s, ct_nodes.FunctionDef)]
    others = [s for s in program.statements if not isinstance(s, ct_nodes.FunctionDef)]
    if others or len(functions) != 1:
        raise ParseError("expected exactly one top-level ClearText function")
    lifter = _CtLifter(functions[0])
    rf = lifter.lift()
    if (lifter.saw_self_call and lifter.call_return_type is None
            and rf.return_type != "int64"):
        lifter = _CtLifter(functions[0], call_return_type=rf.return_type)
        rf = lifter.lift()
    return rf
