import csv
import json
from types import SimpleNamespace

import pytest
import tiktok_workflow

from copy_round_state import CopyRoundStateStore
from round_checkpoint import CheckpointContext, CheckpointState, RoundCheckpointError, RoundCheckpointStore

from tiktok_workflow import (
    AdRow,
    AdGroupRow,
    CampaignRow,
    CampaignExecutionSummary,
    PollingRoundState,
    TikTokAdsWorkflow,
    WorkflowPauseError,
    _clean_row_name,
    _campaign_adgroups_complete,
    _campaign_processing_order,
    _campaign_status_filter_url,
    adgroup_is_eligible,
    campaign_is_eligible,
    parse_money_usd,
    should_close_ad,
    should_stop_metric_scan,
)


def test_parse_money_usd_extracts_amount():
    assert parse_money_usd("70.89 USD") == 70.89
    assert parse_money_usd("1,154.26 USD") == 1154.26
    assert parse_money_usd("-") == 0


def test_read_ads_falls_back_to_zero_when_cost_column_contains_source_text():
    class MalformedCostWorkflow(TikTokAdsWorkflow):
        def _extract_table_rows(self, page, columns):
            return [
                {
                    "text": "广告A 投放中 TikTok 账号 (Spark Ads) 55.00",
                    "lines": [],
                    "columns": {
                        "名称": "广告A",
                        "状态": "投放中",
                        "广告 ID": "1001",
                        "消耗": "TikTok 账号 (Spark Ads)",
                        "11000粉成本": "55.00",
                    },
                    "switch_on": True,
                }
            ]

    logger = RecordingLogger()
    workflow = MalformedCostWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)

    ads = workflow._read_ads(object())

    assert ads[0].cost_usd == 0
    assert ads[0].follower_cost_per_11000 == 55
    fallback = next(fields for event, fields in logger.events if event == "ad_cost_parse_fallback")
    assert fallback["raw_value"] == "TikTok 账号 (Spark Ads)"


