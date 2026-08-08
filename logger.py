from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from daily_summary import DailySummary


class BotLogger:
    def __init__(self, log_dir: str | Path = "logs"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.daily_summary = DailySummary(self.log_dir / "daily_summary.csv")

    def event(self, event_type: str, **payload: Any) -> None:
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "event": event_type,
            **{key: _safe_log_value(value) for key, value in payload.items()},
        }
        line = json.dumps(record, ensure_ascii=False)
        with self._log_path().open("a", encoding="utf-8") as file:
            file.write(line + "\n")
        self._update_daily_summary(event_type)
        _write_console_line(line)

    def _log_path(self) -> Path:
        return self.log_dir / f"{datetime.now().date().isoformat()}.jsonl"

    def _update_daily_summary(self, event_type: str) -> None:
        try:
            if event_type == "round_execution_summary":
                self.daily_summary.record_round_finished()
            elif event_type == "ad_closed":
                self.daily_summary.record_ad_closed()
        except OSError as exc:
            self._write_internal_event(
                "daily_summary_write_failed",
                path=str(self.daily_summary.path),
                error=str(exc),
            )

    def _write_internal_event(self, event_type: str, **payload: Any) -> None:
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "event": event_type,
            **{key: _safe_log_value(value) for key, value in payload.items()},
        }
        line = json.dumps(record, ensure_ascii=False)
        with self._log_path().open("a", encoding="utf-8") as file:
            file.write(line + "\n")
        _write_console_line(line)


def _write_console_line(line: str) -> None:
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(line + "\n")
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
        return
    except UnicodeEncodeError:
        buffer = getattr(stream, "buffer", None)
        if buffer is not None:
            buffer.write((line + "\n").encode("utf-8", errors="replace"))
            flush = getattr(buffer, "flush", None)
            if callable(flush):
                flush()
            return
        stream.write((line + "\n").encode("ascii", errors="backslashreplace").decode("ascii"))
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()


def _safe_log_value(value: Any) -> Any:
    if isinstance(value, str):
        return _truncate_text(value)
    if isinstance(value, dict):
        return {key: _safe_log_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe_log_value(item) for item in value]
    return value


def _truncate_text(value: str, limit: int = 1000) -> str:
    if len(value) <= limit:
        return value
    return f"{value[:limit]}...<truncated {len(value)} chars>"
