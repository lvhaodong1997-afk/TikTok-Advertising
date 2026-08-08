import inspect
import json

from gui_app import (
    BULK_LOW_SPEND_RULE_HELP_TEXT,
    BULK_LOW_SPEND_RULE_TEXT,
    GuiAlreadyRunningError,
    GuiSingleInstanceLock,
    LOG_PRIMARY_LAYOUT,
    LOG_QUICK_FILTERS,
    MonitorGui,
    TASK_DEFINITIONS,
    TASK_SETTING_TABS,
    _compact_log_message,
    _format_live_start_confirmation,
    _log_stage_label,
    _log_record_search_text,
    _format_process_event,
    _log_quick_filter_matches,
    _should_auto_restart,
    _should_use_shared_profile,
    _status_from_output_line,
)
from gui_theme import PALETTE


def test_gui_auto_restart_only_for_monitor_modes():
    assert _should_auto_restart("monitor") is True
    assert _should_auto_restart("top_down") is True
    assert _should_auto_restart("copy_top3") is True
    assert _should_auto_restart("copy_top3_scheduled") is True
    assert _should_auto_restart("bulk_close_ads") is True


def test_gui_single_instance_lock_blocks_second_window(tmp_path):
    lock_path = tmp_path / "runtime" / "gui.lock"

    with GuiSingleInstanceLock(lock_path):
        try:
            with GuiSingleInstanceLock(lock_path):
                pass
        except GuiAlreadyRunningError:
            pass
        else:
            raise AssertionError("second GUI window should be blocked")


def test_gui_uses_shared_profile_only_when_no_task_is_active():
    class Manager:
        def __init__(self, running, active):
            self._running = running
            self._active = active

        def running_modes(self):
            return self._running

        def is_active(self, mode):
            return mode in self._active

    assert _should_use_shared_profile(Manager([], set()), scheduled_modes={"copy_top3_scheduled"}) is True
    assert _should_use_shared_profile(Manager(["monitor"], set()), scheduled_modes={"copy_top3_scheduled"}) is False
    assert _should_use_shared_profile(Manager([], {"copy_top3_scheduled"}), scheduled_modes={"copy_top3_scheduled"}) is False


def test_gui_formats_restart_status_events():
    assert (
        _format_process_event(
            {
                "mode": "monitor",
                "event": "restart_scheduled",
                "exit_code": 1,
                "restart_in_seconds": 5,
            }
        )
        == "正常监控（从下往上）异常退出，5秒后重启"
    )
    assert _format_process_event({"mode": "top_down", "event": "restarted"}) == "正常监控（从上往下）已自动重启"
    assert (
        _format_process_event({"mode": "copy_top3", "event": "exited", "exit_code": 0})
        == "复制原始广告组已结束"
    )


def test_gui_formats_normal_next_run_separately_from_abnormal_restart():
    text = _format_process_event(
        {
            "mode": "bulk_close_ads",
            "event": "next_run_scheduled",
            "restart_in_seconds": 120,
        }
    )

    assert text == "批量关闭广告本轮已完成，下一轮将在120秒后执行"
    assert _format_process_event({"mode": "bulk_close_ads", "event": "next_run_started"}) == "批量关闭广告下一轮已启动"


def test_gui_exposes_only_active_operator_tasks():
    assert [item[0] for item in TASK_DEFINITIONS] == ["copy_top3", "bulk_close_ads"]
    assert TASK_DEFINITIONS[0] == (
        "copy_top3",
        "复制原始广告组",
        "按 11000 粉成本关停广告组，下次启动先复制已关停项",
    )
    assert TASK_SETTING_TABS == {
        "copy_top3": "复制规则",
        "bulk_close_ads": "批量关闭",
    }


def test_copy_settings_tab_exposes_shared_follower_cost_threshold():
    source = inspect.getsource(MonitorGui._build_config_panel)

    assert '"复制流程关停阈值（11000粉成本）", "follower_cost_close_threshold"' in source


def test_gui_restart_status_includes_attempt_number():
    text = _format_process_event(
        {
            "mode": "monitor",
            "event": "restart_scheduled",
            "restart_in_seconds": 20,
            "restart_attempt": 3,
        }
    )

    assert text == "正常监控（从下往上）异常退出，第3次恢复将在20秒后执行"


def test_gui_theme_has_semantic_operation_colors():
    assert set(("background", "surface", "primary", "success", "warning", "danger", "text")) <= set(PALETTE)
    assert len(set(PALETTE.values())) == len(PALETTE)


