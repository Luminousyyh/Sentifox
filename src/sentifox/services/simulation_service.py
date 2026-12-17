"""Full cognitive simulation bridge with instance-local RNG and step cancellation."""
from __future__ import annotations

from dataclasses import asdict, fields
import json
from typing import Any, Dict, List, Optional

from sentifox.core.contracts import RunConfig, SimulationResult
from sentifox.core.errors import RunCancelled, SimulationError
from sentifox.core.protocols import CancellationSignal, EventEmitter
from sentifox.simulation.graph_builder import build_graph_from_posts
from sentifox.simulation.influencer_detection import detect_influencers
from sentifox.simulation.interventions import (
    SeedInfectionIntervention, OfficialResponseIntervention, ReduceTransmissionIntervention,
    DeletionIntervention, InfluencerIntervention, PlatformIntervention, parse_intervention,
    compare_scenarios,
)
from sentifox.simulation.sentifox_simulator import ALGORITHM_VERSION, SentifoxSimulator


def _stable_record(record):
    return json.dumps(record, sort_keys=True, default=str, ensure_ascii=False)


def _intervention(spec):
    if isinstance(spec, str):
        intervention = parse_intervention(spec)
    else:
        data = dict(spec)
        kind = data.pop("type")
        step = int(data.pop("step", 0))
        if kind == "reduce_beta":
            intervention = ReduceTransmissionIntervention(step=step, **data)
        elif kind in {"fact_check", "official"}:
            intervention = OfficialResponseIntervention(step=step, **data)
        elif kind == "delete":
            intervention = DeletionIntervention(step=step, **data)
        elif kind == "kol":
            intervention = InfluencerIntervention(step=step, **data)
        elif kind == "platform":
            intervention = PlatformIntervention(step=step, **data)
        else:
            raise ValueError(f"unknown intervention type: {kind}")
    if intervention.step < 0:
        raise ValueError("intervention step must be nonnegative")
    return intervention


def _snapshot_dict(snapshot: Any) -> Dict[str, Any]:
    return {
        "step": int(snapshot.step),
        "hour": int(snapshot.hour),
        "infected_count": int(snapshot.infected_count),
        "susceptible_count": int(snapshot.susceptible_count),
        "recovered_count": int(snapshot.recovered_count),
        "active_agents": int(snapshot.active_agents),
        "new_actions": int(snapshot.new_actions),
        "new_relations": int(snapshot.new_relations),
        "expired_relations": int(snapshot.expired_relations),
        "hot_events": [[str(event_id), float(score)] for event_id, score in snapshot.hot_events],
        "sentiment_distribution": dict(snapshot.sentiment_distribution),
        "stance_distribution": dict(snapshot.stance_distribution),
        "top_influencers": [[str(agent_id), int(count)] for agent_id, count in snapshot.top_influencers],
        "polarization_index": float(getattr(snapshot, "polarization_index", 0.0)),
        "echo_chamber_count": int(getattr(snapshot, "echo_chamber_count", 0)),
        "discussion_count": int(getattr(snapshot, "discussion_count", 0)),
    }


def _canonical_graph(simulator: SentifoxSimulator, limit: Optional[int] = None) -> Dict[str, Any]:
    raw = simulator.temporal_graph.to_dict()
    entities = []
    id_map: Dict[str, str] = {}
    for entity in raw.get("entities", []):
        entity_type = str(entity.get("entity_type", "unknown"))
        original_id = str(entity.get("entity_id", ""))
        stable_id = original_id
        id_map[original_id] = stable_id
        entities.append(
            {
                "entity_id": stable_id,
                "entity_type": entity_type,
                "name": entity.get("name", ""),
                "properties": entity.get("properties", {}),
                "first_seen": entity.get("first_seen", 0),
                "last_seen": entity.get("last_seen", 0),
                "confidence": entity.get("confidence", 1.0),
            }
        )
    entities.sort(key=lambda item: (item["entity_type"], item["name"], item["entity_id"]))
    truncated_entities = limit is not None and len(entities) > limit
    entities = entities[:limit]

    relations = []
    for relation in raw.get("relations", []):
        relations.append(
            {
                "relation_id": relation.get("relation_id", ""),
                "source_id": id_map.get(str(relation.get("source_id")), str(relation.get("source_id"))),
                "target_id": id_map.get(str(relation.get("target_id")), str(relation.get("target_id"))),
                "relation_type": relation.get("relation_type", ""),
                "created_at": relation.get("created_at", 0),
                "expires_at": relation.get("expires_at"),
                "confidence": relation.get("confidence", 1.0),
                "weight": round(float(relation.get("weight", 1.0)), 6),
                "evidence": list(relation.get("evidence") or []),
            }
        )
    relations.sort(
        key=lambda item: (
            str(item["source_id"]),
            str(item["target_id"]),
            str(item["relation_type"]),
            int(item["created_at"]),
        )
    )
    truncated_relations = limit is not None and len(relations) > limit
    relations = relations[:limit]
    return {
        "entities": entities,
        "relations": relations,
        "stats": simulator.temporal_graph.get_stats(),
        "truncated": truncated_entities or truncated_relations,
    }


