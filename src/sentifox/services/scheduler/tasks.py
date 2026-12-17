"""
定时任务调度模块
使用 APScheduler 实现后台采集-分析-告警流水线
"""
import time
import threading
from typing import Optional, List
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from sentifox.core.config import SCHEDULER_INTERVAL_MINUTES, CONFIG



class SentimentScheduler:
    """舆情监控调度器"""

    def __init__(self, interval_minutes: int = SCHEDULER_INTERVAL_MINUTES):
        self.scheduler = BackgroundScheduler()
        self.interval = interval_minutes
        self.is_running = False
        self._job = None

    def _pipeline(self):
        """Run the same explicit offline service path as Web/CLI."""
        from sentifox.core.contracts import RunConfig
        from sentifox.services.pipeline_service import PipelineService
        from sentifox.core.config import data_dir_scope
        from sentifox.services.alert_service import AlertEngine

        steps = 10 if getattr(CONFIG, "enable_scheduler_simulation", False) else 0
        config = RunConfig(count=50, keywords=list(CONFIG.crawler.keywords), steps=steps)
        result = PipelineService().run(config)
        if result.status == "completed":
            with data_dir_scope(config.data_dir):
                AlertEngine().run_and_save()
        else:
            print(f"Scheduled run {result.status}: {'; '.join(result.errors or result.warnings)}")
        return result

    def start(self):
        """启动调度器"""
        if self.is_running:
            return

        from sentifox.adapters.database import init_db
        init_db()
        self._job = self.scheduler.add_job(
            self._pipeline,
            trigger=IntervalTrigger(minutes=self.interval),
            id="sentiment_pipeline",
            replace_existing=True,
        )
        self.scheduler.start()
        self.is_running = True
        print(f"调度器已启动，间隔: {self.interval} 分钟")

    def stop(self):
        """停止调度器"""
        if not self.is_running:
            return
        self.scheduler.shutdown(wait=False)
        self.is_running = False
        print("调度器已停止")

    def run_once(self):
        """立即执行一次"""
        self._pipeline()


# 全局单例
_scheduler_instance: Optional[SentimentScheduler] = None


def get_scheduler() -> SentimentScheduler:
    """获取调度器单例"""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = SentimentScheduler()
    return _scheduler_instance


def start_scheduler():
    """便捷函数：启动调度器"""
    scheduler = get_scheduler()
    scheduler.start()
    return scheduler


def stop_scheduler():
    """便捷函数：停止调度器"""
    scheduler = get_scheduler()
    scheduler.stop()
