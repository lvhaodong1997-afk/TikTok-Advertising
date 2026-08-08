from pathlib import Path

import pytest

from executor import ActionExecutor, ExecutionError, SafetyState
from rules import RuleDecision


class FakeLocator:
    def __init__(self):
        self.click_count = 0

    def wait_for(self, state="visible", timeout=30000):
        return None

    def click(self, timeout=30000):
        self.click_count += 1


class FakePage:
    def __init__(self, url="https://example.com/page"):
        self.url = url
        self.locators = {"button.switch": FakeLocator()}
        self.screenshot_paths = []

    def locator(self, selector):
        return self.locators[selector]

    def screenshot(self, path, full_page=True):
        self.screenshot_paths.append(Path(path))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"fakepng")


class FakeLogger:
    def __init__(self):
        self.events = []

    def event(self, event_type, **payload):
        self.events.append((event_type, payload))


def make_decision():
    return RuleDecision(
        rule_name="满足条件后打开",
        enabled=True,
        should_execute=True,
        reason="matched",
        action={
            "type": "click",
            "target": "开关按钮",
            "expected_state": {"field": "当前状态", "operator": "==", "value": "已开启"},
        },
        rule={"name": "满足条件后打开"},
    )


def test_executor_dry_run_does_not_click(tmp_path):
    page = FakePage()
    logger = FakeLogger()
    executor = ActionExecutor(SafetyState(tmp_path / "state.json"), logger, tmp_path / "screens")

    result = executor.execute(
        page=page,
        target_url="https://example.com/page",
        decision=make_decision(),
        field_selectors={"开关按钮": "button.switch"},
        dry_run=True,
        max_actions_per_day=20,
        screenshot_before_action=True,
        screenshot_after_action=True,
        verify_state=lambda: {"当前状态": "未开启"},
    )

    assert result.status == "dry_run"
    assert page.locators["button.switch"].click_count == 0
    assert page.screenshot_paths == []


def test_executor_rejects_non_target_page(tmp_path):
    page = FakePage(url="https://example.com/other")
    logger = FakeLogger()
    executor = ActionExecutor(SafetyState(tmp_path / "state.json"), logger, tmp_path / "screens")

    with pytest.raises(ExecutionError, match="target_url"):
        executor.execute(
            page=page,
            target_url="https://example.com/page",
            decision=make_decision(),
            field_selectors={"开关按钮": "button.switch"},
            dry_run=False,
            max_actions_per_day=20,
            screenshot_before_action=True,
            screenshot_after_action=True,
            verify_state=lambda: {"当前状态": "未开启"},
        )
