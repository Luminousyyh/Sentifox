"""Collect storage snapshots, evaluate pure rules and optionally save alerts."""
from datetime import datetime, timedelta

from sentifox.adapters import database
from sentifox.analysis.alert_engine import AlertEngine as AlertRules


class AlertService:
    def __init__(self, config=None):
        self.rules = AlertRules(config)

    def check(self, platforms=None):
        now = datetime.now()
        window = self.rules.config.get("volume_spike_window_minutes", 30)
        recent = database.get_posts(platforms=platforms, start_time=now-timedelta(minutes=window), end_time=now, limit=100000)
        previous = database.get_posts(platforms=platforms, start_time=now-timedelta(minutes=window*2), end_time=now-timedelta(minutes=window), limit=100000)
        return self.rules.check(
            sentiment_dist=database.get_sentiment_distribution(platforms=platforms),
            recent_count=len(recent), previous_count=len(previous),
            trend_data=database.get_trend_by_time(interval="hour", platforms=platforms, start_time=now-timedelta(hours=6), end_time=now),
        )

    def run_and_save(self, platforms=None):
        return [database.insert_alert(**alert) for alert in self.check(platforms)]


AlertEngine = AlertService  # Historical scheduler-facing service name.
