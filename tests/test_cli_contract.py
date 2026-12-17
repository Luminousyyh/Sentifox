"""Frozen pre-migration CLI contract must survive the src-layout move."""
import json
from pathlib import Path

from sentifox.interfaces.cli.main import build_parser

from conftest import ROOT, run_python

FIXTURES = ROOT / "tests" / "fixtures"


def _normalize(parser, commands):
    out = {"prog": parser.prog, "commands": {}, "command_order": list(commands)}
    for action in parser._actions:
        if action.__class__.__name__ != "_SubParsersAction":
            continue
        for name, sub in action.choices.items():
            options = []
            for opt in sub._actions:
                if not opt.option_strings:
                    continue
                options.append(
                    {
                        "flags": list(opt.option_strings),
                        "dest": opt.dest,
                        "default": opt.default
                        if isinstance(opt.default, (str, int, float, bool, list, type(None)))
                        else str(opt.default),
                        "choices": list(opt.choices) if opt.choices else None,
                        "nargs": opt.nargs if isinstance(opt.nargs, (str, int, type(None))) else str(opt.nargs),
                        "action": opt.__class__.__name__,
                        "type": getattr(opt.type, "__name__", None),
                        "help": opt.help,
                    }
                )
            out["commands"][name] = {
                "help": sub.description if sub.description else None,
                "options": options,
            }
    return out


def test_command_and_option_contract_matches_baseline():
    baseline = json.loads((FIXTURES / "cli_contract.json").read_text(encoding="utf-8"))
    parser, commands, _ = build_parser()
    actual = _normalize(parser, commands)
    assert actual["prog"] == baseline["prog"]
    assert set(baseline["command_order"]) <= set(actual["command_order"])
    for name, original in baseline["commands"].items():
        options = {tuple(option["flags"]): option for option in actual["commands"][name]["options"]}
        for old in original["options"]:
            assert tuple(old["flags"]) in options, (name, old["flags"])
            new = options[tuple(old["flags"])]
            for key in ("dest", "default", "choices", "nargs", "action", "type"):
                assert new[key] == old[key], (name, old["flags"], key)


def test_source_launcher_help_matches_baseline():
    baseline = json.loads((FIXTURES / "cli_contract.json").read_text(encoding="utf-8"))
    run = run_python(["cli.py", "--help"], cwd=ROOT, env=_clean_env())
    assert run.returncode == 0, run.stderr
    assert "usage: sentifox" in run.stdout
    assert "舆情分析系统 CLI" in run.stdout
    for command in baseline["command_order"]:
        assert command in run.stdout
    assert "示例:" in run.stdout
    assert "sentifox simulate --from-data" in run.stdout
    assert "-h, --help" in run.stdout


def test_installed_module_help(data_dir_env, tmp_path):
    run = run_python(["-m", "sentifox", "--help"], cwd=tmp_path, env=data_dir_env)
    assert run.returncode == 0, run.stderr
    assert "usage: sentifox" in run.stdout
    assert "simulate" in run.stdout
    # --help must not create the storage directory (import purity).
    assert not Path(data_dir_env["SENTIFOX_DATA_DIR"]).exists()


def test_subcommand_help_still_available(tmp_path, data_dir_env):
    for command in ("simulate", "pipeline"):
        run = run_python(["-m", "sentifox", command, "--help"], cwd=tmp_path, env=data_dir_env)
        assert run.returncode == 0, run.stderr
        assert "usage: sentifox" in run.stdout


def _clean_env():
    import os

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(ROOT / "src")
    return env
