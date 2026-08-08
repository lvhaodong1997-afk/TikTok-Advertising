import main
import pytest
import yaml
from copy_round_state import CopyRoundStateStore


class FakePage:
    url = "https://ads.tiktok.com/i18n/manage/campaign"


class FakeBrowserManager:
    ready_checks = 0

    def __init__(self, config):
        self.config = config
        self.page = FakePage()
        self.manual_login_completed = False
        self.last_detected_aadvid = ""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def open_target(self, target_url):
        self.page.url = target_url
        return self.page

    def ensure_logged_in(self, page, target_url, safety_config):
        return None

    def wait_for_tiktok_ads_ready(self, page, target_url, safety_config, *, logger):
        type(self).ready_checks += 1
        return page


class RebindingBrowserManager(FakeBrowserManager):
    current_aadvid = "222"

    def open_target(self, target_url):
        page = super().open_target(target_url)
        if "aadvid=" not in target_url:
            page.url = f"https://ads.tiktok.com/i18n/manage/campaign?aadvid={self.current_aadvid}"
        return page


class NeutralAccountBrowserManager(FakeBrowserManager):
    pass


class FakeLogger:
    def __init__(self, log_dir="logs"):
        self.events = []

    def event(self, event_type, **payload):
        self.events.append((event_type, payload))


class FakeLogCleanupScheduler:
    instances = []

    def __init__(self, log_dir, retention_hours, logger):
        self.log_dir = log_dir
        self.retention_hours = retention_hours
        self.logger = logger
        self.run_calls = 0
        self.instances.append(self)

    def run_if_due(self):
        self.run_calls += 1
        return self.run_calls == 1


class FakeSafetyState:
    def __init__(self, path):
        self.path = path

    def reset_failures(self):
        return None

    def record_failure(self):
        return 1


class FakeTikTokWorkflow:
    calls = []
    copy_top3_calls = []
    copy_original_calls = []
    bulk_close_ads_calls = []
    language_calls = []
    prepare_language_calls = []
    copy_state_stores = []
    checkpoint_stores = []

    def __init__(self, config, logger, safety_state, screenshot_dir, checkpoint_store=None):
        self.config = config
        self.checkpoint_stores.append(checkpoint_store)

    def ensure_simplified_chinese(self, page, target_url):
        self.language_calls.append((page.url, target_url))
        return page

    def prepare_simplified_chinese_language_state(self, page, target_url):
        self.prepare_language_calls.append((page.url, target_url))
        return page

    def run_round(self, page, target_url, *, dry_run, campaign_order="bottom_up"):
        self.calls.append((page.url, target_url, dry_run, campaign_order))

    def run_copy_top3_adgroups(self, page, target_url, *, dry_run):
        self.copy_top3_calls.append((page.url, target_url, dry_run))
        state = type("CopyState", (), {})()
        state.executed_campaigns = {"campaign-1", "campaign-2"}
        state.copied_adgroups = {"adgroup-1", "adgroup-2", "adgroup-3"}
        return state

    def run_copy_original_adgroups(self, page, target_url, *, dry_run):
        self.copy_original_calls.append((page.url, target_url, dry_run))
        self.copy_state_stores.append(getattr(self, "copy_state_store", None))
        return self.run_copy_top3_adgroups(page, target_url, dry_run=dry_run)

    def run_bulk_close_ads(self, page, target_url, *, dry_run):
        self.bulk_close_ads_calls.append((page.url, target_url, dry_run))
        state = type("BulkCloseState", (), {})()
        state.checked_ads = {"ad-1", "ad-2"}
        state.closed_ads = {"ad-1"}
        return state


class LoginOnceBrowserManager(FakeBrowserManager):
    checks = 0

    def ensure_logged_in(self, page, target_url, safety_config):
        type(self).checks += 1
        if type(self).checks == 1:
            raise main.LoginRequiredError("检测到登录页面")
        return None


class NonAdsLoginPageWorkflow(FakeTikTokWorkflow):
    attempts = 0

    def run_round(self, page, target_url, *, dry_run, campaign_order="bottom_up"):
        type(self).attempts += 1
        if type(self).attempts == 1:
            page.url = "https://business.tiktok.com/login"
            raise main.WorkflowPauseError("当前页面不是 ads.tiktok.com: https://business.tiktok.com/login")
        self.calls.append((page.url, target_url, dry_run, campaign_order))


class FailingSafetyState(FakeSafetyState):
    def record_failure(self):
        return 1


class AlwaysFailTikTokWorkflow(FakeTikTokWorkflow):
    def run_round(self, page, target_url, *, dry_run, campaign_order="bottom_up"):
        raise main.WorkflowPauseError("页面状态异常")


