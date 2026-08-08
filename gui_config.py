from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml


class GuiConfigError(ValueError):
    pass


@dataclass
class GuiConfigValues:
    target_url: str
    check_interval_seconds: int
    dry_run: bool
    follower_cost_close_threshold: float
    bulk_close_campaign_filter: str
    bulk_close_follower_cost_threshold: float
    bulk_close_low_spend_rule_enabled: bool
    bulk_close_next_run_delay_seconds: int
    recharge_guard_enabled: bool
    recharge_url: str
    recharge_cooldown_minutes: int
    recharge_wait_poll_seconds: int
    recharge_wait_timeout_minutes: int
    enable_campaign_paid_follow_close: bool
    campaign_paid_follow_close_threshold: int
    enable_adgroup_copy_publish: bool
    copy_top_adgroups_per_campaign: int
    copy_top3_schedule_enabled: bool
    copy_top3_schedule_interval_minutes: int
    force_simplified_chinese: bool
    language_switch_timeout_seconds: int
    timeout_seconds: int
    max_actions_per_day: int
    date_range_days: int
    retention_hours: int
    max_failures_before_pause: int
    workflow_recovery_delay_seconds: int
    login_wait_poll_seconds: int
    cleanup_browser_cache: bool
    browser_cache_retention_hours: int


def load_gui_config(path: str | Path) -> GuiConfigValues:
    data = _load_yaml(path)
    task = data.get("task") or {}
    browser = data.get("browser") or {}
    workflow = data.get("tiktok_ads") or {}
    safety = data.get("safety") or {}
    logging = data.get("logging") or {}
    return GuiConfigValues(
        target_url=str(task.get("target_url") or ""),
        check_interval_seconds=int(task.get("check_interval_seconds") or 60),
        dry_run=bool(task.get("dry_run", True)),
        follower_cost_close_threshold=float(workflow.get("follower_cost_close_threshold") or 45),
        bulk_close_campaign_filter=str(workflow.get("bulk_close_campaign_filter") or ""),
        bulk_close_follower_cost_threshold=float(workflow.get("bulk_close_follower_cost_threshold") or 45),
        bulk_close_low_spend_rule_enabled=bool(workflow.get("bulk_close_low_spend_rule_enabled", True)),
        bulk_close_next_run_delay_seconds=int(workflow.get("bulk_close_next_run_delay_seconds") or 120),
        recharge_guard_enabled=bool(workflow.get("recharge_guard_enabled", True)),
        recharge_url=str(workflow.get("recharge_url") or "https://tt-biz-adm.newrate.net/account"),
        recharge_cooldown_minutes=int(workflow.get("recharge_cooldown_minutes") or 30),
        recharge_wait_poll_seconds=int(workflow.get("recharge_wait_poll_seconds") or 30),
        recharge_wait_timeout_minutes=int(workflow.get("recharge_wait_timeout_minutes", 0) or 0),
        enable_campaign_paid_follow_close=bool(workflow.get("enable_campaign_paid_follow_close", False)),
        campaign_paid_follow_close_threshold=int(workflow.get("campaign_paid_follow_close_threshold") or 3000),
        enable_adgroup_copy_publish=bool(workflow.get("enable_adgroup_copy_publish", False)),
        copy_top_adgroups_per_campaign=int(workflow.get("copy_top_adgroups_per_campaign") or 3),
        copy_top3_schedule_enabled=bool(workflow.get("copy_top3_schedule_enabled", False)),
        copy_top3_schedule_interval_minutes=int(workflow.get("copy_top3_schedule_interval_minutes") or 60),
        force_simplified_chinese=bool(workflow.get("force_simplified_chinese", True)),
        language_switch_timeout_seconds=int(workflow.get("language_switch_timeout_seconds") or 60),
        timeout_seconds=int(browser.get("timeout_seconds") or 30),
        max_actions_per_day=int(safety.get("max_actions_per_day") or 20),
        date_range_days=int(workflow.get("date_range_days") or 7),
        retention_hours=int(logging.get("retention_hours") or 24),
        max_failures_before_pause=int(safety.get("max_failures_before_pause") or 3),
        workflow_recovery_delay_seconds=int(safety.get("workflow_recovery_delay_seconds") or 30),
        login_wait_poll_seconds=int(safety.get("login_wait_poll_seconds") or 5),
        cleanup_browser_cache=bool(browser.get("cleanup_cache_on_start", False)),
        browser_cache_retention_hours=int(browser.get("cache_retention_hours") or 24),
    )


