"""Executable boundaries for the unified local application."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "sentifox"


def imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.lineno, node.module


def test_presentations_use_services_and_contracts():
    offenders = []
    for scope in ("interfaces/cli", "interfaces/web"):
        for path in (ROOT / scope).rglob("*.py"):
            for line, module in imports(path):
                if module.startswith(("sentifox.adapters", "sentifox.analysis", "sentifox.simulation")) or module.split(".")[0] in {"sqlite3", "httpx", "requests", "openai", "chromadb"}:
                    offenders.append(f"{path.relative_to(ROOT)}:{line} {module}")
    assert not offenders, "Presentation bypasses shared services:\n" + "\n".join(offenders)


def test_algorithms_have_no_presentation_or_external_io_clients():
    offenders = []
    for scope in ("analysis", "simulation"):
        for path in (ROOT / scope).rglob("*.py"):
            for line, module in imports(path):
                if module.startswith(("sentifox.interfaces", "sentifox.adapters.database", "sentifox.adapters.llm_client")) or module.split(".")[0] in {"streamlit", "pyvis", "sqlite3", "httpx", "requests", "openai", "chromadb"}:
                    offenders.append(f"{path.relative_to(ROOT)}:{line} {module}")
    assert not offenders, "Algorithm imports UI or IO client:\n" + "\n".join(offenders)


def test_core_has_no_app_layer_imports():
    offenders = []
    for path in (ROOT / "core").rglob("*.py"):
        for line, module in imports(path):
            if module.startswith(("sentifox.interfaces", "sentifox.adapters", "sentifox.services", "sentifox.analysis", "sentifox.simulation")):
                offenders.append(f"{path.name}:{line} {module}")
    assert not offenders, "Core dependency direction violated:\n" + "\n".join(offenders)