def test_read_ads_safely_skips_close_when_follower_cost_contains_source_text():
    class MalformedFollowerCostWorkflow(TikTokAdsWorkflow):
        def _extract_table_rows(self, page, columns):
            return [
                {
                    "text": "广告A 投放中 1.25 USD TikTok 账号 (Spark Ads)",
                    "lines": [],
                    "columns": {
                        "名称": "广告A",
                        "状态": "投放中",
                        "广告 ID": "1001",
                        "消耗": "1.25 USD",
                        "11000粉成本": "TikTok 账号 (Spark Ads)",
                    },
                    "switch_on": True,
                }
            ]

    logger = RecordingLogger()
    workflow = MalformedFollowerCostWorkflow(
        {"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None
    )

    ads = workflow._read_ads(object())

    assert ads[0].follower_cost_per_11000 == 0
    assert should_close_ad(ads[0], threshold_usd=45).allowed is False
    fallback = next(fields for event, fields in logger.events if event == "ad_follower_cost_parse_fallback")
    assert fallback["raw_value"] == "TikTok 账号 (Spark Ads)"


def test_clean_row_name_collapses_duplicate_full_name_from_virtual_table():
    name = "广告名称2026-07-13 10:05:20"

    assert _clean_row_name(f"{name} {name}") == name


def test_campaign_eligibility_prefers_running_status():
    row = CampaignRow(name="7.9-测试", status="投放中", switch_on=False, row_index=0)

    result = campaign_is_eligible(row)

    assert result.allowed is True
    assert "投放中" in result.reason


def test_campaign_eligibility_rejects_paused_even_if_switch_is_on():
    row = CampaignRow(name="7.9-测试", status="已暂停", switch_on=True, row_index=0)

    result = campaign_is_eligible(row)

    assert result.allowed is False
    assert "已暂停" in result.reason


def test_adgroup_eligibility_allows_partial_delivery_limited_group():
    row = AdGroupRow(
        name="adgroup-a",
        status="\u90e8\u5206\u6295\u653e\u53d7\u9650 \u4fee\u590d \u90e8\u5206\u5e7f\u544a\u672a\u901a\u8fc7\u5ba1\u6838",
        switch_on=True,
        row_index=0,
        adgroup_id="g1",
    )

    result = adgroup_is_eligible(row)

    assert result.allowed is True
    assert "\u90e8\u5206\u6295\u653e\u53d7\u9650" in result.reason


def test_should_close_ad_uses_11000_follower_cost_threshold():
    row = AdRow(
        name="广告A",
        ad_id="1001",
        status="投放中",
        switch_on=True,
        cost_usd=40.01,
        row_index=0,
        follower_cost_per_11000=45,
    )

    assert should_close_ad(row, threshold_usd=45).allowed is True

    row_below_threshold = AdRow("广告B", "1002", "投放中", True, 999, 1, 44.99)
    assert should_close_ad(row_below_threshold, threshold_usd=45).allowed is False

    paused = AdRow("广告C", "1003", "已暂停", True, 999, 2, 60)
    assert should_close_ad(paused, threshold_usd=45).allowed is False


def test_should_close_ad_accepts_running_status_with_extra_page_text():
    running = AdRow("广告A", "1001", "投放中 创意素材库", True, 0.45, 0, 48.53)
    paused = AdRow("广告B", "1002", "已暂停 创意素材库", True, 0.45, 1, 48.53)

    assert should_close_ad(running, threshold_usd=45).allowed is True
    assert should_close_ad(paused, threshold_usd=45).allowed is False


def test_should_close_ad_still_rejects_partial_delivery_limited_ad():
    ad = AdRow(
        "ad-a",
        "1001",
        "\u90e8\u5206\u6295\u653e\u53d7\u9650 \u4fee\u590d \u90e8\u5206\u5e7f\u544a\u672a\u901a\u8fc7\u5ba1\u6838",
        True,
        5.74,
        0,
        51.54,
    )

    result = should_close_ad(ad, threshold_usd=45)

    assert result.allowed is False
    assert "\u4e0d\u662f\u6295\u653e\u4e2d" in result.reason


def test_should_close_ad_allows_unknown_switch_only_when_explicitly_enabled():
    row = AdRow("广告A", "1001", "投放中 创意素材库", None, 1.28, 0, 51.96)

    assert should_close_ad(row, threshold_usd=45).allowed is False
    decision = should_close_ad(row, threshold_usd=45, allow_unknown_switch=True)

    assert decision.allowed is True
    assert "点击前复核" in decision.reason


def test_descending_metric_scan_stops_at_threshold():
    assert should_stop_metric_scan(44.99, threshold_usd=45) is True
    assert should_stop_metric_scan(45, threshold_usd=45) is False
    assert should_stop_metric_scan(45.01, threshold_usd=45) is False


def test_campaign_processing_order_starts_from_last_visible_row():
    campaigns = [
        CampaignRow(name="first", status="投放中", switch_on=True, row_index=0),
        CampaignRow(name="middle", status="投放中", switch_on=True, row_index=1),
        CampaignRow(name="last", status="投放中", switch_on=True, row_index=2),
    ]

    assert [campaign.name for campaign in _campaign_processing_order(campaigns)] == ["last", "middle", "first"]


def test_polling_round_state_prevents_duplicate_ad_closes():
    state = PollingRoundState(round_id=3)

    assert state.mark_ad_closed("1001") is True
    assert state.mark_ad_closed("1001") is False


def test_polling_round_state_pauses_when_checkpoint_save_fails():
    class FailingStore:
        def save(self, state):
            raise RoundCheckpointError("disk full")

    checkpoint = CheckpointState(
        round_id=3,
        context=CheckpointContext("https://ads.tiktok.com", False, 45, True),
    )
    state = PollingRoundState.from_checkpoint(checkpoint, FailingStore())

    with pytest.raises(WorkflowPauseError, match="断点"):
        state.persist()


def test_campaign_adgroups_complete_when_processed_count_reaches_total():
    state = PollingRoundState(round_id=3)
    campaign = CampaignRow(name="campaign-a", status="running", switch_on=True, row_index=0, campaign_id="c1")
    state.mark_adgroup_processed("c1|adgroup-1")
    state.mark_adgroup_processed("c1|adgroup-2")
    state.mark_adgroup_processed("other-campaign|adgroup-1")

    assert _campaign_adgroups_complete(state, campaign, adgroup_total=2) is True
    assert _campaign_adgroups_complete(state, campaign, adgroup_total=3) is False
    assert _campaign_adgroups_complete(state, campaign, adgroup_total=0) is False


class CrossCampaignAdgroupWorkflow(TikTokAdsWorkflow):
    def __init__(self):
        super().__init__({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
        self.reset_calls = 0
        self.clicked_rows = []

    def _assert_allowed_page(self, page, target_url):
        return None

    def _click_tab(self, page, text):
        return None

    def _adgroup_scope_matches_campaign(self, page, campaign):
        return True

    def _read_table_total(self, page, label):
        return 42

    def _read_adgroups(self, page):
        return [
            AdGroupRow(
                name="7.13-王雪-投手鑫-fqaeowsqc0-1.1w-2组",
                status="投放中",
                switch_on=True,
                row_index=0,
                adgroup_id="foreign-group",
            )
        ]

    def _reset_to_adgroup_list(self, page, target_url, campaign):
        self.reset_calls += 1

    def _click_row_name(self, page, name, *, level="row"):
        self.clicked_rows.append((level, name))

    def _save_screenshot(self, page, round_id, phase):
        return ""

    def _handle_ads(self, page, target_url, state, campaign, adgroup, *, dry_run):
        return None

    def _return_to_adgroup_list(self, page):
        return None

    def _scroll_table_down(self, page, columns, round_id, level):
        return False

    def _click_next_page(self, page, round_id, level):
        return False

    def _force_table_wheel_down(self, page, round_id, level):
        return False

    def _rewind_table_to_top(self, page, round_id, level):
        return False


def test_handle_adgroups_pauses_before_clicking_cross_campaign_row():
    workflow = CrossCampaignAdgroupWorkflow()
    state = PollingRoundState(round_id=9)
    campaign = CampaignRow(
        name="7.13-王雪-投手鑫-bblcklnrn8-1.1w",
        status="投放中",
        switch_on=True,
        row_index=0,
        campaign_id="active-campaign",
    )

    try:
        workflow._handle_adgroups(
            object(),
            "https://ads.tiktok.com/i18n/manage/campaign",
            state,
            campaign,
            dry_run=False,
        )
    except WorkflowPauseError as exc:
        assert "广告组不属于当前推广系列" in str(exc)
    else:
        raise AssertionError("WorkflowPauseError was not raised")

    assert workflow.reset_calls == 1
    assert workflow.clicked_rows == []
    assert state.processed_adgroups == set()


class ScopeSequenceWorkflow(CrossCampaignAdgroupWorkflow):
    def __init__(self, scope_results, adgroups=None, total=None):
        super().__init__()
        self.scope_results = list(scope_results)
        self.adgroups = list(adgroups or [])
        self.total = total

    def _adgroup_scope_matches_campaign(self, page, campaign):
        return self.scope_results.pop(0)

    def _read_table_total(self, page, label):
        return self.total

    def _read_adgroups(self, page):
        return list(self.adgroups)


def test_handle_adgroups_uses_valid_rows_when_page_text_scope_check_is_unavailable():
    adgroup = AdGroupRow("campaign-a-1组", "投放中", True, 0, "g1")
    workflow = ScopeSequenceWorkflow([False, False], [adgroup], total=1)
    state = PollingRoundState(round_id=10)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")

    workflow._handle_adgroups(
        object(),
        "https://ads.tiktok.com/i18n/manage/campaign",
        state,
        campaign,
        dry_run=False,
    )

    assert workflow.clicked_rows == [("adgroup", "campaign-a-1组")]
    assert workflow.reset_calls == 0


class IncompleteAdgroupListWorkflow(CrossCampaignAdgroupWorkflow):
    def _read_table_total(self, page, label):
        return 2

    def _read_adgroups(self, page):
        return [AdGroupRow("campaign-a-1组", "已暂停", False, 0, "g1")]


class RecoveringIncompleteAdgroupListWorkflow(CrossCampaignAdgroupWorkflow):
    def __init__(self):
        super().__init__()
        self.recovery_calls = 0
        self.recovered = False

    def _read_table_total(self, page, label):
        return 3

    def _read_adgroups(self, page):
        if not self.recovered:
            return [AdGroupRow("campaign-a-1", "已暂停", False, 0, "g1")]
        return [
            AdGroupRow("campaign-a-2", "已暂停", False, 0, "g2"),
            AdGroupRow("campaign-a-3", "已暂停", False, 0, "g3"),
        ]

    def _recover_incomplete_table_scan(self, page, columns, round_id, level, processed, total):
        self.recovery_calls += 1
        self.recovered = True
        return True


def test_handle_adgroups_runs_recovery_scan_before_pausing_on_incomplete_total():
    workflow = RecoveringIncompleteAdgroupListWorkflow()
    state = PollingRoundState(round_id=13)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")

    workflow._handle_adgroups(
        object(),
        "https://ads.tiktok.com/i18n/manage/campaign",
        state,
        campaign,
        dry_run=False,
    )

    assert workflow.recovery_calls == 1
    assert state.processed_adgroups == {"c1|g1", "c1|g2", "c1|g3"}
    assert any(event == "adgroup_list_recovery_scan_requested" for event, _ in workflow.logger.events)


def test_handle_adgroups_stops_safely_without_reset_when_reported_total_is_not_reached():
    workflow = IncompleteAdgroupListWorkflow()
    state = PollingRoundState(round_id=12)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")

    with pytest.raises(WorkflowPauseError, match="adgroup list incomplete"):
        workflow._handle_adgroups(
            object(),
            "https://ads.tiktok.com/i18n/manage/campaign",
            state,
            campaign,
            dry_run=False,
        )

    assert workflow.reset_calls == 0
    assert state.processed_adgroups == {"c1|g1"}
    assert (
        "adgroup_list_incomplete_safe_stop",
        {
            "round_id": 12,
            "campaign_name": "campaign-a",
            "processed": 1,
            "total": 2,
            "missing": 1,
            "reason": "reported_total_not_reached_without_scope_reset",
        },
    ) in workflow.logger.events
    diagnostics = [fields for event, fields in workflow.logger.events if event == "adgroup_list_incomplete_diagnostics"]
    assert diagnostics == [
        {
            "round_id": 12,
            "campaign_name": "campaign-a",
            "processed": 1,
            "total": 2,
            "current_read_count": 1,
            "current_read_names": ["campaign-a-1组"],
            "last_extraction": {},
        }
    ]
    assert not any(event == "adgroup_list_visible_subset_accepted" for event, _ in workflow.logger.events)


class PageWithMismatchedCampaignId:
    url = "https://ads.tiktok.com/i18n/manage/adgroup?ctid=other-campaign"

    def evaluate(self, script, args):
        return {"found": True}


def test_adgroup_scope_rejects_mismatched_campaign_id_even_when_name_is_visible():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "expected-campaign")

    assert workflow._adgroup_scope_matches_campaign(PageWithMismatchedCampaignId(), campaign) is False


class OrderCheckingWorkflow(TikTokAdsWorkflow):
    def __init__(self):
        super().__init__({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
        self.calls = []

    def _assert_allowed_page(self, page, target_url):
        self.calls.append("assert_allowed_page")

    def _click_tab(self, page, text):
        self.calls.append(f"click_tab:{text}")

    def _ensure_column_preset(self, page, preset_name="中视频预设选项", round_id=None):
        self.calls.append("ensure_column_preset")

    def _wait_for_table(self, page):
        self.calls.append("wait_for_table")

    def _apply_campaign_status_filter(self, page, round_id=None):
        self.calls.append("apply_campaign_status_filter")

    def _move_campaign_list_to_last_result(self, page, round_id):
        self.calls.append("move_campaign_list_to_last_result")
        return False

    def _read_table_total(self, page, label):
        self.calls.append(f"read_table_total:{label}")
        return 0

    def _read_campaigns(self, page):
        self.calls.append("read_campaigns")
        return []

    def _scroll_table_down(self, page, columns, round_id, level):
        self.calls.append(f"scroll_table_down:{level}")
        return False

    def _scroll_table_up(self, page, columns, round_id, level):
        self.calls.append(f"scroll_table_up:{level}")
        return False

    def _click_next_page(self, page, round_id, level):
        self.calls.append(f"click_next_page:{level}")
        return False


def test_run_round_follows_sop_column_preset_before_campaign_tab():
    workflow = OrderCheckingWorkflow()

    workflow.run_round(page=object(), target_url="https://ads.tiktok.com/i18n/manage/campaign", dry_run=True)

    assert workflow.calls[:3] == [
        "assert_allowed_page",
        "wait_for_table",
        "ensure_column_preset",
    ]
    assert workflow.calls[3:5] == [
        "click_tab:推广系列",
        "apply_campaign_status_filter",
    ]


def test_run_round_starts_campaign_scan_from_first_filtered_result():
    workflow = OrderCheckingWorkflow()

    workflow.run_round(page=object(), target_url="https://ads.tiktok.com/i18n/manage/campaign", dry_run=True)

    assert workflow.calls[5:8] == [
        workflow.calls[5],
        "move_campaign_list_to_last_result",
        "read_campaigns",
    ]
    assert workflow.calls[5].startswith("read_table_total:")
    assert "scroll_table_down:campaign" not in workflow.calls
    assert "scroll_table_up:campaign" in workflow.calls


class RoundSummaryWorkflow(OrderCheckingWorkflow):
    def __init__(self, checkpoint_store=None):
        super().__init__()
        self.checkpoint_store = checkpoint_store
        self.campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")

    def _read_campaigns(self, page):
        self.calls.append("read_campaigns")
        return [self.campaign]

    def _save_screenshot(self, page, round_id, phase):
        return ""

    def _click_row_name(self, page, name, *, level="row"):
        self.calls.append(f"click_row_name:{level}:{name}")

    def _handle_adgroups(self, page, target_url, state, campaign, *, dry_run):
        state.mark_ad_checked(f"{campaign.key}|g1|a1")
        state.mark_ad_checked(f"{campaign.key}|g1|a2")

    def _return_to_campaign_list(self, page, target_url):
        self.calls.append("return_to_campaign_list")


class EmptyCampaignRecoveryWorkflow(RoundSummaryWorkflow):
    def __init__(self, *, recover_rows):
        super().__init__()
        self.recover_rows = recover_rows
        self.recovered = False
        self.recovery_calls = 0

    def _read_table_total(self, page, label):
        return 14

    def _read_campaigns(self, page):
        self.calls.append("read_campaigns")
        if self.recovered and self.recover_rows:
            return [self.campaign]
        return []

    def _recover_empty_campaign_list(self, page, target_url, round_id):
        self.recovery_calls += 1
        self.recovered = True


def test_run_round_recovers_when_campaign_total_is_positive_but_rows_are_empty():
    workflow = EmptyCampaignRecoveryWorkflow(recover_rows=True)

    state = workflow.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert workflow.recovery_calls == 1
    assert state.executed_campaigns == {"c1"}
    assert any(event == "campaign_list_empty_recovery_started" for event, _ in workflow.logger.events)


def test_run_round_pauses_instead_of_completing_zero_when_campaign_rows_stay_empty():
    workflow = EmptyCampaignRecoveryWorkflow(recover_rows=False)

    with pytest.raises(WorkflowPauseError, match="报告总数 14"):
        workflow.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert workflow.recovery_calls == 1
    assert not any(event == "round_execution_summary" for event, _ in workflow.logger.events)


def test_run_round_outputs_standalone_execution_summary():
    workflow = RoundSummaryWorkflow()

    workflow.run_round(page=object(), target_url="https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    summaries = [fields for event, fields in workflow.logger.events if event == "round_execution_summary"]
    assert summaries == [
        {
            "round_id": 1,
            "campaigns_executed": 1,
            "ads_checked": 2,
            "closed_ads": 0,
            "new_campaigns_executed": 1,
            "new_ads_checked": 2,
            "new_ads_closed": 0,
            "zero_ads_reason": "",
            "message": "本轮执行完成：累计推广系列 1 个，累计广告 2 条，累计关闭 0 条；本次新增推广系列 1 个，新增广告 2 条，新增关闭 0 条",
        }
    ]


def test_run_round_updates_close_summary_without_round_audit_file(tmp_path):
    workflow = RoundSummaryWorkflow()
    workflow.logger.log_dir = tmp_path

    workflow.run_round(page=object(), target_url="https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    audit_files = list(tmp_path.glob("round_audit_*_round_1.json"))
    assert audit_files == []
    assert (tmp_path / "close_summary.csv").exists()
    assert (tmp_path / "close_summary_detail.csv").exists()
    assert not any(event == "round_audit_written" for event, _ in workflow.logger.events)


class ZeroAdsEligibleAdgroupWorkflow(RoundSummaryWorkflow):
    def _handle_adgroups(self, page, target_url, state, campaign, *, dry_run):
        return CampaignExecutionSummary(
            campaign_name=campaign.name,
            adgroups_seen=1,
            adgroups_eligible=1,
            adgroups_skipped=0,
            ads_checked=0,
        )


def test_run_round_pauses_when_eligible_adgroup_produces_zero_ads():
    workflow = ZeroAdsEligibleAdgroupWorkflow()

    with pytest.raises(WorkflowPauseError, match="广告检查数为 0"):
        workflow.run_round(page=object(), target_url="https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert not any(event == "round_execution_summary" for event, _ in workflow.logger.events)


def test_completed_checkpoint_starts_fresh_scheduled_round(tmp_path):
    store = RoundCheckpointStore(tmp_path / "round_checkpoint.json")
    workflow = RoundSummaryWorkflow(checkpoint_store=store)

    first = workflow.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)
    second = workflow.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert first.round_id == 1
    assert second.round_id == 2
    assert second.initial_ads_checked == 0
    assert second.checked_ads == {"c1|g1|a1", "c1|g1|a2"}


def test_interrupted_checkpoint_resumes_cumulative_round(tmp_path):
    class InterruptedWorkflow(RoundSummaryWorkflow):
        def _handle_adgroups(self, page, target_url, state, campaign, *, dry_run):
            state.mark_ad_checked(f"{campaign.key}|g1|a1")
            state.persist()
            raise WorkflowPauseError("interrupted")

    store = RoundCheckpointStore(tmp_path / "round_checkpoint.json")
    interrupted = InterruptedWorkflow(checkpoint_store=store)
    with pytest.raises(WorkflowPauseError, match="interrupted"):
        interrupted.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    resumed = RoundSummaryWorkflow(checkpoint_store=RoundCheckpointStore(tmp_path / "round_checkpoint.json"))
    state = resumed.run_round(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert state.round_id == 1
    assert state.initial_ads_checked == 1
    assert state.checked_ads == {"c1|g1|a1", "c1|g1|a2"}
    resume_event = next(fields for event, fields in resumed.logger.events if event == "round_checkpoint_resumed")
    assert resume_event["checked_ads"] == 1


class FakeVirtualTablePage:
    def __init__(self):
        self.evaluate_calls = 0

    def evaluate(self, script, arg):
        self.evaluate_calls += 1
        if self.evaluate_calls == 1:
            return []
        return {
            "headers": [
                {"text": "名称", "x": 248, "y": 299, "width": 28, "height": 16},
                {"text": "状态", "x": 548, "y": 299, "width": 28, "height": 16},
                {"text": "消耗", "x": 1052, "y": 299, "width": 28, "height": 16},
            ],
            "texts": [
                {"text": "7.10-杜思语-投手鑫-ppqqkbcvv6-1.1w", "x": 230, "y": 338, "width": 276, "height": 42},
                {"text": "投放中", "x": 550, "y": 349, "width": 48, "height": 20},
                {"text": "不限", "x": 860, "y": 349, "width": 32, "height": 20},
                {"text": "7.65 USD", "x": 1012, "y": 349, "width": 64, "height": 20},
                {"text": "7.9-曹宇霞-投手鑫-g5t5gsuyb7-1.1w", "x": 230, "y": 550, "width": 276, "height": 42},
                {"text": "已暂停", "x": 550, "y": 561, "width": 48, "height": 20},
                {"text": "57.74 USD", "x": 1012, "y": 561, "width": 72, "height": 20},
                {"text": "共计 63 个推广系列", "x": 150, "y": 780, "width": 150, "height": 20},
                {"text": "1,228.52 USD", "x": 980, "y": 780, "width": 88, "height": 20},
            ],
            "switches": [
                {"x": 150, "y": 338, "width": 36, "height": 22, "checked": True},
                {"x": 150, "y": 550, "width": 36, "height": 22, "checked": False},
            ],
        }


def test_read_campaigns_uses_virtual_table_fallback_when_dom_has_no_rows():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)
    page = FakeVirtualTablePage()

    campaigns = workflow._read_campaigns(page)

    assert page.evaluate_calls == 2
    assert [(row.name, row.status, row.switch_on, row.row_index) for row in campaigns] == [
        ("7.10-杜思语-投手鑫-ppqqkbcvv6-1.1w", "投放中", True, 0),
        ("7.9-曹宇霞-投手鑫-g5t5gsuyb7-1.1w", "已暂停", False, 1),
    ]


class FakeAdgroupRowsWithMissingNameColumnPage:
    def evaluate(self, script, arg):
        return [
            {
                "row_index": 0,
                "text": "7.13-高静静-投手鑫-elfmeterheld2-1.1w-3组 投放中 修复 部分广告仍在审核中",
                "lines": ["投放中", "修复", "部分广告仍在审核中"],
                "columns": {"状态": "投放中 修复 部分广告仍在审核中"},
                "name_link_text": "7.13-高静静-投手鑫-elfmeterheld2-1.1w-3组",
                "switch_on": True,
            },
            {
                "row_index": 1,
                "text": "投放中 修复 部分广告仍在审核中",
                "lines": ["投放中", "修复", "部分广告仍在审核中"],
                "columns": {"状态": "投放中 修复 部分广告仍在审核中"},
                "name_link_text": "",
                "switch_on": None,
            },
        ]


class FakeAdgroupRowsWithGuessedNameOnlyPage:
    def __init__(self):
        self.calls = 0

    def evaluate(self, script, arg):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("snapshot unavailable")
        return [
            {
                "row_index": 0,
                "text": f"campaign-a-copy-copy {tiktok_workflow.RUNNING_STATUS} 0.00 USD",
                "lines": ["campaign-a-copy-copy", tiktok_workflow.RUNNING_STATUS, "0.00 USD"],
                "columns": {"\u72b6\u6001": tiktok_workflow.RUNNING_STATUS, "\u6d88\u8017": "0.00 USD"},
                "name_link_text": "",
                "switch_on": False,
            }
        ]


class FakeAdgroupRowsWithStatusOnlyGuessedNamePage:
    def __init__(self):
        self.calls = 0

    def evaluate(self, script, arg):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("snapshot unavailable")
        return [
            {
                "row_index": 0,
                "text": "已暂停 广告组已暂停",
                "lines": ["已暂停 广告组已暂停"],
                "columns": {"状态": "已暂停 广告组已暂停"},
                "name_link_text": "",
                "switch_on": False,
            }
        ]


class FakeAdgroupRowsWithMetricLabelNamesPage:
    def __init__(self):
        self.calls = 0

    def evaluate(self, script, arg):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("snapshot unavailable")
        return [
            {
                "row_index": 0,
                "text": "0 \u8d26\u53f7\u5173\u6ce8",
                "lines": ["0 \u8d26\u53f7\u5173\u6ce8"],
                "columns": {},
                "name_link_text": "",
                "switch_on": True,
            },
            {
                "row_index": 1,
                "text": "\u65e5\u9884\u7b97",
                "lines": ["\u65e5\u9884\u7b97"],
                "columns": {"\u540d\u79f0": "\u65e5\u9884\u7b97"},
                "name_link_text": "",
                "switch_on": None,
            },
            {
                "row_index": 2,
                "text": "7.16-campaign-a-1\u7ec4 \u6295\u653e\u4e2d",
                "lines": ["7.16-campaign-a-1\u7ec4", "\u6295\u653e\u4e2d"],
                "columns": {},
                "name_link_text": "",
                "switch_on": True,
            },
        ]


def test_read_adgroups_uses_name_link_and_skips_status_only_pseudo_rows():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    adgroups = workflow._read_adgroups(FakeAdgroupRowsWithMissingNameColumnPage())

    assert [(row.name, row.status, row.switch_on) for row in adgroups] == [
        ("7.13-高静静-投手鑫-elfmeterheld2-1.1w-3组", "投放中 修复 部分广告仍在审核中", True)
    ]


def test_read_adgroups_uses_line_name_when_snapshot_row_has_no_name_column():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    adgroups = workflow._read_adgroups(FakeAdgroupRowsWithGuessedNameOnlyPage())

    assert [(row.name, row.status, row.switch_on) for row in adgroups] == [
        ("campaign-a-copy-copy", tiktok_workflow.RUNNING_STATUS, False)
    ]


def test_read_adgroups_skips_status_only_rows_when_guessing_name():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    adgroups = workflow._read_adgroups(FakeAdgroupRowsWithStatusOnlyGuessedNamePage())

    assert adgroups == []


def test_read_adgroups_skips_metric_label_rows_when_guessing_name():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    adgroups = workflow._read_adgroups(FakeAdgroupRowsWithMetricLabelNamesPage())

    assert [row.name for row in adgroups] == ["7.16-campaign-a-1\u7ec4"]


class FakeAdgroupRowsWithVirtualSnapshotPage:
    def __init__(self):
        self.evaluate_calls = 0

    def evaluate(self, script, arg):
        self.evaluate_calls += 1
        if self.evaluate_calls == 1:
            return [
                {
                    "row_index": 0,
                    "text": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组 已暂停 1001 0.00 USD",
                    "lines": ["7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组", "已暂停", "1001", "0.00 USD"],
                    "columns": {
                        "名称": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组",
                        "状态": "已暂停",
                        "广告组 ID": "1001",
                        "消耗": "0.00 USD",
                    },
                    "name_link_text": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组",
                    "switch_on": False,
                }
            ]
        return {
            "headers": [
                {"text": "名称", "x": 100, "y": 100, "width": 80, "height": 20},
                {"text": "状态", "x": 320, "y": 100, "width": 80, "height": 20},
                {"text": "广告组 ID", "x": 460, "y": 100, "width": 90, "height": 20},
                {"text": "消耗", "x": 610, "y": 100, "width": 80, "height": 20},
            ],
            "texts": [
                {"text": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组", "x": 100, "y": 140, "width": 240, "height": 20},
                {"text": "已暂停", "x": 320, "y": 140, "width": 80, "height": 20},
                {"text": "1001", "x": 460, "y": 140, "width": 80, "height": 20},
                {"text": "0.00 USD", "x": 610, "y": 140, "width": 80, "height": 20},
                {"text": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-2组", "x": 100, "y": 180, "width": 240, "height": 20},
                {"text": "已暂停", "x": 320, "y": 180, "width": 80, "height": 20},
                {"text": "1002", "x": 460, "y": 180, "width": 80, "height": 20},
                {"text": "0.00 USD", "x": 610, "y": 180, "width": 80, "height": 20},
                {"text": "7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-3组", "x": 100, "y": 220, "width": 240, "height": 20},
                {"text": "已暂停", "x": 320, "y": 220, "width": 80, "height": 20},
                {"text": "1003", "x": 460, "y": 220, "width": 80, "height": 20},
                {"text": "0.00 USD", "x": 610, "y": 220, "width": 80, "height": 20},
            ],
            "switches": [],
        }


def test_read_adgroups_merges_visible_rows_with_virtual_snapshot_rows():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    adgroups = workflow._read_adgroups(FakeAdgroupRowsWithVirtualSnapshotPage())

    assert [(row.name, row.adgroup_id) for row in adgroups] == [
        ("7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-1组", "1001"),
        ("7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-2组", "1002"),
        ("7.14-曹宇霞-投手鑫-odolamhpp8-1.1w-3组", "1003"),
    ]


class FakeAdRowsWithSummaryPage:
    def evaluate(self, script, arg):
        return [
            {
                "row_index": 0,
                "text": "广告A 投放中 1001 1.48 USD 42.5",
                "lines": ["广告A", "投放中", "1001", "1.48 USD", "42.5"],
                "columns": {"名称": "广告A", "状态": "投放中", "广告 ID": "1001", "消耗": "1.48 USD", "11000粉成本": "42.5"},
                "switch_on": True,
            },
            {
                "row_index": 1,
                "text": "共计 10 个广告 3.25 USD",
                "lines": ["共计 10 个广告", "3.25 USD"],
                "columns": {"名称": "共计 10 个广告", "消耗": "3.25 USD"},
                "switch_on": None,
            },
            {
                "row_index": 2,
                "text": "广告B 投放中 1002 0.43 USD 18.2",
                "lines": ["广告B", "投放中", "1002", "0.43 USD", "18.2"],
                "columns": {"名称": "广告B", "状态": "投放中", "广告 ID": "1002", "消耗": "0.43 USD", "11000粉成本": "18.2"},
                "switch_on": True,
            },
        ]


def test_read_ads_skips_table_summary_rows():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=None, safety_state=None)

    ads = workflow._read_ads(FakeAdRowsWithSummaryPage())

    assert [(ad.name, ad.cost_usd) for ad in ads] == [("广告A", 1.48), ("广告B", 0.43)]
    assert [(ad.name, ad.follower_cost_per_11000) for ad in ads] == [("广告A", 42.5), ("广告B", 18.2)]


class FakeRequiredMetricPage:
    url = "https://ads.tiktok.com/i18n/manage/ad"

    def __init__(self, *, metric_visible, restore_metric_on_preset=False, visible_after_waits=None):
        self.metric_visible = metric_visible
        self.restore_metric_on_preset = restore_metric_on_preset
        self.visible_after_waits = visible_after_waits
        self.evaluate_args = []
        self.waits = []

    def evaluate(self, script, arg):
        self.evaluate_args.append(arg)
        if (arg or {}).get("action") == "page_contains_text":
            return {"found": self.metric_visible, "text": arg.get("text")}
        return {}

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)
        if self.visible_after_waits is not None and len(self.waits) >= self.visible_after_waits:
            self.metric_visible = True


class MetricRequiredWorkflow(TikTokAdsWorkflow):
    def __init__(self):
        super().__init__({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
        self.read_ads_called = False
        self.preset_ensure_calls = []

    def _assert_allowed_page(self, page, target_url):
        return None

    def _click_tab(self, page, text):
        return None

    def _ensure_column_preset(self, page, preset_name="中视频预设选项", round_id=None):
        self.preset_ensure_calls.append((preset_name, round_id))
        if page.restore_metric_on_preset:
            page.metric_visible = True

    def _read_ads(self, page):
        self.read_ads_called = True
        return []


def test_handle_ads_reapplies_column_preset_when_metric_was_reset():
    workflow = MetricRequiredWorkflow()
    page = FakeRequiredMetricPage(metric_visible=False, restore_metric_on_preset=True)
    state = PollingRoundState(round_id=4)
    campaign = CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0, campaign_id="c1")
    adgroup = AdGroupRow(name="adgroup-a", status="投放中", switch_on=True, row_index=0, adgroup_id="g1")

    workflow._handle_ads(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign",
        state,
        campaign,
        adgroup,
        dry_run=True,
    )

    assert workflow.preset_ensure_calls == [("中视频预设选项", 4)]
    assert workflow.read_ads_called is True
    metric_checks = [arg for arg in page.evaluate_args if arg.get("action") == "page_contains_text"]
    assert metric_checks == [
        {"action": "page_contains_text", "text": "11000粉成本"},
        {"action": "page_contains_text", "text": "11000粉成本"},
    ]


def test_handle_ads_waits_for_metric_column_after_applying_preset():
    workflow = MetricRequiredWorkflow()
    page = FakeRequiredMetricPage(metric_visible=False, visible_after_waits=2)
    state = PollingRoundState(round_id=4)
    campaign = CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0)
    adgroup = AdGroupRow(name="adgroup-a", status="投放中", switch_on=True, row_index=0)

    workflow._handle_ads(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign",
        state,
        campaign,
        adgroup,
        dry_run=True,
    )

    metric_checks = [arg for arg in page.evaluate_args if arg.get("action") == "page_contains_text"]
    assert len(metric_checks) == 3
    assert page.waits[:2] == [500, 500]


def test_handle_ads_pauses_when_11000_follower_cost_column_is_not_visible():
    workflow = MetricRequiredWorkflow()
    page = FakeRequiredMetricPage(metric_visible=False)
    state = PollingRoundState(round_id=4)
    campaign = CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0)
    adgroup = AdGroupRow(name="adgroup-a", status="投放中", switch_on=True, row_index=0)

    try:
        workflow._handle_ads(page, "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=True)
    except WorkflowPauseError as exc:
        assert "11000" in str(exc)
    else:
        raise AssertionError("WorkflowPauseError was not raised")

    assert workflow.read_ads_called is False
    assert workflow.preset_ensure_calls == [("中视频预设选项", 4)]
    metric_checks = [arg for arg in page.evaluate_args if arg.get("action") == "page_contains_text"]
    assert len(metric_checks) == 9
    assert page.waits[:8] == [500] * 8


class FullAdScanWorkflow(TikTokAdsWorkflow):
    def __init__(self, *, batches, total, scroll_results=None, next_page_results=None):
        super().__init__({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
        self.batches = list(batches)
        self.total = total
        self.scroll_results = list(scroll_results or [])
        self.next_page_results = list(next_page_results or [])
        self.read_calls = 0
        self.scroll_calls = 0
        self.next_page_calls = 0
        self.force_scroll_calls = 0
        self.rewind_calls = 0

    def _assert_allowed_page(self, page, target_url):
        return None

    def _click_tab(self, page, text):
        return None

    def _assert_required_ad_metric_column_visible(self, page, round_id):
        return None

    def _read_table_total(self, page, entity_name):
        assert entity_name == "广告"
        return self.total

    def _read_ads(self, page):
        index = min(self.read_calls, len(self.batches) - 1)
        self.read_calls += 1
        return self.batches[index]

    def _scroll_table_down(self, page, columns, round_id, level):
        assert level == "ad"
        self.scroll_calls += 1
        return self.scroll_results.pop(0) if self.scroll_results else False

    def _click_next_page(self, page, round_id, level):
        assert level == "ad"
        self.next_page_calls += 1
        return self.next_page_results.pop(0) if self.next_page_results else False

    def _force_table_wheel_down(self, page, round_id, level):
        assert level == "ad"
        self.force_scroll_calls += 1
        return False

    def _rewind_table_to_top(self, page, round_id, level):
        assert level == "ad"
        self.rewind_calls += 1
        return False


def _running_ad(name, ad_id):
    return AdRow(name, ad_id, "投放中", True, 1.0, 0, 50.0)


def test_handle_ads_scrolls_until_all_ads_are_processed():
    ad_a = _running_ad("广告A", "1001")
    ad_b = _running_ad("广告B", "1002")
    workflow = FullAdScanWorkflow(
        batches=[[ad_a], [ad_a, ad_b]],
        total=2,
        scroll_results=[True],
    )
    state = PollingRoundState(round_id=5)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=True)

    assert workflow.read_calls == 2
    assert workflow.scroll_calls == 1
    assert len(state.checked_ads) == 2
    assert [fields["ad_name"] for event, fields in workflow.logger.events if event == "ad_close_planned"] == ["广告A", "广告B"]
    assert (
        "ad_list_scan_finished",
        {
            "round_id": 5,
            "campaign_name": "campaign-a",
            "adgroup_name": "adgroup-a",
            "reason": "all_total_processed",
            "processed": 2,
            "total": 2,
        },
    ) in workflow.logger.events


def test_handle_ads_skips_ad_restored_from_checkpoint():
    ad = _running_ad("广告A", "1001")
    workflow = FullAdScanWorkflow(batches=[[ad]], total=1)
    state = PollingRoundState(round_id=8, checked_ads={"c1|g1|1001"})
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=True)

    assert not [event for event, _ in workflow.logger.events if event == "ad_close_planned"]
    skipped = [fields for event, fields in workflow.logger.events if event == "ad_skipped_from_checkpoint"]
    assert skipped == [{"round_id": 8, "campaign_name": "campaign-a", "adgroup_name": "adgroup-a", "ad_name": "广告A", "ad_id": "1001"}]


def test_handle_ads_recovers_close_started_ad_that_is_already_off():
    ad = AdRow("广告A", "1001", "投放中", False, 88.0, 0, 50.0)
    workflow = FullAdScanWorkflow(batches=[[ad]], total=1)
    state = PollingRoundState(
        round_id=9,
        ad_records={"c1|g1|1001": {"result": "close_started"}},
    )
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=False)

    assert "c1|g1|1001" in state.checked_ads
    assert "c1|g1|1001" in state.closed_ads
    assert state.ad_records["c1|g1|1001"]["result"] == "recovered_already_off"
    recovered = [fields for event, fields in workflow.logger.events if event == "ad_close_recovered_already_off"]
    assert recovered[0]["ad_id"] == "1001"


def test_handle_ads_never_reclicks_close_started_ad_with_unknown_switch():
    ad = AdRow("广告A", "1001", "投放中", None, 88.0, 0, 50.0)
    workflow = FullAdScanWorkflow(batches=[[ad]], total=1)
    state = PollingRoundState(
        round_id=10,
        ad_records={"c1|g1|1001": {"result": "close_started"}},
    )
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=False)

    assert state.ad_records["c1|g1|1001"]["result"] == "recovered_click_unverified"
    assert "c1|g1|1001" in state.checked_ads
    assert "c1|g1|1001" in state.closed_ads
    assert any(event == "ad_close_recovered_click_unverified" for event, _ in workflow.logger.events)


def test_handle_ads_uses_next_page_after_current_ad_rows_are_exhausted():
    ad_a = _running_ad("广告A", "1001")
    ad_b = _running_ad("广告B", "1002")
    workflow = FullAdScanWorkflow(
        batches=[[ad_a], [ad_b]],
        total=2,
        scroll_results=[False],
        next_page_results=[True],
    )
    state = PollingRoundState(round_id=6)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=True)

    assert workflow.read_calls == 2
    assert workflow.next_page_calls == 1
    assert len(state.checked_ads) == 2


def test_handle_ads_pauses_when_reported_total_cannot_be_fully_scanned():
    ad_a = _running_ad("广告A", "1001")
    workflow = FullAdScanWorkflow(batches=[[ad_a]], total=2)
    state = PollingRoundState(round_id=7)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")

    try:
        workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=True)
    except WorkflowPauseError as exc:
        assert "广告列表未完整处理" in str(exc)
    else:
        raise AssertionError("WorkflowPauseError was not raised")


def test_handle_ads_writes_skip_decision_detail(tmp_path):
    ad = AdRow("ad-a", "1001", tiktok_workflow.RUNNING_STATUS, True, 1.0, 0, 1.0)
    workflow = FullAdScanWorkflow(batches=[[ad]], total=1)
    workflow.logger.log_dir = tmp_path
    state = PollingRoundState(round_id=11)
    campaign = CampaignRow("campaign-a", tiktok_workflow.RUNNING_STATUS, True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", tiktok_workflow.RUNNING_STATUS, True, 0, "g1")

    workflow._handle_ads(object(), "https://ads.tiktok.com/i18n/manage/campaign", state, campaign, adgroup, dry_run=False)

    decision_files = list(tmp_path.glob("ad_decisions_*.jsonl"))
    assert len(decision_files) == 1
    decisions = [
        json.loads(line)
        for line in decision_files[0].read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert decisions == [
        {
            "round_id": 11,
            "decision": "skipped",
            "campaign_name": "campaign-a",
            "campaign_id": "c1",
            "adgroup_name": "adgroup-a",
            "adgroup_id": "g1",
            "ad_name": "ad-a",
            "ad_id": "1001",
            "cost_usd": 1.0,
            "follower_cost_per_11000": 1.0,
            "status": tiktok_workflow.RUNNING_STATUS,
            "switch_on": True,
            "reason": decisions[0]["reason"],
        }
    ]
    assert "11000" in decisions[0]["reason"]


class RecordingLogger:
    def __init__(self):
        self.events = []

    def event(self, name, **fields):
        self.events.append((name, fields))


class FakeAllowedSafetyState:
    def __init__(self):
        self.recorded_actions = []

    def check_action_allowed(self, rule_name, cooldown_seconds, max_actions_per_day):
        return type("Check", (), {"allowed": True, "reason": "allowed"})()

    def record_action(self, rule_name):
        self.recorded_actions.append(rule_name)


class CloseRecordWorkflow(TikTokAdsWorkflow):
    def _save_screenshot(self, page, round_id, phase):
        return f"{phase}.png"

    def _click_row_switch(self, page, ad_name):
        page.clicked_switches.append(ad_name)

    def _click_optional_confirm(self, page):
        page.confirm_clicked = True

    def _wait_for_table(self, page):
        page.waited = True

    def _confirm_ad_closed(self, page, ad_name):
        return True


class RetryCloseWorkflow(CloseRecordWorkflow):
    def __init__(self, *args, verification_results, **kwargs):
        super().__init__(*args, **kwargs)
        self.verification_results = list(verification_results)

    def _confirm_ad_closed(self, page, ad_name):
        return self.verification_results.pop(0)


class FakeClosePage:
    def __init__(self):
        self.clicked_switches = []
        self.confirm_clicked = False
        self.waited = False


class RecordingMouse:
    def __init__(self):
        self.clicks = []

    def click(self, x, y):
        self.clicks.append((x, y))


class FakeSwitchLocatorPage:
    def __init__(self, result):
        self.result = result
        self.mouse = RecordingMouse()

    def evaluate(self, script, args):
        return self.result


class FakeScrolledSwitchPage:
    def __init__(self):
        self.results = [
            {"found": True, "scrolled": True, "state": "on", "target": "switch"},
            {"found": True, "scrolled": False, "state": "on", "x": 178.0, "y": 420.0, "target": "switch"},
        ]
        self.mouse = RecordingMouse()
        self.waits = []

    def evaluate(self, script, args):
        return self.results.pop(0)

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


class FakeScrolledRowNamePage:
    def __init__(self):
        self.results = [
            {"found": True, "scrolled": True, "source": "name_column_text_mouse"},
            {
                "found": True,
                "scrolled": False,
                "source": "name_column_text_mouse",
                "target": "ks-link",
                "text": "campaign-a",
                "x": 340.0,
                "y": 420.0,
            },
        ]
        self.mouse = RecordingMouse()
        self.waits = []

    def evaluate(self, script, args):
        return self.results.pop(0)

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


class FakeConfirmPage:
    def __init__(self, result):
        self.result = result
        self.mouse = RecordingMouse()
        self.evaluate_args = []
        self.waits = []

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)

    def evaluate(self, script, args):
        self.evaluate_args.append(args)
        return self.result


class FakeUnknownSwitchPage:
    def __init__(self):
        self.waits = []

    def evaluate(self, script, args):
        return {"found": True, "state": "unknown", "evidence": {"tag": "ks-switch-1-1-1n"}}

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


def test_optional_confirm_scans_once_and_clicks_immediately():
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"confirm_texts": ["确认", "确定", "关闭", "暂停"]},
        },
        logger=RecordingLogger(),
        safety_state=None,
    )
    page = FakeConfirmPage({"found": True, "text": "确认", "x": 640.0, "y": 520.0})

    workflow._click_optional_confirm(page)

    assert page.evaluate_args == [{"texts": ["确认", "确定", "关闭", "暂停"]}]
    assert page.mouse.clicks == [(640.0, 520.0)]
    assert page.waits == [200]