class AlwaysCrashCopyTop3Workflow(FakeTikTokWorkflow):
    def run_copy_top3_adgroups(self, page, target_url, *, dry_run):
        raise RuntimeError("Page.goto: net::ERR_CONNECTION_CLOSED")


class FailOnceThenStopTikTokWorkflow(FakeTikTokWorkflow):
    calls = 0

    def run_round(self, page, target_url, *, dry_run, campaign_order="bottom_up"):
        type(self).calls += 1
        if type(self).calls == 1:
            raise main.WorkflowPauseError("页面状态异常")
        raise KeyboardInterrupt()


def test_run_monitor_routes_tiktok_workflow(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.copy_top3_calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeTikTokWorkflow.checkpoint_stores = []
    FakeLogCleanupScheduler.instances = []
    FakeBrowserManager.ready_checks = 0
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
    )

    assert FakeTikTokWorkflow.calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
            True,
            "bottom_up",
        )
    ]
    assert FakeBrowserManager.ready_checks == 1
    assert FakeTikTokWorkflow.language_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
        )
    ]
    assert FakeTikTokWorkflow.checkpoint_stores[0].path == main.Path("logs/round_checkpoint.json")
    cleanup = FakeLogCleanupScheduler.instances[0]
    assert cleanup.log_dir == main.Path("logs")
    assert cleanup.retention_hours == 24
    assert cleanup.run_calls >= 1


def test_existing_logged_in_run_keeps_configured_account_without_neutral_rebind(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeBrowserManager.ready_checks = 0
    RebindingBrowserManager.current_aadvid = "222"
    monkeypatch.setattr(main, "BrowserManager", RebindingBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111&navigate_from=campaignList&st=2026-07-01&et=2026-07-07",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
            "tiktok_ads": {
                "date_range_days": 7,
                "include_today": True,
                "require_detected_aadvid_after_neutral_open": False,
            },
        },
        once=True,
    )

    _, target_url, _, _ = FakeTikTokWorkflow.calls[0]
    assert "aadvid=111" in target_url
    assert "aadvid=222" not in target_url
    assert "st=" in target_url
    assert "et=" in target_url


def test_manual_login_rebinds_tiktok_target_url_from_current_dashboard_aadvid():
    logger = FakeLogger()
    browser = FakeBrowserManager({})
    browser.manual_login_completed = True
    page = browser.page
    page.url = "https://ads.tiktok.com/i18n/dashboard?aadvid=9000000000000000001&is_from_login=1"

    resolved_page, target_url = main.resolve_current_tiktok_account_target_url(
        browser,
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000002&st=2026-07-16&et=2026-07-22",
        {},
        logger,
        {"tiktok_ads": {}},
    )

    assert resolved_page is page
    assert "aadvid=9000000000000000001" in target_url
    assert "aadvid=9000000000000000002" not in target_url
    assert page.url == "https://ads.tiktok.com/i18n/dashboard?aadvid=9000000000000000001&is_from_login=1"
    assert logger.events[-1][0] == "account_id_rebound_after_login"


def test_existing_login_state_uses_configured_aadvid_without_account_rebind():
    logger = FakeLogger()
    browser = FakeBrowserManager({})
    page = browser.page
    page.url = "https://ads.tiktok.com/i18n/dashboard?aadvid=222&is_from_login=1"

    resolved_page, target_url = main.resolve_current_tiktok_account_target_url(
        browser,
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111&st=2026-07-16&et=2026-07-22",
        {},
        logger,
        {"tiktok_ads": {}},
    )

    assert resolved_page is page
    assert "aadvid=111" in target_url
    assert "aadvid=222" not in target_url
    assert logger.events[-1][0] == "account_config_url_used"


