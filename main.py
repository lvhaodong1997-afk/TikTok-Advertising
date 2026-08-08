from __future__ import annotations

import argparse
import msvcrt
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import yaml

from browser import BrowserManager, LoginRequiredError
from copy_round_state import CopyRoundStateStore
from executor import ActionExecutor, ExecutionError, SafetyState
from extractor import DataExtractor, ExtractionError
from logger import BotLogger
from log_cleanup import LogCleanupScheduler
from round_checkpoint import RoundCheckpointStore
from rules import RuleEngine
from tiktok_workflow import TikTokAdsWorkflow, WorkflowPauseError


class ProcessRestartRequested(RuntimeError):
    """Raised when the supervisor should restart the bot process."""


class AlreadyRunningError(RuntimeError):
    """Raised when another bot process already owns the instance lock."""


def is_manual_intervention_pause(exc: Exception) -> bool:
    message = str(exc)
    return any(
        token in message
        for token in (
            "当前页面不是 ads.tiktok.com",
            "登录",
            "短信验证",
            "验证码",
            "滑块验证",
            "手机验证",
            "重新登录",
        )
    )


def wait_for_manual_login_or_verification(
    logger: BotLogger,
    exc: Exception,
    *,
    browser: BrowserManager,
    page: Any,
    target_url: str,
    safety_config: dict[str, Any],
    config: dict[str, Any] | None = None,
) -> str:
    logger.event("paused_login_required", error=str(exc))
    logger.event("manual_intervention_waiting", target_url=target_url)
    browser.ensure_logged_in(page, target_url, safety_config)
    detected_aadvid = str(getattr(browser, "last_detected_aadvid", "") or "") or _detect_page_tiktok_aadvid(
        getattr(browser, "page", None) or page
    )
    if detected_aadvid:
        configured_aadvid = _query_value_from_url(target_url, "aadvid")
        target_url = _replace_query_value(target_url, "aadvid", detected_aadvid)
        if config is not None:
            _persist_tiktok_account_aadvid(config, detected_aadvid, logger)
            if configured_aadvid and configured_aadvid != detected_aadvid:
                logger.event(
                    "account_id_rebound_after_login",
                    configured_aadvid=configured_aadvid,
                    current_aadvid=detected_aadvid,
                    target_url=target_url,
                )
    browser.open_target(target_url)
    logger.event("manual_intervention_resumed", target_url=target_url)
    return target_url


def ensure_tiktok_simplified_chinese(workflow: Any, page: Any, target_url: str) -> Any:
    ensure_language = getattr(workflow, "ensure_simplified_chinese", None)
    if not callable(ensure_language):
        return page
    return ensure_language(page, target_url)


def prepare_tiktok_simplified_chinese(workflow: Any, page: Any, target_url: str) -> Any:
    prepare_language = getattr(workflow, "prepare_simplified_chinese_language_state", None)
    if not callable(prepare_language):
        return page
    return prepare_language(page, target_url)


class SingleInstanceLock:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.file = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.file = self.path.open("a+b")
            self.file.seek(0)
            if self.file.read(1) == b"":
                self.file.seek(0)
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if self.file is not None:
                self.file.close()
            self.file = None
            raise AlreadyRunningError(f"已有机器人实例正在运行: {self.path}") from exc
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.file is None:
            return None
        try:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.file.close()
            self.file = None
        return None


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file) or {}
    if "task" not in config:
        raise ValueError("配置缺少 task 节点")
    config["_config_path"] = str(config_path)
    return config