def test_click_row_switch_uses_real_mouse_click_for_unknown_active_switch():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeSwitchLocatorPage(
        {"found": True, "state": "unknown", "x": 156.5, "y": 348.0, "target": "visual_toggle"}
    )

    workflow._click_row_switch(page, "广告A")

    assert page.mouse.clicks == [(156.5, 348.0)]
    assert logger.events[-1][0] == "ad_switch_clicked"


def test_click_row_switch_scrolls_offscreen_target_then_relocates_before_click():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeScrolledSwitchPage()

    workflow._click_row_switch(page, "广告A")

    assert page.waits == [200]
    assert page.mouse.clicks == [(178.0, 420.0)]
    assert any(event == "ad_switch_scrolled_into_view" for event, _ in logger.events)


def test_click_row_name_scrolls_offscreen_target_then_relocates_before_click():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeScrolledRowNamePage()

    workflow._click_row_name(page, "campaign-a", level="campaign")

    assert page.waits == [200]
    assert page.mouse.clicks == [(340.0, 420.0)]
    assert any(event == "row_name_scrolled_into_view" for event, _ in logger.events)
    assert "scrollIntoView" in tiktok_workflow._CLICK_ROW_NAME_SCRIPT


def test_switch_probe_inspects_custom_element_properties_and_shadow_dom():
    script = tiktok_workflow._CLICK_ROW_SWITCH_SCRIPT

    assert "typeof el.checked === 'boolean'" in script
    assert "el.shadowRoot" in script
    assert "switchEvidence" in script
    assert "scrollIntoView" in script


