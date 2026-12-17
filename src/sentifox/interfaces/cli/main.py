"""舆情分析系统 CLI: presentation and argument translation only."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import shlex
import sys
import webbrowser

from rich.console import Console

from sentifox.core.contracts import RunConfig
from sentifox.core.errors import ConfigurationError, RunCancelled
from sentifox.interfaces.cli.ascii_fox import play_startup_animation, print_welcome_with_fox
from sentifox.interfaces.cli.ui import CommandHistory
from sentifox.services.doctor_service import DoctorService
from sentifox.services.migration_service import LegacyMigrationService
from sentifox.services.pipeline_service import PipelineService
from sentifox.services.legacy_commands import LegacyCommandService

HAS_RICH = True
console = Console()


def add_global_options(parser, inherited=False):
    defaults = argparse.SUPPRESS if inherited else None
    parser.add_argument("--mode", choices=["offline", "online"], default=argparse.SUPPRESS if inherited else "offline")
    parser.add_argument("--data-dir", default=defaults, help="工作区数据目录")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS if inherited else False, help="JSON输出")


def config_from_args(args):
    command = args.command
    mode = getattr(args, "mode", "offline")
    if command == "demo" and mode != "offline":
        raise ConfigurationError("demo requires --mode offline; use pipeline --mode online for live data")
    if command == "crawl" and mode != "online":
        raise ConfigurationError("crawl requires --mode online; offline mock data is available through mock/demo")
    if command == "mock" and mode != "offline":
        raise ConfigurationError("mock requires --mode offline")
    if command == "simulate" and not args.from_data:
        raise ConfigurationError("simulate requires --from-data")
    seed = getattr(args, "random_seed", 42)
    if command == "demo":
        seed = args.seed
    steps = getattr(args, "simulate_steps", getattr(args, "steps", 0))
    simulate = command in ("demo", "pipeline", "simulate") and not getattr(args, "no_simulate", False)
    if not simulate:
        steps = 0
    raw_keywords = getattr(args, "keywords", "")
    metadata = {
        "time_range": getattr(args, "time_range", "all"),
        "clusters": getattr(args, "clusters", 5),
        "title": getattr(args, "title", "舆情分析报告"),
        "interventions": list(getattr(args, "intervention", [])),
        "compare_baseline": getattr(args, "compare_baseline", False),
        "interview": getattr(args, "interview", ""),
        "query": getattr(args, "query", ""),
        "use_cognitive": not getattr(args, "no_cognitive", False),
        "use_communication": not getattr(args, "no_communication", False),
        "realtime": getattr(args, "realtime", False),
        "simulate_report": getattr(args, "report", getattr(args, "simulate_report", True)),
        "beta": getattr(args, "beta", 0.3),
        "gamma": getattr(args, "gamma", 0.1),
        "model": getattr(args, "model", "sir"),
        "layout": getattr(args, "layout", "force_atlas2"),
        "sentiment": getattr(args, "sentiment", ""),
        "sync_vectors": command == "mock" and not getattr(args, "no_vectors", False),
        "read_scope": "stored" if command not in ("demo", "pipeline", "mock", "crawl") else "acquired",
    }
    if metadata["clusters"] <= 0:
        raise ConfigurationError("clusters must be positive")
    if command == "graph" and (not 0 <= metadata["beta"] <= 1 or not 0 <= metadata["gamma"] <= 1):
        raise ConfigurationError("beta and gamma must be between 0 and 1")
    platforms = getattr(args, "platforms", None) or ([args.platform] if getattr(args, "platform", "") else [])
    source = "live" if mode == "online" else ("mock" if command in ("demo", "pipeline", "mock") else "legacy")
    kwargs = dict(mode=mode, seed=seed, source=source, seed_nodes=list(getattr(args, "seed", [])) if command == "simulate" else [],
                  keywords=[item.strip() for item in raw_keywords.split(",") if item.strip()] or ["品牌", "产品"], platforms=platforms,
                  count=getattr(args, "count", 50), steps=steps, simulation=simulate,
                  max_posts=getattr(args, "max_posts", 2000), output_dir=getattr(args, "output_dir", ""), metadata=metadata)
    if getattr(args, "data_dir", None):
        kwargs["data_dir"] = args.data_dir
    return RunConfig(**kwargs)


def _event_printer(event):
    console.print(f"[{event.stage}] {event.message}", markup=False)


def _pipeline(args):
    config = config_from_args(args)
    callback = _event_printer if (getattr(args, "verbose", False) or getattr(args, "realtime", False)) and not getattr(args, "json", False) else None
    return PipelineService().run(config, on_event=callback).to_dict()


def _legacy(args):
    config = config_from_args(args)
    service = LegacyCommandService(config)
    callback = _event_printer if getattr(args, "realtime", False) and not getattr(args, "json", False) else None
    if args.command == "rag" and not args.query and config.mode == "online":
        if getattr(args, "json", False):
            raise ConfigurationError("rag --json requires --query")
        answers = []
        while True:
            try:
                query = input("问题（exit 退出）> ").strip()
            except EOFError:
                break
            if query.lower() in ("exit", "quit", "q"):
                break
            if not query:
                continue
            question_args = argparse.Namespace(**{**vars(args), "query": query})
            answer = service.execute("rag", question_args, on_event=callback)
            answers.append(answer)
            console.print(answer.get("answer", ""), markup=False)
        return {"status": "completed", "answers": answers}
    return service.execute(args.command, args, on_event=callback)


cmd_init = cmd_mock = cmd_crawl = cmd_status = cmd_overview = cmd_topics = cmd_graph = _legacy
cmd_rag = cmd_insight = cmd_alert = cmd_report = cmd_sync_vectors = cmd_test = cmd_simulate = _legacy
cmd_pipeline = cmd_demo = _pipeline


def cmd_doctor(args):
    payload = DoctorService().run(config_from_args(args)).to_dict()
    payload["status"] = "completed" if payload["ok"] else "failed"
    return payload


def cmd_migrate_data(args):
    config = config_from_args(args)
    payload = LegacyMigrationService().migrate(args.source, data_dir=config.data_dir, backup_dir=args.backup_dir, dry_run=args.dry_run).to_dict()
    payload["migration_status"] = payload["status"]
    payload["status"] = "completed" if payload["verified"] else "failed"
    return payload


class CLIExit(Exception):
    """CLI 内部退出信号，不终止整个进程"""
    pass


class NoExitArgumentParser(argparse.ArgumentParser):
    """Report argparse errors without terminating the interactive shell."""
    def error(self, message):
        self._print_message(f"{self.prog}: error: {message}\n", sys.stderr)
        raise CLIExit(2)

    def exit(self, status=0, message=None):
        if message:
            self._print_message(message, sys.stderr)
        raise CLIExit(status)


def build_parser():
    parser = NoExitArgumentParser(
        prog="sentifox",
        description="舆情分析系统 CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=""",
