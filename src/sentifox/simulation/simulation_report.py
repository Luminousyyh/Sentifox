"""Compatibility import for the safe report adapter; no simulation logic here."""
from sentifox.adapters.reports.simulation_report import generate_simulation_report, _build_html

__all__ = ["generate_simulation_report"]
