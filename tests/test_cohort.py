"""Offline tests for the two-round study. Never send a provider request."""
from collections import Counter
import gzip
import csv
import json
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def runner(monkeypatch):
    pytest.importorskip("aiohttp")
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import online_cohort as cohort
    return cohort


def test_reservation_fence(tmp_path, runner):
    work = runner.Work("AB BC CD DE", (1, 2, 3, 4), 2, 1, 3)
    tasks = [work] * 8
    a = runner.Study(tmp_path, tasks)
    batch = a.reserve(3)
    assert [row[0] for row in batch] == [0, 1, 2]
    a.settle([(batch[1][3], (1, "ok", 3, 3, 58, 3, 0, 12, 19, "a" * 24))])
    a.db.close()
    b = runner.Study(tmp_path, tasks)
    assert b.next == 3
    assert b.counts == Counter(reserved=2, ok=1)
    assert b.inbox[3] == [1]
    assert [row[0] for row in b.reserve(1)] == [3]
    b.inp = runner.INPUT_LIMIT
    assert not b.reserve(1)
    b.db.close()


def test_single_output_and_private_peer_answers(runner):
    assert runner.parse("B 25", [9, 8]) == (8, 25)
    for value in ["B 2", "A23 B10", "A1\nA2", "xA 80", "A-1", "A 1.5"]:
        assert runner.parse(value, [9]) is None
    work = runner.Work("AC XX BR EC", (1, 2, 3, 4), 30, 15, 45)
    prompt, choices = runner.prompt([work] * 8, 0, 3, [2, 1], 2)
    assert choices == [1, 2] and "30 + 15" in prompt and "45" not in prompt
    prompt, choices = runner.prompt([work] * 8, 0, 3, [], 2)
    assert choices == [0] and "Self-check" in prompt


def test_cohort_graph_and_public_counts():
    directory = ROOT / "site" / "evidence"
    trace = directory / "decisions.csv.gz"
    if not trace.exists():
        pytest.skip("No completed local run in this checkout")
    audit = json.loads((directory / "audit.json").read_bytes())
    snapshot = json.loads((ROOT / "site" / "cohort.json").read_bytes())
    received = Counter()
    sources = {}
    edges = nx.DiGraph()
    actors = set()
    receipts = set()
    responded = set()
    checks = 0
    states = Counter()
    decisions = bytearray(b'0' * 100_000)
    with gzip.open(trace, "rt", encoding="ascii", newline="") as data:
        for n,row in enumerate(csv.DictReader(data)):
            a = int(row["actor"])
            phase = int(row["phase"])
            assert int(row["id"]) == n == a + 100_000 * (phase-1)
            states[row["state"]] += 1
            if row["receipt"]:
                responded.add(a)
                assert row["receipt"] not in receipts
                receipts.add(row["receipt"])
            else:
                assert not (row["inp"] or row["out"] or row["hit"])
            if row["state"] != "ok":
                assert not row["target"] and not row["answer"]
                decisions[a] = ord("4")
                continue
            actors.add(a)
            b = int(row["target"])
            if phase == 1:
                assert (b-a) % 100_000 in (1, 99_999, 33_333, 75_000)
                sources[a] = b
                received[b] += 1
                decisions[a] = ord("1")
            elif a != b:
                assert sources[b] == a
                edges.add_edge(b,a)
                decisions[a] = ord("3")
            else:
                assert not received[a]
                checks += 1
                decisions[a] = ord("2")
    assert n+1 == 200_000 == snapshot["settled"]
    assert states == audit["states"]
    assert len(receipts) == audit["receipts"] == snapshot["receipts"]
    assert len(actors) == snapshot["active"]
    assert len(responded) == audit["responded"]
    assert sum(received[j] > 1 for _,j in edges.edges) == audit["accepted_multi"]
    assert decisions.decode("ascii") == snapshot["grid"]
    assert checks == snapshot["selfchecks"]
    assert edges.number_of_edges() == audit["accepted"] == snapshot["accepted"]
    assert edges.number_of_nodes() == snapshot["members"]
    assert sum(1 for a,b in edges.edges if a < b and edges.has_edge(b,a)) == audit["mutual"]
    assert Counter(str(len(c)) for c in nx.weakly_connected_components(edges)) == audit["sizes"]
    assert nx.number_weakly_connected_components(edges) == snapshot["teams"]
