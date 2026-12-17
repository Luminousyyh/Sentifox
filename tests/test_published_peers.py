"""Check the published run without credentials or network traffic."""
import ast
import json
from pathlib import Path

import networkx as nx


def test_actual_review_trace():
    root = Path(__file__).resolve().parents[1]
    run = json.loads((root / "site/run.json").read_text(encoding="utf8"))
    assert run["run"] == "675ad971527d"
    actions = run["events"]
    assert len(actions) == len({e["receipt"] for e in actions}) == run["attempts"] == 120
    assert sum(e["input"] for e in actions) == run["input"] == 15657
    assert sum(e["output"] for e in actions) == run["output"] == 1080
    assert len({e["agent"] for e in actions if e["state"] == "ok"}) == run["agents"] == 60
    assert [(e["agent"], e["phase"]) for e in actions if e["state"] != "ok"] == [(9, 2)]
    assert {(e["agent"], e["phase"]) for e in actions} == {(i, p) for i in range(60) for p in (1, 2)}
    invitations = {e["agent"]: e for e in actions if e["phase"] == 1}
    graph = nx.Graph()
    accepted = set()
    for e in actions:
        if e["state"] != "ok":
            continue
        i, j = e["agent"], e["peer"]
        if e["phase"] == 1:
            assert (j - i) % 60 in (1, 59, 20, 45)
        elif i != j:
            assert invitations[j]["peer"] == i and j not in accepted
            accepted.add(j)
            graph.add_edge(i, j)
            f = root / "src/sentifox" / run["modules"][j]
            tree = ast.parse(f.read_text(encoding="utf-8-sig"))
            count = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree))
            assert count == e["count"] == invitations[j]["count"] == e["expected"]
    assert len(invitations) == run["sent"] == 60
    assert len(accepted) == run["accepted"] == run["verified"] == 48
    assert graph.number_of_nodes() == 56 and graph.number_of_edges() == 35
    assert sorted(map(len, nx.connected_components(graph)), reverse=True) == run["teams"]
    assert len(run["teams"]) == 21