def test_first_manual_login_rebinds_and_persists_detected_aadvid(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    runtime_config = root / "runtime" / "bulk_close_ads" / "task.yaml"
    old_url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111&st=2026-07-03&et=2026-07-10"
    for path in (base_config, runtime_config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump({"task": {"workflow": "tiktok_ads", "target_url": old_url}, "tiktok_ads": {}}, sort_keys=False),
            encoding="utf-8",
        )
    logger = FakeLogger()
    browser = FakeBrowserManager({})
    browser.manual_login_completed = True
    browser.last_detected_aadvid = "222"
    config = {
        "_config_path": str(runtime_config),
        "task": {"workflow": "tiktok_ads", "target_url": old_url},
        "tiktok_ads": {},
    }

    _, target_url = main.resolve_current_tiktok_account_target_url(
        browser,
        browser.page,
        old_url,
        {},
        logger,
        config,
    )

    assert "aadvid=222" in target_url
    assert "aadvid=222" in yaml.safe_load(runtime_config.read_text(encoding="utf-8"))["task"]["target_url"]
    assert "aadvid=222" in yaml.safe_load(base_config.read_text(encoding="utf-8"))["task"]["target_url"]
    assert logger.events[-1][0] == "account_id_rebound_after_login"


def test_rebinding_tiktok_account_persists_runtime_and_base_config(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    runtime_config = root / "runtime" / "bulk_close_ads" / "task.yaml"
    old_url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000002&st=2026-07-03&et=2026-07-10"
    for path in (base_config, runtime_config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(
                {"task": {"workflow": "tiktok_ads", "target_url": old_url}, "tiktok_ads": {}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
    logger = FakeLogger()
    browser = FakeBrowserManager({})
    browser.manual_login_completed = True
    page = browser.page
    page.url = "https://ads.tiktok.com/i18n/dashboard?aadvid=9000000000000000001&is_from_login=1"
    config = {
        "_config_path": str(runtime_config),
        "task": {"workflow": "tiktok_ads", "target_url": old_url},
        "tiktok_ads": {},
    }

    _, target_url = main.resolve_current_tiktok_account_target_url(
        browser,
        page,
        old_url,
        {},
        logger,
        config,
    )

    assert "aadvid=9000000000000000001" in target_url
    assert "aadvid=9000000000000000001" in yaml.safe_load(runtime_config.read_text(encoding="utf-8"))["task"]["target_url"]
    assert "aadvid=9000000000000000001" in yaml.safe_load(base_config.read_text(encoding="utf-8"))["task"]["target_url"]
    assert config["task"]["target_url"].startswith("https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000001")
    assert any(event == "account_id_config_persisted" for event, _ in logger.events)


def test_runtime_context_payload_includes_config_profile_and_aadvid(monkeypatch):
    monkeypatch.setattr(main.sys, "executable", "C:/app/TikTokAdsMonitor.exe")

    payload = main.runtime_context_payload(
        {
            "_config_path": "runtime/bulk_close_ads/task.yaml",
            "browser": {
                "profile_dir": "profiles/chrome-browser-bulk_close_ads",
                "profile_source_dir": "profiles/chrome-browser",
                "profile_mode": "isolated",
            },
        },
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000001&st=2026-07-17&et=2026-07-23",
    )

    assert payload == {
        "config_path": "runtime/bulk_close_ads/task.yaml",
        "executable_path": "C:/app/TikTokAdsMonitor.exe",
        "profile_dir": "profiles/chrome-browser-bulk_close_ads",
        "profile_source_dir": "profiles/chrome-browser",
        "profile_mode": "isolated",
        "target_url": "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000001&st=2026-07-17&et=2026-07-23",
        "target_aadvid": "9000000000000000001",
    }


def test_existing_login_run_does_not_use_account_neutral_url_when_page_has_no_aadvid(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeBrowserManager.ready_checks = 0
    monkeypatch.setattr(main, "BrowserManager", NeutralAccountBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111&navigate_from=campaignList&st=2026-07-01&et=2026-07-07",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
            "tiktok_ads": {
                "date_range_days": 7,
                "include_today": True,
                "require_detected_aadvid_after_neutral_open": False,
            },
        },
        once=True,
    )

    _, target_url, _, _ = FakeTikTokWorkflow.calls[0]
    assert "aadvid=111" in target_url
    assert "navigate_from=campaignList" in target_url
    assert "st=" in target_url
    assert "et=" in target_url


def test_bulk_close_existing_login_keeps_configured_account_without_neutral_detection(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeBrowserManager.ready_checks = 0
    monkeypatch.setattr(main, "BrowserManager", NeutralAccountBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign?aadvid=111&navigate_from=campaignList&st=2026-07-01&et=2026-07-07",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
            "tiktok_ads": {"date_range_days": 7, "include_today": True},
        },
        once=True,
        bulk_close_ads=True,
    )

    _, target_url, _ = FakeTikTokWorkflow.bulk_close_ads_calls[0]
    assert "aadvid=111" in target_url


def test_run_monitor_routes_copy_top3_adgroups_mode_once(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.copy_top3_calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeTikTokWorkflow.checkpoint_stores = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
        copy_top3_adgroups=True,
    )

    assert FakeTikTokWorkflow.calls == []
    assert FakeTikTokWorkflow.language_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
        )
    ]
    assert FakeTikTokWorkflow.copy_top3_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
            False,
        )
    ]


def test_run_monitor_routes_copy_original_adgroups_and_attaches_state_store(monkeypatch, tmp_path):
    FakeTikTokWorkflow.copy_top3_calls = []
    FakeTikTokWorkflow.copy_original_calls = []
    FakeTikTokWorkflow.copy_state_stores = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)
    state_path = tmp_path / "copy_original_state.json"

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
            "copy_original_state_file": str(state_path),
        },
        once=True,
        copy_original_adgroups=True,
    )

    assert FakeTikTokWorkflow.copy_original_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
            False,
        )
    ]
    assert FakeTikTokWorkflow.copy_state_stores[0].path == state_path
    assert CopyRoundStateStore(state_path).is_completed() is True


