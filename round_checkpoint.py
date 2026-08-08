from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SCHEMA_VERSION = 1


class RoundCheckpointError(RuntimeError):
    pass


@dataclass(frozen=True)
class CheckpointContext:
    target_url: str
    dry_run: bool
    threshold_usd: float
    close_when_switch_unknown: bool
    campaign_order: str = "bottom_up"

    def as_dict(self) -> dict[str, Any]:
        return {
            "target_url": _normalize_url(self.target_url),
            "dry_run": self.dry_run,
            "threshold_usd": self.threshold_usd,
            "close_when_switch_unknown": self.close_when_switch_unknown,
            "campaign_order": self.campaign_order,
        }

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(self.as_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class CheckpointState:
    round_id: int
    context: CheckpointContext
    status: str = "running"
    started_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    completed_at: str | None = None
    processed_campaigns: set[str] = field(default_factory=set)
    executed_campaigns: set[str] = field(default_factory=set)
    processed_adgroups: set[str] = field(default_factory=set)
    checked_ads: set[str] = field(default_factory=set)
    closed_ads: set[str] = field(default_factory=set)
    ad_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    closed_adgroups: set[str] = field(default_factory=set)
    pending_adgroup_copies: set[str] = field(default_factory=set)
    copied_adgroups: set[str] = field(default_factory=set)
    adgroup_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    adgroup_copy_poll_count: int = 0
    adgroup_copy_last_campaign_total: int = 0


@dataclass(frozen=True)
class CheckpointStartResult:
    state: CheckpointState
    resumed: bool
    rejected_reason: str | None = None


class RoundCheckpointStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def start_or_resume(self, context: CheckpointContext) -> CheckpointStartResult:
        previous_round_id = 0
        rejected_reason = None
        if self.path.exists():
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                rejected_reason = "invalid_json"
                self._archive_rejected()
            else:
                previous_round_id = int(payload.get("round_id") or 0)
                if payload.get("schema_version") != SCHEMA_VERSION:
                    rejected_reason = "schema_mismatch"
                    self._archive_rejected()
                elif payload.get("status") == "running" and payload.get("context_fingerprint") == context.fingerprint:
                    try:
                        resumed_state = _state_from_payload(payload, context)
                    except (TypeError, ValueError):
                        rejected_reason = "invalid_schema"
                        self._archive_rejected()
                    else:
                        return CheckpointStartResult(state=resumed_state, resumed=True)
                elif payload.get("status") == "running":
                    rejected_reason = "context_mismatch"
                    self._archive_rejected()
                elif payload.get("status") == "completed" and payload.get("context_fingerprint") == context.fingerprint:
                    try:
                        carried_state = _carry_completed_state(payload, context, previous_round_id + 1)
                    except (TypeError, ValueError):
                        rejected_reason = "invalid_schema"
                        self._archive_rejected()
                    else:
                        self.save(carried_state)
                        return CheckpointStartResult(state=carried_state, resumed=False)

        state = CheckpointState(round_id=previous_round_id + 1, context=context)
        self.save(state)
        return CheckpointStartResult(state=state, resumed=False, rejected_reason=rejected_reason)

    def save(self, state: CheckpointState) -> None:
        state.updated_at = _now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_name(f"{self.path.name}.tmp")
        try:
            temp_path.write_text(
                json.dumps(_state_to_payload(state), ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            temp_path.replace(self.path)
        except OSError as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise RoundCheckpointError(f"无法保存轮次断点: {exc}") from exc

    def complete(self, state: CheckpointState) -> None:
        state.status = "completed"
        state.completed_at = _now()
        self.save(state)

    def _archive_rejected(self) -> None:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        archive = self.path.with_name(f"{self.path.stem}.rejected-{timestamp}{self.path.suffix}")
        try:
            self.path.replace(archive)
        except OSError as exc:
            raise RoundCheckpointError(f"无法归档无效轮次断点: {exc}") from exc


def _state_to_payload(state: CheckpointState) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "round_id": state.round_id,
        "status": state.status,
        "started_at": state.started_at,
        "updated_at": state.updated_at,
        "completed_at": state.completed_at,
        "context": state.context.as_dict(),
        "context_fingerprint": state.context.fingerprint,
        "processed_campaigns": sorted(state.processed_campaigns),
        "executed_campaigns": sorted(state.executed_campaigns),
        "processed_adgroups": sorted(state.processed_adgroups),
        "checked_ads": sorted(state.checked_ads),
        "closed_ads": sorted(state.closed_ads),
        "ad_records": state.ad_records,
        "closed_adgroups": sorted(state.closed_adgroups),
        "pending_adgroup_copies": sorted(state.pending_adgroup_copies),
        "copied_adgroups": sorted(state.copied_adgroups),
        "adgroup_records": state.adgroup_records,
        "adgroup_copy_poll_count": state.adgroup_copy_poll_count,
        "adgroup_copy_last_campaign_total": state.adgroup_copy_last_campaign_total,
    }


def _state_from_payload(payload: dict[str, Any], context: CheckpointContext) -> CheckpointState:
    return CheckpointState(
        round_id=int(payload.get("round_id") or 1),
        context=context,
        status="running",
        started_at=str(payload.get("started_at") or _now()),
        updated_at=str(payload.get("updated_at") or _now()),
        completed_at=None,
        processed_campaigns=set(payload.get("processed_campaigns") or []),
        executed_campaigns=set(payload.get("executed_campaigns") or []),
        processed_adgroups=set(payload.get("processed_adgroups") or []),
        checked_ads=set(payload.get("checked_ads") or []),
        closed_ads=set(payload.get("closed_ads") or []),
        ad_records=dict(payload.get("ad_records") or {}),
        closed_adgroups=set(payload.get("closed_adgroups") or []),
        pending_adgroup_copies=set(payload.get("pending_adgroup_copies") or []),
        copied_adgroups=set(payload.get("copied_adgroups") or []),
        adgroup_records=dict(payload.get("adgroup_records") or {}),
        adgroup_copy_poll_count=int(payload.get("adgroup_copy_poll_count") or 0),
        adgroup_copy_last_campaign_total=int(payload.get("adgroup_copy_last_campaign_total") or 0),
    )


def _carry_completed_state(payload: dict[str, Any], context: CheckpointContext, next_round_id: int) -> CheckpointState:
    return CheckpointState(
        round_id=next_round_id,
        context=context,
        closed_adgroups=set(payload.get("closed_adgroups") or []),
        pending_adgroup_copies=set(payload.get("pending_adgroup_copies") or []),
        copied_adgroups=set(payload.get("copied_adgroups") or []),
        adgroup_records=dict(payload.get("adgroup_records") or {}),
        adgroup_copy_poll_count=int(payload.get("adgroup_copy_poll_count") or 0),
        adgroup_copy_last_campaign_total=int(payload.get("adgroup_copy_last_campaign_total") or 0),
    )


def _normalize_url(value: str) -> str:
    parts = urlsplit(value)
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, query, ""))


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
