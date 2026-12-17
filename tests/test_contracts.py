"""Frozen data, SQLite and report contracts from the pre-migration baseline."""
import json
from dataclasses import fields
from pathlib import Path

from conftest import ROOT, run_python

FIXTURES = ROOT / "tests" / "fixtures"


def _normalized_fields(cls):
    out = []
    for item in fields(cls):
        type_name = str(item.type).replace("sentifox.simulation.", "graph_analysis.")
        out.append({"name": item.name, "type": type_name})
    return out


def test_post_graphedge_and_simulation_result_contracts():
    from sentifox.adapters.crawlers.base import GraphEdge, Post
    from sentifox.simulation.sentifox_simulator import SimulationResult

    baseline = json.loads((FIXTURES / "data_contract.json").read_text(encoding="utf-8"))
    for key, cls in (("Post", Post), ("GraphEdge", GraphEdge), ("SimulationResult", SimulationResult)):
        expected = [(item["name"], item["type"]) for item in baseline[key]]
        actual = [(item["name"], item["type"]) for item in _normalized_fields(cls)]
        assert actual == expected, key


def test_sqlite_schema_and_insert_contract(tmp_path, data_dir_env):
    code = r"""
import json, sqlite3
from sentifox.adapters.database import DB_PATH, init_db, insert_posts, get_posts

init_db()
init_db()  # idempotent
inserted = insert_posts([{
    "post_id": "contract-1", "platform": "微博", "author": "a", "author_id": "u1",
    "content": "contract sample", "publish_time": "2026-11-11 10:00:00",
    "url": "https://example.invalid/1", "sentiment_label": "neutral",
    "sentiment_score": 0.5, "topic_id": 0, "keywords": ["brand"],
    "likes": 1, "comments": 2, "reposts": 3,
}])
conn = sqlite3.connect(DB_PATH)
objects = conn.execute(
    "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
).fetchall()
columns = {t: [list(r) for r in conn.execute(f"PRAGMA table_info({t})")] for t in ("posts", "graph_edges", "alerts")}
conn.close()
posts = get_posts()
print(json.dumps({
    "db_path": DB_PATH,
    "objects": [{"type": t, "name": n, "sql": " ".join((s or "").split())} for t, n, s in objects],
    "columns": columns,
    "inserted": inserted,
    "post_ids": [p["post_id"] for p in posts],
    "keywords": posts[0]["keywords"] if posts else None,
}, ensure_ascii=False))
"""
    run = run_python(["-c", code], cwd=tmp_path, env=data_dir_env)
    assert run.returncode == 0, run.stderr
    payload = json.loads(run.stdout)

    baseline = json.loads((FIXTURES / "sqlite_schema.json").read_text(encoding="utf-8"))
    original_objects = {item["name"]: item for item in baseline["objects"]}
    actual_objects = {item["name"]: item for item in payload["objects"]}
    for name, original in original_objects.items():
        assert name in actual_objects, name
        # Stage 2 intentionally adds provenance/run tables and may add columns;
        # original tables/columns and insertion semantics remain compatible.
        assert actual_objects[name]["type"] == original["type"]
    for table, expected in baseline["columns"].items():
        actual_columns = {row[1]: row[1:6] for row in payload["columns"][table]}
        for column in expected:
            assert actual_columns[column["name"]] == [
                column["name"], column["type"], column["notnull"], column["default"], column["pk"]
            ]
    assert Path(payload["db_path"]).is_file()
    assert payload["inserted"] == 1
    assert payload["post_ids"] == ["contract-1"]
    assert json.loads(payload["keywords"]) == ["brand"]


def test_report_sections_and_public_api_preserved():
    baseline = json.loads((FIXTURES / "report_contract.json").read_text(encoding="utf-8"))
    source = (ROOT / "src" / "sentifox" / "adapters" / "reports" / "generator.py").read_text(
        encoding="utf-8"
    )
    for heading in (
        "一、数据概览",
        "二、情感趋势分析",
        "三、热门话题",
        "四、传播网络分析",
        "五、告警摘要",
        "六、建议措施",
    ):
        assert heading in source
    assert baseline["report_kinds"] == ["docx"]
    for name in ("generate_report", "get_report_list"):
        assert f"def {name}(" in source


def test_baseline_evidence_files_exist():
    for name in (
        "cli_help_pre_migration.txt",
        "cli_contract.json",
        "sqlite_schema.json",
        "data_contract.json",
        "report_contract.json",
        "known_failures.json",
    ):
        assert (FIXTURES / name).is_file(), name
    assert (ROOT / "docs" / "baseline.md").is_file()