def test_click_row_switch_rejects_switch_that_is_already_off():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
    page = FakeSwitchLocatorPage(
        {"found": True, "state": "off", "x": 156.5, "y": 348.0, "target": "visual_toggle"}
    )

    try:
        workflow._click_row_switch(page, "广告A")
    except WorkflowPauseError as exc:
        assert "已经关闭" in str(exc)
    else:
        raise AssertionError("WorkflowPauseError was not raised")

    assert page.mouse.clicks == []


def test_confirm_ad_closed_returns_pending_instead_of_pausing_for_unknown_custom_switch():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeUnknownSwitchPage()

    result = workflow._confirm_ad_closed(page, "广告A")

    assert result == "pending"
    assert len(page.waits) == 23
    pending = next(fields for event, fields in logger.events if event == "ad_switch_close_pending_verification")
    assert pending["ad_name"] == "广告A"
    assert pending["state"] == "unknown"


def test_confirm_ad_closed_reports_still_on_separately_from_unknown():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeUnknownSwitchPage()
    page.evaluate = lambda script, args: {
        "found": True,
        "state": "on",
        "evidence": {"checked_property": True},
    }

    with pytest.raises(WorkflowPauseError, match="首次真实点击后等待 12 秒"):
        workflow._confirm_ad_closed(page, "广告A")


