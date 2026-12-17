"""Legacy compatibility launcher for the Streamlit console.

Usage: ``streamlit run app.py`` (source checkout, no editable install needed).
The real application lives in ``sentifox.interfaces.web.app``.
"""
import os
import runpy
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

if __name__ == "__main__":
    runpy.run_module("sentifox.interfaces.web.app", run_name="__main__")
