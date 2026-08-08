from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable


NowFactory = Callable[[], str]


class CopyRoundStateStore:
    def __init__(self, path: str | Path, *, now: NowFactory | None = None) -> None:
        self.path = Path(path)
        self._now = now or _iso_now

    def start(self, run_id: str) -> None:
        existing = self._read()
        if self._has_incomplete_tasks(existing) or (
            existing.get("tasks") and existing.get("status") != "completed"
        ):
            existing["status"] = "running"
            existing["finished_at"] = None
            existing["last_error"] = None
            existing["resumed_at"] = self._now()
            existing["resume_count"] = int(existing.get("resume_count") or 0) + 1
            self._write(existing)
            return
        self._write(
            {
                "run_id": run_id,
                "status": "running",
                "started_at": self._now(),
                "finished_at": None,
                "campaigns_executed": 0,
                "copied_adgroups": 0,
                "last_error": None,
                "resume_count": 0,
                "tasks": {},
            }
        )

    def freeze_tasks(self, tasks: list[dict]) -> None:
        payload = self._read()
        frozen = payload.setdefault("tasks", {})
        if not isinstance(frozen, dict):
            frozen = {}
            payload["tasks"] = frozen
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_key = str(task.get("task_key") or "").strip()
            if not task_key or task_key in frozen:
                continue
            record = dict(task)
            record["task_key"] = task_key
            record["status"] = "pending"
            record["created_at"] = self._now()
            record["updated_at"] = self._now()
            record["retry_count"] = int(record.get("retry_count") or 0)
            frozen[task_key] = record
        self._write(payload)

    def update_task(self, task_key: str, status: str, **fields) -> None:
        allowed = {
            "pending",
            "selected",
            "copy_modal_opened",
            "copy_confirmed",
            "publish_started",
            "published",
            "failed",
            "abandoned",
        }
        if status not in allowed:
            raise ValueError(f"Unsupported copy task status: {status}")
        payload = self._read()
        tasks = payload.setdefault("tasks", {})
        if not isinstance(tasks, dict) or task_key not in tasks:
            raise KeyError(f"Unknown copy task: {task_key}")
        record = tasks[task_key]
        if record.get("status") == "published" and status != "published":
            return
        record.update(fields)
        record["status"] = status
        record["updated_at"] = self._now()
        if status == "failed":
            record["retry_count"] = int(record.get("retry_count") or 0) + 1
        tasks[task_key] = record
        self._write(payload)

    def abandon_tasks(self, task_keys: list[str], *, reason: str) -> None:
        payload = self._read()
        tasks = payload.setdefault("tasks", {})
        if not isinstance(tasks, dict):
            return
        changed = False
        for task_key in task_keys:
            record = tasks.get(task_key)
            if not isinstance(record, dict):
                continue
            if record.get("status") in {"published", "abandoned"}:
                continue
            record["status"] = "abandoned"
            record["abandon_reason"] = reason
            record["updated_at"] = self._now()
            tasks[task_key] = record
            changed = True
        if changed:
            self._write(payload)

    def get_task(self, task_key: str) -> dict:
        tasks = self._read().get("tasks") or {}
        record = tasks.get(task_key) if isinstance(tasks, dict) else None
        return dict(record) if isinstance(record, dict) else {}

    def tasks(self) -> dict[str, dict]:
        tasks = self._read().get("tasks") or {}
        if not isinstance(tasks, dict):
            return {}
        return {
            str(key): dict(value)
            for key, value in tasks.items()
            if isinstance(value, dict)
        }

    def complete(self, *, campaigns_executed: int, copied_adgroups: int) -> None:
        payload = self._read()
        if self._has_incomplete_tasks(payload):
            raise RuntimeError("cannot complete copy round with incomplete copy tasks")
        payload["status"] = "completed"
        payload["finished_at"] = self._now()
        payload["campaigns_executed"] = int(campaigns_executed)
        payload["copied_adgroups"] = int(copied_adgroups)
        payload["last_error"] = None
        self._write(payload)

    def fail(self, error: str) -> None:
        payload = self._read()
        if not payload:
            payload = {
                "run_id": "",
                "status": "running",
                "started_at": None,
                "finished_at": None,
                "campaigns_executed": 0,
                "copied_adgroups": 0,
            }
        payload["status"] = "failed"
        payload["finished_at"] = self._now()
        payload["last_error"] = error
        self._write(payload)

    def is_completed(self) -> bool:
        payload = self._read()
        return payload.get("status") == "completed" and not self._has_incomplete_tasks(payload)

    def has_incomplete_tasks(self) -> bool:
        return self._has_incomplete_tasks(self._read())

    @staticmethod
    def _has_incomplete_tasks(payload: dict) -> bool:
        tasks = payload.get("tasks") or {}
        if not isinstance(tasks, dict):
            return False
        return any(
            isinstance(task, dict) and task.get("status") not in {"published", "abandoned"}
            for task in tasks.values()
        )

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write(self, payload: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(self.path)


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
