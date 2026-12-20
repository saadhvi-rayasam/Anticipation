"""Allow ``python -m anticipation``."""

import sys

from .cli import main

if __name__ == "__main__":
    # Sheet and source data contains non-ASCII characters (accents, dashes);
    # a Windows console defaults to cp1252 and would raise on printing them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    raise SystemExit(main())
