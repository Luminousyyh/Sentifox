"""Behavioral compatibility and truthful batch exits for the service CLI."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sentifox.interfaces.cli import main as cli


def test_legacy_contract_is_preserved_with_additions():
    frozen = json.loads((Path(__file__).parent / "fixtures/cli_contract.json").read_text(encoding="utf-8"))
    parser, commands, subs = cli.build_parser()
    assert list(commands)[:15] == frozen["command_order"]
    for name, spec in frozen["commands"].items():
        actual = {tuple(action.option_strings): action for action in subs.choices[name]._actions}
        for option in spec["options"]:
            action = actual[tuple(option["flags"])]
            assert action.dest == option["dest"]
            assert action.default == option["default"]
            assert (list(action.choices) if action.choices else None) == option["choices"]
            assert action.nargs == option["nargs"]
    assert {"doctor", "demo", "migrate-data"} <= commands.keys()


@pytest.mark.parametrize("argv", [
    ["--mode", "online", "--data-dir", "scope", "doctor", "--json"],
    ["doctor", "--json", "--data-dir", "scope", "--mode", "online"],
])
def test_global_options_before_or_after_subcommand(argv):
    args = cli.build_parser()[0].parse_args(argv)
    assert args.mode == "online"
    assert args.data_dir == "scope"
    assert args.json


def test_rng_seed_and_node_seed_have_distinct_meanings():
    parser = cli.build_parser()[0]
    args = parser.parse_args(["simulate", "--from-data", "--seed", "alice", "bob", "--random-seed", "9", "--intervention", "delete:alice@step1", "--compare-baseline", "--interview", "alice", "--query", "why?"])
    config = cli.config_from_args(args)
    assert config.seed == 9
    assert config.seed_nodes == ["alice", "bob"]
    assert config.metadata["interventions"] == ["delete:alice@step1"]
    assert config.metadata["compare_baseline"]
    assert config.metadata["interview"] == "alice"
    assert config.metadata["query"] == "why?"
    assert cli.config_from_args(parser.parse_args(["demo", "--seed", "7"])).seed == 7


@pytest.mark.parametrize("status,expected", [("failed", 1), ("cancelled", 130), ("completed", 0)])
def test_pipeline_status_controls_exit_and_json(monkeypatch, capsys, tmp_path, status, expected):
    class Pipeline:
        def run(self, config, cancel=None, on_event=None):
            return SimpleNamespace(to_dict=lambda: {"status": status, "errors": ["example failure"] if status == "failed" else [], "run_id": "run-1"})
    monkeypatch.setattr(cli, "PipelineService", Pipeline)
    assert cli.main(["demo", "--data-dir", str(tmp_path), "--json"]) == expected
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == status


def test_offline_rag_failure_has_nonzero_exit(capsys, tmp_path):
    assert cli.main(["rag", "--query", "why?", "--data-dir", str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "failed"
    assert "offline" in payload["errors"][0].lower()


def test_repl_quoted_arguments_and_help_failure_survive(monkeypatch):
    parser, commands, subs = cli.build_parser()
    received = []
    commands["report"] = lambda args: received.append(args.title)
    lines = iter(["report --title 'My report'", "report --bad-option", "help", "exit"])
    monkeypatch.setattr("builtins.input", lambda *args: next(lines))
    monkeypatch.setattr(cli, "play_startup_animation", lambda: None)
    monkeypatch.setattr(cli, "print_welcome", lambda: None)
    monkeypatch.setattr(cli.CommandHistory, "save", lambda self: None)
    cli.interactive_mode(parser, commands, subs)
    assert received == ["My report"]


def test_cli_has_no_direct_adapter_sql_or_http_imports():
    for path in Path(cli.__file__).parent.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            else:
                continue
            assert not any(name.startswith(("sentifox.adapters", "sqlite3", "requests", "httpx")) for name in names), (path, names)


@pytest.mark.parametrize("command", [["simulate"], ["graph", "--simulate", "--beta", "2"], ["mock", "--clusters", "0"]])
def test_invalid_command_configuration_exits_nonzero(tmp_path, capsys, command):
    assert cli.main(command + ["--data-dir", str(tmp_path), "--json"]) != 0
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_module_failure_has_process_exit_code(tmp_path):
    import os
    import subprocess
    import sys
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(cli.__file__).resolve().parents[3])
    result = subprocess.run([sys.executable, "-m", "sentifox", "rag", "--query", "why?", "--json", "--data-dir", str(tmp_path)], env=env, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "failed"

@pytest.fixture()
def legacy_workspace(tmp_path):
    from sentifox.adapters import database
    from sentifox.core.config import data_dir_scope
    with data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_posts([
            {"post_id": "a", "author": "Alice", "author_id": "alice", "platform": "微博", "content": "品牌服务非常满意", "publish_time": "2026-11-11 08:00:00", "sentiment_label": "positive"},
            {"post_id": "b", "author": "Bob", "author_id": "bob", "platform": "知乎", "content": "品牌质量太差", "publish_time": "2026-11-11 09:00:00", "sentiment_label": "negative"},
        ], source_kind="mock", run_id="fixture")
        database.insert_edges([{"source_id": "alice", "target_id": "bob", "platform": "微博", "relation_type": "repost", "timestamp": "2026-11-11 09:00:00"}], source_kind="mock", run_id="fixture")
        database.insert_alert("negative", "high", "test alert")
    return tmp_path


def test_online_workspace_uses_insight_facade_and_rag_document_contract(monkeypatch, legacy_workspace):
    from sentifox.core.contracts import RunConfig
    from sentifox.services.workspace_service import WorkspaceService
    from sentifox.services import insight_service
    from sentifox.adapters.rag import rag_engine
    service = WorkspaceService(RunConfig(mode="online", source="live", data_dir=str(legacy_workspace), platforms=["微博"]))
    captured = {}
    def insight(posts, sentiments, platforms):
        captured["insight"] = [post["post_id"] for post in posts]
        return "fixture insight"
    def answer(query, docs):
        captured["docs"] = docs
        assert all("document" in doc for doc in docs)
        return {"answer": "fixture answer", "sources": []}
    monkeypatch.setattr(insight_service, "generate_insight", insight)
    monkeypatch.setattr(rag_engine, "generate_answer", answer)
    assert service.insight()["insight"] == "fixture insight"
    assert captured["insight"] == ["a"]
    assert service.ask("why?")["answer"] == "fixture answer"
    assert [doc["metadata"]["post_id"] for doc in captured["docs"]] == ["a"]


@pytest.mark.parametrize("command", [
    ["init"], ["status"], ["overview", "--time-range", "all"],
    ["topics", "--clusters", "1"], ["graph"], ["alert", "--limit", "1"],
    ["report", "--title", "CLI fixture", "--platforms", "微博"], ["test"],
])
def test_legacy_commands_execute_real_local_operations(command, legacy_workspace, capsys):
    assert cli.main(command + ["--data-dir", str(legacy_workspace), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "completed"
    if command[0] == "report":
        from docx import Document
        path = Path(result["reports"]["docx"])
        assert path.is_relative_to(legacy_workspace)
        assert any("CLI fixture" in p.text for p in Document(path).paragraphs)
    elif command[0] == "topics":
        assert result["topics"]
    elif command[0] == "alert":
        assert len(result["alerts"]) == 1


@pytest.mark.parametrize("command", [["rag", "--query", "why?"], ["insight"], ["sync-vectors"], ["overview", "--insight"], ["crawl"]])
def test_unavailable_online_commands_fail_explicitly(command, legacy_workspace, capsys):
    assert cli.main(command + ["--data-dir", str(legacy_workspace), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "failed"
    assert result["errors"]


def test_mock_persists_requested_count_and_records_vector_skip(tmp_path, capsys):
    from sentifox.core.contracts import RunConfig
    from sentifox.services.workspace_service import WorkspaceService
    assert cli.main(["mock", "--count", "5", "--clusters", "1", "--no-vectors", "--data-dir", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["vectors"]["reason"] == "--no-vectors"
    assert WorkspaceService(RunConfig(data_dir=str(tmp_path))).overview()["total_posts"] == 5


@pytest.mark.parametrize("model", ["sir", "agent"])
def test_graph_model_executes_and_writes_html(model, legacy_workspace, capsys):
    output = legacy_workspace / (model + ".html")
    assert cli.main(["graph", "--simulate", "--model", model, "--beta", "0.2", "--gamma", "0.3", "--steps", "2", "--layout", "barnes_hut", "--output", str(output), "--data-dir", str(legacy_workspace), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["simulation"]["model"] == model
    assert payload["simulation"]["timeline"]
    assert "barnesHut" in output.read_text(encoding="utf-8")


def test_full_engine_interview_interventions_comparison_and_events(legacy_workspace):
    from sentifox.services.legacy_commands import LegacyCommandService
    args = cli.build_parser()[0].parse_args(["simulate", "--from-data", "--seed", "alice", "--steps", "2", "--random-seed", "17", "--intervention", "delete:alice@step1", "--compare-baseline", "--interview", "bob", "--query", "你为什么这样想？", "--data-dir", str(legacy_workspace)])
    events = []
    payload = LegacyCommandService(cli.config_from_args(args)).execute("simulate", args, events.append)
    assert payload["status"] == "completed"
    assert len(payload["simulation"]["timeline"]) == len(payload["baseline"]["timeline"]) == 2
    assert payload["simulation"]["interventions_applied"]
    assert payload["comparison"]["infected_total"]["baseline"] >= 0
    assert payload["interview"]["agent_id"] == "bob"
    assert payload["interview"]["answer"]
    assert [event.step for event in events] == [0, 1]


def test_full_engine_disabled_layers_and_report(legacy_workspace, capsys):
    assert cli.main(["simulate", "--from-data", "--steps", "1", "--no-cognitive", "--no-communication", "--report", "--data-dir", str(legacy_workspace), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["use_cognitive"] is payload["use_communication"] is False
    assert Path(payload["reports"]["html"]).is_file()


@pytest.mark.parametrize("extra", [["--seed", "missing"], ["--interview", "missing"], ["--query", "why?"], ["--intervention", "bad"], ["--intervention", "delete:alice@step99"], ["--steps", "0"]])
def test_simulation_rejects_unapplied_requests(extra, legacy_workspace, capsys):
    assert cli.main(["simulate", "--from-data", "--steps", "2", *extra, "--data-dir", str(legacy_workspace), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


@pytest.mark.parametrize("launcher", [["-m", "sentifox"], ["cli.py"]])
def test_launchers_preserve_failure_status(launcher, tmp_path):
    from conftest import ROOT, run_python
    import os
    env = os.environ.copy()
    env.update(PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
    result = run_python([*launcher, "rag", "--query", "why?", "--json", "--data-dir", str(tmp_path)], cwd=ROOT, env=env)
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "failed"
