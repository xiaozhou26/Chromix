#!/usr/bin/env python3
"""Prepare the explicitly authorized Windows159 native-PGO2 source build."""
from __future__ import annotations

from windows157_fresh import main
from windows_releases import WINDOWS159

if __name__ == "__main__":
    raise SystemExit(main(WINDOWS159))