def resolve_tiktok_target_url(config: dict[str, Any], target_url: str, *, today: date | None = None) -> str:
    workflow_config = config.get("tiktok_ads") or {}
    days = int(workflow_config.get("date_range_days") or 0)
    if days <= 0:
        return target_url

    current_date = today or date.today()
    include_today = bool(workflow_config.get("include_today", True))
    end_date = current_date if include_today else current_date - timedelta(days=1)
    start_date = end_date - timedelta(days=days - 1)

    parsed = urlparse(target_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["st"] = start_date.isoformat()
    query["et"] = end_date.isoformat()
    return urlunparse(parsed._replace(query=urlencode(query)))


def _query_value_from_url(url: str, key: str) -> str:
    try:
        parsed = urlparse(str(url))
    except Exception:
        return ""
    for name, value in parse_qsl(parsed.query, keep_blank_values=True):
        if name == key:
            return value
    return ""


def _replace_query_value(target_url: str, key: str, value: str) -> str:
    parsed = urlparse(target_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query[key] = value
    return urlunparse(parsed._replace(query=urlencode(query)))


def _remove_query_value(target_url: str, key: str) -> str:
    parsed = urlparse(target_url)
    query = [(name, value) for name, value in parse_qsl(parsed.query, keep_blank_values=True) if name != key]
    return urlunparse(parsed._replace(query=urlencode(query)))


def _write_yaml_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    temp_path.replace(path)


def _config_paths_for_account_persist(config: dict[str, Any]) -> list[Path]:
    raw_config_path = str(config.get("_config_path") or "").strip()
    if not raw_config_path:
        return []
    config_path = Path(raw_config_path)
    paths = [config_path]
    parts = [part.lower() for part in config_path.parts]
    if len(config_path.parents) >= 3 and "runtime" in parts and config_path.name.lower() in {"task.yaml", "task.yml"}:
        paths.append(config_path.parent.parent.parent / "config" / "task.yaml")

    unique_paths = []
    seen = set()
    for path in paths:
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique_paths.append(path)
    return unique_paths


def _persist_tiktok_account_aadvid(
    config: dict[str, Any],
    current_aadvid: str,
    logger: BotLogger,
) -> None:
    task_config = config.setdefault("task", {})
    current_url = str(task_config.get("target_url") or "")
    if current_url:
        task_config["target_url"] = _replace_query_value(current_url, "aadvid", current_aadvid)

    for path in _config_paths_for_account_persist(config):
        if not path.exists():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                continue
            data.setdefault("task", {})
            file_url = str(data["task"].get("target_url") or current_url)
            if not file_url:
                continue
            data["task"]["target_url"] = _replace_query_value(file_url, "aadvid", current_aadvid)
            _write_yaml_atomic(path, data)
            logger.event("account_id_config_persisted", path=str(path), aadvid=current_aadvid)
        except Exception as exc:
            logger.event("account_id_config_persist_failed", path=str(path), aadvid=current_aadvid, error=str(exc))


def _page_url(page: Any) -> str:
    try:
        return str(getattr(page, "url", "") or "")
    except Exception:
        return ""


def _detect_page_tiktok_aadvid(page: Any) -> str:
    current_url = _page_url(page)
    aadvid = _query_value_from_url(current_url, "aadvid")
    if aadvid:
        return aadvid

    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return ""
    try:
        candidates = evaluate(
            """() => {
                const urls = [window.location.href];
                for (const element of document.querySelectorAll('a[href*="aadvid="], form[action*="aadvid="]')) {
                    const href = element.getAttribute('href');
                    const action = element.getAttribute('action');
                    if (href) urls.push(new URL(href, window.location.href).href);
                    if (action) urls.push(new URL(action, window.location.href).href);
                    if (urls.length >= 50) break;
                }
                return urls;
            }"""
        )
    except Exception:
        return ""
    if isinstance(candidates, str):
        candidates = [candidates]
    if not isinstance(candidates, list):
        return ""
    for candidate in candidates:
        aadvid = _query_value_from_url(str(candidate), "aadvid")
        if aadvid:
            return aadvid
    return ""


def resolve_current_tiktok_account_target_url(
    browser: BrowserManager,
    page: Any,
    target_url: str,
    safety_config: dict[str, Any],
    logger: BotLogger,
    config: dict[str, Any],
) -> tuple[Any, str]:
    workflow_config = config.get("tiktok_ads") or {}
    if not bool(workflow_config.get("auto_detect_current_account", True)):
        return page, target_url

    configured_aadvid = _query_value_from_url(target_url, "aadvid")
    if not configured_aadvid:
        return page, target_url

    manual_login_completed = bool(getattr(browser, "manual_login_completed", False))
    if not manual_login_completed:
        logger.event(
            "account_config_url_used",
            configured_aadvid=configured_aadvid,
            current_url=_page_url(page),
            target_url=target_url,
        )
        return page, target_url

    cached_aadvid = str(getattr(browser, "last_detected_aadvid", "") or "")
    page_aadvid = _detect_page_tiktok_aadvid(page)
    current_aadvid = cached_aadvid or page_aadvid
    if current_aadvid:
        if current_aadvid == configured_aadvid:
            logger.event("account_id_confirmed_after_login", aadvid=current_aadvid)
            return page, target_url
        rebound_target_url = _replace_query_value(target_url, "aadvid", current_aadvid)
        _persist_tiktok_account_aadvid(config, current_aadvid, logger)
        logger.event(
            "account_id_rebound_after_login",
            configured_aadvid=configured_aadvid,
            current_aadvid=current_aadvid,
            old_target_url=target_url,
            target_url=rebound_target_url,
        )
        return page, rebound_target_url

    logger.event(
        "account_id_detection_required_after_login",
        configured_aadvid=configured_aadvid,
        current_url=_page_url(page),
        target_url=target_url,
    )
    raise WorkflowPauseError(
        f"首次登录后无法识别当前 TikTok 广告账号 aadvid，已停止避免进入全量广告: configured_aadvid={configured_aadvid}"
    )
def runtime_context_payload(config: dict[str, Any], target_url: str) -> dict[str, Any]:
    browser_config = config.get("browser") or {}
    return {
        "config_path": str(config.get("_config_path") or ""),
        "executable_path": str(sys.executable),
        "profile_dir": str(browser_config.get("profile_dir") or ""),
        "profile_source_dir": str(browser_config.get("profile_source_dir") or ""),
        "profile_mode": str(browser_config.get("profile_mode") or ""),
        "target_url": target_url,
        "target_aadvid": _query_value_from_url(target_url, "aadvid"),
    }


def run_monitor(
    config: dict[str, Any],
    *,
    once: bool = False,
    dry_run_override: bool | None = None,
    copy_top3_adgroups: bool = False,
    copy_original_adgroups: bool = False,
    bulk_close_ads: bool = False,
    top_down_campaigns: bool = False,
) -> None:
    task_config = config.get("task") or {}
    browser_config = config.get("browser") or {}
    data_extract_config = config.get("data_extract") or {}
    safety_config = config.get("safety") or {}
    logging_config = config.get("logging") or {}

    base_target_url = str(task_config.get("target_url") or "")
    if not base_target_url:
        raise ValueError("task.target_url 不能为空")

    interval = int(task_config.get("check_interval_seconds") or 60)
    dry_run = bool(task_config.get("dry_run", True)) if dry_run_override is None else dry_run_override
    max_actions_per_day = int(safety_config.get("max_actions_per_day") or 20)
    max_failures = int(safety_config.get("max_failures_before_pause") or 3)
    auto_restart_on_failures = bool(safety_config.get("auto_restart_on_failures", True))
    recovery_delay = int(safety_config.get("workflow_recovery_delay_seconds") or 30)
    timeout_seconds = int(browser_config.get("timeout_seconds") or 30)

    log_dir = Path(config.get("log_dir") or "logs")
    logger = BotLogger(log_dir)
    cleanup_scheduler = LogCleanupScheduler(
        log_dir,
        float(logging_config.get("retention_hours") or 24),
        logger,
    )
    cleanup_scheduler.run_if_due()
    safety_state = SafetyState(Path(config.get("state_file") or "logs/state.json"))
    screenshot_dir = Path(config.get("screenshot_dir") or "logs/screenshots")

    target_url = resolve_tiktok_target_url(config, base_target_url) if task_config.get("workflow") == "tiktok_ads" else base_target_url
    logger.event("bot_start", task_name=task_config.get("name"), target_url=target_url, dry_run=dry_run)
    logger.event("runtime_context", **runtime_context_payload(config, target_url))
    if task_config.get("workflow") == "tiktok_ads":
        campaign_order = "top_down" if top_down_campaigns else "bottom_up"
        checkpoint_store = RoundCheckpointStore(
            Path(config.get("round_checkpoint_file") or "logs/round_checkpoint.json")
        )
        workflow = TikTokAdsWorkflow(
            config,
            logger,
            safety_state,
            screenshot_dir,
            checkpoint_store=checkpoint_store,
        )
        if bulk_close_ads:
            with BrowserManager(browser_config) as browser:
                page = prepare_tiktok_simplified_chinese(workflow, browser.page, target_url)
                page = browser.open_target(target_url)
                while True:
                    try:
                        target_url = resolve_tiktok_target_url(config, base_target_url)
                        browser.ensure_logged_in(page, target_url, safety_config)
                        page, target_url = resolve_current_tiktok_account_target_url(
                            browser,
                            page,
                            target_url,
                            safety_config,
                            logger,
                            config,
                        )
                        page = prepare_tiktok_simplified_chinese(workflow, page, target_url)
                        page = browser.open_target(target_url)
                        page = browser.wait_for_tiktok_ads_ready(
                            page,
                            target_url,
                            safety_config,
                            logger=logger,
                        )
                        page = ensure_tiktok_simplified_chinese(workflow, page, target_url)
                        workflow.run_bulk_close_ads(
                            page,
                            target_url,
                            dry_run=dry_run,
                        )
                        safety_state.reset_failures()
                        return
                    except LoginRequiredError as exc:
                        target_url = wait_for_manual_login_or_verification(
                            logger,
                            exc,
                            browser=browser,
                            page=page,
                            target_url=target_url,
                            safety_config=safety_config,
                            config=config,
                        )
                        continue
                    except WorkflowPauseError as exc:
                        if is_manual_intervention_pause(exc):
                            target_url = wait_for_manual_login_or_verification(
                                logger,
                                exc,
                                browser=browser,
                                page=page,
                                target_url=target_url,
                                safety_config=safety_config,
                                config=config,
                            )
                            continue
                        failures = safety_state.record_failure()
                        logger.event("workflow_paused", error=str(exc), consecutive_failures=failures)
                        raise
                    except Exception as exc:
                        logger.event("bulk_close_ads_failed", error=str(exc))
                        raise
        if copy_top3_adgroups or copy_original_adgroups:
            state_path = (
                config.get("copy_original_state_file")
                if copy_original_adgroups
                else config.get("copy_top3_state_file")
            )
            copy_state_store = CopyRoundStateStore(
                Path(
                    state_path
                    or (
                        "logs/copy_original_state.json"
                        if copy_original_adgroups
                        else "logs/copy_top3_state.json"
                    )
                )
            )
            copy_state_store.start(time.strftime("%Y%m%d_%H%M%S", time.localtime()))
            workflow.copy_state_store = copy_state_store
            with BrowserManager(browser_config) as browser:
                page = prepare_tiktok_simplified_chinese(workflow, browser.page, target_url)
                page = browser.open_target(target_url)
                while True:
                    try:
                        target_url = resolve_tiktok_target_url(config, base_target_url)
                        browser.ensure_logged_in(page, target_url, safety_config)
                        page, target_url = resolve_current_tiktok_account_target_url(
                            browser,
                            page,
                            target_url,
                            safety_config,
                            logger,
                            config,
                        )
                        page = prepare_tiktok_simplified_chinese(workflow, page, target_url)
                        page = browser.open_target(target_url)
                        page = browser.wait_for_tiktok_ads_ready(
                            page,
                            target_url,
                            safety_config,
                            logger=logger,
                        )
                        page = ensure_tiktok_simplified_chinese(workflow, page, target_url)
                        if copy_original_adgroups:
                            copy_state = workflow.run_copy_original_adgroups(
                                page,
                                target_url,
                                dry_run=dry_run,
                            )
                        else:
                            copy_state = workflow.run_copy_top3_adgroups(
                                page,
                                target_url,
                                dry_run=dry_run,
                            )
                        copy_state_store.complete(
                            campaigns_executed=len(getattr(copy_state, "executed_campaigns", set())),
                            copied_adgroups=len(getattr(copy_state, "copied_adgroups", set())),
                        )
                        safety_state.reset_failures()
                        return
                    except LoginRequiredError as exc:
                        target_url = wait_for_manual_login_or_verification(
                            logger,
                            exc,
                            browser=browser,
                            page=page,
                            target_url=target_url,
                            safety_config=safety_config,
                            config=config,
                        )
                        continue
                    except WorkflowPauseError as exc:
                        if is_manual_intervention_pause(exc):
                            target_url = wait_for_manual_login_or_verification(
                                logger,
                                exc,
                                browser=browser,
                                page=page,
                                target_url=target_url,
                                safety_config=safety_config,
                                config=config,
                            )
                            continue
                        failures = safety_state.record_failure()
                        logger.event("workflow_paused", error=str(exc), consecutive_failures=failures)
                        copy_state_store.fail(str(exc))
                        raise
                    except Exception as exc:
                        logger.event(
                            "copy_original_failed" if copy_original_adgroups else "copy_top3_failed",
                            error=str(exc),
                        )
                        copy_state_store.fail(str(exc))
                        raise
        with BrowserManager(browser_config) as browser:
            page = prepare_tiktok_simplified_chinese(workflow, browser.page, target_url)
            page = browser.open_target(target_url)
            while True:
                cleanup_scheduler.run_if_due()
                next_delay = interval
                try:
                    target_url = resolve_tiktok_target_url(config, base_target_url)
                    browser.ensure_logged_in(page, target_url, safety_config)
                    page, target_url = resolve_current_tiktok_account_target_url(
                        browser,
                        page,
                        target_url,
                        safety_config,
                        logger,
                        config,
                    )
                    page = prepare_tiktok_simplified_chinese(workflow, page, target_url)
                    page = browser.open_target(target_url)
                    page = browser.wait_for_tiktok_ads_ready(
                        page,
                        target_url,
                        safety_config,
                        logger=logger,
                    )
                    page = ensure_tiktok_simplified_chinese(workflow, page, target_url)
                    workflow.run_round(page, target_url, dry_run=dry_run, campaign_order=campaign_order)
                    safety_state.reset_failures()
                except LoginRequiredError as exc:
                    target_url = wait_for_manual_login_or_verification(
                        logger,
                        exc,
                        browser=browser,
                        page=page,
                        target_url=target_url,
                        safety_config=safety_config,
                        config=config,
                    )
                    continue
                except WorkflowPauseError as exc:
                    if is_manual_intervention_pause(exc):
                        target_url = wait_for_manual_login_or_verification(
                            logger,
                            exc,
                            browser=browser,
                            page=page,
                            target_url=target_url,
                            safety_config=safety_config,
                            config=config,
                        )
                        continue
                    failures = safety_state.record_failure()
                    logger.event("workflow_paused", error=str(exc), consecutive_failures=failures)
                    if failures >= max_failures:
                        if auto_restart_on_failures:
                            logger.event(
                                "workflow_auto_restart_requested",
                                error=str(exc),
                                consecutive_failures=failures,
                            )
                            raise ProcessRestartRequested(
                                f"连续失败 {failures} 次，请求自动重启: {exc}"
                            ) from exc
                        logger.event(
                            "workflow_recovery_waiting",
                            consecutive_failures=failures,
                            delay_seconds=recovery_delay,
                        )
                        next_delay = recovery_delay
                    else:
                        next_delay = recovery_delay
                except KeyboardInterrupt:
                    logger.event("bot_stop", reason="keyboard_interrupt")
                    raise

                if once:
                    return
                logger.event(
                    "next_round_scheduled",
                    delay_seconds=next_delay,
                    next_run_at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + next_delay)),
                )
                time.sleep(next_delay)
        return

    extractor = DataExtractor(data_extract_config, timeout_seconds=timeout_seconds)
    rule_engine = RuleEngine(config.get("rules") or [])
    executor = ActionExecutor(safety_state, logger, screenshot_dir)

    with BrowserManager(browser_config) as browser:
        page = browser.open_target(base_target_url)
        while True:
            cleanup_scheduler.run_if_due()
            try:
                browser.ensure_logged_in(page, base_target_url, safety_config)
                page = browser.open_target(base_target_url)
                extraction = extractor.extract(page)
                logger.event("check_data", values=extraction.values)

                for decision in rule_engine.evaluate(extraction.values):
                    logger.event(
                        "rule_decision",
                        rule_name=decision.rule_name,
                        should_execute=decision.should_execute,
                        reason=decision.reason,
                    )
                    if not decision.should_execute:
                        continue

                    result = executor.execute(
                        page=page,
                        target_url=base_target_url,
                        decision=decision,
                        field_selectors=extraction.field_selectors,
                        dry_run=dry_run,
                        max_actions_per_day=max_actions_per_day,
                        screenshot_before_action=bool(safety_config.get("screenshot_before_action", True)),
                        screenshot_after_action=bool(safety_config.get("screenshot_after_action", True)),
                        verify_state=lambda: extractor.extract(page).values,
                        timeout_seconds=timeout_seconds,
                    )
                    logger.event("execution_result", status=result.status, message=result.message)

                safety_state.reset_failures()
            except LoginRequiredError as exc:
                wait_for_manual_login_or_verification(
                    logger,
                    exc,
                    browser=browser,
                    page=page,
                    target_url=base_target_url,
                    safety_config=safety_config,
                    config=config,
                )
                continue
            except (ExtractionError, ExecutionError) as exc:
                failures = safety_state.record_failure()
                logger.event("round_error", error=str(exc), consecutive_failures=failures)
                if failures >= max_failures:
                    raise ProcessRestartRequested(
                        f"连续失败 {failures} 次，请求自动重启: {exc}"
                    ) from exc
            except KeyboardInterrupt:
                logger.event("bot_stop", reason="keyboard_interrupt")
                raise

            if once:
                return
            time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TikTok 广告消耗监控机器人")
    parser.add_argument("--config", default="config/task.yaml", help="配置文件路径")
    parser.add_argument("--once", action="store_true", help="只执行一轮检测")
    parser.add_argument("--dry-run", action="store_true", help="强制使用演练模式，不关闭广告")
    parser.add_argument("--copy-top3-adgroups", action="store_true", help="只执行独立广告组前三条复制发布流程")
    parser.add_argument("--copy-original-adgroups", action="store_true", help="复制所有名称不含副本的原始广告组并发布")
    parser.add_argument("--bulk-close-ads", action="store_true", help="按筛选范围批量关闭广告")
    parser.add_argument("--top-down-campaigns", action="store_true", help="推广系列按从上往下顺序执行")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        lock_path = Path(config.get("lock_file") or "logs/bot.lock")
        with SingleInstanceLock(lock_path):
            dry_run_override = True if args.dry_run else None
            run_monitor(
                config,
                once=args.once,
                dry_run_override=dry_run_override,
                copy_top3_adgroups=args.copy_top3_adgroups,
                copy_original_adgroups=args.copy_original_adgroups,
                bulk_close_ads=args.bulk_close_ads,
                top_down_campaigns=args.top_down_campaigns,
            )
    except AlreadyRunningError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"启动失败: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
