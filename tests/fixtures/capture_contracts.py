"""One-shot pre-migration contract capture (run against the legacy tree).

Not collected by pytest (filename does not start with test_).
"""
import json
import runpy
import sqlite3
import sys
import tempfile
from dataclasses import MISSING, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FIXTURES = Path(__file__).resolve().parent


def capture_cli():
    ns = runpy.run_path(str(ROOT / "cli.py"), run_name="legacy_cli_capture")
    parser, commands, subparsers = ns["build_parser"]()
    result = {
        "prog": parser.prog,
        "commands": {},
        "command_order": list(commands),
    }
    for action in parser._actions:
        if action.__class__.__name__ != "_SubParsersAction":
            continue
        for name, sub in action.choices.items():
            options = []
            for opt in sub._actions:
                if not opt.option_strings:
                    continue
                options.append(
                    {
                        "flags": list(opt.option_strings),
                        "dest": opt.dest,
                        "default": opt.default if isinstance(opt.default, (str, int, float, bool, list, type(None))) else str(opt.default),
                        "choices": list(opt.choices) if opt.choices else None,
                        "nargs": opt.nargs if isinstance(opt.nargs, (str, int, type(None))) else str(opt.nargs),
                        "action": opt.__class__.__name__,
                        "type": getattr(opt.type, "__name__", None),
                        "help": opt.help,
                    }
                )
            result["commands"][name] = {
                "help": sub.description if sub.description else None,
                "options": options,
            }
    (FIXTURES / "cli_contract.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return result


def capture_sqlite():
    import utils.database as db

    tmp = Path(tempfile.mkdtemp()) / "baseline.db"
    db.DB_PATH = str(tmp)
    db.init_db()
    conn = sqlite3.connect(tmp)
    objects = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    columns = {}
    for table in ("posts", "graph_edges", "alerts"):
        columns[table] = [
            {"name": row[1], "type": row[2], "notnull": row[3], "default": row[4], "pk": row[5]}
            for row in conn.execute(f"PRAGMA table_info({table})")
        ]
    conn.close()
    payload = {
        "objects": [
            {"type": t, "name": n, "sql": " ".join((s or "").split())}
            for t, n, s in objects
        ],
        "columns": columns,
    }
    (FIXTURES / "sqlite_schema.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def _dataclass_contract(cls):
    out = []
    for f in fields(cls):
        default = None
        if f.default is not MISSING:
            default = f.default
        elif f.default_factory is not MISSING:  # type: ignore[comparison-overlap]
            try:
                default = f.default_factory()  # type: ignore[misc]
            except Exception:
                default = "<factory>"
        if isinstance(default, (str, int, float, bool, list, dict, type(None))):
            pass
        else:
            default = str(default)
        out.append({"name": f.name, "type": str(f.type), "default": default})
    return out


def capture_data():
    from crawlers.base import Post, GraphEdge
    from graph_analysis.sentifox_simulator import SimulationResult

    payload = {
        "Post": _dataclass_contract(Post),
        "GraphEdge": _dataclass_contract(GraphEdge),
        "SimulationResult": _dataclass_contract(SimulationResult),
        "post_to_db_columns": [
            "post_id", "platform", "author", "author_id", "content", "publish_time",
            "url", "sentiment_label", "sentiment_score", "topic_id", "keywords",
            "likes", "comments", "reposts",
        ],
    }
    (FIXTURES / "data_contract.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def capture_reports():
    import reports.generator as gen

    source = (ROOT / "reports" / "generator.py").read_text(encoding="utf-8")
    headings = [
        line.strip()
        for line in source.splitlines()
        if "add_heading" in line or "add_paragraph" in line and "\"\"\"" not in line
    ]
    payload = {
        "module": "reports.generator",
        "public_functions": sorted(
            name for name in vars(gen) if callable(getattr(gen, name)) and not name.startswith("_")
        ),
        "report_kinds": ["docx"],
        "section_calls": headings,
    }
    (FIXTURES / "report_contract.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    capture_cli()
    capture_sqlite()
    capture_data()
    capture_reports()
    print("captured")