def test_close_ad_retries_once_when_switch_is_still_on(tmp_path):
    workflow = RetryCloseWorkflow(
        {"browser": {"timeout_seconds": 1}, "log_dir": str(tmp_path), "safety": {"max_actions_per_day": 20}},
        logger=RecordingLogger(),
        safety_state=FakeAllowedSafetyState(),
        verification_results=["still_on", "verified"],
    )
    page = FakeClosePage()
    state = PollingRoundState(round_id=11)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")
    ad = AdRow("ad-a", "1001", "投放中", True, 88.0, 0, 46.0)

    workflow._close_ad(page, state, campaign, adgroup, ad)

    assert page.clicked_switches == ["ad-a", "ad-a"]
    assert "c1|g1|1001" in state.closed_ads
    assert any(event == "ad_switch_close_retry" for event, _ in workflow.logger.events)


def test_close_ad_does_not_record_success_when_retry_remains_on(tmp_path):
    workflow = RetryCloseWorkflow(
        {"browser": {"timeout_seconds": 1}, "log_dir": str(tmp_path), "safety": {"max_actions_per_day": 20}},
        logger=RecordingLogger(),
        safety_state=FakeAllowedSafetyState(),
        verification_results=["still_on", "still_on"],
    )
    page = FakeClosePage()
    state = PollingRoundState(round_id=12)
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")
    ad = AdRow("ad-a", "1001", "投放中", True, 88.0, 0, 46.0)

    with pytest.raises(WorkflowPauseError, match="仍为开启状态"):
        workflow._close_ad(page, state, campaign, adgroup, ad)

    assert page.clicked_switches == ["ad-a", "ad-a"]
    assert state.closed_ads == set()
    assert state.checked_ads == set()
    assert state.ad_records["c1|g1|1001"]["result"] == "close_started"


def test_close_ad_records_real_close_time_and_ad_name(tmp_path):
    logger = RecordingLogger()
    safety_state = FakeAllowedSafetyState()
    workflow = CloseRecordWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "log_dir": str(tmp_path),
            "safety": {"max_actions_per_day": 20},
        },
        logger=logger,
        safety_state=safety_state,
    )
    page = FakeClosePage()
    state = PollingRoundState(round_id=6)
    campaign = CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0, campaign_id="c1")
    adgroup = AdGroupRow(name="adgroup-a", status="投放中", switch_on=True, row_index=0, adgroup_id="g1")
    ad = AdRow(
        name="ad-a",
        ad_id="1001",
        status="投放中",
        switch_on=True,
        cost_usd=88.0,
        row_index=0,
        follower_cost_per_11000=46.0,
    )

    workflow._close_ad(page, state, campaign, adgroup, ad)

    record_files = list(tmp_path.glob("closed_ads_*.jsonl"))
    assert len(record_files) == 1
    record = json.loads(record_files[0].read_text(encoding="utf-8").strip())
    assert record == {
        "closed_at": record["closed_at"],
        "action": "关闭广告",
        "result": "closed",
        "round_id": 6,
        "campaign_name": "campaign-a",
        "campaign_id": "c1",
        "adgroup_name": "adgroup-a",
        "adgroup_id": "g1",
        "ad_name": "ad-a",
        "ad_id": "1001",
        "cost_usd": 88.0,
        "follower_cost_per_11000": 46.0,
        "threshold_usd": 45.0,
        "status_before": "投放中",
        "switch_before": True,
        "before_screenshot": "ad_close_before.png",
        "after_screenshot": "ad_close_after.png",
        "message": "已真实关闭广告：campaign-a / adgroup-a / ad-a；11000粉成本 46.00，阈值 45.00，消耗 88.00 USD",
    }
    assert "T" in record["closed_at"]
    closed_event = next(fields for event, fields in logger.events if event == "ad_closed")
    assert closed_event == record


def test_write_close_summary_files_overwrites_summary_and_detail(tmp_path):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {"browser": {"timeout_seconds": 1}, "log_dir": str(tmp_path)},
        logger=logger,
        safety_state=None,
    )
    state = PollingRoundState(round_id=31)
    state.ad_records = {
        "c1|g1|1001": {
            "result": "closed",
            "round_id": 30,
            "campaign_name": "campaign-a",
            "campaign_id": "c1",
            "adgroup_name": "adgroup-a",
            "adgroup_id": "g1",
            "ad_name": "ad-a",
            "ad_id": "1001",
            "follower_cost_per_11000": 46.5,
            "message": "high follower cost",
            "closed_at": "2026-07-16T16:35:48",
        },
        "c1|g1|1002": {
            "result": "closed",
            "round_id": 31,
            "campaign_name": "campaign-a",
            "campaign_id": "c1",
            "adgroup_name": "adgroup-a",
            "adgroup_id": "g1",
            "ad_name": "ad-b",
            "ad_id": "1002",
            "follower_cost_per_11000": 51.2,
            "message": "higher follower cost",
            "closed_at": "2026-07-16T16:36:10",
        },
        "c1|g2|1003": {
            "result": "closed_pending_verification",
            "round_id": 31,
            "campaign_name": "campaign-a",
            "adgroup_name": "adgroup-b",
            "ad_name": "ad-c",
            "ad_id": "1003",
            "follower_cost_per_11000": 99.0,
            "closed_at": "2026-07-16T16:37:10",
        },
    }

    workflow._write_close_summary_files(state)

    summary_rows = list(csv.DictReader((tmp_path / "close_summary.csv").open(encoding="utf-8-sig")))
    detail_rows = list(csv.DictReader((tmp_path / "close_summary_detail.csv").open(encoding="utf-8-sig")))
    assert summary_rows == [
        {
            "推广系列": "campaign-a",
            "广告组": "adgroup-a",
            "关闭广告数": "2",
            "关闭广告名称": "ad-a; ad-b",
            "广告ID": "1001; 1002",
            "最高11000粉成本": "51.20",
            "最近关闭时间": "2026-07-16T16:36:10",
            "最后轮次": "31",
        }
    ]
    assert detail_rows == [
        {
            "推广系列": "campaign-a",
            "广告组": "adgroup-a",
            "广告名称": "ad-a",
            "广告ID": "1001",
            "11000粉成本": "46.50",
            "关闭原因": "high follower cost",
            "关闭时间": "2026-07-16T16:35:48",
            "轮次": "30",
        },
        {
            "推广系列": "campaign-a",
            "广告组": "adgroup-a",
            "广告名称": "ad-b",
            "广告ID": "1002",
            "11000粉成本": "51.20",
            "关闭原因": "higher follower cost",
            "关闭时间": "2026-07-16T16:36:10",
            "轮次": "31",
        },
    ]
    assert ("close_summary_written", {"summary_path": str(tmp_path / "close_summary.csv"), "detail_path": str(tmp_path / "close_summary_detail.csv"), "groups": 1, "ads": 2}) in logger.events


