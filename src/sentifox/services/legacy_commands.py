"""Compatibility operations for the legacy CLI, using the shared workspace.

Optional online integrations are reached only through WorkspaceService. Importing
this module does not initialise storage, load models, or contact a provider.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sentifox.core import config as app_config
from sentifox.core.contracts import RunConfig
from sentifox.core.errors import ConfigurationError
from sentifox.core.protocols import EventEmitter
from sentifox.core.serialization import jsonable
from sentifox.services.workspace_service import WorkspaceService


class LegacyCommandService:
    def __init__(self, config: RunConfig):
        self.config = config
        self.workspace = WorkspaceService(config)

    def execute(self, command: str, args: Any, on_event=None) -> dict:
        handlers = {
            "init": self._init, "status": self._status,
            "overview": self._overview, "topics": self._topics,
            "graph": self._graph, "rag": self._rag, "insight": self._insight,
            "alert": self._alerts, "report": self._report,
            "sync-vectors": self._vectors, "mock": self._ingest,
            "crawl": self._ingest, "simulate": self._simulate,
            "test": self._test, "pipeline": self._pipeline,
        }
        if command not in handlers:
            raise ConfigurationError(f"unknown legacy command: {command}")
        self.command = command
        self.events = EventEmitter(on_event)
        with app_config.data_dir_scope(str(self.workspace.data_dir)):
            payload = handlers[command](args)
        payload = jsonable(payload)
        payload.setdefault("status", "completed")
        return payload

    def _init(self, args):
        from sentifox.adapters import database
        database.init_db(str(self.workspace.db_path))
        return {"db_path": str(self.workspace.db_path), "tables": database.table_counts()}

    def _status(self, args):
        from sentifox.services.data_service import SOCIAL_CREDENTIALS
        import os
        platforms = {}
        for platform in app_config.CONFIG.crawler.platforms:
            credential = SOCIAL_CREDENTIALS.get(platform)
            supported = platform in (*SOCIAL_CREDENTIALS, "新闻")
            configured = bool(os.environ.get(credential, "")) if credential else supported
            platforms[platform] = {
                "available": supported and configured,
                "supported": supported,
                "credential_configured": configured,
                "reason": "configured" if supported and configured else "credentials missing" if supported else "live adapter unavailable",
            }
        return {"mode": self.config.mode, "platforms": platforms,
                "db_path": str(self.workspace.db_path), "total_posts": self.workspace.overview()["total_posts"]}

    def _overview(self, args):
        result = self.workspace.overview()
        if getattr(args, "insight", False):
            result["insight"] = self.workspace.insight()
        return result

    def _selected(self):
        if self.config.max_posts <= 0:
            raise ConfigurationError("max-posts must be positive")
        return self.workspace.posts(limit=self.config.max_posts), self.workspace.edges()

    def _topics(self, args):
        from sentifox.services.analysis_service import AnalysisService
        posts, edges = self._selected()
        analysis = AnalysisService().analyze(posts, edges, self.config)
        return {"topics": analysis["topics"], "keywords": analysis["keywords"],
                "empty": analysis["empty"], "post_count": len(posts),
                "warnings": analysis["warnings"], "provenance": self.workspace.overview()["provenance"]}

    def _rag(self, args):
        return self.workspace.ask(getattr(args, "query", ""))

    def _insight(self, args):
        return self.workspace.insight()

    def _vectors(self, args):
        return self.workspace.sync_vectors()

    def _alerts(self, args):
        from sentifox.adapters import database
        limit = getattr(args, "limit", 20)
        if limit < 0:
            raise ConfigurationError("limit must be non-negative")
        return {"alerts": database.get_alerts(limit=limit) if self.workspace.db_path.exists() else []}

    def _pipeline(self, args):
        from sentifox.services.pipeline_service import PipelineService
        return PipelineService().run(self.config, on_event=self.events.callback).to_dict()

    def _ingest(self, args):
        if self.command == "mock" and (self.config.mode != "offline" or self.config.source != "mock"):
            raise ConfigurationError("mock requires offline mock source")
        if self.command == "crawl" and (self.config.mode != "online" or self.config.source != "live"):
            raise ConfigurationError("crawl requires online live source")
        from sentifox.services.pipeline_service import PipelineService
        count = self.config.count
        if self.command == "crawl":
            # DataService accepts a total; legacy --count is per platform.
            count *= len(self.config.platforms or app_config.PLATFORMS)
        result = PipelineService().run(replace(self.config, simulation=False, steps=0, count=count), on_event=self.events.callback).to_dict()
        if result["status"] == "completed" and self.command == "mock":
            if getattr(args, "no_vectors", False):
                result["vectors"] = {"status": "skipped", "reason": "--no-vectors"}
            else:
                result["vectors"] = {"status": "skipped", "reason": "vector synchronization requires --mode online; run sync-vectors --mode online explicitly"}
                result.setdefault("warnings", []).append(result["vectors"]["reason"])
        return result

    def _report(self, args):
        from sentifox.adapters.reports.generator import generate_report
        period = self.config.metadata.get("time_range", "all")
        end = datetime.fromisoformat(str(self.config.clock)) if self.config.clock else datetime.now()
        hours = {"24h": 24, "3d": 72, "7d": 168, "30d": 720}
        if period != "all" and period not in hours:
            raise ConfigurationError(f"unknown time range: {period}")
        start = end - timedelta(hours=hours[period]) if period != "all" else None
        path = generate_report(title=getattr(args, "title", "舆情分析报告"),
                               platforms=self.config.platforms or None,
                               start_time=start, end_time=end if start else None)
        return {"reports": {"docx": str(Path(path).resolve())},
                "provenance": self.workspace.overview()["provenance"]}

    def _graph(self, args):
        from sentifox.simulation.graph_builder import build_graph_from_posts, get_graph_stats
        from sentifox.simulation.influencer_detection import detect_influencers, detect_negative_amplifiers
        posts, edges = self._selected()
        graph = build_graph_from_posts(posts, edges, directed=True)
        result = {"graph": get_graph_stats(graph), "influencers": detect_influencers(graph),
                  "negative_amplifiers": detect_negative_amplifiers(graph), "empty": not posts,
                  "provenance": self.workspace.overview()["provenance"]}
        layout = getattr(args, "layout", "force_atlas2")
        layouts = {"force_atlas2": "forceAtlas2Based", "barnes_hut": "barnesHut", "repulsion": "repulsion", "hierarchical": "hierarchicalRepulsion"}
        if layout not in layouts:
            raise ConfigurationError(f"unknown graph layout: {layout}; choices: {', '.join(layouts)}")
        if getattr(args, "simulate", False):
            from sentifox.simulation.propagation_simulator import simulate_sir, simulate_agent_based
            if not posts or not graph:
                raise ConfigurationError("graph simulation requires stored posts with author nodes")
            beta, gamma, steps = args.beta, args.gamma, args.steps
            if not 0 <= beta <= 1 or not 0 <= gamma <= 1 or steps <= 0:
                raise ConfigurationError("beta/gamma must be in [0,1] and steps must be positive")
            seeds = [item["node_id"] for item in detect_influencers(graph, top_n=3)]
            if args.model == "sir":
                timeline = simulate_sir(graph, seeds, beta=beta, gamma=gamma, steps=steps).timeline
            elif args.model == "agent":
                timeline = simulate_agent_based(graph, seeds, steps=steps, base_prob=beta, gamma=gamma, seed=self.config.seed)
            else:
                raise ConfigurationError(f"unknown graph simulation model: {args.model}")
            result["simulation"] = {"model": args.model, "seed_nodes": seeds, "timeline": timeline}
        output = getattr(args, "output", "")
        if output or getattr(args, "open", False):
            from sentifox.interfaces.visualization.graph_viz import create_pyvis_network, add_nodes_to_network, add_edges_to_network
            network = create_pyvis_network(graph)
            network.cdn_resources = "in_line"
            add_nodes_to_network(network, graph)
            add_edges_to_network(network, graph)
            network.options["physics"]["solver"] = layouts[layout]
            if layout == "hierarchical":
                network.set_options('{"layout":{"hierarchical":{"enabled":true}},"physics":{"solver":"hierarchicalRepulsion"}}')
            path = Path(output).expanduser().resolve() if output else self._output_path("graph.html")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(network.generate_html(), encoding="utf-8")
            result["open_path"] = str(path)
        result["layout"] = layout
        return result

    def _output_path(self, name):
        from sentifox.core.contracts import ensure_run_id
        root = Path(self.config.output_dir).expanduser().resolve() if self.config.output_dir else self.workspace.data_dir / "runs"
        folder = root / ensure_run_id("legacy")
        folder.mkdir(parents=True, exist_ok=False)
        return folder / name

    def _simulate(self, args):
        from sentifox.simulation.sentifox_simulator import SentifoxSimulator
        from sentifox.simulation.interventions import SeedInfectionIntervention, parse_intervention, OfficialResponseIntervention, compare_scenarios
        from sentifox.simulation.graph_builder import build_graph_from_posts
        from sentifox.simulation.influencer_detection import detect_influencers
        if not getattr(args, "from_data", False):
            raise ConfigurationError("simulate requires --from-data")
        steps = getattr(args, "steps", self.config.steps)
        if steps <= 0:
            raise ConfigurationError("steps must be positive for simulate")
        posts, edges = self._selected()
        if not posts:
            raise ConfigurationError("simulation requires stored posts; run mock or demo first")
        metadata = self.config.metadata
        engine_config = {"total_steps": steps, "seed": self.config.seed,
                         "use_cognitive": metadata.get("use_cognitive", True),
                         "use_communication": metadata.get("use_communication", True),
                         "beta": metadata.get("beta", 0.3), "gamma": metadata.get("gamma", 0.1)}
        simulator = SentifoxSimulator.from_data(posts, edges, config=engine_config)
        if not simulator.agents:
            raise ConfigurationError("no agents could be built from the selected posts")
        seeds = self.config.seed_nodes or [item["node_id"] for item in detect_influencers(build_graph_from_posts(posts, edges), top_n=3) if item["node_id"] in simulator.agents]
        seeds = seeds or sorted(simulator.agents)[:3]
        missing = set(seeds) - set(simulator.agents)
        if missing:
            raise ConfigurationError(f"unknown seed nodes: {sorted(missing)}")
        simulator.add_intervention(SeedInfectionIntervention(seeds, step=0))
        for spec in metadata.get("interventions", []):
            try:
                intervention = OfficialResponseIntervention(int(spec.split("@step", 1)[1])) if spec.startswith("official@step") else parse_intervention(spec)
            except (ValueError, IndexError) as exc:
                raise ConfigurationError(f"invalid intervention: {spec}") from exc
            if not 0 <= intervention.step < steps:
                raise ConfigurationError(f"intervention step is outside simulation: {spec}")
            target = getattr(intervention, "target_id", None)
            if target is not None and target not in simulator.agents:
                raise ConfigurationError(f"unknown intervention target: {target}")
            platform = getattr(intervention, "platform", None)
            if platform and platform not in {agent.platform for agent in simulator.agents.values()}:
                raise ConfigurationError(f"unknown intervention platform: {platform}")
            simulator.add_intervention(intervention)
        interview = metadata.get("interview", "")
        if interview and interview not in simulator.agents:
            raise ConfigurationError(f"unknown interview agent: {interview}")
        if metadata.get("query") and not interview:
            raise ConfigurationError("simulate --query requires --interview AGENT_ID")

        def callback(step, snapshot, actions):
            self.events.emit("simulation_step", stage="simulate", step=step,
                             message=f"simulation step {step + 1}/{steps}",
                             progress=(step + 1) / steps,
                             data={"infected": snapshot.infected_count, "actions": len(actions)})

        engine_result = simulator.run(steps=steps, realtime_callback=callback)
        simulation = jsonable(engine_result)
        cognitive = {"emotion_samples": [], "bdi_samples": [], "bridge_nodes": []}
        for agent_id, agent in simulator.cognitive_agents.items():
            persona = simulator.agents.get(agent_id)
            cognitive["emotion_samples"].append({"agent_id": agent_id, "agent_name": getattr(persona, "name", agent_id),
                                                  "emotion": agent.emotion.dominant, "intensity": agent.emotion.intensity,
                                                  "arousal": agent.emotion.arousal, "valence": agent.emotion.valence})
            cognitive["bdi_samples"].extend({"agent_id": agent_id, "agent_name": getattr(persona, "name", agent_id),
                                              **log, "emotion": log.get("emotion", {}).get("dominant", "?")}
                                             for log in agent.reasoning_log)
        if engine_result.timeline:
            cognitive["bridge_nodes"] = [{"id": node, "name": getattr(simulator.agents.get(node), "name", node), "score": score}
                                           for node, score in engine_result.timeline[-1].bridge_nodes]
        result = {"simulation": simulation, "seed_nodes": seeds,
                  "use_cognitive": simulator.use_cognitive, "use_communication": simulator.use_communication,
                  "provenance": self.workspace.overview()["provenance"]}
        result["cognitive"] = cognitive
        if metadata.get("compare_baseline", False):
            baseline = SentifoxSimulator.from_data(posts, edges, config=engine_config)
            baseline.add_intervention(SeedInfectionIntervention(seeds, step=0))
            baseline_result = jsonable(baseline.run(steps=steps))
            for payload in (baseline_result, simulation):
                for snapshot in payload["timeline"]:
                    counts = snapshot["sentiment_distribution"]
                    snapshot["negative_ratio"] = counts.get("negative", 0) / max(1, sum(counts.values()))
            result["baseline"] = baseline_result
            result["comparison"] = compare_scenarios(baseline_result, simulation)
        if interview:
            question = metadata.get("query") or "你为什么持有目前的立场？"
            result["interview"] = {"agent_id": interview, "question": question,
                                   "answer": simulator.interview_agent(interview, question)}
        if getattr(args, "report", False) or getattr(args, "open", False):
            from sentifox.simulation.simulation_report import generate_simulation_report
            path = generate_simulation_report(engine_result, simulator.temporal_graph.to_dict(),
                                               cognitive_data=cognitive,
                                               output_path=str(self._output_path("simulation.html")), simulator=simulator)
            result["reports"] = {"html": path}
            result["open_path"] = path
        return result

    def _test(self, args):
        from sentifox.services.doctor_service import DoctorService
        from sentifox.services.data_service import DataService
        from sentifox.services.analysis_service import AnalysisService
        from sentifox.simulation.sentifox_simulator import SentifoxSimulator
        config = replace(self.config, mode="offline", source="mock", count=5, steps=1)
        report = DoctorService().run(config).to_dict()
        bundle = DataService().acquire(config)
        analysis = AnalysisService().analyze(bundle.posts, bundle.edges, config)
        simulator = SentifoxSimulator.from_data(bundle.posts, bundle.edges, config={"seed": config.seed})
        timeline = simulator.run(steps=1).timeline
        ok = report["ok"] and not analysis["empty"] and len(timeline) == 1
        return {"status": "completed" if ok else "failed", "doctor": report,
                "checks": {"mock_posts": len(bundle.posts), "analyzed_posts": analysis["post_count"], "simulation_steps": len(timeline)},
                "errors": [] if ok else ["local functional checks failed"]}
