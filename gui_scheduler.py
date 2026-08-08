from __future__ import annotations

import time
from typing import Callable


TimeFactory = Callable[[], float]


class CopyTop3IntervalScheduler:
    def __init__(self, *, now: TimeFactory = time.time) -> None:
        self._now = now
        self.enabled = False
        self.interval_seconds = 3600
        self.next_run_at: float | None = None

    def configure(self, *, enabled: bool, interval_minutes: int) -> None:
        self.enabled = bool(enabled)
        self.interval_seconds = max(1, int(interval_minutes)) * 60
        if not self.enabled:
            self.next_run_at = None
            return
        if self.next_run_at is None:
            self.next_run_at = self._now() + self.interval_seconds

    def should_start(self, *, is_running: bool) -> bool:
        if not self.enabled or is_running or self.next_run_at is None:
            return False
        return self._now() >= self.next_run_at

    def mark_started(self) -> None:
        self.next_run_at = self._now() + self.interval_seconds
