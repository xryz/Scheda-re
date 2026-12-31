"""S5 first slice: Ghidra-style decompiler output -> the C subset -> IR.

A decompiled function is not quite C. It carries comments and WARNING lines, calling
convention qualifiers, and Ghidra's own width-typed aliases (undefined4, uint, ulong,
byte ...). The normaliser maps every alias *by width and signedness* and nothing else:

    undefined/undefined1 -> uint8_t     undefined2 -> uint16_t
    undefined4           -> uint32_t    undefined8 -> uint64_t
    byte -> uint8_t   sbyte -> int8_t   uchar -> uint8_t   ushort -> uint16_t
    uint -> uint32_t  ulong -> uint64_t longlong -> int64_t ulonglong -> uint64_t
    word -> uint16_t  dword -> uint32_t qword -> uint64_t

Anything the C front-end cannot lift (pointers, goto, unknown types) is still refused by
`parse_function` with a ParseError — the normaliser renames types, it never approximates.
"""
from __future__ import annotations

import re

from .from_c import ParseError, parse_function  # re-exported for callers

_TYPE_ALIASES = {
    "undefined": "uint8_t",
    "undefined1": "uint8_t",
    "undefined2": "uint16_t",
    "undefined4": "uint32_t",
    "undefined8": "uint64_t",
    "byte": "uint8_t",
    "sbyte": "int8_t",
    "uchar": "uint8_t",
    "ushort": "uint16_t",
    "uint": "uint32_t",
    "ulong": "uint64_t",
    "longlong": "int64_t",
    "ulonglong": "uint64_t",
    "word": "uint16_t",
    "dword": "uint32_t",
    "qword": "uint64_t",
}

_QUALIFIERS = re.compile(
    r"\b(__fastcall|__stdcall|__cdecl|__thiscall|__vectorcall|FAR|NEAR)\b\s*"
)

_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def normalize(text: str) -> str:
    """Strip decompiler noise and map width aliases; leave everything else intact."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", " ", text)
    lines = [
        ln for ln in text.splitlines()
        if not ln.strip().startswith(("WARNING:", "NOTE:", "INFO:"))
    ]
    text = "\n".join(lines)
    text = _QUALIFIERS.sub("", text)
    text = _IDENT.sub(lambda m: _TYPE_ALIASES.get(m.group(0), m.group(0)), text)
    return text


def parse_decompiled_function(text: str):
    return parse_function(normalize(text))


__all__ = ["normalize", "parse_decompiled_function", "ParseError"]
