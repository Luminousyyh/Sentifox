from sentifox.services.scheduler.tasks import SentimentScheduler


def test_scheduler_uses_shared_offline_service(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTIFOX_DATA_DIR", str(tmp_path))
    scheduler = SentimentScheduler()
    result = scheduler._pipeline()
    assert result.status == "completed", result.errors
    assert result.config["mode"] == "offline"
    assert result.analysis["sentiment"]["method"].startswith("keyword-rule")