def test_run_monitor_copy_top3_marks_round_state_completed(monkeypatch, tmp_path):
    state_path = tmp_path / "copy_top3_state.json"
    FakeTikTokWorkflow.copy_top3_calls = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
            "copy_top3_state_file": str(state_path),
        },
        once=True,
        copy_top3_adgroups=True,
    )

    assert CopyRoundStateStore(state_path).is_completed() is True


def test_run_monitor_copy_top3_marks_round_state_failed_on_unexpected_error(monkeypatch, tmp_path):
    state_path = tmp_path / "copy_top3_state.json"
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", AlwaysCrashCopyTop3Workflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    with pytest.raises(RuntimeError):
        main.run_monitor(
            {
                "task": {
                    "workflow": "tiktok_ads",
                    "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                    "dry_run": False,
                    "check_interval_seconds": 1,
                },
                "browser": {},
                "safety": {},
                "logging": {"retention_hours": 24},
                "copy_top3_state_file": str(state_path),
            },
            once=True,
            copy_top3_adgroups=True,
        )

    failed = CopyRoundStateStore(state_path)._read()
    assert failed["status"] == "failed"
    assert failed["last_error"] == "Page.goto: net::ERR_CONNECTION_CLOSED"


def test_run_monitor_routes_top_down_campaign_order(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.copy_top3_calls = []
    FakeTikTokWorkflow.checkpoint_stores = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
        top_down_campaigns=True,
    )

    assert FakeTikTokWorkflow.calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
            False,
            "top_down",
        )
    ]


def test_run_monitor_routes_bulk_close_ads_mode_once(monkeypatch):
    FakeTikTokWorkflow.calls = []
    FakeTikTokWorkflow.bulk_close_ads_calls = []
    FakeTikTokWorkflow.language_calls = []
    FakeTikTokWorkflow.prepare_language_calls = []
    FakeTikTokWorkflow.checkpoint_stores = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
        bulk_close_ads=True,
    )

    assert FakeTikTokWorkflow.calls == []
    assert FakeTikTokWorkflow.language_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
        )
    ]
    assert FakeTikTokWorkflow.prepare_language_calls[0] == (
        "https://ads.tiktok.com/i18n/manage/campaign",
        "https://ads.tiktok.com/i18n/manage/campaign",
    )
    assert FakeTikTokWorkflow.bulk_close_ads_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign",
            "https://ads.tiktok.com/i18n/manage/campaign",
            False,
        )
    ]


def test_run_monitor_dry_run_override_wins_over_live_config(monkeypatch):
    FakeTikTokWorkflow.calls = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": False,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
        dry_run_override=True,
    )

    assert FakeTikTokWorkflow.calls[0][2] is True


def test_run_monitor_once_retries_after_manual_login_pause(monkeypatch):
    FakeTikTokWorkflow.calls = []
    LoginOnceBrowserManager.checks = 0
    prompts = []
    monkeypatch.setattr(main, "BrowserManager", LoginOnceBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FakeSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FakeTikTokWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)
    monkeypatch.setattr("builtins.input", lambda: prompts.append("prompted"))

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {},
            "logging": {"retention_hours": 24},
        },
        once=True,
    )

    assert prompts == []
    assert LoginOnceBrowserManager.checks == 3
    assert FakeTikTokWorkflow.calls


def test_run_monitor_treats_non_ads_login_page_as_manual_login_pause(monkeypatch):
    FakeTikTokWorkflow.calls = []
    NonAdsLoginPageWorkflow.attempts = 0
    prompts = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FailingSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", NonAdsLoginPageWorkflow)
    monkeypatch.setattr(main, "LogCleanupScheduler", FakeLogCleanupScheduler)
    monkeypatch.setattr("builtins.input", lambda: prompts.append("prompted"))

    main.run_monitor(
        {
            "task": {
                "workflow": "tiktok_ads",
                "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                "dry_run": True,
                "check_interval_seconds": 1,
            },
            "browser": {},
            "safety": {
                "max_failures_before_pause": 1,
                "auto_restart_on_failures": True,
            },
            "logging": {"retention_hours": 24},
        },
        once=True,
    )

    assert prompts == []
    assert NonAdsLoginPageWorkflow.attempts == 2
    assert FakeTikTokWorkflow.calls


