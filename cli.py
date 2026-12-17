#!/usr/bin/env python3
"""Legacy compatibility launcher for a source checkout.

Keeps ``python cli.py ...`` working before ``pip install -e .`` has been run.
The real implementation lives in ``sentifox.interfaces.cli.main``.
"""
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sentifox.interfaces.cli.main import main  # noqa: E402

if __name__ == "__main__":
    main()
