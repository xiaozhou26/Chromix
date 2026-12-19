#!/usr/bin/env python3
"""Validate exact Windows159 host generators and prepare the fresh Crubit tool."""
from __future__ import annotations

from windows157_tools import main
from windows_releases import WINDOWS159

if __name__ == "__main__":
    raise SystemExit(main(WINDOWS159))
