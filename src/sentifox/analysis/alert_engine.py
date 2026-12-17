"""Pure alert rules over explicit aggregate snapshots."""
from sentifox.core.config import ALERT_CONFIG
from sentifox.analysis.trend_analysis import calculate_sentiment_index


class AlertEngine:
    def __init__(self, config=None):
        self.config = dict(ALERT_CONFIG if config is None else config)

    def check(self, sentiment_dist=None, recent_count=0, previous_count=0, trend_data=None):
        alerts = []
        distribution = sentiment_dist or {}
        total = sum(distribution.values())
        negative = distribution.get("negative", 0)
        ratio = negative / total if total else 0
        threshold = self.config.get("negative_ratio_threshold", 0.6)
        if total and ratio > threshold:
            alerts.append({
                "alert_type": "negative_spike", "severity": "high" if ratio > 0.8 else "medium",
                "message": f"负面情感占比异常: {ratio*100:.1f}% (阈值: {threshold*100:.0f}%)",
                "details": f"负面: {negative}, 总计: {total}",
            })
        window = self.config.get("volume_spike_window_minutes", 30)
        multiplier = self.config.get("volume_spike_multiplier", 3.0)
        if previous_count > 0 and recent_count > previous_count * multiplier:
            alerts.append({
                "alert_type": "volume_spike", "severity": "high",
                "message": f"提及量突增: 最近{window}分钟 {recent_count} 条 (前{window}分钟 {previous_count} 条, 倍数: {recent_count/previous_count:.1f}x)",
                "details": f"触发倍数阈值: {multiplier}x",
            })
        indices = calculate_sentiment_index(trend_data or [])
        if len(indices) >= 3:
            recent = indices[-1]["sentiment_index"]
            previous = indices[-2]["sentiment_index"]
            drop = previous - recent
            if drop > 30:
                alerts.append({
                    "alert_type": "sentiment_drop", "severity": "medium",
                    "message": f"情感指数骤降: 从 {previous:.1f} 降至 {recent:.1f} (降幅: {drop:.1f})",
                    "details": f"时间窗口: {indices[-2]['time_bucket']} -> {indices[-1]['time_bucket']}",
                })
        return alerts
