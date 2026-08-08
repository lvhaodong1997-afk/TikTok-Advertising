import os
from datetime import datetime, timedelta

from log_cleanup import LogCleanupScheduler, cleanup_logs


def _set_age(path, *, now, hours):
    timestamp = (now - timedelta(hours=hours)).timestamp()
    os.utime(path, (timestamp, timestamp))


def test_cleanup_removes_all_expired_log_types_and_keeps_recent_files(tmp_path):
    now = datetime(2026, 7, 14, 18, 0, 0)
    old_daily = tmp_path / "2026-07-13.jsonl"
    old_closed = tmp_path / "closed_ads_2026-07-13.jsonl"
    old_rejected = tmp_path / "round_checkpoint.rejected-20260713.json"
    recent = tmp_path / "2026-07-14.jsonl"
    screenshot_dir = tmp_path / "screenshots" / "20260713"
    screenshot_dir.mkdir(parents=True)
    old_screenshot = screenshot_dir / "before.png"
    for path in (old_daily, old_closed, old_rejected, recent, old_screenshot):
        path.write_bytes(b"1234")
    for path in (old_daily, old_closed, old_rejected, old_screenshot):
        _set_age(path, now=now, hours=25)
    _set_age(recent, now=now, hours=23)

    result = cleanup_logs(tmp_path, retention_hours=24, now=now)

    assert not old_daily.exists()
    assert not old_closed.exists()
    assert not old_rejected.exists()
    assert not old_screenshot.exists()
    assert recent.exists()
    assert not screenshot_dir.exists()
    assert result.deleted_files == 4
    assert result.deleted_directories >= 1
    assert result.freed_bytes == 16
    assert result.failures == []


def test_cleanup_never_deletes_active_state_checkpoint_or_lock(tmp_path):
    now = datetime(2026, 7, 14, 18, 0, 0)
    protected = [tmp_path / "state.json", tmp_path / "round_checkpoint.json", tmp_path / "bot.lock"]
    for path in protected:
        path.write_text("old", encoding="utf-8")
        _set_age(path, now=now, hours=100)

    result = cleanup_logs(tmp_path, retention_hours=24, now=now)

    assert all(path.exists() for path in protected)
    assert result.deleted_files == 0


def test_cleanup_preserves_long_term_summary_action_and_copy_state_files(tmp_path):
    now = datetime(2026, 7, 14, 18, 0, 0)
    names = [
        "daily_summary.csv",
        "close_summary.csv",
        "close_summary_detail.csv",
        "campaign_close_actions.csv",
        "adgroup_close_actions.csv",
        "adgroup_copy_actions.csv",
        "adgroup_copy_top3_actions.csv",
        "copy_top3_state.json",
        "adgroup_copy_original_actions.csv",
        "copy_original_state.json",
    ]
    files = [tmp_path / name for name in names]
    for path in files:
        path.write_text("old", encoding="utf-8")
        _set_age(path, now=now, hours=100)

    result = cleanup_logs(tmp_path, retention_hours=24, now=now)

    assert all(path.exists() for path in files)
    assert result.deleted_files == 0


def test_cleanup_continues_when_one_file_cannot_be_deleted(tmp_path, monkeypatch):
    now = datetime(2026, 7, 14, 18, 0, 0)
    failed = tmp_path / "2026-07-12.jsonl"
    removed = tmp_path / "closed_ads_2026-07-12.jsonl"
    for path in (failed, removed):
        path.write_text("old", encoding="utf-8")
        _set_age(path, now=now, hours=48)

    original_unlink = type(failed).unlink

    def selective_unlink(self, *args, **kwargs):
        if self.name == failed.name:
            raise PermissionError("in use")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(type(failed), "unlink", selective_unlink)

    result = cleanup_logs(tmp_path, retention_hours=24, now=now)

    assert failed.exists()
    assert not removed.exists()
    assert len(result.failures) == 1
    assert result.failures[0]["path"].endswith(failed.name)


def test_scheduler_runs_immediately_then_at_most_once_per_hour(tmp_path):
    calls = []
    events = []

    def fake_cleanup(log_dir, retention_hours):
        calls.append((log_dir, retention_hours))
        return type(
            "Result",
            (),
            {"scanned_files": 3, "deleted_files": 1, "deleted_directories": 0, "freed_bytes": 20, "failures": []},
        )()

    logger = type("Logger", (), {"event": lambda self, name, **fields: events.append((name, fields))})()
    scheduler = LogCleanupScheduler(tmp_path, 24, logger, cleanup_func=fake_cleanup)

    assert scheduler.run_if_due(monotonic_now=100) is True
    assert scheduler.run_if_due(monotonic_now=3699) is False
    assert scheduler.run_if_due(monotonic_now=3700) is True

    assert len(calls) == 2
    assert [name for name, _ in events] == ["log_cleanup_finished", "log_cleanup_finished"]
