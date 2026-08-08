from datetime import datetime, timedelta

from executor import SafetyState


def test_safety_state_blocks_after_daily_limit(tmp_path):
    state = SafetyState(tmp_path / "state.json")
    now = datetime(2026, 7, 10, 9, 0, 0)

    assert state.check_action_allowed("规则A", cooldown_seconds=0, max_actions_per_day=1, now=now).allowed
    state.record_action("规则A", now=now)

    result = state.check_action_allowed(
        "规则A",
        cooldown_seconds=0,
        max_actions_per_day=1,
        now=now + timedelta(minutes=1),
    )

    assert result.allowed is False
    assert "每日点击次数" in result.reason


def test_safety_state_blocks_during_cooldown(tmp_path):
    state = SafetyState(tmp_path / "state.json")
    now = datetime(2026, 7, 10, 9, 0, 0)

    state.record_action("规则A", now=now)
    result = state.check_action_allowed(
        "规则A",
        cooldown_seconds=300,
        max_actions_per_day=20,
        now=now + timedelta(seconds=299),
    )

    assert result.allowed is False
    assert "冷却" in result.reason


def test_safety_state_loads_utf8_bom_file(tmp_path):
    state_file = tmp_path / "state.json"
    state_file.write_text(
        '{"actions": [], "last_action_by_rule": {}, "consecutive_failures": 2}',
        encoding="utf-8-sig",
    )

    state = SafetyState(state_file)

    assert state.consecutive_failures == 2