def test_manual_intervention_wait_uses_browser_instead_of_terminal_input(monkeypatch):
    browser = FakeBrowserManager({})
    logger = FakeLogger()
    calls = []
    monkeypatch.setattr(browser, "ensure_logged_in", lambda page, target_url, config: calls.append("waited"))
    monkeypatch.setattr(browser, "open_target", lambda target_url: calls.append(target_url))
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(AssertionError("input must not be called")))

    main.wait_for_manual_login_or_verification(
        logger,
        main.LoginRequiredError("检测到登录页面"),
        browser=browser,
        page=browser.page,
        target_url="https://ads.tiktok.com/i18n/manage/campaign",
        safety_config={},
    )

    assert calls == ["waited", "https://ads.tiktok.com/i18n/manage/campaign"]
    assert logger.events[-1][0] == "manual_intervention_resumed"


def test_manual_intervention_wait_reopens_current_account_after_login(monkeypatch):
    browser = FakeBrowserManager({})
    logger = FakeLogger()
    opened_urls = []

    def ensure_logged_in(page, target_url, config):
        browser.last_detected_aadvid = "9000000000000000001"

    def open_target(target_url):
        opened_urls.append(target_url)
        browser.page.url = target_url
        return browser.page

    monkeypatch.setattr(browser, "ensure_logged_in", ensure_logged_in)
    monkeypatch.setattr(browser, "open_target", open_target)

    target_url = main.wait_for_manual_login_or_verification(
        logger,
        main.LoginRequiredError("检测到登录页面"),
        browser=browser,
        page=browser.page,
        target_url="https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000002&st=2026-07-16&et=2026-07-22",
        safety_config={},
    )

    assert target_url == "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000001&st=2026-07-16&et=2026-07-22"
    assert opened_urls == [target_url]
    assert logger.events[-1] == ("manual_intervention_resumed", {"target_url": target_url})


def test_run_monitor_requests_process_restart_instead_of_waiting_for_input(monkeypatch):
    assert hasattr(main, "ProcessRestartRequested")
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FailingSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", AlwaysFailTikTokWorkflow)
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(AssertionError("input must not be called")))

    try:
        main.run_monitor(
            {
                "task": {
                    "workflow": "tiktok_ads",
                    "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                    "dry_run": False,
                    "check_interval_seconds": 600,
                },
                "browser": {},
                "safety": {
                    "max_failures_before_pause": 1,
                    "auto_restart_on_failures": True,
                    "workflow_recovery_delay_seconds": 30,
                },
            },
            once=False,
        )
    except main.ProcessRestartRequested as exc:
        assert "页面状态异常" in str(exc)
    else:
        raise AssertionError("ProcessRestartRequested was not raised")


def test_single_instance_lock_rejects_second_process(tmp_path):
    assert hasattr(main, "SingleInstanceLock")
    lock_path = tmp_path / "bot.lock"

    with main.SingleInstanceLock(lock_path):
        try:
            with main.SingleInstanceLock(lock_path):
                pass
        except main.AlreadyRunningError:
            pass
        else:
            raise AssertionError("AlreadyRunningError was not raised")


def test_run_monitor_retries_recoverable_workflow_error_after_short_delay(monkeypatch):
    FailOnceThenStopTikTokWorkflow.calls = 0
    sleeps = []
    monkeypatch.setattr(main, "BrowserManager", FakeBrowserManager)
    monkeypatch.setattr(main, "BotLogger", FakeLogger)
    monkeypatch.setattr(main, "SafetyState", FailingSafetyState)
    monkeypatch.setattr(main, "TikTokAdsWorkflow", FailOnceThenStopTikTokWorkflow)
    monkeypatch.setattr(main.time, "sleep", sleeps.append)

    try:
        main.run_monitor(
            {
                "task": {
                    "workflow": "tiktok_ads",
                    "target_url": "https://ads.tiktok.com/i18n/manage/campaign",
                    "dry_run": False,
                    "check_interval_seconds": 600,
                },
                "browser": {},
                "safety": {
                    "max_failures_before_pause": 3,
                    "auto_restart_on_failures": True,
                    "workflow_recovery_delay_seconds": 30,
                },
            },
            once=False,
        )
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("KeyboardInterrupt was not raised")

    assert FailOnceThenStopTikTokWorkflow.calls == 2
    assert sleeps == [30]
