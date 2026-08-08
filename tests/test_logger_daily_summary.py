from io import BytesIO

import logger as logger_module
from logger import BotLogger


def test_logger_updates_daily_summary_for_rounds_and_closed_ads(tmp_path):
    logger = BotLogger(tmp_path)

    logger.event("round_execution_summary", round_id=1)
    logger.event("ad_closed", ad_name="a")
    logger.event("workflow_paused", error="ignored")
    logger.event("ad_closed", ad_name="b")

    lines = (tmp_path / "daily_summary.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "日期,执行次数,关闭广告条数"
    today, rounds, closed_ads = lines[1].split(",")
    assert len(today) == 10
    assert rounds == "1"
    assert closed_ads == "2"


def test_logger_does_not_fail_when_daily_summary_is_locked(tmp_path, monkeypatch):
    logger = BotLogger(tmp_path)

    def locked_summary():
        raise PermissionError("file is open")

    monkeypatch.setattr(logger.daily_summary, "record_round_finished", locked_summary)

    logger.event("round_execution_summary", round_id=1)

    log_path = next(tmp_path.glob("*.jsonl"))
    log_lines = log_path.read_text(encoding="utf-8").splitlines()
    assert any('"event": "round_execution_summary"' in line for line in log_lines)
    assert any('"event": "daily_summary_write_failed"' in line for line in log_lines)


class GbkOnlyStdout:
    def __init__(self):
        self.buffer = BytesIO()
        self.flushed = False

    def write(self, text):
        text.encode("gbk")

    def flush(self):
        self.flushed = True


def test_logger_writes_utf8_to_stdout_buffer_when_console_encoding_is_gbk(tmp_path, monkeypatch):
    stdout = GbkOnlyStdout()
    monkeypatch.setattr(logger_module.sys, "stdout", stdout)
    logger = BotLogger(tmp_path)

    logger.event("ad_closed", ad_name="contains-unencodable-\U0001f1e9")

    assert b"contains-unencodable-" in stdout.buffer.getvalue()
    assert "contains-unencodable-\U0001f1e9" in (tmp_path / next(tmp_path.glob("*.jsonl")).name).read_text(encoding="utf-8")