def test_write_close_summary_files_does_not_pause_when_summary_file_is_locked(tmp_path, monkeypatch):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {"browser": {"timeout_seconds": 1}, "log_dir": str(tmp_path)},
        logger=logger,
        safety_state=None,
    )
    state = PollingRoundState(round_id=31)

    def locked_csv(path, fieldnames, rows):
        raise PermissionError("file is open")

    monkeypatch.setattr(tiktok_workflow, "_write_csv", locked_csv)

    workflow._write_close_summary_files(state)

    failures = [fields for event, fields in logger.events if event == "close_summary_write_failed"]
    assert failures == [
        {
            "summary_path": str(tmp_path / "close_summary.csv"),
            "detail_path": str(tmp_path / "close_summary_detail.csv"),
            "error": "file is open",
        }
    ]


def test_close_ad_persists_confirmed_close_to_checkpoint(tmp_path):
    logger = RecordingLogger()
    safety_state = FakeAllowedSafetyState()
    store = RoundCheckpointStore(tmp_path / "round_checkpoint.json")
    started = store.start_or_resume(
        CheckpointContext("https://ads.tiktok.com/i18n/manage/campaign", False, 45, False)
    )
    state = PollingRoundState.from_checkpoint(started.state, store)
    workflow = CloseRecordWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "log_dir": str(tmp_path),
            "safety": {"max_actions_per_day": 20},
        },
        logger=logger,
        safety_state=safety_state,
    )
    page = FakeClosePage()
    campaign = CampaignRow("campaign-a", "投放中", True, 0, "c1")
    adgroup = AdGroupRow("adgroup-a", "投放中", True, 0, "g1")
    ad = AdRow("ad-a", "1001", "投放中", True, 88.0, 0, 46.0)

    workflow._close_ad(page, state, campaign, adgroup, ad)
    resumed = RoundCheckpointStore(tmp_path / "round_checkpoint.json").start_or_resume(started.state.context)

    assert resumed.state.checked_ads == {"c1|g1|1001"}
    assert resumed.state.closed_ads == {"c1|g1|1001"}
    assert resumed.state.ad_records["c1|g1|1001"]["result"] == "closed"


class ActiveCampaignStatusFilterWorkflow(TikTokAdsWorkflow):
    def _campaign_status_filter_already_active(self, page):
        return {"active": True, "source": "url_filter", "visible_statuses": ["running"]}


class VisibleRunningCampaignRowsWorkflow(TikTokAdsWorkflow):
    def _read_campaigns(self, page):
        return [
            CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0),
            CampaignRow(name="campaign-b", status="投放中", switch_on=True, row_index=1),
        ]


class FakeCampaignStatusPage:
    url = "https://ads.tiktok.com/i18n/manage/campaign"

    def evaluate(self, script, arg):
        return {"active": False}


class FakeMouse:
    def __init__(self):
        self.moves = []
        self.clicks = []

    def move(self, x, y):
        self.moves.append((x, y))

    def click(self, x, y):
        self.clicks.append((x, y))


class FakeColumnPresetPage:
    def __init__(self, *, current_preset="默认项", option_found=True, trigger_found_after=1):
        self.url = "https://ads.tiktok.com/i18n/manage/campaign"
        self.current_preset = current_preset
        self.option_found = option_found
        self.trigger_found_after = trigger_found_after
        self.trigger_attempts = 0
        self.evaluate_args = []
        self.mouse = FakeMouse()
        self.waits = []

    def evaluate(self, script, arg):
        self.evaluate_args.append(arg)
        action = (arg or {}).get("action")
        if action == "find_column_preset_trigger":
            self.trigger_attempts += 1
            if self.trigger_attempts < self.trigger_found_after:
                return {"found": False, "text": "自定义列"}
            return {
                "found": True,
                "target": "custom-column-button",
                "text": f"自定义列 {self.current_preset}",
                "current_preset": self.current_preset,
                "x": 120,
                "y": 40,
            }
        if action == "find_column_preset_option":
            if not self.option_found:
                return {"found": False, "text": arg.get("presetName")}
            return {
                "found": True,
                "target": "column-preset-option",
                "text": arg.get("presetName"),
                "x": 160,
                "y": 260,
            }
        return {}

    def wait_for_load_state(self, state, timeout):
        return None

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


def test_column_preset_noops_when_zhongshipin_preset_already_active():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeColumnPresetPage(current_preset="中视频预设选项")

    workflow._ensure_column_preset(page, "中视频预设选项", round_id=3)

    assert page.mouse.clicks == []
    assert [arg.get("action") for arg in page.evaluate_args] == ["find_column_preset_trigger"]
    assert (
        "column_preset_already_active",
        {
            "round_id": 3,
            "preset_name": "中视频预设选项",
            "source": "custom-column-button",
            "current_preset": "中视频预设选项",
        },
    ) in logger.events


def test_column_preset_clicks_custom_column_and_selects_zhongshipin_preset():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeColumnPresetPage(current_preset="默认项")

    workflow._ensure_column_preset(page, "中视频预设选项", round_id=5)

    assert page.mouse.clicks == [(120.0, 40.0), (160.0, 260.0)]
    assert [arg.get("action") for arg in page.evaluate_args] == [
        "find_column_preset_trigger",
        "find_column_preset_option",
    ]
    assert ("column_preset_planned", {"round_id": 5, "preset_name": "中视频预设选项"}) in logger.events
    assert (
        "column_preset_applied",
        {
            "round_id": 5,
            "preset_name": "中视频预设选项",
            "trigger": "custom-column-button",
            "option": "column-preset-option",
        },
    ) in logger.events


def test_column_preset_retries_until_toolbar_is_rendered():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeColumnPresetPage(current_preset="默认项", trigger_found_after=3)

    workflow._ensure_column_preset(page, "中视频预设选项", round_id=7)

    assert page.trigger_attempts == 3
    assert page.mouse.clicks == [(120.0, 40.0), (160.0, 260.0)]
    assert [arg.get("action") for arg in page.evaluate_args] == [
        "find_column_preset_trigger",
        "find_column_preset_trigger",
        "find_column_preset_trigger",
        "find_column_preset_option",
    ]


def test_column_preset_pauses_when_zhongshipin_option_is_missing():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
    page = FakeColumnPresetPage(current_preset="默认项", option_found=False)

    try:
        workflow._ensure_column_preset(page, "中视频预设选项", round_id=6)
    except WorkflowPauseError as exc:
        assert "找不到自定义列预设选项: 中视频预设选项" in str(exc)
    else:
        raise AssertionError("WorkflowPauseError was not raised")


def test_campaign_status_filter_url_preserves_existing_query_params():
    url = (
        "https://ads.tiktok.com/i18n/manage/campaign?"
        "aadvid=9000000000000000002&navigate_from=campaignList&st=2026-07-07&et=2026-07-13"
    )

    filtered = _campaign_status_filter_url(url)

    assert "aadvid=9000000000000000002" in filtered
    assert "st=2026-07-07" in filtered
    assert "et=2026-07-13" in filtered
    assert "campaign_status=delivery_ok" in filtered


def test_campaign_status_filter_url_rejects_adgroup_page():
    url = "https://ads.tiktok.com/i18n/manage/adgroup?st=2026-07-07&et=2026-07-13"

    assert _campaign_status_filter_url(url) == ""


class UrlOnlyCampaignStatusWorkflow(TikTokAdsWorkflow):
    def _read_campaigns(self, page):
        return []


class FakeUrlOnlyCampaignStatusPage:
    url = "https://ads.tiktok.com/i18n/manage/campaign?campaign_status=delivery_ok&st=2026-07-07&et=2026-07-13"

    def evaluate(self, script, arg):
        return {"active": False}


class StructuredUrlCampaignStatusWorkflow(TikTokAdsWorkflow):
    def _read_campaigns(self, page):
        return [
            CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0),
            CampaignRow(name="campaign-b", status="投放中", switch_on=True, row_index=1),
        ]


class FakeStructuredUrlCampaignStatusPage:
    url = (
        "https://ads.tiktok.com/i18n/manage/campaign?"
        "filters%5B0%5D%5Bfield%5D=campaign_status&"
        "filters%5B0%5D%5Bfilter_type%5D=0&"
        "filters%5B0%5D%5Bin_field_values%5D%5B0%5D=delivery_ok"
    )

    def evaluate(self, script, arg):
        return {"active": False}


def test_campaign_status_filter_url_parameter_alone_is_not_sop_active_filter():
    workflow = UrlOnlyCampaignStatusWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)

    result = workflow._campaign_status_filter_already_active(FakeUrlOnlyCampaignStatusPage())

    assert result == {"active": False, "source": "not_active", "visible_statuses": []}


def test_campaign_status_filter_recognizes_structured_tiktok_filter_after_apply():
    workflow = StructuredUrlCampaignStatusWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)

    result = workflow._campaign_status_filter_already_active(FakeStructuredUrlCampaignStatusPage())

    assert result == {
        "active": True,
        "source": "structured_url_filter",
        "visible_statuses": ["投放中", "投放中"],
    }


def test_campaign_status_filter_visible_running_rows_do_not_replace_sop_filter():
    workflow = VisibleRunningCampaignRowsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)

    result = workflow._campaign_status_filter_already_active(FakeCampaignStatusPage())

    assert result == {
        "active": False,
        "source": "not_active",
        "visible_statuses": ["投放中", "投放中"],
    }


def test_campaign_status_filter_missing_option_continues_when_filter_already_active():
    logger = RecordingLogger()
    workflow = ActiveCampaignStatusFilterWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)

    assert workflow._campaign_status_filter_can_continue_after_missing_option(object(), round_id=9) is True
    assert (
        "campaign_status_filter_option_missing_but_active",
        {"round_id": 9, "status": "投放中", "source": "url_filter", "visible_statuses": ["running"]},
    ) in logger.events


class FakeStatusFilterMouse:
    def __init__(self, page):
        self.page = page
        self.moves = []
        self.clicks = []

    def move(self, x, y):
        self.moves.append((x, y))

    def click(self, x, y):
        self.clicks.append((x, y))
        if abs(x - 726) <= 5 and abs(y - 342) <= 5:
            self.page.filter_panel_opened = True
        if abs(x - 704) <= 5 and abs(y - 520) <= 5:
            self.page.running_checked = True
        if abs(x - 800) <= 5 and abs(y - 620) <= 5:
            self.page.filter_applied = True


class FakeStatusFilterMenuPage:
    url = "https://ads.tiktok.com/i18n/manage/campaign"

    def __init__(self):
        self.mouse = FakeStatusFilterMouse(self)
        self.waits = []
        self.menu_args = []
        self.filter_panel_opened = False
        self.running_checked = False
        self.filter_applied = False

    def evaluate(self, script, arg):
        if arg.get("columnText") == "状态" and "attempt" not in arg:
            return {"active": False}
        if arg.get("columnText") == "状态":
            return {"found": True, "target": "status-header", "x": 686, "y": 307}
        if arg.get("text") == "筛选":
            self.menu_args.append(arg)
            if arg.get("minY", 0) > 307:
                return {"found": True, "target": "dropdown-filter-item", "text": "筛选", "x": 726, "y": 342}
            return {"found": True, "target": "header-hover-filter", "text": "筛选", "x": 684, "y": 307}
        if arg.get("optionText") == "全部":
            return {"found": False}
        if arg.get("optionText") in {"待投放", "未投放", "已暂停", "已删除"}:
            return {"found": False}
        if arg.get("optionText") == "投放中":
            if not self.filter_panel_opened:
                return {"found": False, "optionText": "投放中", "reason": "filter_panel_not_opened"}
            if "应用" in script:
                return {"found": True, "target": "apply-button", "text": "应用", "x": 800, "y": 620}
            return {"found": True, "target": "running-checkbox", "text": "投放中", "checked": self.running_checked, "x": 704, "y": 520}
        return {}

    def wait_for_load_state(self, state, timeout):
        return None

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


