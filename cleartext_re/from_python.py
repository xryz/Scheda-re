"""Python front-end — lift a Python function into the same RE IR the C front-end builds.

The point: one IR, many languages. A Python function parsed here can be emitted to ClearText
(`ct`), Python, C or Zig by the existing emitters, so Python becomes another source language
for the `translation-ct` idea rather than a separate pipeline.

Honest subset (anything else raises ParseError rather than being approximated):

  * one top-level `def` per source string (a module docstring is ignored);
  * parameters and locals are typed: annotation -> RE type (`int` -> int32, `float` ->
    float64, `bool` -> bool, `str` -> string; RE names like `uint8` accepted too). An
    unannotated parameter or unknown name is refused — this front-end does not guess types;
  * expressions: int/float/bool constants, names, binary `+ - * /` (Python `/` is true
    division -> float64), unary `- !`, comparisons `== != < <= > >=`, calls to the function
    itself (or to a name in `known_functions` mapping);
  * statements: assignment (incl. annotated), augmented `+= -= *=`, `return`, `if`/`elif`/
    `else`, `while`, expression statements that are docstrings (ignored), `pass` (ignored);
  * refused: `for`, `import`, `class`, `lambda`, comprehensions, `//` and `%`, bitwise ops,
    `and`/`or`, chained comparisons, starred args, closures, multiple targets, anything with
    side effects this IR cannot represent.

Python has no integer widths; `int` maps to int32 and the lift records that choice, so a
reimplementation is only exact for values within int32 (the PROVENANCE note says so).
"""
from __future__ import annotations

import ast

from .from_c import ParseError
from .ir import (
    IRBinary, IRBoolean, IRFloat, IRIf, IRInteger, IRParameter, IRReference, IRReturn,
    RECall, REAssign, REBinary, REBreak, REContinue, REReference, REUnary, REWhile, REFunction, SourceSpan, Type,
    assign_node_ids,
)


_ANNOTATIONS = {
    "int": "int32",
    "float": "float64",
    "bool": "bool",
    "str": "string",
    "int8": "int8", "int16": "int16", "int32": "int32", "int64": "int64",
    "uint8": "uint8", "uint16": "uint16", "uint32": "uint32", "uint64": "uint64",
    "float32": "float32", "float64": "float64",
}

_BINOPS = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
}

_CMPOPS = {
    ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}


def _span(node: ast.AST) -> SourceSpan:
    line = getattr(node, "lineno", 0)
    col = getattr(node, "col_offset", 0) + 1
    end_col = getattr(node, "end_col_offset", None)
    length = max(1, (end_col - (col - 1))) if end_col is not None else 1
    return SourceSpan(line=line, column=col, length=length)


def _type_of_annotation(node: ast.AST | None, where: str) -> str:
    if node is None:
        raise ParseError(f"{where} has no type annotation")
    if isinstance(node, ast.Name) and node.id in _ANNOTATIONS:
        return _ANNOTATIONS[node.id]
    if isinstance(node, ast.Subscript):
        raise ParseError(f"{where}: generic annotations are not supported")
    raise ParseError(f"{where}: unsupported annotation {ast.dump(node)}")


def _is_int(ty: str) -> bool:
    return ty in ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64")


def _is_float(ty: str) -> bool:
    return ty in ("float32", "float64")


def _common(a: str, b: str) -> str:
    if a == b:
        return a
    if _is_float(a) or _is_float(b):
        return "float64"
    raise ParseError(f"incompatible operand types {a!r} and {b!r}")