def save_gui_config(path: str | Path, values: GuiConfigValues) -> None:
    _validate(values)
    data = _load_yaml(path)
    data.setdefault("task", {})
    data.setdefault("browser", {})
    data.setdefault("tiktok_ads", {})
    data.setdefault("safety", {})
    data.setdefault("logging", {})
    data["task"]["target_url"] = values.target_url.strip()
    data["task"]["check_interval_seconds"] = int(values.check_interval_seconds)
    data["task"]["dry_run"] = bool(values.dry_run)
    data["browser"]["timeout_seconds"] = int(values.timeout_seconds)
    data["tiktok_ads"]["follower_cost_close_threshold"] = float(values.follower_cost_close_threshold)
    data["tiktok_ads"]["bulk_close_campaign_filter"] = values.bulk_close_campaign_filter.strip()
    data["tiktok_ads"]["bulk_close_follower_cost_threshold"] = float(values.bulk_close_follower_cost_threshold)
    data["tiktok_ads"]["bulk_close_low_spend_rule_enabled"] = bool(values.bulk_close_low_spend_rule_enabled)
    data["tiktok_ads"]["bulk_close_next_run_delay_seconds"] = int(values.bulk_close_next_run_delay_seconds)
    data["tiktok_ads"]["recharge_guard_enabled"] = bool(values.recharge_guard_enabled)
    data["tiktok_ads"]["recharge_url"] = values.recharge_url.strip()
    data["tiktok_ads"]["recharge_cooldown_minutes"] = int(values.recharge_cooldown_minutes)
    data["tiktok_ads"]["recharge_wait_poll_seconds"] = int(values.recharge_wait_poll_seconds)
    data["tiktok_ads"]["recharge_wait_timeout_minutes"] = int(values.recharge_wait_timeout_minutes)
    data["tiktok_ads"]["enable_campaign_paid_follow_close"] = bool(values.enable_campaign_paid_follow_close)
    data["tiktok_ads"]["campaign_paid_follow_close_threshold"] = int(values.campaign_paid_follow_close_threshold)
    data["tiktok_ads"]["enable_adgroup_copy_publish"] = bool(values.enable_adgroup_copy_publish)
    data["tiktok_ads"]["copy_top_adgroups_per_campaign"] = int(values.copy_top_adgroups_per_campaign)
    data["tiktok_ads"]["copy_top3_schedule_enabled"] = bool(values.copy_top3_schedule_enabled)
    data["tiktok_ads"]["copy_top3_schedule_interval_minutes"] = int(values.copy_top3_schedule_interval_minutes)
    data["tiktok_ads"]["force_simplified_chinese"] = bool(values.force_simplified_chinese)
    data["tiktok_ads"]["language_switch_timeout_seconds"] = int(values.language_switch_timeout_seconds)
    data["safety"]["max_actions_per_day"] = int(values.max_actions_per_day)
    data["tiktok_ads"]["date_range_days"] = int(values.date_range_days)
    data["logging"]["retention_hours"] = int(values.retention_hours)
    data["safety"]["max_failures_before_pause"] = int(values.max_failures_before_pause)
    data["safety"]["workflow_recovery_delay_seconds"] = int(values.workflow_recovery_delay_seconds)
    data["safety"]["login_wait_poll_seconds"] = int(values.login_wait_poll_seconds)
    data["browser"]["cleanup_cache_on_start"] = bool(values.cleanup_browser_cache)
    data["browser"]["cache_retention_hours"] = int(values.browser_cache_retention_hours)
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = config_path.with_suffix(config_path.suffix + ".tmp")
    temp_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    temp_path.replace(config_path)


def _load_yaml(path: str | Path) -> dict:
    config_path = Path(path)
    if not config_path.exists():
        raise GuiConfigError(f"配置文件不存在: {config_path}")
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise GuiConfigError("配置文件格式不正确")
    return data


def _validate(values: GuiConfigValues) -> None:
    parsed = urlparse(values.target_url.strip())
    if parsed.netloc != "ads.tiktok.com":
        raise GuiConfigError("目标 URL 必须是 ads.tiktok.com")
    if int(values.check_interval_seconds) <= 0:
        raise GuiConfigError("执行间隔必须大于 0")
    if float(values.follower_cost_close_threshold) < 0:
        raise GuiConfigError("关闭阈值不能小于 0")
    if float(values.bulk_close_follower_cost_threshold) < 0:
        raise GuiConfigError("批量关闭广告 11000 粉成本阈值不能小于 0")
    if int(values.bulk_close_next_run_delay_seconds) <= 0:
        raise GuiConfigError("批量关闭每轮间隔必须大于 0")
    recharge_url = urlparse(values.recharge_url.strip())
    if recharge_url.scheme not in {"http", "https"} or not recharge_url.netloc:
        raise GuiConfigError("充值页面 URL 格式不正确")
    if int(values.recharge_cooldown_minutes) < 0:
        raise GuiConfigError("充值页面冷却时间不能小于 0")
    if int(values.recharge_wait_poll_seconds) <= 0:
        raise GuiConfigError("充值后检测间隔必须大于 0")
    if int(values.recharge_wait_timeout_minutes) < 0:
        raise GuiConfigError("充值等待超时不能小于 0")
    if int(values.campaign_paid_follow_close_threshold) < 0:
        raise GuiConfigError("推广系列付费关注数阈值不能小于 0")
    if int(values.copy_top3_schedule_interval_minutes) <= 0:
        raise GuiConfigError("定时复制间隔必须大于 0")
    if int(values.language_switch_timeout_seconds) <= 0:
        raise GuiConfigError("语言切换等待时间必须大于 0")
    if int(values.timeout_seconds) <= 0:
        raise GuiConfigError("浏览器超时必须大于 0")
    if int(values.max_actions_per_day) <= 0:
        raise GuiConfigError("每日最大动作数必须大于 0")
    if int(values.date_range_days) <= 0:
        raise GuiConfigError("日期范围必须大于 0")
    if int(values.retention_hours) <= 0:
        raise GuiConfigError("日志保留时间必须大于 0")
    if int(values.max_failures_before_pause) <= 0:
        raise GuiConfigError("连续失败阈值必须大于 0")
    if int(values.workflow_recovery_delay_seconds) <= 0:
        raise GuiConfigError("恢复等待时间必须大于 0")
    if int(values.login_wait_poll_seconds) <= 0:
        raise GuiConfigError("登录检测间隔必须大于 0")
    if int(values.browser_cache_retention_hours) <= 0:
        raise GuiConfigError("浏览器缓存保留时间必须大于 0")