def test_gui_bulk_low_spend_rule_text_matches_actual_threshold_window():
    assert BULK_LOW_SPEND_RULE_TEXT == "启用低消耗规则"
    assert BULK_LOW_SPEND_RULE_HELP_TEXT == "消耗 0.01-0.5，且 11000粉成本 > 阈值-5 时关闭广告"
    assert "< 5" not in BULK_LOW_SPEND_RULE_HELP_TEXT


def test_gui_live_start_confirmation_is_explicit_about_real_actions():
    assert (
        _format_live_start_confirmation("bulk_close_ads")
        == "本次将真实执行：批量关闭广告。\n\n程序可能会真实关闭广告或发布复制结果，不是演练。确认启动？"
    )


def test_gui_bulk_close_finished_status_includes_round_numbers():
    line = (
        '{"event":"bulk_close_ads_finished","scanned_ads":56,'
        '"closed_ads":3,"failed_ads":0,"suspected_missing":false}'
    )

    assert _status_from_output_line(line) == "本轮完成：扫描 56，关闭 3，失败 0，疑似漏扫 否"


def test_gui_bulk_close_finished_status_reports_recharge_guard():
    line = '{"event":"bulk_close_ads_finished","recharge_required":true,"scanned_ads":0,"closed_ads":0}'

    assert _status_from_output_line(line) == "本轮停止：检测到余额/预算不足，已打开充值页"
    assert _status_from_output_line('{"event":"recharge_waiting"}') == "等待充值：充值页已打开"
    assert _status_from_output_line('{"event":"recharge_page_opened"}') == "充值页面已打开"


def test_gui_bulk_close_incomplete_status_is_not_finished():
    line = '{"event":"bulk_close_ads_incomplete","scanned_ads":200,"total_ads":436}'

    assert _status_from_output_line(line) == "本轮未完整：扫描 200/436，将重新拉起扫描"


def test_gui_turns_structured_child_output_into_operator_status():
    line = '{"event":"manual_intervention_waiting","target_url":"https://ads.tiktok.com"}'

    assert _status_from_output_line(line) == "等待登录或验证"
    assert _status_from_output_line("plain text") is None


def test_gui_reports_target_page_wait_without_marking_task_failed():
    waiting = '{"event":"target_page_waiting","reason":"login_or_target_page_not_ready"}'
    ready = '{"event":"target_page_ready"}'

    assert _status_from_output_line(waiting) == "等待登录或推广页面就绪"
    assert _status_from_output_line(ready) == "推广页面已就绪"


def test_gui_log_quick_filters_match_operator_categories():
    assert "只看关闭成功" in LOG_QUICK_FILTERS
    assert _log_quick_filter_matches("只看关闭成功", {"event": "ad_closed", "severity": "success", "message": ""}) is True
    assert _log_quick_filter_matches("只看关闭成功", {"event": "bulk_close_ad_skipped", "severity": "info", "message": ""}) is False
    assert _log_quick_filter_matches("只看跳过原因", {"event": "bulk_close_ad_skipped", "severity": "info", "message": ""}) is True
    assert _log_quick_filter_matches("只看等待/登录", {"event": "target_page_waiting", "severity": "info", "message": ""}) is True


def test_gui_log_display_uses_operator_stage_and_short_message():
    assert _log_stage_label("tiktok_language_switch_probe") == "语言切换"
    assert _log_stage_label("bulk_close_ad_failed") == "批量关闭"
    assert _log_stage_label("recharge_page_opened") == "充值"
    assert _compact_log_message({"event": "workflow_paused", "message": "x" * 260}, limit=80).endswith("...")
    assert len(_compact_log_message({"event": "workflow_paused", "message": "x" * 260}, limit=80)) <= 83


def test_gui_reports_language_switch_failure_as_operator_status():
    line = json.dumps(
        {
            "event": "tiktok_language_switch_step_failed",
            "result": {"action": "business_menu_not_opened", "reason": "business_menu_not_opened"},
        },
        ensure_ascii=False,
    )

    assert _status_from_output_line(line) == "语言切换失败：左上角入口未打开菜单"
    assert (
        _compact_log_message(
            {
                "event": "tiktok_language_switch_failed",
                "last_result": {"action": "business_menu_not_opened", "reason": "business_menu_not_opened"},
            }
        )
        == "语言切换失败：左上角入口未打开菜单"
    )


def test_gui_log_search_text_handles_structured_fields():
    text = _log_record_search_text(
        {
            "event": "tiktok_language_switch_failed",
            "message": "语言切换失败",
            "last_result": {"action": "business_menu_not_opened", "reason": "business_menu_not_opened"},
        }
    )

    assert "business_menu_not_opened" in text
    assert "语言切换失败" in text


