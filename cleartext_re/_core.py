"""Locate the ClearText core checkout and re-export what the RE IR extends.

ClearText-RE is an *extension* of the core: it imports the core's IR envelope and source
spans rather than redefining them, and it never edits the core. The checkout is found at
`$CLEARTEXT_CORE_SRC` (a path containing the `cleartext` package) or the default mirror
`/opt/cleartext-core/src` (Forgejo forgejo_admin/cleartext @ 96c7136).

The core declares `requires-python >= 3.12`; its IR modules are plain dataclasses and import
cleanly on 3.11, which is what this host runs. Only the IR surface is imported here, never
the compiler pipeline, so the version pin does not bite yet.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

CORE_SRC = Path(os.environ.get("CLEARTEXT_CORE_SRC", "/opt/cleartext-core/src"))

if CORE_SRC.is_dir():
    if str(CORE_SRC) not in sys.path:
        sys.path.insert(0, str(CORE_SRC))
else:
    raise ImportError(
        f"ClearText core checkout not found at {CORE_SRC}. "
        "Set CLEARTEXT_CORE_SRC to a checkout's src/ directory "
        "(clone: git clone <bundle> /opt/cleartext-core)."
    )

try:
    from cleartext.errors import SourceSpan
    from cleartext.ir import IRNode
except ImportError as exc:  # pragma: no cover - environment failure, not logic
    raise ImportError(
        f"cleartext package not importable from {CORE_SRC}: {exc}"
    ) from exc

__all__ = ["CORE_SRC", "IRNode", "SourceSpan"]
