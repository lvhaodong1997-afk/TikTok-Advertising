from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from rules import RuleDecision, evaluate_condition


class ExecutionError(Exception):
    """Raised when an action cannot be safely executed."""


@dataclass(frozen=True)
class SafetyCheck:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class ExecutionResult:
    status: str
    rule_name: str
    message: str
    before_screenshot: str | None = None
    after_screenshot: str | None = None


class SafetyState:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self._load()

    def check_action_allowed(
        self,
        rule_name: str,
        cooldown_seconds: int,
        max_actions_per_day: int,
        now: datetime | None = None,
    ) -> SafetyCheck:
        now = now or datetime.now()
        today = now.date().isoformat()
        daily_count = sum(1 for item in self.data["actions"] if str(item.get("at", "")).startswith(today))
        if daily_count >= max_actions_per_day:
            return SafetyCheck(False, f"已达到每日点击次数限制: {max_actions_per_day}")

        last_at = self.data["last_action_by_rule"].get(rule_name)
        if last_at and cooldown_seconds > 0:
            elapsed = (now - datetime.fromisoformat(last_at)).total_seconds()
            if elapsed < cooldown_seconds:
                return SafetyCheck(False, f"规则仍在冷却中，剩余 {int(cooldown_seconds - elapsed)} 秒")

        return SafetyCheck(True, "允许执行")

    def record_action(self, rule_name: str, now: datetime | None = None) -> None:
        now = now or datetime.now()
        at = now.isoformat(timespec="seconds")
        self.data["actions"].append({"rule_name": rule_name, "at": at})
        self.data["last_action_by_rule"][rule_name] = at
        self._save()

    def record_failure(self) -> int:
        self.data["consecutive_failures"] = int(self.data.get("consecutive_failures") or 0) + 1
        self._save()
        return self.data["consecutive_failures"]

    def reset_failures(self) -> None:
        self.data["consecutive_failures"] = 0
        self._save()

    @property
    def consecutive_failures(self) -> int:
        return int(self.data.get("consecutive_failures") or 0)

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"actions": [], "last_action_by_rule": {}, "consecutive_failures": 0}
        with self.path.open("r", encoding="utf-8-sig") as file:
            data = json.load(file)
        data.setdefault("actions", [])
        data.setdefault("last_action_by_rule", {})
        data.setdefault("consecutive_failures", 0)
        return data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(self.data, file, ensure_ascii=False, indent=2)


class ActionExecutor:
    def __init__(self, safety_state: SafetyState, logger: Any, screenshot_dir: str | Path):
        self.safety_state = safety_state
        self.logger = logger
        self.screenshot_dir = Path(screenshot_dir)

    def execute(
        self,
        *,
        page: Any,
        target_url: str,
        decision: RuleDecision,
        field_selectors: dict[str, str],
        dry_run: bool,
        max_actions_per_day: int,
        screenshot_before_action: bool,
        screenshot_after_action: bool,
        verify_state: Callable[[], dict[str, Any]],
        timeout_seconds: int = 30,
    ) -> ExecutionResult:
        if not decision.should_execute:
            return ExecutionResult("skipped", decision.rule_name, decision.reason)

        action = decision.action
        if action.get("type") != "click":
            raise ExecutionError(f"不支持的动作类型: {action.get('type')}")

        if not is_target_page(page.url, target_url):
            raise ExecutionError(f"当前页面不匹配 target_url，拒绝点击: {page.url}")

        target_name = str(action.get("target") or "")
        selector = field_selectors.get(target_name)
        if not selector:
            raise ExecutionError(f"找不到动作目标字段 selector: {target_name}")

        cooldown_seconds = int(action.get("cooldown_seconds") or 0)
        if dry_run:
            self.logger.event(
                "dry_run_action",
                rule_name=decision.rule_name,
                target=target_name,
                selector=selector,
                reason=decision.reason,
            )
            return ExecutionResult("dry_run", decision.rule_name, "dry_run=true，本次仅记录应点击")

        check = self.safety_state.check_action_allowed(
            decision.rule_name,
            cooldown_seconds=cooldown_seconds,
            max_actions_per_day=max_actions_per_day,
        )
        if not check.allowed:
            raise ExecutionError(check.reason)

        before_path = None
        after_path = None
        if screenshot_before_action:
            before_path = self._save_screenshot(page, decision.rule_name, "before")

        timeout_ms = timeout_seconds * 1000
        locator = page.locator(selector)
        locator.wait_for(state="visible", timeout=timeout_ms)
        locator.click(timeout=timeout_ms)

        confirm_selector = action.get("confirm_selector")
        if confirm_selector:
            confirm = page.locator(str(confirm_selector))
            confirm.wait_for(state="visible", timeout=timeout_ms)
            confirm.click(timeout=timeout_ms)

        if screenshot_after_action:
            after_path = self._save_screenshot(page, decision.rule_name, "after")

        expected_state = action.get("expected_state")
        if expected_state:
            latest_values = verify_state()
            matched, reason = evaluate_condition(expected_state, latest_values)
            if not matched:
                raise ExecutionError(f"点击后二次校验失败: {reason}")

        self.safety_state.record_action(decision.rule_name)
        self.safety_state.reset_failures()
        self.logger.event(
            "action_success",
            rule_name=decision.rule_name,
            target=target_name,
            selector=selector,
            before_screenshot=before_path,
            after_screenshot=after_path,
        )
        return ExecutionResult("clicked", decision.rule_name, "点击成功", before_path, after_path)

    def _save_screenshot(self, page: Any, rule_name: str, phase: str) -> str:
        date_dir = datetime.now().strftime("%Y%m%d")
        timestamp = datetime.now().strftime("%H%M%S_%f")
        safe_rule = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", rule_name).strip("_") or "rule"
        path = self.screenshot_dir / date_dir / f"{timestamp}_{safe_rule}_{phase}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path), full_page=True)
        return str(path)


def is_target_page(current_url: str, target_url: str) -> bool:
    current = urlparse(current_url)
    target = urlparse(target_url)
    if current.scheme != target.scheme or current.netloc != target.netloc:
        return False
    if current.path.rstrip("/") != target.path.rstrip("/"):
        return False
    if target.query and current.query != target.query:
        return False
    return True
