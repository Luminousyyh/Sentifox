"""Shared test paths and subprocess helpers (offline only)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


@pytest.fixture()
def data_dir_env(tmp_path):
    """Isolated SENTIFOX_DATA_DIR so tests never touch ~/.sentifox."""
    env = os.environ.copy()
    env["SENTIFOX_DATA_DIR"] = str(tmp_path / "sentifox-data")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(SRC)
    return env


def run_python(args, *, cwd, env, timeout=120):
    """Run a python subprocess with UTF-8 output and no network assertions."""
    return subprocess.run(
        [sys.executable, *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