class _Lifter:
    def __init__(self, fn: ast.FunctionDef, known_functions: dict[str, str] | None = None):
        self.fn_node = fn
        self.known = dict(known_functions or {})
        self.return_type = "int32"
        self.env: dict[str, str] = {}

    # ------------------------------------------------------------------ expressions
    def expr(self, node: ast.AST):
        sp = _span(node)
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, bool):
                return IRBoolean(span=sp, node_id="", resolved_type="bool", value=v)
            if isinstance(v, int):
                return IRInteger(span=sp, node_id="", resolved_type="int32", value=v)
            if isinstance(v, float):
                return IRFloat(span=sp, node_id="", resolved_type="float64", value=v)
            raise ParseError(f"constant of type {type(v).__name__} is not in the subset")
        if isinstance(node, ast.Name):
            if node.id not in self.env:
                raise ParseError(f"unknown name {node.id!r}")
            return REReference(span=sp, node_id="", resolved_type=self.env[node.id],
                               name=node.id)
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                op = "&&"
            elif isinstance(node.op, ast.Or):
                op = "||"
            else:
                raise ParseError("unsupported boolean operator")
            vals = [self.expr(v) for v in node.values]
            for v in vals:
                if getattr(v, "resolved_type", "") != "bool":
                    raise ParseError("boolean operator operands must be boolean")
            acc = vals[0]
            for v in vals[1:]:
                acc = REBinary(span=sp, node_id="", resolved_type="bool", operator=op,
                               left=acc, right=v)
            return acc
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.USub):
                op = "-"
            elif isinstance(node.op, ast.Not):
                op = "!"
            else:
                raise ParseError("unsupported unary operator")
            operand = self.expr(node.operand)
            ty = "bool" if op == "!" else getattr(operand, "resolved_type", "int32")
            return REUnary(span=sp, node_id="", resolved_type=ty, operator=op, operand=operand)
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _BINOPS:
                raise ParseError(f"binary operator {type(node.op).__name__} is not in the subset")
            op = _BINOPS[type(node.op)]
            left = self.expr(node.left)
            right = self.expr(node.right)
            lt = getattr(left, "resolved_type", "")
            rt = getattr(right, "resolved_type", "")
            if op == "/":
                if not (_is_int(lt) or _is_float(lt)) or not (_is_int(rt) or _is_float(rt)):
                    raise ParseError("division requires numeric operands")
                ty = "float64"
            else:
                ty = _common(lt, rt)
            return REBinary(span=sp, node_id="", resolved_type=ty, operator=op,
                            left=left, right=right)
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1 or len(node.comparators) != 1:
                raise ParseError("chained comparisons are not in the subset")
            op = _CMPOPS.get(type(node.ops[0]))
            if op is None:
                raise ParseError("comparison operator is not in the subset")
            left = self.expr(node.left)
            right = self.expr(node.comparators[0])
            lt = getattr(left, "resolved_type", "")
            rt = getattr(right, "resolved_type", "")
            if _common(lt, rt) is None:
                raise ParseError("incomparable types")
            return REBinary(span=sp, node_id="", resolved_type="bool", operator=op,
                            left=left, right=right)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ParseError("only direct calls to named functions are supported")
            if node.keywords:
                raise ParseError("keyword arguments are not in the subset")
            name = node.func.id
            ret = self.known.get(name)
            if name == self.fn_node.name:
                ret = self.return_type
            if ret is None:
                raise ParseError(f"call to unknown function {name!r}")
            args = [self.expr(a) for a in node.args]
            return RECall(span=sp, node_id="", resolved_type=ret, name=name, args=args)
        raise ParseError(f"expression {type(node).__name__} is not in the subset")

    # ------------------------------------------------------------------ statements
    def block(self, body: list[ast.stmt]) -> list:
        out = []
        for s in body:
            out.extend(self.statement(s))
        return out

    def _check_value_type(self, declared: str, value) -> str:
        vt = getattr(value, "resolved_type", "")
        if vt == declared:
            return declared
        if _is_int(vt) and _is_int(declared):
            return declared
        if _is_float(vt) and _is_float(declared):
            return declared
        raise ParseError(f"cannot store {vt!r} into {declared!r}")

    def statement(self, s: ast.stmt) -> list:
        sp = _span(s)
        if isinstance(s, ast.Pass):
            return []
        if isinstance(s, ast.Expr):
            if isinstance(s.value, ast.Constant) and isinstance(s.value.value, str):
                return []                      # docstring
            raise ParseError("expression statements are not in the subset")
        if isinstance(s, ast.Return):
            if s.value is None:
                return [IRReturn(span=sp, node_id="", expression=None)]
            value = self.expr(s.value)
            vt = getattr(value, "resolved_type", "")
            if vt != self.return_type and not (
                    (_is_int(vt) and _is_int(self.return_type))
                    or (_is_float(vt) and _is_float(self.return_type))):
                raise ParseError(f"return {vt!r} from {self.return_type!r} function")
            return [IRReturn(span=sp, node_id="", expression=value)]
        if isinstance(s, ast.AnnAssign):
            if not isinstance(s.target, ast.Name) or s.value is None:
                raise ParseError("only `x: T = expr` is in the subset")
            ty = _type_of_annotation(s.annotation, "variable annotation")
            value = self.expr(s.value)
            self._check_value_type(ty, value)
            self.env[s.target.id] = ty
            t = Type("bool", 1) if ty == "bool" else Type(ty, 0 if ty == "string" else
                                                          int("".join(c for c in ty if c.isdigit())))
            return [REAssign(span=sp, node_id="", name=s.target.id, value=value,
                             type=t, declared=True)]
        if isinstance(s, ast.Assign):
            if len(s.targets) != 1 or not isinstance(s.targets[0], ast.Name):
                raise ParseError("only a single Name target is in the subset")
            name = s.targets[0].id
            value = self.expr(s.value)
            vt = getattr(value, "resolved_type", "")
            declared = name not in self.env
            if name in self.env:
                vt = self._check_value_type(self.env[name], value)
            else:
                self.env[name] = vt
            ty = vt
            t = Type("bool", 1) if ty == "bool" else Type(ty, 0 if ty == "string" else
                                                          int("".join(c for c in ty if c.isdigit())))
            return [REAssign(span=sp, node_id="", name=name, value=value, type=t,
                             declared=declared)]
        if isinstance(s, ast.AugAssign):
            if not isinstance(s.target, ast.Name) or type(s.op) not in _BINOPS:
                raise ParseError("augmented assignment is only supported for names with + - *")
            name = s.target.id
            if name not in self.env:
                raise ParseError(f"augmented assignment to unknown name {name!r}")
            op = _BINOPS[type(s.op)]
            ref = REReference(span=sp, node_id="", resolved_type=self.env[name], name=name)
            rhs = self.expr(s.value)
            ty = _common(self.env[name], getattr(rhs, "resolved_type", ""))
            if op == "/":
                ty = "float64"
            value = REBinary(span=sp, node_id="", resolved_type=ty, operator=op,
                             left=ref, right=rhs)
            t = Type("bool", 1) if ty == "bool" else Type(ty, 0 if ty == "string" else
                                                          int("".join(c for c in ty if c.isdigit())))
            return [REAssign(span=sp, node_id="", name=name, value=value, type=t,
                             declared=False)]
        if isinstance(s, ast.If):
            cond = self.expr(s.test)
            ct = getattr(cond, "resolved_type", "")
            if ct != "bool":
                raise ParseError("if condition must be boolean")
            then_body = self.block(s.body)
            else_body = self.block(s.orelse)
            return [IRIf(span=sp, node_id="", condition=cond, then_body=then_body,
                         otherwise_body=else_body)]
        if isinstance(s, ast.Break):
            return [REBreak(span=sp, node_id="")]
        if isinstance(s, ast.Continue):
            return [REContinue(span=sp, node_id="")]
        if isinstance(s, ast.While):
            cond = self.expr(s.test)
            if getattr(cond, "resolved_type", "") != "bool":
                raise ParseError("while condition must be boolean")
            return [REWhile(span=sp, node_id="", condition=cond, body=self.block(s.body))]
        if isinstance(s, ast.For):
            if s.orelse:
                raise ParseError("for-else is not in the subset")
            if not isinstance(s.target, ast.Name):
                raise ParseError("for target must be a single name")
            it = s.iter
            if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name)
                    and it.func.id == "range" and not it.keywords
                    and 1 <= len(it.args) <= 3):
                raise ParseError("for is only supported over range(start, stop[, step])")
            name = s.target.id
            args = [self.expr(a) for a in it.args]
            for a in args:
                if getattr(a, "resolved_type", "") != "int32":
                    raise ParseError("range arguments must be int32 integers")
            if len(args) == 1:
                start = IRInteger(span=sp, node_id="", resolved_type="int32", value=0)
                stop = args[0]
                step = 1
            elif len(args) == 2:
                start, stop, step = args[0], args[1], 1
            else:
                try:
                    step_value = ast.literal_eval(it.args[2])
                except Exception:
                    step_value = None
                if step_value not in (1, -1):
                    raise ParseError("range step is only supported as 1 or -1")
                start, stop, step = args[0], args[1], step_value
            existed = name in self.env
            if existed and self.env[name] != "int32":
                raise ParseError(f"for target {name!r} is not int32")
            self.env[name] = "int32"
            cur_name = f"__for_cur_{name}"
            while cur_name in self.env:
                cur_name += "_"
            self.env[cur_name] = "int32"
            itype = Type("int32", 32)
            init = REAssign(span=sp, node_id="", name=name, value=start, type=itype,
                            declared=not existed)
            init_cur = REAssign(span=sp, node_id="", name=cur_name, value=start, type=itype,
                                declared=True)
            cur_ref = lambda: REReference(span=sp, node_id="", resolved_type="int32",
                                          name=cur_name)
            op = "<" if step > 0 else ">"
            cond = REBinary(span=sp, node_id="", resolved_type="bool", operator=op,
                            left=cur_ref(), right=stop)
            set_i = REAssign(span=sp, node_id="", name=name, type=itype, declared=False,
                             value=cur_ref())
            inc = REAssign(span=sp, node_id="", name=cur_name, type=itype, declared=False,
                           value=REBinary(span=sp, node_id="", resolved_type="int32",
                                          operator="+" if step > 0 else "-",
                                          left=cur_ref(),
                                          right=IRInteger(span=sp, node_id="",
                                                          resolved_type="int32", value=1)))
            body = [set_i, inc] + self.block(s.body)
            return [init, init_cur, REWhile(span=sp, node_id="", condition=cond, body=body)]
        raise ParseError(f"statement {type(s).__name__} is not in the subset")

    def lift(self) -> REFunction:
        fn = self.fn_node
        self.return_type = _type_of_annotation(fn.returns, "return annotation") \
            if fn.returns is not None else "int32"
        params: list[IRParameter] = []
        for a in fn.args.args:
            if a.annotation is None:
                raise ParseError(f"parameter {a.arg!r} has no type annotation")
            ty = _type_of_annotation(a.annotation, f"parameter {a.arg!r}")
            self.env[a.arg] = ty
            params.append(IRParameter(span=_span(a), node_id="", name=a.arg, type_name=ty))
        if fn.args.vararg or fn.args.kwarg or fn.args.kwonlyargs or fn.args.defaults:
            raise ParseError("default/var/keyword-only parameters are not in the subset")
        body = self.block(fn.body)
        # A Python function may fall off the end; the IR body just ends. `emit_ct` will
        # refuse unless there is a top-level return or a single-exit lowering, which is
        # the same honesty rule as the C front-end.
        rf = REFunction(
            span=_span(fn),
            node_id="",
            source_name=fn.name,
            symbol_name=fn.name,
            function_id=f"py:{fn.name}",
            parameters=params,
            body=body,
            return_type=self.return_type,
            structs=(),
        )
        return assign_node_ids(rf)


def parse_python_function(src: str, known_functions: dict[str, str] | None = None) -> REFunction:
    tree = ast.parse(src)
    body = [n for n in tree.body
            if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                    and isinstance(n.value.value, str))]
    if len(body) != 1 or not isinstance(body[0], ast.FunctionDef):
        raise ParseError("expected exactly one top-level function definition")
    return _Lifter(body[0], known_functions).lift()
