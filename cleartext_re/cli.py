"""cleartext_re CLI — lift a C file and print the reimplementation."""
from __future__ import annotations

import argparse
import sys

from . import emit, parse_function


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="cleartext_re")
    p.add_argument("cmd", choices=["from-c"])
    p.add_argument("path")
    p.add_argument("--emit", default="python", choices=["python", "zig", "c"])
    a = p.parse_args(argv)

    src = open(a.path).read()
    fn = parse_function(src)
    try:
        sys.stdout.write(emit(fn, a.emit))
    except NotImplementedError as e:
        print(f"{a.emit}: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
