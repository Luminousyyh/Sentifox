"""Offline regressions for the full simulation service bridge."""
import random

import numpy as np
import pytest

from sentifox.core.contracts import RunConfig
from sentifox.core.errors import RunCancelled, SimulationError
from sentifox.core.protocols import CancellationToken, EventEmitter
from sentifox.services.simulation_service import SimulationService


def posts(count=18):
    return [dict(post_id=str(i), author_id=f"u{i:02}", author=f"User {i}",
                 content="Huawei Apple test", platform="weibo", likes=i,
                 sentiment_label="negative" if i % 2 else "positive") for i in range(count)]


def edges(count=18):
    return [dict(source_id=f"u{i:02}", target_id=f"u{(i + 1) % count:02}",
                 relation_type="trust", weight=0.8) for i in range(count)]


def test_service_never_touches_global_rngs():
    py_state, np_state = random.getstate(), np.random.get_state()
    SimulationService().run(posts(), edges(), RunConfig(seed=11, steps=3))
    assert random.getstate() == py_state
    current = np.random.get_state()
    assert current[0] == np_state[0]
    np.testing.assert_array_equal(current[1], np_state[1])
    assert current[2:] == np_state[2:]


def test_service_metadata_and_invalid_explicit_seed():
    result = SimulationService().run(posts(), edges(), RunConfig(
        steps=3, metadata={"use_cognitive": False, "use_communication": False, "beta": 0, "gamma": 1},
        seed_nodes=["u00"]))
    assert not result.summary["use_cognitive"]
    assert not result.summary["use_communication"]
    assert result.snapshots[0]["recovered_count"] == 1
    assert result.snapshots[0]["infected_count"] == 0
    with pytest.raises(SimulationError, match="seed"):
        SimulationService().run(posts(), edges(), RunConfig(steps=1, seed_nodes=["u00", "missing"]))


def test_service_cancel_after_first_event_is_immediate():
    token = CancellationToken()
    seen = []
    def receive(event):
        seen.append(event)
        token.cancel()
    with pytest.raises(RunCancelled):
        SimulationService().run(posts(), edges(), RunConfig(steps=30),
                                events=EventEmitter(receive), cancel=token)
    assert len(seen) == 1
    assert seen[0].step == 0


def test_short_run_bdi_is_actual_state_or_actual_reasoning():
    result = SimulationService().run(posts(), edges(), RunConfig(steps=3))
    assert result.bdi_samples
    details = result.engine["agent_details"]
    for sample in result.bdi_samples:
        logs = details[sample["agent_id"]]["reasoning_log"]
        if sample["status"] == "no_decision":
            assert not logs
            assert sample["step"] is None and sample["reasoning"] == []
            assert sample["intention"] is None and sample["desire"] == "none"
        else:
            assert any(log["step"] == sample["step"] and log["reasoning"] == sample["reasoning"]
                       and log["desire"] == sample["desire"] and log["intention"] == sample["intention"]
                       for log in logs)
    assert "agent_logs" in result.engine and "events" in result.engine


def test_metadata_interventions_and_baseline_comparison():
    result = SimulationService().run(posts(), edges(), RunConfig(steps=3, seed_nodes=["u00"], metadata={
        "beta": 0.7, "gamma": 0, "compare_baseline": True,
        "interventions": [{"type": "reduce_beta", "step": 1, "factor": 0.25},
                          {"type": "fact_check", "step": 2}]}))
    assert len(result.engine["interventions_applied"]) == 3
    assert len(result.engine["baseline"]["snapshots"]) == 3
    assert result.engine["comparison"]
    assert result.summary["algorithm_version"] != "sentifox-simulation-cognitive-v1"


def test_deletion_intervention_keeps_cognitive_layer_consistent_and_interview_real():
    result = SimulationService().run(posts(), edges(), RunConfig(steps=3, metadata={
        "interventions": ["delete:u00@step1"], "interview": "u01", "query": "why"}))
    assert result.summary["agent_count"] == 17
    assert "u00" not in result.engine["agent_details"]
    assert result.engine["interview"]["agent_id"] == "u01"
    assert result.engine["interview"]["answer"]


@pytest.mark.parametrize("metadata", [{"interventions": ["delete:u00@step99"]},
                                      {"interventions": ["delete:missing@step1"]},
                                      {"interview": "missing"}])
def test_service_rejects_requests_that_cannot_apply(metadata):
    with pytest.raises(SimulationError):
        SimulationService().run(posts(), edges(), RunConfig(steps=3, metadata=metadata))
