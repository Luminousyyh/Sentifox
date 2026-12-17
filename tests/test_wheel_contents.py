"""Build a wheel from a temp copy and verify its contents offline."""
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from conftest import ROOT

pytestmark = pytest.mark.slow

REQUIRED = {
    "sentifox/__init__.py",
    "sentifox/__main__.py",
    "sentifox/core/config.py",
    "sentifox/adapters/database.py",
    "sentifox/adapters/crawlers/manager.py",
    "sentifox/analysis/topic_clustering.py",
    "sentifox/simulation/sentifox_simulator.py",
    "sentifox/services/scheduler/tasks.py",
    "sentifox/interfaces/cli/main.py",
    "sentifox/interfaces/web/app.py",
    "sentifox/interfaces/visualization/graph_viz.py",
    "sentifox/assets/stopwords.txt",
    "sentifox/assets/lib/vis-9.1.2/vis-network.min.js",
    "sentifox/assets/lib/tom-select/tom-select.css",
}


@pytest.mark.skipif(
    importlib.util.find_spec("setuptools") is None or importlib.util.find_spec("wheel") is None,
    reason="setuptools/wheel are needed for a no-isolation offline build",
)
def test_wheel_contains_package_assets_and_no_legacy_top_level(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(
        ROOT / "src" / "sentifox",
        project / "src" / "sentifox",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(ROOT / name, project / name)

    dist = tmp_path / "dist"
    result = subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--no-isolation", "--outdir", str(dist), str(project)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    wheels = list(dist.glob("sentifox-*.whl"))
    assert len(wheels) == 1, wheels

    with zipfile.ZipFile(wheels[0]) as archive:
        names = set(archive.namelist())
        entry_points = archive.read(
            next(n for n in names if n.endswith(".dist-info/entry_points.txt"))
        ).decode("utf-8")
    missing = REQUIRED - names
    assert missing == set()
    assert "sentifox = sentifox.interfaces.cli.main:main" in entry_points
    assert not any(name.split("/")[0] in {"analysis", "graph_analysis", "crawlers", "rag"} for name in names)

    # Install the built wheel outside the source tree (no network, no deps) and
    # prove the packaged module + assets still work from that location.
    target = tmp_path / "installed"
    install = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--target",
            str(target),
            str(wheels[0]),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert install.returncode == 0, install.stdout + install.stderr

    env = {**os.environ, "PYTHONPATH": str(target), "PYTHONIOENCODING": "utf-8"}
    env["SENTIFOX_DATA_DIR"] = str(tmp_path / "outside-data")
    run = subprocess.run(
        [sys.executable, "-c", "import sentifox; print(sentifox.__file__)"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert run.returncode == 0, run.stderr
    assert str(target) in run.stdout
    help_run = subprocess.run(
        [sys.executable, "-m", "sentifox", "--help"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert help_run.returncode == 0, help_run.stderr
    assert "usage: sentifox" in help_run.stdout

    # Exercise the installed wheel, not the source checkout, under explicit
    # network and optional-model import blockades. This is the release path.
    demo_code = r"""
import importlib.abc, json, runpy, socket, sys
from pathlib import Path
class NoOptionalModels(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'transformers', 'openai', 'chromadb'}:
            raise AssertionError('optional backend imported: ' + fullname)
sys.meta_path.insert(0, NoOptionalModels())
def no_network(*args, **kwargs):
    raise AssertionError('network access attempted')
socket.socket.connect = no_network
socket.create_connection = no_network
import sentifox
assert str(Path(sys.argv[1]).resolve()) in str(Path(sentifox.__file__).resolve())
data_dir = sys.argv[2]
sys.argv = ['sentifox', 'demo', '--seed', '42', '--count', '12', '--steps', '3', '--data-dir', data_dir]
runpy.run_module('sentifox', run_name='__main__')
"""
    demo = subprocess.run(
        [sys.executable, "-c", demo_code, str(target), str(tmp_path / "wheel-demo")],
        cwd=str(tmp_path), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    assert demo.returncode == 0, demo.stdout + demo.stderr
    manifests = list((tmp_path / "wheel-demo" / "runs").glob("*/manifest.json"))
    assert len(manifests) == 1
    import json
    manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert manifest["status"] == "completed", manifest
    assert (manifests[0].parent / "report.html").is_file()
    result = json.loads((manifests[0].parent / "run.json").read_text(encoding="utf-8"))
    assert len(result["simulation"]["snapshots"]) == 3


def test_pyproject_is_the_dependency_source():
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    base = " ".join(project["dependencies"]).lower()
    for heavy in ("torch", "transformers", "openai", "chromadb"):
        assert heavy not in base
    extras = project["optional-dependencies"]
    assert {"web", "ml", "online", "dev", "all"} <= set(extras)
    assert "torch" in " ".join(extras["ml"]).lower()
    assert "chromadb" in " ".join(extras["online"]).lower()
    assert {"pytest", "build", "ruff"} <= {
        item.split(">")[0].split("=")[0].strip() for item in extras["dev"]
    }
    assert project["scripts"]["sentifox"] == "sentifox.interfaces.cli.main:main"
    assert data["tool"]["setuptools"]["package-dir"] == {"": "src"}
