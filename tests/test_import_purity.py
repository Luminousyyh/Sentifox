"""Import purity and architecture boundary checks."""
import ast
import os
from pathlib import Path

from conftest import ROOT, run_python

SRC = ROOT / "src"
HEAVY = {"torch", "transformers", "openai", "chromadb", "streamlit"}


def test_import_sentifox_and_cli_help_are_light(tmp_path):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONIOENCODING"] = "utf-8"
    code = (
        "import sys, sentifox, sentifox.interfaces.cli.main;"
        "print(','.join(sorted({m.split('.')[0] for m in sys.modules} & "
        "{'torch','transformers','openai','chromadb','streamlit'})))"
    )
    run = run_python(["-c", code], cwd=tmp_path, env=env)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == ""


def test_config_import_creates_no_directory(tmp_path):
    env = os.environ.copy()
    env["SENTIFOX_DATA_DIR"] = str(tmp_path / "not-created")
    env["PYTHONPATH"] = str(SRC)
    code = "import sentifox.core.config as c; print(c.DATA_DIR); print(c.STOPWORDS_PATH)"
    run = run_python(["-c", code], cwd=tmp_path, env=env)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "not-created").exists()
    assert "stopwords.txt" in run.stdout


def test_default_data_dir_is_home_sentifox(tmp_path):
    env = os.environ.copy()
    env.pop("SENTIFOX_DATA_DIR", None)
    env["PYTHONPATH"] = str(SRC)
    code = "import sentifox.core.config as c; print(c.DATA_DIR)"
    run = run_python(["-c", code], cwd=tmp_path, env=env)
    assert run.returncode == 0, run.stderr
    assert Path(run.stdout.strip()) == Path.home() / ".sentifox"


def test_simulation_has_no_ui_imports():
    offenders = []
    for path in (SRC / "sentifox" / "simulation").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in {"streamlit", "pyvis"}:
                        offenders.append(f"{path.name}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] in {"streamlit", "pyvis"}:
                    offenders.append(f"{path.name}:{node.lineno} from {node.module}")
    assert offenders == []


def test_adapter_package_import_does_not_load_optional_backends(tmp_path):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    code = (
        "import sys, sentifox.adapters, sentifox.adapters.database, sentifox.adapters.crawlers;"
        "print(','.join(sorted({m.split('.')[0] for m in sys.modules} & "
        "{'torch','transformers','openai','chromadb','streamlit'})))"
    )
    run = run_python(["-c", code], cwd=tmp_path, env=env)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == ""
