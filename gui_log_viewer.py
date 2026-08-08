from __future__ import annotations

import csv
import json
from collections import deque
from pathlib import Path
from typing import Any

EXTRA_LOG_FIELDS = (
    "scanned_ads",
    "matched_ads",
    "closed_ads",
    "failed_ads",
    "suspected_missing",
    "recharge_required",
    "action",
    "reason",
    "result",
    "last_result",
    "screenshot_path",
)


def latest_log_lines(log_dir: str | Path, *, limit: int = 200) -> list[str]:
    latest = _latest_file(Path(log_dir), "*.jsonl")
    if latest is None:
        return []
    lines = latest.read_text(encoding="utf-8", errors="replace").splitlines()
    return [_format_log_line(line) for line in lines[-limit:] if line.strip()]


def read_csv_preview(path: str | Path, *, limit: int = 200) -> list[list[str]]:
    csv_path = Path(path)
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    if len(rows) <= limit:
        return rows
    if limit <= 1:
        return rows[:limit]
    return [rows[0], *rows[-(limit - 1) :]]


def read_latest_csv_preview(log_dir: str | Path, filename: str, *, limit: int = 200) -> list[list[str]]:
    base = Path(log_dir)
    if not base.exists():
        return []
    candidates = [path for path in base.rglob(filename) if path.is_file()]
    if not candidates:
        return []
    latest = max(candidates, key=lambda path: path.stat().st_mtime)
    return read_csv_preview(latest, limit=limit)


def _latest_file(directory: Path, pattern: str) -> Path | None:
    if not directory.exists():
        return None
    files = [path for path in directory.rglob(pattern) if path.is_file()]
    if not files:
        return None
    return max(files, key=lambda path: (path.stat().st_mtime_ns, path.name))


def read_recent_log_records(log_dir: str | Path, *, limit: int = 300) -> list[dict[str, str]]:
    base = Path(log_dir)
    if not base.exists() or limit <= 0:
        return []

    records: list[dict[str, str]] = []
    for path in base.rglob("*.jsonl"):
        if not path.is_file():
            continue
        source = _log_source(base, path)
        try:
            with path.open("r", encoding="utf-8", errors="replace") as file:
                lines = deque(file, maxlen=limit)
        except OSError:
            continue
        for line in lines:
            record = _parse_log_record(line, source)
            if record is not None:
                records.append(record)

    records.sort(key=lambda item: item["timestamp"])
    return records[-limit:]


def _parse_log_record(line: str, source: str) -> dict[str, str] | None:
    try:
        raw: dict[str, Any] = json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None

    event = str(raw.get("event") or "")
    record = {
        "timestamp": str(raw.get("timestamp") or ""),
        "event": event,
        "severity": _event_severity(event),
        "source": source,
        "campaign": str(raw.get("campaign_name") or raw.get("campaign") or ""),
        "adgroup": str(raw.get("adgroup_name") or raw.get("adgroup") or ""),
        "message": str(
            raw.get("message")
            or raw.get("error")
            or raw.get("reason")
            or raw.get("status")
            or raw.get("action")
            or ""
        ),
    }
    for key in EXTRA_LOG_FIELDS:
        if key in raw:
            record[key] = raw[key]
    return record


def _event_severity(event: str) -> str:
    normalized = event.lower()
    if any(token in normalized for token in ("failed", "error", "paused", "missing")):
        return "error"
    if any(token in normalized for token in ("retry", "restart", "waiting", "unknown", "skipped", "unavailable")):
        return "warning"
    if any(token in normalized for token in ("finished", "completed", "closed", "copied", "published")):
        return "success"
    return "info"


def _log_source(base: Path, path: Path) -> str:
    relative = path.relative_to(base)
    parts = relative.parts
    if len(parts) >= 3 and parts[0] == "instances":
        return parts[1]
    return "main"


def _format_log_line(line: str) -> str:
    try:
        record: dict[str, Any] = json.loads(line)
    except json.JSONDecodeError:
        return line
    timestamp = str(record.get("timestamp") or "")
    event = str(record.get("event") or "")
    message = str(record.get("message") or record.get("error") or record.get("reason") or "")
    if message:
        return f"{timestamp} | {event} | {message}"
    return f"{timestamp} | {event}"
