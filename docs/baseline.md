# Sentifox pre-migration baseline (2026-11-11)

Frozen before the Stage 1 mechanical move to `src/sentifox`. Source revision
`92bc2a5` (commit `3afbc3c` only adds the design/plan docs). Captured with
Python 3.13.9 in the isolated project virtualenv. The legacy tree had **no
automated tests and no CI**, so this baseline records observable contracts and
known failures instead of claiming that the old installation worked.

Fixtures live in `tests/fixtures/`; `capture_contracts.py` is the one-shot
capture script (not collected by pytest).

## CLI contract

`python cli.py --help` exits 0 once `rich` is installed; the exact output is
`tests/fixtures/cli_help_pre_migration.txt`. Command order and every option
(flag, destination, default, choices, nargs, action, type, help) are frozen in
`tests/fixtures/cli_contract.json`.

15 commands, order preserved:

| command | options |
| --- | --- |
| init | – |
| mock | `--count --keywords --clusters --no-vectors` |
| crawl | `--platforms --keywords --count` |
| status | – |
| overview | `--time-range --platforms --insight` |
| topics | `--time-range --clusters` |
| graph | `--time-range --simulate --model --beta --gamma --steps --layout --output --open` |
| rag | `--query --platform --sentiment` |
| insight | `--time-range` |
| alert | `--limit` |
| report | `--title --time-range --platforms` |
| sync-vectors | – |
| pipeline | `--keywords --platforms --count --verbose --output-dir --open --simulate-steps --no-simulate --simulate-report --max-posts` |
| test | – |
| simulate | `--from-data --steps --seed --max-posts --intervention --compare-baseline --realtime --report --open --interview --query` |

Defaults that callers may rely on: `mock --count 200`, `crawl --count 50`,
`graph --model sir --beta 0.3 --gamma 0.1 --steps 50`,
`pipeline --count 50 --simulate-steps 48`, `simulate --steps 48`,
`overview --time-range 7d`.

## SQLite contract

`tests/fixtures/sqlite_schema.json` contains the exact `sqlite_master` SQL and
`PRAGMA table_info` output produced by `init_db()`.

- `posts`: `post_id` unique, platform/author/content/time/url, sentiment label
  and score, topic id, JSON-encoded keywords, likes/comments/reposts,
  `created_at` default `CURRENT_TIMESTAMP`.
- `graph_edges`: unique `(source_id, target_id, relation_type)`, timestamp,
  weight, platform.
- `alerts`: type, severity, message, details, triggered/resolved timestamps,
  `is_resolved` flag.
- Indexes: platform, publish time, sentiment label, edge source, edge target.

Database location was `./data/sentiment.db` relative to the checkout and
`import config` created `data/` and `reports/output/`. Post-migration the
default is `~/.sentifox/sentiment.db`, overridable with `SENTIFOX_DATA_DIR`,
and directories are created by database operations, not by import.

## Data contract

From `tests/fixtures/data_contract.json`:

- `Post`: post_id, platform, content, author, author_id, publish_time, url,
  sentiment_label, sentiment_score, topic_id, keywords, likes, comments,
  reposts, extra.
- `GraphEdge`: source_id, target_id, relation_type, timestamp, weight,
  platform.
- `SimulationResult`: timeline, agent_logs, events, final_graph_stats,
  interventions_applied.
- `insert_posts` accepts the 14 post columns listed in the fixture and
  round-trips `keywords` as JSON text.

## Report contract

`tests/fixtures/report_contract.json` records the public exports of
`reports.generator` and the document structure. DOCX reports contain the
sections:

1. 一、数据概览
2. 二、情感趋势分析
3. 三、热门话题
4. 四、传播网络分析 (关键传播节点)
5. 五、告警摘要
6. 六、建议措施

Files are named `舆情报告_YYYYMMDD_HHMMSS.docx`; listing reads `*.docx` newest
first. No sample report was generated in the baseline because that requires
database rows and (for graph content) a populated network.

## Known failures (pre-migration)

`tests/fixtures/known_failures.json` holds the machine-readable list.

| id | observed result |
| --- | --- |
| `build-invalid-packages` | `python -m build --wheel` fails: `invalid pyproject.toml config: tool.setuptools.packages` for `packages = [""]`. |
| `no-module-entrypoint` | `python -m sentifox --help` → `No module named sentifox`; there is no package or `__main__`. |
| `console-script-shadowed` | `sentifox = "cli:main"` cannot resolve: the `cli/` package shadows root `cli.py` and has no `main`. |
| `cli-help-needs-rich` | Without `rich`, `cli/ascii_fox.py` raises `NameError: Text` at import even though the import is guarded. |
| `import-time-mkdir` | `import config` creates `data/` and `reports/output/`; read-only installs fail. |
| `hard-model-imports` | `analysis.sentiment`, `rag.vector_store`, `utils.llm_client` import Torch/Transformers/Chroma/OpenAI at module import. |
| `no-tests-ci` | No tests and no CI; nothing verified the old installation. |

These are recorded, not asserted as desired behaviour. Stage 1 fixes packaging
and import purity only; algorithm/UI defects remain deferred.

## Stage 1 acceptance (source of truth: task completion criteria)

```
python -m pip install -e .[dev]
python -m pytest -q
python -m build
python -m sentifox --help
python cli.py --help
```

The packaging tests build a wheel from a temporary copy with
`--no-isolation` (no network), inspect its contents, and compare the live CLI
parser with the frozen fixture. Import-purity tests assert that importing
`sentifox`, `sentifox.adapters` and the CLI help path never loads Torch,
Transformers, OpenAI, Chroma or Streamlit. Actual model inference, live
crawling, Chroma persistence and real online LLM calls are **not** exercised
in this stage and remain unverified here.
