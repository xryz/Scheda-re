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
    IRBoolean, IRFloat, IRIf, IRInteger, IRParameter, IRReturn,
    REAssign, REBinary, REBreak, RECast, REContinue, REReference, REFunction, REWhile,
    Type, assign_node_ids,
)

from cleartext import ast_nodes as ct_nodes  # noqa: E402
from cleartext.errors import ClearTextError  # noqa: E402
from cleartext.parser import parse_source  # noqa: E402


def _map_type(type_name: str) -> str:
    mapping = {"integer": "int64", "number": "float64", "float": "float64",
               "boolean": "bool", "bool": "bool"}
    if type_name in mapping:
        return mapping[type_name]
    raise ParseError(f"ClearText type {type_name!r} is not in the .ct -> IR subset")


def _common_number(a: str, b: str) -> str:
    if a == b and a in ("int64", "float64"):
        return a
    if a in ("int64", "float64") and b in ("int64", "float64"):
        return "float64"
    raise ParseError(f"incompatible operands {a!r} and {b!r} in .ct -> IR lift")


class _CtLifter:
    def __init__(self, fn: ct_nodes.FunctionDef):
        self.fn = fn
        self.env: dict[str, str] = {}

    def expr(self, node):
        sp = node.span
        if isinstance(node, ct_nodes.IntegerLiteral):
            return IRInteger(span=sp, node_id="", resolved_type="int64", value=node.value)
        if isinstance(node, ct_nodes.FloatLiteral):
            return IRFloat(span=sp, node_id="", resolved_type="float64", value=node.value)
        if isinstance(node, ct_nodes.BooleanLiteral):
            return IRBoolean(span=sp, node_id="", resolved_type="boolean", value=node.value)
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
            raise ParseError("function calls are not in the .ct -> IR subset")
        if isinstance(node, ct_nodes.StringLiteral):
            raise ParseError("string literals are not in the .ct -> IR subset")
        raise ParseError(f"{type(node).__name__} is not in the .ct -> IR subset")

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
                if cur != ty and not (cur in ("int64", "float64") and ty in ("int64", "float64")):
                    raise ParseError(
                        f"cannot store {ty!r} into {node.name!r} of type {cur!r}")
                ty = cur
            self.env[node.name] = ty
            return [REAssign(span=sp, node_id="", name=node.name, value=value,
                             type=Type(ty, 64 if ty == "int64" else
                                       64 if ty == "float64" else 1),
                             declared=declared)]
        if isinstance(node, ct_nodes.IfStatement):
            cond = self.expr(node.condition)
            if cond.resolved_type != "boolean":
                raise ParseError("If condition must be boolean")
            then_body = self.block(node.then_body)
            else_body = self.block(node.otherwise_body)
            return [IRIf(span=sp, node_id="", condition=cond, then_body=then_body,
                         otherwise_body=else_body)]
        if isinstance(node, ct_nodes.WhileStatement):
            cond = self.expr(node.condition)
            if cond.resolved_type != "boolean":
                raise ParseError("Repeat while condition must be boolean")
            return [REWhile(span=sp, node_id="", condition=cond, body=self.block(node.body))]
        if isinstance(node, ct_nodes.BreakStatement):
            return [REBreak(span=sp, node_id="")]
        if isinstance(node, ct_nodes.ContinueStatement):
            return [REContinue(span=sp, node_id="")]
        if isinstance(node, ct_nodes.ReturnStatement):
            value = self.expr(node.expression)
            return [IRReturn(span=sp, node_id="", expression=value)]
        raise ParseError(f"{type(node).__name__} is not in the .ct -> IR subset")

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
            parameters=params, body=body, return_type=return_type, structs=(),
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
    return _CtLifter(functions[0]).lift()
