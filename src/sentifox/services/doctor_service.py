"""Read-only-ish environment diagnostics for the ``doctor`` command.

Doctor never performs network I/O.  It checks local storage, schema, optional
dependency presence and (when explicitly running in online mode) credentials.
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from sentifox.adapters import database
from sentifox.core import config as app_config
from sentifox.core.contracts import RunConfig
from sentifox.core.errors import CredentialsMissingError
from sentifox.core.serialization import jsonable, utc_now_iso


@dataclass
class DoctorCheck:
    name: str
    status: str
    detail: str
    required: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(self)


@dataclass
class DoctorReport:
    mode: str
    data_dir: str
    db_path: str
    checks: List[DoctorCheck] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    @property
    def ok(self) -> bool:
        return all(
            check.status != "fail" for check in self.checks if check.required
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "data_dir": self.data_dir,
            "db_path": self.db_path,
            "created_at": self.created_at,
            "checks": [check.to_dict() for check in self.checks],
            "warnings": list(self.warnings),
        }


class DoctorService:
    REQUIRED_TABLES = ("posts", "graph_edges", "alerts", "data_provenance", "runs")
    OPTIONAL_MODULES = ("torch", "transformers", "openai", "chromadb", "streamlit", "playwright")

    def run(self, config: Optional[RunConfig] = None) -> DoctorReport:
        config = config or RunConfig()
        data_dir = Path(config.data_dir).expanduser().resolve()
        report = DoctorReport(
            mode=config.mode,
            data_dir=str(data_dir),
            db_path=str(data_dir / "sentiment.db"),
        )

        with app_config.data_dir_scope(str(data_dir)):
            self._check_data_dir(report, data_dir)
            self._check_database(report)
            self._check_optional_modules(report)
            if config.mode == "online":
                self._check_online_credentials(report, config)
            else:
                report.checks.append(
                    DoctorCheck(
                        "offline mode",
                        "pass",
                        "offline demo performs no network calls and needs no API keys",
                    )
                )
        return report

    # ── checks ────────────────────────────────────────────
    def _check_data_dir(self, report: DoctorReport, data_dir: Path) -> None:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            report.checks.append(DoctorCheck("data directory", "fail", f"{data_dir}: {exc}"))
            return
        report.checks.append(DoctorCheck("data directory", "pass", str(data_dir)))
        try:
            with tempfile.NamedTemporaryFile(
                prefix=".sentifox-doctor-", dir=str(data_dir), delete=True
            ) as handle:
                handle.write(b"ok")
                handle.flush()
            report.checks.append(DoctorCheck("data directory writable", "pass", "temporary write ok"))
        except Exception as exc:
            report.checks.append(DoctorCheck("data directory writable", "fail", str(exc)))

    def _check_database(self, report: DoctorReport) -> None:
        try:
            database.init_db()
            with database.get_connection() as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                counts = database.table_counts()
        except Exception as exc:
            report.checks.append(DoctorCheck("SQLite", "fail", str(exc)))
            return
        if integrity != "ok":
            report.checks.append(DoctorCheck("SQLite integrity", "fail", str(integrity)))
        else:
            report.checks.append(DoctorCheck("SQLite integrity", "pass", "PRAGMA integrity_check = ok"))
        missing = [name for name in self.REQUIRED_TABLES if name not in tables]
        if missing:
            report.checks.append(
                DoctorCheck("SQLite schema", "fail", "missing tables: " + ", ".join(missing))
            )
        else:
            report.checks.append(
                DoctorCheck(
                    "SQLite schema",
                    "pass",
                    ", ".join(f"{name}={counts.get(name, 0)}" for name in self.REQUIRED_TABLES),
                )
            )

    def _check_optional_modules(self, report: DoctorReport) -> None:
        found = {}
        for module in self.OPTIONAL_MODULES:
            try:
                found[module] = importlib.util.find_spec(module) is not None
            except (ImportError, ValueError):
                found[module] = False
        installed = [name for name, present in found.items() if present]
        report.checks.append(
            DoctorCheck(
                "optional dependencies",
                "pass",
                "installed: " + (", ".join(installed) if installed else "none")
                + "; base install does not require them",
                required=False,
            )
        )
        report.warnings.append(
            "offline RAG/LLM are intentionally unavailable without the online extra and credentials"
        )

    def _check_online_credentials(self, report: DoctorReport, config: RunConfig) -> None:
        key = os.environ.get("VOLCES_API_KEY", "") or app_config.LLM_CONFIG.get("api_key", "")
        if key:
            report.checks.append(DoctorCheck("LLM credentials", "pass", "VOLCES_API_KEY is set"))
        else:
            report.checks.append(
                DoctorCheck(
                    "LLM credentials",
                    "fail",
                    "online mode requires VOLCES_API_KEY; offline mode is the safe default",
                )
            )
        missing = []
        platforms = config.platforms or list(app_config.PLATFORMS)
        for platform, env_name in (
            ("微博", "WEIBO_COOKIE"),
            ("知乎", "ZHIHU_COOKIE"),
            ("小红书", "XIAOHONGSHU_COOKIE"),
        ):
            if platform in platforms and not os.environ.get(env_name, ""):
                missing.append(f"{platform} ({env_name})")
        if missing:
            report.checks.append(
                DoctorCheck("collection credentials", "fail", "missing: " + ", ".join(missing))
            )
        else:
            report.checks.append(
                DoctorCheck("collection credentials", "pass", "required cookies are set")
            )


__all__ = ["DoctorCheck", "DoctorReport", "DoctorService"]