class StatusFilterWorkflow(TikTokAdsWorkflow):
    def _read_campaigns(self, page):
        return [CampaignRow(name="campaign-a", status="投放中", switch_on=True, row_index=0)]


def test_campaign_status_filter_clicks_dropdown_filter_item_below_header():
    logger = RecordingLogger()
    workflow = StatusFilterWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeStatusFilterMenuPage()

    workflow._apply_campaign_status_filter(page, round_id=8)

    assert page.menu_args[0]["minY"] > 307
    assert (726.0, 342.0) in page.mouse.clicks
    assert page.filter_applied is True


class FakeTextLocator:
    def __init__(self, page, text):
        self.page = page
        self.text = text

    @property
    def first(self):
        return self

    def wait_for(self, *, state, timeout):
        if self.text not in self.page.visible_texts:
            raise TimeoutError(self.text)

    def click(self, *, timeout):
        self.page.clicked_texts.append(self.text)
        if self.text in {"按降序排序", "按降序排列", "降序排序"}:
            self.page.sort_rows_descending()


class FakeKeyboard:
    def __init__(self):
        self.presses = []

    def press(self, key):
        self.presses.append(key)


class FakeSortPage:
    def __init__(
        self,
        *,
        semantic_desc_results=None,
        visible_texts=(),
        sort_options=None,
        open_menu_results=None,
        fail_actions_once=(),
        explicit_empty_state=False,
    ):
        self.actions = []
        self.scroll_column_args = []
        self.open_menu_args = []
        self.sort_options_args = []
        self.sort_direction_args = []
        self.cost_menu_text_args = []
        self.semantic_desc_results = list(semantic_desc_results or [True])
        self.visible_texts = set(visible_texts)
        self.sort_options = list(sort_options or ["按升序排序", "按降序排序"])
        self.open_menu_results = list(open_menu_results if open_menu_results is not None else [True, True])
        self.fail_actions_once = set(fail_actions_once)
        self.failed_actions = set()
        self.explicit_empty_state = explicit_empty_state
        self.clicked_texts = []
        self.screenshots = []
        self.keyboard = FakeKeyboard()
        self.column_scrolled = False
        self.rows = [
            self._row("广告A", "1001", 10),
            self._row("广告B", "1002", 80),
            self._row("广告C", "1003", 30),
        ]

    @staticmethod
    def _row(name, ad_id, cost):
        return {
            "row_index": 0,
            "text": f"{name} 投放中 {ad_id} {cost:.2f} USD",
            "lines": [name, "投放中", ad_id, f"{cost:.2f} USD"],
            "columns": {
                "名称": name,
                "状态": "投放中",
                "广告 ID": ad_id,
                "消耗": f"{cost:.2f} USD",
            },
            "switch_on": True,
        }

    def evaluate(self, script, arg=None):
        action = (arg or {}).get("action")
        if action:
            self.actions.append(action)
        if action in self.fail_actions_once and action not in self.failed_actions:
            self.failed_actions.add(action)
            raise RuntimeError(f"{action} failed")
        if action == "scroll_column_into_view":
            self.scroll_column_args.append(arg)
            self.column_scrolled = True
            return {"scrolled": True, "source": "column_id"}
        if action == "open_column_menu":
            self.open_menu_args.append(arg)
            clicked = self.open_menu_results.pop(0) if self.open_menu_results else False
            return {"clicked": clicked and self.column_scrolled, "source": "title_slot"}
        if action == "visible_sort_options":
            self.sort_options_args.append(arg)
            return self.sort_options
        if action == "click_sort_direction":
            self.sort_direction_args.append(arg)
            descending_available = any("降序" in option for option in self.sort_options)
            clicked = (self.semantic_desc_results.pop(0) if self.semantic_desc_results else False) and descending_available
            if clicked:
                self.sort_rows_descending()
            return {
                "clicked": clicked,
                "text": "按降序排序" if clicked else "",
                "source": "semantic_slot",
            }
        if action == "click_cost_menu_text":
            self.cost_menu_text_args.append(arg)
            text = arg.get("text")
            clicked = text in self.visible_texts
            if clicked:
                self.clicked_texts.append(text)
                self.sort_rows_descending()
            return {"clicked": clicked, "text": text if clicked else "", "source": "cost_menu_text"}
        if action == "ad_table_empty_state":
            return self.explicit_empty_state
        if arg and "columns" in arg:
            return self.rows
        return False

    def get_by_text(self, text, exact=True):
        return FakeTextLocator(self, text)

    def wait_for_load_state(self, state, timeout):
        return None

    def wait_for_timeout(self, timeout):
        return None

    def screenshot(self, *, path, full_page):
        self.screenshots.append(path)

    def sort_rows_descending(self):
        self.rows.sort(key=lambda row: parse_money_usd(row["columns"]["消耗"]), reverse=True)


def test_sort_cost_desc_uses_cost_column_and_semantic_descending_option(tmp_path):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=logger,
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage()

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert page.scroll_column_args == [
        {
            "action": "scroll_column_into_view",
            "columnId": "stat_cost",
            "titleSlot": "title-stat_cost",
        }
    ]
    assert page.open_menu_args == [
        {
            "action": "open_column_menu",
            "columnId": "stat_cost",
            "titleSlot": "title-stat_cost",
        }
    ]
    assert page.sort_options_args == [
        {
            "action": "visible_sort_options",
            "columnId": "stat_cost",
            "titleSlot": "title-stat_cost",
        }
    ]
    assert page.sort_direction_args == [
        {
            "action": "click_sort_direction",
            "columnId": "stat_cost",
            "titleSlot": "title-stat_cost",
            "direction": "desc",
        }
    ]
    assert [parse_money_usd(row["columns"]["消耗"]) for row in page.rows] == [80, 30, 10]
    assert [name for name, _ in logger.events] == [
        "cost_sort_desc_planned",
        "cost_sort_menu_opened",
        "cost_sort_desc_clicked",
        "cost_sort_verified",
    ]


def test_sort_cost_desc_scrolls_cost_column_before_opening_menu(tmp_path):
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=RecordingLogger(),
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage()

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert page.actions[:2] == ["scroll_column_into_view", "open_column_menu"]


def test_sort_cost_desc_falls_back_to_supported_menu_texts(tmp_path):
    for option_text in ("按降序排序", "按降序排列", "降序排序"):
        logger = RecordingLogger()
        workflow = TikTokAdsWorkflow(
            {
                "browser": {"timeout_seconds": 1},
                "tiktok_ads": {"navigate_in_dry_run": True},
            },
            logger=logger,
            safety_state=None,
            screenshot_dir=tmp_path,
        )
        page = FakeSortPage(semantic_desc_results=[False], visible_texts={option_text})

        workflow._sort_cost_desc(page, dry_run=True, round_id=1)

        assert page.clicked_texts == [option_text]
        if page.cost_menu_text_args:
            assert page.cost_menu_text_args[0]["titleSlot"] == "title-stat_cost"
        assert [parse_money_usd(row["columns"]["消耗"]) for row in page.rows] == [80, 30, 10]


def test_sort_cost_desc_reopens_menu_after_first_option_lookup_failure(tmp_path):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=logger,
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage(semantic_desc_results=[False, True])

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert len(page.open_menu_args) == 2
    assert page.keyboard.presses == ["Escape"]
    assert [name for name, _ in logger.events].count("cost_sort_attempt_failed") == 1
    assert [parse_money_usd(row["columns"]["消耗"]) for row in page.rows] == [80, 30, 10]


def test_sort_cost_desc_accepts_existing_descending_state(tmp_path):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=logger,
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage(sort_options=["按升序排序"])
    page.sort_rows_descending()

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert page.sort_direction_args == []
    assert page.keyboard.presses == ["Escape"]
    verified_event = next(fields for name, fields in logger.events if name == "cost_sort_verified")
    assert verified_event["already_descending"] is True


def test_visible_cost_verification_rejects_unexplained_empty_rows():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
    page = FakeSortPage(explicit_empty_state=False)
    page.rows = []

    assert workflow._visible_costs_are_descending(page) == (False, [])

    page.explicit_empty_state = True
    assert workflow._visible_costs_are_descending(page) == (True, [])


class FakeNavigationPage:
    def __init__(self):
        self.url = "https://ads.tiktok.com/i18n/manage/campaign"
        self.visible_texts = {"广告组", "推广系列", "测试推广系列"}
        self.clicked_texts = []
        self.goto_calls = []

    def get_by_text(self, text, exact=True):
        return FakeTextLocator(self, text)

    def wait_for_load_state(self, state, timeout):
        return None

    def wait_for_timeout(self, timeout):
        return None

    def goto(self, *args, **kwargs):
        self.goto_calls.append((args, kwargs))
        if args:
            self.url = args[0]


def test_return_to_adgroup_list_uses_light_tab_switch_without_campaign_reset():
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=RecordingLogger(), safety_state=None)
    page = FakeNavigationPage()

    workflow._return_to_adgroup_list(page)

    assert page.clicked_texts == ["广告组"]
    assert page.goto_calls == []


class ReturnCampaignWorkflow(TikTokAdsWorkflow):
    def _apply_campaign_status_filter(self, page, round_id=None):
        self.logger.event("campaign_status_filter_stubbed", round_id=round_id)


def test_return_to_campaign_list_prefers_light_tab_switch_without_goto():
    logger = RecordingLogger()
    workflow = ReturnCampaignWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeNavigationPage()

    workflow._return_to_campaign_list(page, "https://ads.tiktok.com/i18n/manage/campaign")

    assert page.clicked_texts == ["推广系列"]
    assert page.goto_calls == []
    assert ("campaign_status_filter_stubbed", {"round_id": workflow.round_id}) in logger.events


class FakeAdgroupNavigationPage(FakeNavigationPage):
    def __init__(self):
        super().__init__()
        self.url = "https://ads.tiktok.com/i18n/manage/adgroup?st=2026-07-07&et=2026-07-13"


class FakeFilteredAdgroupNavigationPage(FakeNavigationPage):
    def __init__(self):
        super().__init__()
        self.url = (
            "https://ads.tiktok.com/i18n/manage/adgroup?"
            "aadvid=9000000000000000002&ctid=9000000000000000003&st=2026-07-07&et=2026-07-13&"
            "filters%5B0%5D%5Bfield%5D=campaign_status&"
            "filters%5B0%5D%5Bfilter_type%5D=0&"
            "filters%5B0%5D%5Bin_field_values%5D%5B0%5D=delivery_ok"
        )


def test_return_to_campaign_list_falls_back_when_tab_switch_stays_on_adgroup_page():
    logger = RecordingLogger()
    workflow = ReturnCampaignWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeAdgroupNavigationPage()
    target_url = "https://ads.tiktok.com/i18n/manage/campaign?st=2026-07-07&et=2026-07-13"

    workflow._return_to_campaign_list(page, target_url)

    assert page.clicked_texts == ["推广系列", "推广系列"]
    assert page.goto_calls == [((target_url,), {"wait_until": "domcontentloaded", "timeout": 1000})]
    assert page.url == target_url


def test_return_to_campaign_list_preserves_structured_status_filter_on_fallback():
    logger = RecordingLogger()
    workflow = ReturnCampaignWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeFilteredAdgroupNavigationPage()
    target_url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000002&st=2026-07-07&et=2026-07-13"

    workflow._return_to_campaign_list(page, target_url)

    fallback_url = page.goto_calls[0][0][0]
    assert "/i18n/manage/campaign?" in fallback_url
    assert "filters%5B0%5D%5Bfield%5D=campaign_status" in fallback_url
    assert "filters%5B0%5D%5Bin_field_values%5D%5B0%5D=delivery_ok" in fallback_url
    assert "ctid=" not in fallback_url


