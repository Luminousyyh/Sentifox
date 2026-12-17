"""Regression tests for synchronous diffusion, cancellation and graph perception."""
import networkx as nx
import pytest

from sentifox.core.errors import RunCancelled
from sentifox.core.protocols import CancellationToken
from sentifox.simulation.persona_agent import PersonaAgent
from sentifox.simulation.propagation_simulator import simulate_agent_based, simulate_sir
from sentifox.simulation.sentifox_simulator import SentifoxSimulator
from sentifox.simulation.temporal_graph import TemporalGraph, TemporalEntity, TemporalRelation


def engine(order="ABC", **config):
    graph = TemporalGraph(use_embedding=False)
    agents = {}
    for aid in order:
        graph.add_entity(TemporalEntity(aid, "person", aid))
        agents[aid] = PersonaAgent(aid, aid, influence_base=1000)
    for source, target in [("A", "B"), ("B", "C")]:
        graph.add_relation(TemporalRelation(source_id=source, target_id=target, relation_type="trust", weight=5))
    agents["A"].record_infection(0, "seed")
    sim = SentifoxSimulator(graph, agents, config={"use_cognitive": False, "use_communication": False,
                                                "base_infection_prob": 1, **config})
    sim.temporal_engine.is_agent_active = lambda *args: False
    return sim


def test_full_engine_defers_new_sources_until_next_step():
    sim = engine()
    sim._propagate_infection(0)
    assert [sim.agents[x].state for x in "ABC"] == ["I", "I", "S"]
    sim._propagate_infection(1)
    assert sim.agents["C"].state == "I"


def test_agent_model_defers_new_sources(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.5)
    graph = nx.DiGraph([("A", "B"), ("B", "C")])
    result = simulate_agent_based(graph, ["A"], steps=1, base_prob=1000)
    assert result[0]["new_infected"] == 1
    assert result[0]["susceptible"] == 1


def test_full_engine_gamma_one_transmits_then_recovers():
    sim = engine(gamma=1)
    result = sim.run(steps=1)
    assert [sim.agents[x].state for x in "ABC"] == ["R", "I", "S"]
    assert result.timeline[0].recovered_count == 1


def test_agent_gamma_one_transmits_before_recovery():
    graph = nx.DiGraph([("A", "B"), ("B", "C")])
    result = simulate_agent_based(graph, ["A"], steps=1, base_prob=1000, gamma=1, seed=7)
    assert (result[0]["new_infected"], result[0]["recovered"], result[0]["infected"]) == (1, 1, 1)


def test_sir_equations_and_delayed_recovery():
    graph = nx.DiGraph([("A", "B"), ("B", "C")])
    result = simulate_sir(graph, ["A"], beta=1, gamma=1, steps=1, seed=7)
    assert result.infected == {"B"}
    assert result.recovered == {"A"}
    assert result.susceptible == {"C"}


def test_engine_callback_cancellation_is_not_swallowed():
    sim = engine()
    def callback(*args):
        raise RunCancelled("stop in callback")
    with pytest.raises(RunCancelled, match="stop in callback"):
        sim.run(steps=10, realtime_callback=callback)
    assert len(sim.timeline) == 1


def test_engine_checks_cancel_after_each_callback():
    sim = engine()
    cancel = CancellationToken()
    with pytest.raises(RunCancelled):
        sim.run(steps=10, cancel=cancel, realtime_callback=lambda *args: cancel.cancel())
    assert len(sim.timeline) == 1


def test_hot_event_cache_has_snapshot_lifetime():
    graph = TemporalGraph(use_embedding=False)
    graph.record_event_activity("one", 0)
    with graph.perception_snapshot():
        assert graph.get_hot_events(0) == graph.get_hot_events(0)
        assert graph.hot_event_counters["scans"] == 1
        graph.record_event_activity("two", 0)
        assert len(graph.get_hot_events(0)) == 2
    assert graph.get_hot_events(0) == [("one", 1.1), ("two", 1.1)]
    assert graph.hot_event_counters["scans"] == 3


@pytest.mark.parametrize("runner", [simulate_sir, simulate_agent_based])
def test_invalid_explicit_seeds_are_rejected(runner):
    with pytest.raises(ValueError, match="seed"):
        runner(nx.DiGraph([("A", "B")]), ["missing"], steps=1)


def test_hot_event_cache_nested_mutation_does_not_restore_stale_data():
    graph = TemporalGraph(use_embedding=False)
    graph.record_event_activity("first", 0)
    with graph.perception_snapshot():
        assert graph.get_hot_events(0) == [("first", 1.1)]
        with graph.perception_snapshot():
            graph.record_event_activity("second", 0)
            assert len(graph.get_hot_events(0)) == 2
        assert len(graph.get_hot_events(0)) == 2
        with graph.perception_snapshot(enabled=False):
            graph.record_event_activity("third", 0)
        assert len(graph.get_hot_events(0)) == 3


def test_hot_event_cache_returns_independent_results_and_query_keys():
    graph = TemporalGraph(use_embedding=False)
    graph.record_event_activity("one", 0)
    graph.record_event_activity("two", 2)
    with graph.perception_snapshot():
        graph.get_hot_events(2).clear()
        assert len(graph.get_hot_events(2)) == 2
        assert graph.get_hot_events(2, top_n=1) == [("one", 1.1)]
        assert graph.get_hot_events(2, window=1) == [("two", 1.1)]
        assert graph.get_hot_events(3, window=0) == []
    assert graph.hot_event_counters == {"calls": 5, "scans": 4, "cache_hits": 1}


@pytest.mark.parametrize("runner", [simulate_sir, simulate_agent_based])
def test_simple_models_check_cancellation_each_step(runner):
    class CancelOnSecondCheck:
        checks = 0
        def raise_if_cancelled(self):
            self.checks += 1
            if self.checks == 2:
                raise RunCancelled("second step")
    token = CancelOnSecondCheck()
    with pytest.raises(RunCancelled, match="second step"):
        runner(nx.DiGraph([("A", "B"), ("B", "C")]), ["A"], steps=100, gamma=0, cancel=token)
    assert token.checks == 2


def test_full_engine_order_swap_and_new_infections_do_not_recover():
    first, second = engine(gamma=1), engine(order="CBA", gamma=1)
    assert first.run(steps=1).timeline == second.run(steps=1).timeline
    assert second.agents["B"].state == "I"
    assert second.agents["C"].state == "S"


def test_llm_callback_cancellation_never_becomes_fallback():
    from sentifox.simulation.propagation_simulator import LLMDrivenSimulator
    def callback(context):
        raise RunCancelled("caller cancelled")
    with pytest.raises(RunCancelled):
        LLMDrivenSimulator(callback).simulate_full(nx.DiGraph([("A", "B")]), ["A"])


def test_documented_official_intervention_string_and_explicit_stance():
    from sentifox.simulation.interventions import parse_intervention
    assert parse_intervention("official@step3").step == 3
    assert parse_intervention("kol:A@step2:oppose").new_stance == "oppose"