def test_gui_layout_makes_logs_the_primary_workspace():
    assert LOG_PRIMARY_LAYOUT["task_panel_location"] == "sidebar"
    assert LOG_PRIMARY_LAYOUT["settings_access"] == "modal"
    assert LOG_PRIMARY_LAYOUT["log_column_weight"] > LOG_PRIMARY_LAYOUT["sidebar_column_weight"]
    assert LOG_PRIMARY_LAYOUT["log_row_weight"] >= 1
    assert 340 <= LOG_PRIMARY_LAYOUT["sidebar_width"] <= 390


class _FakeStatusVar:
    def __init__(self):
        self.value = ""

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


def test_gui_metrics_show_latest_bulk_close_round_counts():
    gui = object.__new__(MonitorGui)
    gui.metric_vars = {
        "bulk_scanned": _FakeStatusVar(),
        "bulk_matched": _FakeStatusVar(),
        "bulk_closed": _FakeStatusVar(),
        "bulk_failed": _FakeStatusVar(),
        "errors": _FakeStatusVar(),
    }
    records = [
        {"event": "bulk_close_ads_finished", "severity": "success", "scanned_ads": 10, "matched_ads": 4, "closed_ads": 2, "failed_ads": 1},
        {"event": "round_error", "severity": "error"},
        {"event": "bulk_close_ads_finished", "severity": "success", "scanned_ads": 56, "matched_ads": 7, "closed_ads": 3, "failed_ads": 0},
    ]

    gui._update_metrics(records)

    assert gui.metric_vars["bulk_scanned"].get() == "56"
    assert gui.metric_vars["bulk_matched"].get() == "7"
    assert gui.metric_vars["bulk_closed"].get() == "3"
    assert gui.metric_vars["bulk_failed"].get() == "0"
    assert gui.metric_vars["errors"].get() == "1"


def test_gui_refreshes_stale_target_url_from_disk_before_start(tmp_path):
    old_url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111"
    new_url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=222"
    config_path = tmp_path / "config" / "task.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        "task:\n"
        "  workflow: tiktok_ads\n"
        f"  target_url: {new_url}\n"
        "  check_interval_seconds: 10\n"
        "  dry_run: true\n"
        "browser:\n"
        "  timeout_seconds: 30\n"
        "tiktok_ads:\n"
        "  date_range_days: 7\n"
        "safety:\n"
        "  max_actions_per_day: 20\n"
        "  max_failures_before_pause: 3\n"
        "  workflow_recovery_delay_seconds: 30\n"
        "  login_wait_poll_seconds: 5\n"
        "logging:\n"
        "  retention_hours: 24\n",
        encoding="utf-8",
    )
    gui = object.__new__(MonitorGui)
    gui.config_path = config_path
    gui.values = type("Values", (), {"target_url": old_url})()
    gui.vars = {"target_url": _FakeStatusVar()}
    gui.vars["target_url"].set(old_url)

    assert gui._refresh_target_url_from_disk_if_stale() is True

    assert gui.vars["target_url"].get() == new_url


class _FakeSettingsWindow:
    def __init__(self):
        self.destroyed = False

    def winfo_exists(self):
        return True

    def destroy(self):
        self.destroyed = True


def test_gui_save_config_closes_settings_window_after_success(monkeypatch):
    gui = object.__new__(MonitorGui)
    values = type("Values", (), {"bulk_close_next_run_delay_seconds": 45})()
    window = _FakeSettingsWindow()
    saved = []
    restart_delays = []
    gui.config_path = "config/task.yaml"
    gui.values = None
    gui.settings_window = window
    gui.settings_notebook = object()
    gui.settings_tabs = {"bulk_close_ads": object()}
    gui.status_var = _FakeStatusVar()
    gui.process_manager = type(
        "ProcessManager",
        (),
        {"set_restart_delay": lambda self, mode, seconds: restart_delays.append((mode, seconds))},
    )()
    gui.read_values = lambda: values
    gui._configure_copy_top3_scheduler = lambda current_values: None
    gui._update_header_context = lambda: None
    monkeypatch.setattr("gui_app.save_gui_config", lambda path, current_values: saved.append((path, current_values)))

    assert gui.save_config() is True

    assert saved == [("config/task.yaml", values)]
    assert restart_delays == [("bulk_close_ads", 45)]
    assert window.destroyed is True
    assert gui.settings_window is None
    assert gui.settings_notebook is None
    assert gui.settings_tabs == {}
