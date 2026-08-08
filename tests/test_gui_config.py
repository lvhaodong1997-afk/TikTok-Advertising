from pathlib import Path

import pytest
import yaml

from gui_config import GuiConfigError, load_gui_config, save_gui_config


def write_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "task": {
                    "name": "bot",
                    "workflow": "tiktok_ads",
                    "target_url": "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
                    "check_interval_seconds": 10,
                    "dry_run": False,
                },
                "browser": {
                    "timeout_seconds": 600,
                    "profile_dir": "profiles/chrome-browser",
                    "cleanup_cache_on_start": True,
                    "cache_retention_hours": 24,
                },
                "logging": {"retention_hours": 24},
                "tiktok_ads": {
                    "date_range_days": 7,
                    "follower_cost_close_threshold": 45,
                    "bulk_close_campaign_filter": "7.20-test",
                    "bulk_close_follower_cost_threshold": 55,
                    "bulk_close_low_spend_rule_enabled": True,
                    "bulk_close_next_run_delay_seconds": 120,
                    "recharge_guard_enabled": True,
                    "recharge_url": "https://tt-biz-adm.newrate.net/account",
                    "recharge_cooldown_minutes": 30,
                    "recharge_wait_poll_seconds": 30,
                    "recharge_wait_timeout_minutes": 0,
                    "enable_campaign_paid_follow_close": True,
                    "campaign_paid_follow_close_threshold": 3000,
                    "enable_adgroup_copy_publish": False,
                    "copy_top_adgroups_per_campaign": 3,
                    "copy_top3_schedule_enabled": True,
                    "copy_top3_schedule_interval_minutes": 30,
                    "force_simplified_chinese": True,
                    "language_switch_timeout_seconds": 60,
                },
                "safety": {
                    "max_actions_per_day": 2000,
                    "max_failures_before_pause": 3,
                    "workflow_recovery_delay_seconds": 30,
                    "login_wait_poll_seconds": 5,
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_load_gui_config_maps_editable_fields(tmp_path):
    config_path = tmp_path / "config" / "task.yaml"
    write_config(config_path)

    values = load_gui_config(config_path)

    assert values.target_url.startswith("https://ads.tiktok.com/")
    assert values.check_interval_seconds == 10
    assert values.dry_run is False
    assert values.follower_cost_close_threshold == 45
    assert values.bulk_close_campaign_filter == "7.20-test"
    assert values.bulk_close_follower_cost_threshold == 55
    assert values.bulk_close_low_spend_rule_enabled is True
    assert values.bulk_close_next_run_delay_seconds == 120
    assert values.recharge_guard_enabled is True
    assert values.recharge_url == "https://tt-biz-adm.newrate.net/account"
    assert values.recharge_cooldown_minutes == 30
    assert values.recharge_wait_poll_seconds == 30
    assert values.recharge_wait_timeout_minutes == 0
    assert values.enable_campaign_paid_follow_close is True
    assert values.campaign_paid_follow_close_threshold == 3000
    assert values.copy_top_adgroups_per_campaign == 3
    assert values.enable_adgroup_copy_publish is False
    assert values.copy_top3_schedule_enabled is True
    assert values.copy_top3_schedule_interval_minutes == 30
    assert values.force_simplified_chinese is True
    assert values.language_switch_timeout_seconds == 60
    assert values.timeout_seconds == 600
    assert values.max_actions_per_day == 2000
    assert values.date_range_days == 7
    assert values.retention_hours == 24
    assert values.max_failures_before_pause == 3
    assert values.workflow_recovery_delay_seconds == 30
    assert values.login_wait_poll_seconds == 5
    assert values.cleanup_browser_cache is True
    assert values.browser_cache_retention_hours == 24


def test_save_gui_config_validates_and_updates_yaml(tmp_path):
    config_path = tmp_path / "config" / "task.yaml"
    write_config(config_path)
    values = load_gui_config(config_path)
    values.dry_run = True
    values.check_interval_seconds = 20
    values.follower_cost_close_threshold = 50.5
    values.bulk_close_campaign_filter = "new-batch"
    values.bulk_close_follower_cost_threshold = 66.6
    values.bulk_close_low_spend_rule_enabled = False
    values.bulk_close_next_run_delay_seconds = 30
    values.recharge_guard_enabled = False
    values.recharge_url = "https://tt-biz-adm.newrate.net/account"
    values.recharge_cooldown_minutes = 45
    values.recharge_wait_poll_seconds = 15
    values.recharge_wait_timeout_minutes = 10
    values.enable_campaign_paid_follow_close = False
    values.campaign_paid_follow_close_threshold = 5000
    values.copy_top_adgroups_per_campaign = 4
    values.enable_adgroup_copy_publish = True
    values.copy_top3_schedule_enabled = False
    values.copy_top3_schedule_interval_minutes = 45
    values.force_simplified_chinese = False
    values.language_switch_timeout_seconds = 90
    values.date_range_days = 14
    values.retention_hours = 48
    values.max_failures_before_pause = 5
    values.workflow_recovery_delay_seconds = 45
    values.login_wait_poll_seconds = 3
    values.cleanup_browser_cache = False
    values.browser_cache_retention_hours = 12

    save_gui_config(config_path, values)

    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert data["task"]["dry_run"] is True
    assert data["task"]["check_interval_seconds"] == 20
    assert data["tiktok_ads"]["follower_cost_close_threshold"] == 50.5
    assert data["tiktok_ads"]["bulk_close_campaign_filter"] == "new-batch"
    assert data["tiktok_ads"]["bulk_close_follower_cost_threshold"] == 66.6
    assert data["tiktok_ads"]["bulk_close_low_spend_rule_enabled"] is False
    assert data["tiktok_ads"]["bulk_close_next_run_delay_seconds"] == 30
    assert data["tiktok_ads"]["recharge_guard_enabled"] is False
    assert data["tiktok_ads"]["recharge_url"] == "https://tt-biz-adm.newrate.net/account"
    assert data["tiktok_ads"]["recharge_cooldown_minutes"] == 45
    assert data["tiktok_ads"]["recharge_wait_poll_seconds"] == 15
    assert data["tiktok_ads"]["recharge_wait_timeout_minutes"] == 10
    assert data["tiktok_ads"]["enable_campaign_paid_follow_close"] is False
    assert data["tiktok_ads"]["campaign_paid_follow_close_threshold"] == 5000
    assert data["tiktok_ads"]["copy_top_adgroups_per_campaign"] == 4
    assert data["tiktok_ads"]["enable_adgroup_copy_publish"] is True
    assert data["tiktok_ads"]["copy_top3_schedule_enabled"] is False
    assert data["tiktok_ads"]["copy_top3_schedule_interval_minutes"] == 45
    assert data["tiktok_ads"]["force_simplified_chinese"] is False
    assert data["tiktok_ads"]["language_switch_timeout_seconds"] == 90
    assert data["tiktok_ads"]["date_range_days"] == 14
    assert data["logging"]["retention_hours"] == 48
    assert data["safety"]["max_failures_before_pause"] == 5
    assert data["safety"]["workflow_recovery_delay_seconds"] == 45
    assert data["safety"]["login_wait_poll_seconds"] == 3
    assert data["browser"]["cleanup_cache_on_start"] is False
    assert data["browser"]["cache_retention_hours"] == 12


def test_save_gui_config_rejects_unsafe_values(tmp_path):
    config_path = tmp_path / "config" / "task.yaml"
    write_config(config_path)
    values = load_gui_config(config_path)
    values.target_url = "https://example.com/not-ads"

    with pytest.raises(GuiConfigError, match="ads.tiktok.com"):
        save_gui_config(config_path, values)

    values.target_url = "https://ads.tiktok.com/i18n/manage/campaign"
    values.copy_top_adgroups_per_campaign = 0
    save_gui_config(config_path, values)


def test_save_gui_config_rejects_invalid_bulk_close_next_run_delay(tmp_path):
    config_path = tmp_path / "config" / "task.yaml"
    write_config(config_path)
    values = load_gui_config(config_path)
    values.bulk_close_next_run_delay_seconds = 0

    with pytest.raises(GuiConfigError):
        save_gui_config(config_path, values)
