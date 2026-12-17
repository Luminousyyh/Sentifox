"""Legacy import shim for ``config``.

Configuration now lives in :mod:`sentifox.core.config`. Importing this module
has the same side effects as the package module: none on disk or network.
"""
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sentifox.core.config import *  # noqa: F401,F403,E402
from sentifox.core.config import __all__ as _sentifox_config_all  # noqa: E402

__all__ = list(_sentifox_config_all)