class FakeScrollPage:
    def __init__(self):
        self.keyboard = FakeKeyboard()
        self.mouse = None
        self.waits = []

    def evaluate(self, script, arg=None):
        if (arg or {}).get("action") == "scroll_table_down":
            return {"moved": True, "before": 0, "after": 420, "max_scroll": 1200, "source": "deep"}
        if (arg or {}).get("action") == "scroll_table_up":
            return {"moved": True, "before": 420, "after": 0, "max_scroll": 1200, "source": "deep"}
        if (arg or {}).get("action") == "move_table_to_bottom":
            return {"moved": True, "before": 0, "after": 1200, "max_scroll": 1200, "source": "deep"}
        return {}

    def wait_for_load_state(self, state, timeout):
        return None

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


class FakeRecoveryPage:
    def __init__(self):
        self.viewport_size = {"width": 960, "height": 720}
        self.viewport_updates = []
        self.keyboard = FakeKeyboard()
        self.mouse = FakeMouse()
        self.waits = []

    def set_viewport_size(self, size):
        self.viewport_updates.append(size)
        self.viewport_size = dict(size)

    def evaluate(self, script, arg=None):
        if (arg or {}).get("action") == "recover_incomplete_table_scan":
            return {
                "attempted": True,
                "moved": False,
                "candidate_count": 1,
                "actions": [{"source": "DIV", "before": 193, "after": 193, "max_scroll": 193}],
                "points": [],
            }
        return {}

    def wait_for_timeout(self, timeout):
        self.waits.append(timeout)


def test_recovery_scan_expands_small_viewport_before_retrying_virtual_table():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeRecoveryPage()

    assert workflow._recover_incomplete_table_scan(page, ["名称", "状态"], 7, "adgroup", 6, 9) is True

    assert page.viewport_updates == [{"width": 1600, "height": 1400}]
    events = dict(logger.events)
    assert events["adgroup_recovery_viewport_expanded"] == {
        "round_id": 7,
        "before_width": 960,
        "before_height": 720,
        "after_width": 1600,
        "after_height": 1400,
    }


def test_scroll_table_down_logs_successful_table_scroll():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeScrollPage()

    assert workflow._scroll_table_down(page, ["名称", "状态"], 7, "campaign") is True

    event_name, fields = logger.events[-1]
    assert event_name == "campaign_list_scrolled"
    assert fields["round_id"] == 7
    assert fields["before"] == 0
    assert fields["after"] == 420
    assert fields["max_scroll"] == 1200
    assert fields["source"] == "deep"


def test_scroll_table_up_logs_successful_campaign_scroll():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeScrollPage()

    assert workflow._scroll_table_up(page, ["鍚嶇О", "鐘舵€?"], 7, "campaign") is True

    event_name, fields = logger.events[-1]
    assert event_name == "campaign_list_scrolled_up"
    assert fields["round_id"] == 7
    assert fields["before"] == 420
    assert fields["after"] == 0
    assert fields["max_scroll"] == 1200
    assert fields["source"] == "deep"


def test_move_campaign_list_to_last_result_logs_bottom_position():
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow({"browser": {"timeout_seconds": 1}}, logger=logger, safety_state=None)
    page = FakeScrollPage()

    assert workflow._move_campaign_list_to_last_result(page, 7) is True

    event_name, fields = logger.events[-1]
    assert event_name == "campaign_list_moved_to_last_result"
    assert fields["round_id"] == 7
    assert fields["before"] == 0
    assert fields["after"] == 1200
    assert fields["max_scroll"] == 1200
    assert fields["source"] == "deep"


def test_sort_cost_desc_retries_operational_exception_without_unscoped_escape(tmp_path):
    logger = RecordingLogger()
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=logger,
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage(fail_actions_once={"open_column_menu"})

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert page.keyboard.presses == []
    failed = [fields for name, fields in logger.events if name == "cost_sort_attempt_failed"]
    assert len(failed) == 1
    assert failed[0]["stage"] == "open_menu"
    assert "open_column_menu failed" in failed[0]["error"]


def test_sort_cost_desc_does_not_press_escape_when_menu_never_opened(tmp_path):
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "tiktok_ads": {"navigate_in_dry_run": True},
        },
        logger=RecordingLogger(),
        safety_state=None,
        screenshot_dir=tmp_path,
    )
    page = FakeSortPage(open_menu_results=[False, True])

    workflow._sort_cost_desc(page, dry_run=True, round_id=1)

    assert page.keyboard.presses == []


def test_copy_original_uses_saved_filter_then_sorts_adgroups_and_closes_by_threshold(tmp_path):
    class CopyOriginalFilteredWorkflow(TikTokAdsWorkflow):
        def __init__(self):
            super().__init__(
                {
                    "browser": {"timeout_seconds": 1},
                    "log_dir": str(tmp_path),
                    "tiktok_ads": {
                        "bulk_close_campaign_filter": "batch-a",
                        "follower_cost_close_threshold": 45,
                        "enable_adgroup_copy_publish": False,
                    },
                },
                logger=RecordingLogger(),
                safety_state=None,
            )
            self.calls = []

        def _assert_allowed_page(self, page, target_url):
            self.calls.append(("assert_allowed", target_url))

        def _wait_for_table(self, page):
            self.calls.append(("wait_table",))

        def _ensure_column_preset(self, page, preset_name="preset", round_id=None):
            self.calls.append(("preset", round_id))

        def _click_tab(self, page, text):
            self.calls.append(("tab", text))

        def _apply_bulk_campaign_filter(self, page, keyword, round_id):
            self.calls.append(("bulk_filter", keyword, round_id))
            return True

        def _read_table_total(self, page, label):
            return 2 if label in {"推广系列", "广告组", "鎺ㄥ箍绯诲垪"} else None

        def _advance_adgroup_copy_schedule(self, state, *, campaign_total):
            self.calls.append(("advance_copy_schedule", campaign_total))

        def _process_pending_adgroup_copies(self, page, target_url, state, *, dry_run, campaign_total=None):
            self.calls.append(("process_pending_copies", dry_run, campaign_total))

        def _assert_required_ad_metric_column_visible(self, page, round_id):
            self.calls.append(("metric_visible", round_id))

        def _sort_follower_cost_desc(self, page, *, dry_run, round_id):
            self.calls.append(("sort_11000_desc", dry_run, round_id))
            return True

        def _read_adgroups(self, page):
            return [
                SimpleNamespace(
                    name="adgroup-high",
                    status=tiktok_workflow.RUNNING_STATUS,
                    switch_on=True,
                    row_index=0,
                    adgroup_id="dom:slot-row:g-high",
                    key="dom:slot-row:g-high",
                    follower_cost_per_11000=55.0,
                ),
                SimpleNamespace(
                    name="adgroup-low",
                    status=tiktok_workflow.RUNNING_STATUS,
                    switch_on=True,
                    row_index=1,
                    adgroup_id="dom:slot-row:g-low",
                    key="dom:slot-row:g-low",
                    follower_cost_per_11000=44.0,
                ),
            ]

        def _scroll_table_down(self, page, columns, round_id, level):
            self.calls.append(("scroll_down", level))
            return False

        def _click_next_page(self, page, round_id, level):
            self.calls.append(("next_page", level))
            return False

        def _close_adgroup(self, page, state, campaign, adgroup, scan_result):
            self.calls.append(("close_adgroup", campaign.name, adgroup.name))
            task_key = f"{campaign.key}|{adgroup.key}"
            state.adgroup_records[task_key] = {
                "campaign_name": campaign.name,
                "campaign_id": campaign.campaign_id,
                "adgroup_name": adgroup.name,
                "adgroup_id": adgroup.adgroup_id,
            }
            state.mark_adgroup_closed(task_key)
            state.mark_adgroup_copy_pending(task_key)

    workflow = CopyOriginalFilteredWorkflow()

    state = workflow.run_copy_original_adgroups(object(), "https://ads.tiktok.com/i18n/manage/campaign", dry_run=False)

    assert ("bulk_filter", "batch-a", 1) in workflow.calls
    assert ("tab", "广告组") in workflow.calls
    assert ("metric_visible", 1) in workflow.calls
    assert ("sort_11000_desc", False, 1) in workflow.calls
    assert [call for call in workflow.calls if call[0] == "close_adgroup"] == [
        ("close_adgroup", "复制原始广告组筛选范围", "adgroup-high")
    ]
    assert state.pending_adgroup_copies == {"copy_original_filter_scope|dom:slot-row:g-high"}
    assert state.adgroup_records["copy_original_filter_scope|dom:slot-row:g-high"]["follower_cost_per_11000"] == 55.0


def test_copy_original_checkbox_not_found_keeps_task_pending_for_retry(monkeypatch, tmp_path):
    workflow = TikTokAdsWorkflow(
        {
            "browser": {"timeout_seconds": 1},
            "log_dir": str(tmp_path),
            "tiktok_ads": {"enable_adgroup_copy_publish": True},
        },
        logger=RecordingLogger(),
        safety_state=None,
    )
    store = CopyRoundStateStore(tmp_path / "copy_original_state.json")
    store.start("run-1")
    store.freeze_tasks(
        [
            {
                "task_key": "copy_original_filter_scope|dom:slot-row:g1",
                "campaign_name": "复制原始广告组筛选范围",
                "campaign_id": "copy_original_filter_scope",
                "adgroup_name": "0.04-7.24-李昊-投手鑫-henryfan1729-1.1w-5",
                "adgroup_id": "dom:slot-row:g1",
            }
        ]
    )
    workflow.copy_state_store = store
    state = PollingRoundState(
        round_id=8,
        pending_adgroup_copies={"copy_original_filter_scope|dom:slot-row:g1"},
        adgroup_records={
            "copy_original_filter_scope|dom:slot-row:g1": {
                "campaign_name": "复制原始广告组筛选范围",
                "campaign_id": "copy_original_filter_scope",
                "adgroup_name": "0.04-7.24-李昊-投手鑫-henryfan1729-1.1w-5",
                "adgroup_id": "dom:slot-row:g1",
            }
        },
    )

    def raise_checkbox_not_found(*args, **kwargs):
        raise WorkflowPauseError("找不到唯一的广告组复选框: 0.04-7.24-李昊-投手鑫-henryfan1729-1.1w-5")

    monkeypatch.setattr(tiktok_workflow, "_ORIGINAL_COPY_AND_PUBLISH_ADGROUP", raise_checkbox_not_found)

    workflow._copy_and_publish_adgroup(
        object(),
        state,
        "copy_original_filter_scope|dom:slot-row:g1",
        {
            "task_key": "copy_original_filter_scope|dom:slot-row:g1",
            "campaign_name": "复制原始广告组筛选范围",
            "campaign_id": "copy_original_filter_scope",
            "adgroup_name": "0.04-7.24-李昊-投手鑫-henryfan1729-1.1w-5",
            "adgroup_id": "dom:slot-row:g1",
        },
        action="复制原始广告组并全部发布",
        reason="retryable missing checkbox",
        log_filename="adgroup_copy_original_actions.csv",
    )

    assert state.pending_adgroup_copies == {"copy_original_filter_scope|dom:slot-row:g1"}
    assert state.copied_adgroups == set()
    saved = store.get_task("copy_original_filter_scope|dom:slot-row:g1")
    assert saved["status"] == "pending"
    assert saved["retry_count"] == 0
    assert any(event == "adgroup_copy_retry_deferred" for event, _ in workflow.logger.events)
