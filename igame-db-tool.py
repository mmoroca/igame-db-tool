#!/usr/bin/env python3
"""Direct launcher for iGame Database Tool (runs GUI with no arguments, or CLI subcommands)."""

from ig_tool.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
