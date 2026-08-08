from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class RuleError(Exception):
    """Raised when a rule is malformed or cannot be evaluated."""


@dataclass(frozen=True)
class RuleDecision:
    rule_name: str
    enabled: bool
    should_execute: bool
    reason: str
    action: dict[str, Any]
    rule: dict[str, Any]


class RuleEngine:
    def __init__(self, rules: list[dict[str, Any]]):
        self.rules = rules

    def evaluate(self, data: dict[str, Any]) -> list[RuleDecision]:
        decisions: list[RuleDecision] = []
        for rule in self.rules:
            rule_name = str(rule.get("name") or "未命名规则")
            enabled = bool(rule.get("enabled", True))
            action = dict(rule.get("action") or {})

            if not enabled:
                decisions.append(
                    RuleDecision(
                        rule_name=rule_name,
                        enabled=False,
                        should_execute=False,
                        reason="规则已禁用",
                        action=action,
                        rule=rule,
                    )
                )
                continue

            matched, reason = evaluate_when(rule.get("when") or {}, data)
            decisions.append(
                RuleDecision(
                    rule_name=rule_name,
                    enabled=True,
                    should_execute=matched,
                    reason=reason,
                    action=action,
                    rule=rule,
                )
            )
        return decisions


def evaluate_when(when: dict[str, Any], data: dict[str, Any]) -> tuple[bool, str]:
    if "all" in when:
        conditions = list(when.get("all") or [])
        for condition in conditions:
            matched, reason = evaluate_condition(condition, data)
            if not matched:
                return False, reason
        return True, "all 条件全部满足"

    if "any" in when:
        conditions = list(when.get("any") or [])
        reasons: list[str] = []
        for condition in conditions:
            matched, reason = evaluate_condition(condition, data)
            if matched:
                return True, reason
            reasons.append(reason)
        return False, "; ".join(reasons) if reasons else "any 条件为空"

    return True, "未配置 when，默认满足"


def evaluate_condition(condition: dict[str, Any], data: dict[str, Any]) -> tuple[bool, str]:
    field = condition.get("field")
    operator = condition.get("operator")
    expected = condition.get("value")
    if not field or not operator:
        raise RuleError(f"条件缺少 field 或 operator: {condition}")

    actual = data.get(str(field))
    matched = compare(actual, str(operator), expected)
    if matched:
        return True, f"{field} {operator} {expected} matched"
    return False, f"{field} 当前值 {actual!r} 不满足 {operator} {expected!r}"


def compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator in {">", ">=", "<", "<="}:
        left = _as_number(actual)
        right = _as_number(expected)
        if operator == ">":
            return left > right
        if operator == ">=":
            return left >= right
        if operator == "<":
            return left < right
        return left <= right

    if operator == "==":
        return actual == expected
    if operator == "!=":
        return actual != expected
    if operator == "contains":
        return str(expected) in str(actual)
    if operator == "not_contains":
        return str(expected) not in str(actual)
    if operator == "in":
        return actual in expected
    if operator == "not_in":
        return actual not in expected
    if operator == "exists":
        return actual is not None
    if operator == "not_exists":
        return actual is None

    raise RuleError(f"不支持的 operator: {operator}")


def _as_number(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError as exc:
        raise RuleError(f"无法按数字比较: {value!r}") from exc
