from sentifox.simulation.interventions import compare_scenarios, DeletionIntervention, SeedInfectionIntervention
from sentifox.simulation.sentifox_simulator import SentifoxSimulator
from sentifox.core.contracts import RunConfig
from sentifox.services.simulation_service import SimulationService


def test_recovered_people_count_as_ever_infected():
    report = compare_scenarios({"timeline": [{"infected_count": 10, "recovered_count": 0}]},
        {"timeline": [{"infected_count": 0, "recovered_count": 100}]})
    assert report["infected_total"]["baseline"] == 10
    assert report["infected_total"]["intervention"] == 100
    assert report["infected_total"]["reduction_pct"] == -900
    assert report["intervention_effectiveness"] != "有效"


def test_deleted_infected_agents_remain_in_cumulative_history():
    posts = [dict(post_id=x, author_id=x, author=x, content="test", platform="test") for x in ("a", "b")]
    engine = SentifoxSimulator.from_data(posts, [], config={"beta": 0, "gamma": 1, "use_cognitive": False, "use_communication": False})
    engine.add_intervention(SeedInfectionIntervention(["a"], step=0))
    engine.add_intervention(DeletionIntervention("a", step=1))
    result = engine.run(steps=2)
    report = compare_scenarios({"timeline": [], "final_graph_stats": {"cumulative_infected": 1}},
        {"timeline": [vars(s) for s in result.timeline], "final_graph_stats": result.final_graph_stats})
    assert report["infected_total"]["intervention"] == 1
    assert result.final_graph_stats["cumulative_infected"] == 1


def test_shared_service_comparison_uses_sentiment_distribution():
    posts = [dict(post_id=str(i), author_id=str(i), author=str(i), content="bad", sentiment_label="negative", platform="test") for i in range(6)]
    edges = [dict(source_id=str(i), target_id=str((i+1)%6), relation_type="oppose", weight=1) for i in range(6)]
    result = SimulationService().run(posts, edges, RunConfig(steps=1,seed_nodes=["0"],metadata={"beta":0,"gamma":1,"use_cognitive":False,"use_communication":False,"compare_baseline":True}))
    comparison = result.engine["comparison"]
    assert comparison["infected_total"]["baseline"] == 1
    assert comparison["infected_total"]["intervention"] == 1
    assert comparison["negative_ratio"]["baseline"] == 1
    assert comparison["negative_ratio"]["intervention"] == 1
