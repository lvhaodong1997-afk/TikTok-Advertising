from rules import RuleEngine


def test_rule_engine_matches_all_conditions():
    rules = [
        {
            "name": "满足条件后打开",
            "enabled": True,
            "when": {
                "all": [
                    {"field": "监控数值", "operator": ">=", "value": 100},
                    {"field": "当前状态", "operator": "!=", "value": "已开启"},
                ]
            },
            "action": {
                "type": "click",
                "target": "开关按钮",
                "expected_state": {
                    "field": "当前状态",
                    "operator": "==",
                    "value": "已开启",
                },
            },
        }
    ]

    decisions = RuleEngine(rules).evaluate({"监控数值": 120, "当前状态": "未开启"})

    assert len(decisions) == 1
    assert decisions[0].should_execute is True
    assert decisions[0].rule_name == "满足条件后打开"


def test_rule_engine_explains_unmatched_condition():
    rules = [
        {
            "name": "状态未开启才点击",
            "enabled": True,
            "when": {
                "all": [
                    {"field": "当前状态", "operator": "!=", "value": "已开启"},
                ]
            },
            "action": {"type": "click", "target": "开关按钮"},
        }
    ]

    decisions = RuleEngine(rules).evaluate({"当前状态": "已开启"})

    assert decisions[0].should_execute is False
    assert "当前状态" in decisions[0].reason