class SimulationService:
    """Drive ``SentifoxSimulator`` and expose the unified result contract."""

    def run(
        self,
        posts: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        config: RunConfig,
        *,
        cancel: Optional[CancellationSignal] = None,
        events: Optional[EventEmitter] = None,
    ) -> SimulationResult:
        if config.steps <= 0 or not config.simulation:
            return SimulationResult(
                empty=True,
                summary={"skipped": True, "reason": "simulation disabled or steps=0"},
                warnings=["simulation skipped by configuration"],
            )
        if not posts:
            return SimulationResult(
                empty=True,
                summary={"skipped": True, "reason": "no data"},
                warnings=["simulation skipped because no posts were available"],
            )
        if cancel:
            cancel.raise_if_cancelled()

        engine_config = {"use_cognitive": True, "use_communication": True, "speed": 1.0,
                         **config.metadata, "total_steps": config.steps, "seed": config.seed}

        try:
            simulator = SentifoxSimulator.from_data(
                posts,
                edges,
                config=engine_config,
            )
        except RunCancelled:
            raise
        except Exception as exc:
            raise SimulationError(f"failed to build simulation: {exc}") from exc

        if not simulator.agents:
            return SimulationResult(
                empty=True,
                summary={"skipped": True, "reason": "no agents built from data"},
                warnings=["simulation skipped because no agents were built"],
            )

        missing_seed_nodes = sorted(set(config.seed_nodes) - set(simulator.agents))
        if missing_seed_nodes:
            raise SimulationError(f"invalid seed nodes: {missing_seed_nodes}")
        seed_ids = sorted(set(config.seed_nodes))

        if not seed_ids:
            graph = build_graph_from_posts(
                sorted(posts, key=_stable_record), sorted(edges, key=_stable_record), directed=True
            )
            influencers = detect_influencers(graph, metric="pagerank", top_n=3)
            seed_ids = [
                str(item.get("node_id"))
                for item in influencers
                if item.get("node_id") in simulator.agents
            ]
        if not seed_ids:
            seed_ids = sorted(simulator.agents)[:3]

        simulator.add_intervention(SeedInfectionIntervention(seed_ids, step=0))
        try:
            for spec in config.metadata.get("interventions", []):
                intervention = _intervention(spec)
                if intervention.step >= config.steps:
                    raise ValueError("intervention step must be inside the requested run")
                if getattr(intervention, "target_id", None) not in {None, *simulator.agents}:
                    raise ValueError(f"unknown intervention target: {intervention.target_id}")
                simulator.add_intervention(intervention)
        except (TypeError, ValueError, KeyError) as exc:
            raise SimulationError(f"invalid intervention: {exc}") from exc

        interview_id = config.metadata.get("interview")
        if interview_id and interview_id not in simulator.agents:
            raise SimulationError(f"unknown interview agent: {interview_id}")

        def _callback(step: int, snapshot: Any, actions: Any) -> None:
            if events is not None:
                total = max(1, config.steps)
                events.emit(
                    "simulation_step",
                    stage="simulate",
                    message=f"simulation step {step + 1}/{config.steps}",
                    progress=round((step + 1) / total, 4),
                    step=step,
                    data={
                        "infected": int(snapshot.infected_count),
                        "susceptible": int(snapshot.susceptible_count),
                        "recovered": int(snapshot.recovered_count),
                    },
                )
            if cancel is not None:
                cancel.raise_if_cancelled()

        try:
            engine_result = simulator.run(steps=config.steps, realtime_callback=_callback, cancel=cancel)
        except RunCancelled:
            raise
        except Exception as exc:
            raise SimulationError(f"simulation run failed: {exc}") from exc

        if cancel and cancel.is_cancelled():
            raise RunCancelled("cancelled after simulation engine returned")

        snapshots = [_snapshot_dict(snapshot) for snapshot in engine_result.timeline]
        summary: Dict[str, Any] = {
            "skipped": False,
            "steps_requested": config.steps,
            "steps_executed": len(snapshots),
            "agent_count": len(simulator.agents),
            "seed_nodes": seed_ids,
            "missing_seed_nodes": missing_seed_nodes,
            "use_cognitive": bool(simulator.use_cognitive),
            "use_communication": bool(simulator.use_communication),
            "algorithm_version": ALGORITHM_VERSION,
            "interventions_applied": engine_result.interventions_applied,
            "final_graph_stats": engine_result.final_graph_stats,
        }
        if snapshots:
            final = snapshots[-1]
            summary["final"] = {
                "infected": final["infected_count"],
                "susceptible": final["susceptible_count"],
                "recovered": final["recovered_count"],
                "polarization_index": final["polarization_index"],
                "echo_chamber_count": final["echo_chamber_count"],
                "discussion_count": final["discussion_count"],
            }
            summary["peak_infected"] = max(item["infected_count"] for item in snapshots)
            summary["total_discussions"] = max(item["discussion_count"] for item in snapshots)
            summary["peak_echo_chambers"] = max(item["echo_chamber_count"] for item in snapshots)

        emotion_samples = []
        for agent_id in sorted(simulator.cognitive_agents):
            cognitive = simulator.cognitive_agents[agent_id]
            persona = simulator.agents.get(agent_id)
            emotion_samples.append(
                {
                    "agent_id": agent_id,
                    "agent_name": getattr(persona, "name", agent_id),
                    "platform": getattr(persona, "platform", ""),
                    "stance": getattr(persona, "stance", "neutral"),
                    "state": getattr(persona, "state", "S"),
                    **cognitive.emotion.to_dict(),
                }
            )
            if len(emotion_samples) >= 30:
                break

        bdi_samples = []
        agent_details = {}
        for agent_id, persona in simulator.agents.items():
            detail = {field.name: getattr(persona, field.name) for field in fields(persona)
                      if field.name not in {"rng", "seed"}}
            cognitive = simulator.cognitive_agents.get(agent_id)
            if cognitive is not None:
                detail.update(belief=asdict(cognitive.belief),
                              desire=asdict(cognitive.desire) if cognitive.desire else None,
                              intention=asdict(cognitive.intention),
                              emotion=cognitive.emotion.to_dict(),
                              reasoning_log=list(cognitive.reasoning_log),
                              memory={"working": [asdict(item) for item in cognitive.memory.working.items],
                                      "episodic": [asdict(item) for item in cognitive.memory.episodic.episodes],
                                      "semantic": dict(vars(cognitive.memory.semantic))})
                logs = cognitive.reasoning_log[-3:]
                # An idle agent has real BDI state but has made no decision.
                # Keep that distinction explicit; never invent a reasoning log.
                for log in logs or [{"step": None, "emotion": cognitive.emotion.to_dict(),
                                     "desire": cognitive.desire.goal_type if cognitive.desire else "none",
                                     "intention": cognitive.intention.target_action, "reasoning": []}]:
                    bdi_samples.append({"agent_id": agent_id, "agent_name": persona.name,
                                        **log, "emotion": log["emotion"]["dominant"],
                                        "status": "decision" if logs else "no_decision"})
            agent_details[agent_id] = detail
        # Prefer observed decisions when the graph exceeds the UI sample budget.
        bdi_samples.sort(key=lambda item: (item["status"] != "decision", item["agent_id"],
                                           -1 if item["step"] is None else item["step"]))
        bdi_samples = bdi_samples[:60]

        bridge_nodes = []
        if snapshots:
            final_snapshot = engine_result.timeline[-1]
            for node_id, score in getattr(final_snapshot, "bridge_nodes", []):
                persona = simulator.agents.get(node_id)
                bridge_nodes.append(
                    {
                        "id": node_id,
                        "name": getattr(persona, "name", node_id),
                        "score": round(float(score), 6),
                    }
                )

        engine = {"algorithm_version": ALGORITHM_VERSION,
                  "interventions_applied": engine_result.interventions_applied,
                  "final_graph_stats": engine_result.final_graph_stats,
                  "agent_logs": engine_result.agent_logs, "events": engine_result.events,
                  "agent_details": agent_details,
                  "communication": {"messages": [asdict(item) for item in simulator.communication.message_log],
                                    "threads": {key: asdict(value) for key, value in simulator.communication.threads.items()}},
                  "perception_counters": dict(simulator.temporal_graph.hot_event_counters)}
        if interview_id:
            if interview_id not in simulator.agents:
                raise SimulationError(f"interview agent was removed during simulation: {interview_id}")
            question = str(config.metadata.get("query", ""))
            engine["interview"] = {"agent_id": interview_id, "question": question,
                                   "answer": simulator.interview_agent(interview_id, question)}
        if config.metadata.get("compare_baseline"):
            baseline_config = RunConfig(**{**vars(config), "metadata": {**config.metadata,
                                       "interventions": [], "compare_baseline": False}})
            baseline = self.run(posts, edges, baseline_config, cancel=cancel)
            engine["baseline"] = {"snapshots": baseline.snapshots, "summary": baseline.summary}
            engine["comparison"] = compare_scenarios(
                {"timeline": baseline.snapshots, "final_graph_stats": baseline.summary["final_graph_stats"]},
                {"timeline": snapshots, "final_graph_stats": engine_result.final_graph_stats},
            )

        return SimulationResult(
            snapshots=snapshots,
            graph=_canonical_graph(simulator),
            emotion_samples=emotion_samples,
            bdi_samples=bdi_samples,
            bridge_nodes=bridge_nodes,
            seed_nodes=seed_ids,
            summary=summary,
            engine=engine,
            warnings=[],
            empty=not snapshots,
        )


__all__ = ["SimulationService"]
