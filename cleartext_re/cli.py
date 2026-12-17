"""cleartext_re CLI — lift a C file and print the reimplementation."""
from __future__ import annotations

import argparse
import sys

from . import emit, parse_function


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="cleartext_re")
    p.add_argument("cmd", choices=["from-c", "from-decompiled"])
    p.add_argument("path")
    p.add_argument("--emit", default="python", choices=["ct", "python", "zig", "c"])
    a = p.parse_args(argv)

    src = open(a.path).read()
    if a.cmd == "from-decompiled":
        from .from_decompiler import parse_decompiled_function
        fn = parse_decompiled_function(src)
    else:
        fn = parse_function(src)
    try:
        sys.stdout.write(emit(fn, a.emit))
    except NotImplementedError as e:
        print(f"{a.emit}: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
