"""Allow running the package via `python3 -m ig_tool`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
