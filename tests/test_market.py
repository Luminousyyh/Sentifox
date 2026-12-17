import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np
import pytest

from sentifox.adapters.delegate import Delegate, Ledger, BudgetError
from sentifox.services.swarm import (
    experiment,
    Config,
    Society,
    SCENARIOS,
    read,
    inspect_person,
    replay,
    location,
)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_market_pairing_and_conservation(tmp_path, scenario):
    cfg = Config(127, 23, 19, "local", scenario)
    a = experiment(cfg, tmp_path)
    b = experiment(cfg, archive=False)
    assert a["metrics"]["fingerprint"] == b["metrics"]["fingerprint"]
    assert a["frames"] == b["frames"]
    assert a["metrics"]["handoffs"] > 0
    assert a["metrics"]["joins"] > 0
    assert a["metrics"]["completed"] <= a["metrics"]["created"]
    assert a["frames"][-1]["splits"] > 0
    history = set()
    for step in range(1, 24):
        events = replay(tmp_path, a["id"], step)["events"]
        assert len({v[2] for v in events}) == len(events)
        for tid, old, new, skill, stage, ok in events:
            if ok:
                assert (tid, stage) not in history
                history.add((tid, stage))
    assert sum(s == 4 for _, s in history) == a["metrics"]["completed"]
    assert inspect_person(tmp_path, a["id"], 4)["energy"] >= 0
    assert read(tmp_path, a["id"])["status"] == "completed"
    if scenario == "outage":
        assert min(f["active"] for f in a["frames"]) < 127


def test_resume(tmp_path):
    cfg = Config(200, 27, 97)
    seen = []
    interrupted = experiment(cfg, tmp_path, cancel=lambda: len(seen) == 7, progress=seen.append)
    assert interrupted["status"] == "cancelled"
    with pytest.raises(ValueError):
        replay(tmp_path, interrupted["id"])
    resumed = experiment(cfg, tmp_path, resume=interrupted["id"])
    assert resumed["metrics"]["fingerprint"] == experiment(cfg, archive=False)["metrics"]["fingerprint"]
    with pytest.raises(ValueError):
        location(tmp_path, "../run")


def test_edges_and_isolation():
    s = Society(Config(1000, 21, 7, "independent"))
    for _ in range(21):
        s.step()
    assert s.handoffs == 0 and s.graph.nnz == 8000
    assert s.initial + s.recharged == s.spent + s.energy.sum()
    t = Society(Config(1000, 21))
    for _ in range(21):
        t.step()
    assert np.all(np.diff(np.sort(t.contacts, axis=1), axis=1) > 0)
    assert not (t.contacts == t.ids[:, None]).any()


def test_ledger_races(tmp_path):
    db = Ledger(tmp_path / "budget.sqlite")

    def reserve(_):
        try:
            return db.reserve("probe", 100, 80)
        except BudgetError:
            return None

    with ThreadPoolExecutor(4) as pool:
        assert sum(bool(t) for t in pool.map(reserve, range(10))) == 5
    assert db.report()["totals"] == (5, 500, 400)
    with pytest.raises(BudgetError):
        db.reserve("paired", 230001, 2)


def test_delegate_no_credential_or_input_storage(tmp_path):
    ledger = Ledger(tmp_path / "budget.sqlite")

    def server(r):
        assert r.url.host == "api.deepseek.com"
        assert json.loads(r.content)["model"] == "deepseek-flash"
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 33, "completion_tokens": 8},
                "choices": [{"message": {"content": '{"policy":"balance"}'}}],
            },
        )

    delegate = Delegate(ledger, "never-store-this", transport=httpx.MockTransport(server))
    result = experiment(Config(120, 15, 42, "hybrid"), delegate=delegate, archive=False)
    assert result["frames"][-1]["policy"] == "balance"
    assert ledger.report()["totals"] == (3, 99, 24)
    assert b"never-store-this" not in ledger.path.read_bytes()

    def broken(r):
        return httpx.Response(429)

    with pytest.raises(RuntimeError, match="http_429"):
        Delegate(ledger, "test", transport=httpx.MockTransport(broken))({})
    assert ledger.report()["totals"][0] == 4
    with pytest.raises(ValueError):
        experiment(Config(100, 5, 7, "hybrid"), archive=False)


def test_cli_and_ui(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTIFOX_DATA_DIR", str(tmp_path))
    from sentifox.interfaces.cli.main import main

    assert main(["swarm", "run", "--agents", "100", "--steps", "10", "--offline", "--json"]) == 0
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string("from sentifox.interfaces.web.swarm import dashboard\ndashboard()").run(timeout=30)
    assert not app.exception
    assert len(app.tabs) == 5
    assert len(app.metric) == 4