示例:
  sentifox init
  sentifox mock --count 200 --keywords "品牌,产品"
  sentifox crawl --platforms 微博 知乎 --count 30
  sentifox status
  sentifox overview --time-range 7d --insight
  sentifox topics --clusters 5
  sentifox graph --simulate --model sir --output graph.html --open
  sentifox rag --query "最近负面舆情主要集中在哪些方面？"
  sentifox insight
  sentifox alert
  sentifox report --title "周报"
  sentifox pipeline --keywords "品牌" --count 50 --open --simulate-steps 48
  sentifox pipeline --keywords "品牌" --count 50 --no-simulate
  sentifox simulate --from-data --steps 48 --realtime --report
  sentifox test
        """,

    )
    add_global_options(parser)
    subparsers = parser.add_subparsers(dest="command", help="可用命令")

    # init
    subparsers.add_parser("init", help="初始化数据库")

    # mock
    p_mock = subparsers.add_parser("mock", help="生成模拟数据并处理")
    p_mock.add_argument("--count", type=int, default=200, help="帖子数量")
    p_mock.add_argument("--keywords", type=str, default="", help="关键词，逗号分隔")
    p_mock.add_argument("--clusters", type=int, default=5, help="话题聚类数")
    p_mock.add_argument("--no-vectors", action="store_true", help="跳过向量库同步")

    # crawl
    p_crawl = subparsers.add_parser("crawl", help="真实采集")
    p_crawl.add_argument("--platforms", nargs="+", help="平台列表")
    p_crawl.add_argument("--keywords", type=str, default="", help="关键词")
    p_crawl.add_argument("--count", type=int, default=50, help="每平台数量")

    # status
    subparsers.add_parser("status", help="查看平台状态")

    # overview
    p_overview = subparsers.add_parser("overview", help="概览统计")
    p_overview.add_argument("--time-range", type=str, default="7d", choices=["24h", "3d", "7d", "30d", "all"], help="时间范围")
    p_overview.add_argument("--platforms", nargs="+", help="平台筛选")
    p_overview.add_argument("--insight", action="store_true", help="生成AI洞察")

    # topics
    p_topics = subparsers.add_parser("topics", help="话题分析")
    p_topics.add_argument("--time-range", type=str, default="all", choices=["24h", "3d", "7d", "30d", "all"])
    p_topics.add_argument("--clusters", type=int, default=5, help="聚类数")

    # graph
    p_graph = subparsers.add_parser("graph", help="传播图谱")
    p_graph.add_argument("--time-range", type=str, default="all", choices=["24h", "3d", "7d", "30d", "all"])
    p_graph.add_argument("--simulate", action="store_true", help="运行传播模拟")
    p_graph.add_argument("--model", type=str, default="sir", choices=["sir", "agent"], help="模拟模型")
    p_graph.add_argument("--beta", type=float, default=0.3, help="SIR感染率")
    p_graph.add_argument("--gamma", type=float, default=0.1, help="SIR恢复率")
    p_graph.add_argument("--steps", type=int, default=50, help="模拟步数")
    p_graph.add_argument("--layout", type=str, default="force_atlas2", help="网络布局")
    p_graph.add_argument("--output", type=str, default="", help="输出HTML文件路径")
    p_graph.add_argument("--open", action="store_true", help="生成后自动打开浏览器")

    # rag
    p_rag = subparsers.add_parser("rag", help="RAG智能问答")
    p_rag.add_argument("--query", type=str, default="", help="问题（为空则进入交互模式）")
    p_rag.add_argument("--platform", type=str, default="", help="过滤平台")
    p_rag.add_argument("--sentiment", type=str, default="", choices=["", "positive", "negative", "neutral"], help="过滤情感")

    # insight
    p_insight = subparsers.add_parser("insight", help="AI洞察")
    p_insight.add_argument("--time-range", type=str, default="all", choices=["24h", "3d", "7d", "30d", "all"])

    # alert
    p_alert = subparsers.add_parser("alert", help="告警列表")
    p_alert.add_argument("--limit", type=int, default=20, help="显示条数")

    # report
    p_report = subparsers.add_parser("report", help="生成报告")
    p_report.add_argument("--title", type=str, default="舆情分析报告", help="报告标题")
    p_report.add_argument("--time-range", type=str, default="all", choices=["24h", "3d", "7d", "30d", "all"])
    p_report.add_argument("--platforms", nargs="+", help="平台筛选")

    # sync-vectors
    subparsers.add_parser("sync-vectors", help="同步到向量库")

    # pipeline
    p_pipeline = subparsers.add_parser("pipeline", help="完整流水线")
    p_pipeline.add_argument("--keywords", type=str, default="", help="关键词")
    p_pipeline.add_argument("--platforms", nargs="+", help="平台列表")
    p_pipeline.add_argument("--count", type=int, default=50, help="每平台数量")
    p_pipeline.add_argument("--verbose", action="store_true", help="详细输出")
    p_pipeline.add_argument("--output-dir", type=str, default="", help="输出目录（报告和图谱HTML）")
    p_pipeline.add_argument("--open", action="store_true", help="自动打开传播图谱")
    p_pipeline.add_argument("--simulate-steps", type=int, default=48, help="Sentifox 仿真步数（默认48，0=不仿真）")
    p_pipeline.add_argument("--no-simulate", action="store_true", help="跳过 Sentifox 仿真")
    p_pipeline.add_argument("--simulate-report", action="store_true", default=True, help="生成仿真 HTML 报告")
    p_pipeline.add_argument("--max-posts", type=int, default=2000, help="仿真时最大加载帖子数")

    # test
    subparsers.add_parser("test", help="功能测试")
    
    # simulate (Sentifox 传播仿真)
    p_simulate = subparsers.add_parser("simulate", help="Sentifox 多智能体传播仿真")
    p_simulate.add_argument("--from-data", action="store_true", help="从当前数据库数据构建仿真")
    p_simulate.add_argument("--steps", type=int, default=48, help="仿真步数（每步=1小时）")
    p_simulate.add_argument("--seed", nargs="+", default=[], help="种子节点ID列表")
    p_simulate.add_argument("--max-posts", type=int, default=2000, help="最大加载帖子数")
    p_simulate.add_argument("--intervention", nargs="+", default=[], help="干预措施（如 delete:user@step10）")
    p_simulate.add_argument("--compare-baseline", action="store_true", help="与无干预基准对比")
    p_simulate.add_argument("--realtime", action="store_true", help="CLI 实时展示仿真过程")
    p_simulate.add_argument("--report", action="store_true", help="生成 HTML 报告")
    p_simulate.add_argument("--open", action="store_true", help="仿真结束后自动打开报告")
    p_simulate.add_argument("--interview", type=str, default="", help="采访指定 Agent")
    p_simulate.add_argument("--query", type=str, default="", help="采访问题")

    commands = {
        "init": cmd_init,
        "mock": cmd_mock,
        "crawl": cmd_crawl,
        "status": cmd_status,
        "overview": cmd_overview,
        "topics": cmd_topics,
        "graph": cmd_graph,
        "rag": cmd_rag,
        "insight": cmd_insight,
        "alert": cmd_alert,
        "report": cmd_report,
        "sync-vectors": cmd_sync_vectors,
        "pipeline": cmd_pipeline,
        "test": cmd_test,
        "simulate": cmd_simulate,
    }

    p_simulate.add_argument("--random-seed", type=int, default=42, help="随机数种子（--seed 仍为节点ID）")
    p_simulate.add_argument("--no-cognitive", action="store_true", help="禁用认知层")
    p_simulate.add_argument("--no-communication", action="store_true", help="禁用交流层")
    subparsers.add_parser("doctor", help="本地环境诊断（不访问网络）")
    demo = subparsers.add_parser("demo", help="确定性的离线完整演示")
    demo.add_argument("--seed", type=int, default=42)
    demo.add_argument("--count", type=int, default=50)
    demo.add_argument("--steps", type=int, default=12)
    demo.add_argument("--keywords", default="品牌,产品")
    demo.add_argument("--output-dir", default="")
    demo.add_argument("--no-simulate", action="store_true")
    migration = subparsers.add_parser("migrate-data", help="备份并校验旧SQLite数据迁移")
    migration.add_argument("--source", default=None, help="旧数据库路径，默认 ./data/sentiment.db")
    migration.add_argument("--backup-dir", default=None)
    migration.add_argument("--dry-run", action="store_true")
    commands.update({"doctor": cmd_doctor, "demo": cmd_demo, "migrate-data": cmd_migrate_data})
    market = subparsers.add_parser("swarm", help="大规模协同仿真、基准和事件回放")
    market.add_argument("action", choices=("run","benchmark","compare","replay"))
    market.add_argument("--agents", type=int, default=1000)
    market.add_argument("--steps", type=int, default=100)
    market.add_argument("--seed", type=int, default=42)
    market.add_argument("--strategy", choices=("independent","fixed","local"), default="local")
    market.add_argument("--scenario", choices=("allocation","skills","information","outage"), default="skills")
    market.add_argument("--suite", choices=("scale","coordination"), default="coordination")
    market.add_argument("--run-id")
    market.add_argument("--resume")
    market.add_argument("--step",type=int)
    online = market.add_mutually_exclusive_group()
    online.add_argument("--provider",choices=("deepseek",))
    online.add_argument("--offline",action="store_true")
    def market_command(args):
        from sentifox.services.swarm import command
        return command(args)
    commands["swarm"]=market_command
    for sub in subparsers.choices.values():
        add_global_options(sub, inherited=True)
    return parser, commands, subparsers


def print_welcome():
    print_welcome_with_fox()


def print_interactive_help(subparsers):
    for name, sub in subparsers.choices.items():
        console.print(f"  {name:14} {sub.description or ''}", markup=False)
    console.print("help / ? / h: 帮助; history: 最近命令; clear: 清屏; exit / quit / q: 退出", markup=False)


def _execute(args, commands):
    try:
        # Third-party tokenizer diagnostics go to stderr so JSON remains parseable.
        with redirect_stdout(sys.stderr):
            payload = commands[args.command](args)
        if payload is None:  # injected REPL handlers may render their own output
            return 0
        if hasattr(payload, "to_dict"):
            payload = payload.to_dict()
        payload.setdefault("status", "completed")
        code = {"completed": 0, "cancelled": 130, "failed": 1}.get(payload["status"], 1)
        if getattr(args, "open", False) and code == 0:
            target = payload.get("open_path") or payload.get("reports", {}).get("html")
            if target:
                webbrowser.open(Path(target).resolve().as_uri())
    except (KeyboardInterrupt, RunCancelled):
        payload, code = {"status": "cancelled", "errors": ["cancelled by user"]}, 130
    except Exception as exc:
        payload, code = {"status": "failed", "errors": [f"{type(exc).__name__}: {exc}"]}, 1
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, default=str))
    else:
        console.print(json.dumps(payload, ensure_ascii=False, default=str, indent=2), markup=False, highlight=False)
    return code


def interactive_mode(parser, commands, subparsers):
    play_startup_animation()
    print_welcome()
    history = CommandHistory()
    while True:
        try:
            user_input = input("sentifox> ")
        except (EOFError, KeyboardInterrupt):
            history.save()
            return 0
        user_input = re.sub(r"[\ufeff\u200b\u200c\u200d\x00]", "", user_input).strip()
        if not user_input:
            continue
        lowered = user_input.lower()
        if lowered in ("exit", "quit", "q"):
            history.save()
            return 0
        if lowered in ("help", "?", "h"):
            print_interactive_help(subparsers)
            continue
        if lowered == "clear":
            console.clear()
            print_welcome()
            continue
        if lowered == "history":
            for item in history.get_recent(20):
                console.print(item, markup=False)
            continue
        history.add(user_input)
        try:
            # POSIX tokenization preserves quoted titles and query strings.
            args = parser.parse_args(shlex.split(user_input))
            if args.command:
                _execute(args, commands)
        except CLIExit:
            continue
        except ValueError as exc:
            console.print(str(exc), markup=False)


def main(argv=None):
    # Pipe output has a stable encoding on Windows as well as Unix. Changing
    # an environment variable after startup would not reconfigure TextIOWrapper.
    if argv is None:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
    parser, commands, subparsers = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        if not arguments:
            code = interactive_mode(parser, commands, subparsers)
        else:
            try:
                args = parser.parse_args(arguments)
            except CLIExit as exc:
                code = exc.args[0] if exc.args else 0
            else:
                if not args.command:
                    parser.print_help()
                    code = 0
                else:
                    code = _execute(args, commands)
    except KeyboardInterrupt:
        code = 130
    # Existing launchers call main() without sys.exit; preserve real shell exits.
    if argv is None:
        raise SystemExit(code)
    return code


if __name__ == "__main__":
    main()
