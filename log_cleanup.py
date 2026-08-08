from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


PROTECTED_LOG_NAMES = {
    "state.json",
    "round_checkpoint.json",
    "copy_top3_state.json",
    "copy_original_state.json",
    "bot.lock",
    "daily_summary.csv",
    "close_summary.csv",
    "close_summary_detail.csv",
    "campaign_close_actions.csv",
    "adgroup_close_actions.csv",
    "adgroup_copy_actions.csv",
    "adgroup_copy_top3_actions.csv",
    "adgroup_copy_original_actions.csv",
}


@dataclass
class LogCleanupResult:
    scanned_files: int = 0
    deleted_files: int = 0
    deleted_directories: int = 0
    freed_bytes: int = 0
    failures: list[dict[str, str]] = field(default_factory=list)


def cleanup_logs(
    log_dir: str | Path,
    retention_hours: float,
    *,
    now: datetime | None = None,
) -> LogCleanupResult:
    if retention_hours <= 0:
        raise ValueError("日志保留时间必须大于 0 小时")

    root = Path(log_dir)
    result = LogCleanupResult()
    if not root.exists():
        return result

    cutoff = (now or datetime.now()).timestamp() - retention_hours * 3600
    for path in list(root.rglob("*")):
        if not path.is_file():
            continue
        result.scanned_files += 1
        if path.name in PROTECTED_LOG_NAMES:
            continue
        try:
            stat = path.stat()
            if stat.st_mtime >= cutoff:
                continue
            size = stat.st_size
            path.unlink()
            result.deleted_files += 1
            result.freed_bytes += size
        except OSError as exc:
            result.failures.append({"path": str(path), "error": str(exc)})

    directories = sorted(
        (path for path in root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in directories:
        try:
            directory.rmdir()
            result.deleted_directories += 1
        except OSError:
            pass
    return result


class LogCleanupScheduler:
    def __init__(
        self,
        log_dir: str | Path,
        retention_hours: float,
        logger: Any,
        *,
        interval_seconds: float = 3600,
        cleanup_func: Callable[..., LogCleanupResult] = cleanup_logs,
    ):
        self.log_dir = Path(log_dir)
        self.retention_hours = retention_hours
        self.logger = logger
        self.interval_seconds = interval_seconds
        self.cleanup_func = cleanup_func
        self.last_run_monotonic: float | None = None

    def run_if_due(self, *, monotonic_now: float | None = None) -> bool:
        current = time.monotonic() if monotonic_now is None else monotonic_now
        if self.last_run_monotonic is not None and current - self.last_run_monotonic < self.interval_seconds:
            return False
        self.last_run_monotonic = current
        try:
            result = self.cleanup_func(self.log_dir, self.retention_hours)
        except Exception as exc:
            self.logger.event("log_cleanup_failed", path=str(self.log_dir), error=str(exc))
            return True

        for failure in result.failures:
            self.logger.event("log_cleanup_failed", **failure)
        self.logger.event(
            "log_cleanup_finished",
            retention_hours=self.retention_hours,
            scanned_files=result.scanned_files,
            deleted_files=result.deleted_files,
            deleted_directories=result.deleted_directories,
            freed_bytes=result.freed_bytes,
            failures=len(result.failures),
        )
        return True
