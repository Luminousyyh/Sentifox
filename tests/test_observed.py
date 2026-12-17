"""Contact snapshots constrain the auction and do not change the next round's graph."""

from pathlib import Path
import importlib.util

import numpy as np
import pytest

from sentifox.simulation.swarm import Config, Society

script = Path(__file__).resolve().parents[1] / "benchmarks" / "workplace.py"
spec = importlib.util.spec_from_file_location("workplace_case", script)
workplace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workplace)


def test_self_only_matches_independent_and_restores_graph():
    sim = Society(Config(96, 30, 19))
    independent = Society(Config(96, 30, 19, "independent"))
    isolated = np.repeat(sim.ids[:, None], 8, axis=1)
    graph = sim.graph
    contacts = sim.contacts.copy()
    for i in range(30):
        frame, records = sim.step_on_contacts(isolated)
        _, baseline = independent.step()
        # Belief dynamics differ, but only the owner can execute in this scenario.
        np.testing.assert_array_equal(records, baseline)
        assert frame["handoffs"] == 0 and frame["new_links"] == 0
    with pytest.raises(StopIteration):
        sim.step_on_contacts(isolated)
    assert graph is sim.graph
    np.testing.assert_array_equal(contacts, sim.contacts)


def test_snapshot_never_introduces_an_unseen_edge():
    sim = Society(Config(256, 30, 42))
    for i in range(30):
        contact = (sim.ids[:, None] + np.arange(1, 9) + i) % sim.n
        copy = contact.copy()
        frame, records = sim.step_on_contacts(contact)
        for _, owner, worker, *_ in records:
            assert worker == owner or worker in contact[owner]
        np.testing.assert_array_equal(contact, copy)
        assert frame["new_links"] == 0
    assert sim.handoffs > 0 and sim.joins > 0


@pytest.mark.parametrize("bad", [np.zeros((12, 2), int), np.zeros((12, 8)), np.full((12, 8), -1), np.full((12, 8), 12)])
def test_invalid_input_does_not_advance(bad):
    sim = Society(Config(12))
    with pytest.raises(ValueError):
        sim.step_on_contacts(bad)
    assert sim.tick == 0
    with pytest.raises(ValueError):
        Society(Config(12, strategy="fixed")).step_on_contacts(np.zeros((12, 8), int))


def test_temporal_split_unseen_sources_and_two_denominators():
    lists = workplace.shortlist([(20, 1, 2), (40, 1, 2), (60, 1, 3)])
    assert lists["frequency"][1] == [2, 3]
    assert lists["recency"][1] == [3, 2]
    scores = workplace.evaluate([(100, 1, 2), (120, 1, 2), (140, 1, 4)], lists)
    assert scores["intervals"] == 6 and scores["pairs"] == 4
    assert scores["unseen_source_intervals"] == 1
    assert scores["hits"]["frequency"] == [4, 2]
    assert 4 not in lists["popularity"]


def test_windows_respect_endpoints_and_filtering():
    w = workplace
    edge = w.START + w.BIN
    events = [(edge, 1, 2), (edge + 20, 2, 3)]
    contacts = w.snapshots(events, [1, 2, 3], [0])
    assert contacts[0, 0, 0] == 1 and contacts[1, 1, 0] == 2
    assert set(contacts[0, 2]) == {2} and set(contacts[1, 0]) == {0}
    directed = w.snapshots(events, [1, 2, 3], [0], {1: [2]})
    assert directed[0, 0, 0] == 1 and set(directed[:, 1].ravel()) == {1}
    assert w.day(w.DAY) == 0 and w.day(w.DAY + 20) == 1
    with pytest.raises(ValueError):
        w.snapshots([(w.START, 1, 2)], [1, 2], [0])


def test_forecast_is_frozen_and_replay_reproducible():
    first = [(w * workplace.DAY + workplace.START + 20, x, x + 1) for w in range(10) for x in range(1, 12)]
    result = workplace.run(first, seeds=[3])
    assert result == workplace.run(first, seeds=[3])
    assert result["test_days"] == list(range(5, 10))
    assert result["synthetic_tasks"]["solo"][0]["handoffs"] == 0
    assert result["retrieval"]["hits"]["frequency"] == [110, 22]
    assert (
        sum(result["synthetic_tasks"]["observed"][0]["daily"]) == result["synthetic_tasks"]["observed"][0]["completed"]
    )
