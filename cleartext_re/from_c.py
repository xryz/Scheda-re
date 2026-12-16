"""Tiny C front-end for the vertical slice.

Recognises a small, honest subset: one function, scalar parameters and locals, integer and
float literals, + - * / % & | ^ << >> and comparisons, unary - ! ~, parentheses, calls,
if/else, while, return. Anything else raises ParseError rather than being approximated —
an RE front-end that quietly drops a construct is worse than one that refuses.
"""
from __future__ import annotations

import re

from .ir import (Assign, BinOp, Call, Const, Function, If, Raw, Return, Stmt, Type,
                 UnOp, Var, While, C_TYPES)


class ParseError(Exception):
    pass


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>0[xX][0-9a-fA-F]+|\d+\.\d+|\d+)
  | (?P<ident>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<op><<|>>|<=|>=|==|!=|&&|\|\||[+\-*/%&|^~!<>=,;(){}\[\].])
""", re.X)


def tokenize(text: str) -> list[str]:
    out, i = [], 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if not m:
            raise ParseError(f"cannot tokenize at {text[i:i+12]!r}")
        i = m.end()
        if m.lastgroup != "ws":
            out.append(m.group())
    return out


class P:
    def __init__(self, toks: list[str]):
        self.t = toks
        self.i = 0

    def peek(self, k: int = 0) -> str:
        return self.t[self.i + k] if self.i + k < len(self.t) else ""

    def take(self, want: str | None = None) -> str:
        tok = self.peek()
        if want is not None and tok != want:
            raise ParseError(f"expected {want!r}, got {tok!r}")
        self.i += 1
        return tok

    # ---- types
    def is_type_start(self) -> bool:
        return self.peek() in ("void", "bool", "_Bool", "char", "short", "int", "long",
                               "unsigned", "signed", "float", "double", "size_t",
                               "int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t",
                               "uint32_t", "int64_t", "uint64_t")

    def parse_type(self) -> Type:
        parts = []
        while self.peek() in ("unsigned", "signed", "char", "short", "int", "long",
                              "float", "double", "void", "bool", "_Bool", "size_t",
                              "int8_t", "uint8_t", "int16_t", "uint16_t",
                              "int32_t", "uint32_t", "int64_t", "uint64_t"):
            parts.append(self.take())
            if parts[-1] in ("int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t",
                             "uint32_t", "int64_t", "uint64_t", "size_t", "bool",
                             "_Bool", "float", "double", "void", "char"):
                break
        key = " ".join(parts)
        if key not in C_TYPES:
            raise ParseError(f"unsupported type {key!r}")
        return C_TYPES[key]

    # ---- expressions
    def expr(self) -> Expr:
        return self.binary(0)

    PREC = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6,
            "<": 7, ">": 7, "<=": 7, ">=": 7, "<<": 8, ">>": 8,
            "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}

    def binary(self, min_prec: int) -> Expr:
        left = self.unary()
        while True:
            op = self.peek()
            if op not in self.PREC or self.PREC[op] < min_prec:
                return left
            self.take()
            right = self.binary(self.PREC[op] + 1)
            left = BinOp(op, left, right)

    def unary(self) -> Expr:
        tok = self.peek()
        if tok in ("-", "!", "~"):
            self.take()
            return UnOp(tok, self.unary())
        return self.primary()

    def primary(self) -> Expr:
        tok = self.take()
        if tok == "(":
            e = self.expr()
            self.take(")")
            return e
        if re.match(r"^(0[xX][0-9a-fA-F]+|\d+\.\d+|\d+)$", tok):
            val = int(tok, 0) if not tok.startswith(tok[0] + ".") and "." not in tok else float(tok)
            ty = Type("float64", 64) if isinstance(val, float) else Type("int32", 32)
            return Const(val, ty)
        if re.match(r"^[A-Za-z_]", tok):
            if self.peek() == "(":
                self.take("(")
                args = []
                if self.peek() != ")":
                    args.append(self.expr())
                    while self.peek() == ",":
                        self.take(",")
                        args.append(self.expr())
                self.take(")")
                return Call(tok, args)
            return Var(tok)
        raise ParseError(f"unexpected token {tok!r} in expression")


def parse_function(src: str) -> Function:
    p = P(tokenize(src))
    ret = p.parse_type()
    name = p.take()
    p.take("(")
    params: list[tuple[str, Type]] = []
    if p.peek() != ")":
        while True:
            if p.peek() == "void" and p.peek(1) == ")":
                p.take()
                break
            ty = p.parse_type()
            pname = p.take()
            params.append((pname, ty))
            if p.peek() == ",":
                p.take()
                continue
            break
    p.take(")")
    p.take("{")
    body = stmts(p, until="}")
    p.take("}")
    return Function(name, params, ret, body)


def stmts(p: P, until: str = "}") -> list[Stmt]:
    out: list[Stmt] = []
    while p.peek() and p.peek() != until:
        out.append(statement(p))
    return out


def statement(p: P) -> Stmt:
    tok = p.peek()
    if tok == "return":
        p.take()
        if p.peek() == ";":
            p.take(";")
            return Return(None)
        e = p.expr()
        p.take(";")
        return Return(e)
    if tok == "if":
        p.take(); p.take("(")
        cond = p.expr(); p.take(")")
        then = block_or_stmt(p)
        other: list[Stmt] = []
        if p.peek() == "else":
            p.take()
            other = block_or_stmt(p)
        return If(cond, then, other)
    if tok == "while":
        p.take(); p.take("(")
        cond = p.expr(); p.take(")")
        return While(cond, block_or_stmt(p))
    if tok == "{":
        p.take()
        body = stmts(p, until="}")
        p.take("}")
        return If(Const(1, Type("int32", 32)), body)   # block, kept simple
    if p.is_type_start():
        ty = p.parse_type()
        name = p.take()
        val: Expr | None = None
        if p.peek() == "=":
            p.take()
            val = p.expr()
        p.take(";")
        return Assign(name, val if val is not None else Const(0, ty), ty)
    # assignment or expression statement
    if re.match(r"^[A-Za-z_]", tok) and p.peek(1) == "=":
        name = p.take(); p.take("=")
        e = p.expr(); p.take(";")
        return Assign(name, e)
    raise ParseError(f"unsupported statement starting at {tok!r}")


def block_or_stmt(p: P) -> list[Stmt]:
    if p.peek() == "{":
        p.take()
        body = stmts(p, until="}")
        p.take("}")
        return body
    return [statement(p)]
