from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from profile_cleanup import cleanup_browser_cache


class LoginRequiredError(Exception):
    """Raised when the page requires manual login or verification."""


class BrowserProfileInUseError(Exception):
    """Raised when the configured Chrome profile is locked by normal Chrome."""


DEFAULT_LOGIN_REQUIRED_SELECTORS = (
    'input[type="password"]',
    'input[autocomplete="current-password"]',
    'iframe[src*="login"]',
    'iframe[src*="passport"]',
    'iframe[src*="auth"]',
    '[data-testid*="login"]',
    '[class*="login-container"]',
)

DEFAULT_TIKTOK_READY_SELECTORS = (
    'a[href*="/i18n/manage/campaign"]',
    'a[href*="/manage/campaign"]',
    '[data-testid*="campaign"]',
)


class BrowserManager:
    def __init__(self, browser_config: dict[str, Any]):
        self.config = browser_config
        self.playwright = None
        self.context = None
        self.page = None
        self.last_detected_aadvid = ""
        self.manual_login_completed = False

    def __enter__(self) -> "BrowserManager":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        from playwright.sync_api import sync_playwright

        ensure_profile_available(self.config)
        profile_dir = Path(self.config.get("profile_dir") or "profiles/browser")
        profile_dir.mkdir(parents=True, exist_ok=True)
        if self.config.get("cleanup_cache_on_start", False):
            cleanup_browser_cache(
                profile_dir,
                float(self.config.get("cache_retention_hours") or 24),
            )
        timeout_ms = int(self.config.get("timeout_seconds") or 30) * 1000

        self.playwright = sync_playwright().start()
        self.context = self.playwright.chromium.launch_persistent_context(**build_launch_options(self.config))
        self.context.set_default_timeout(timeout_ms)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()

    def open_target(self, target_url: str):
        page = self._current_page(self.page)
        if page is None:
            raise RuntimeError("浏览器尚未启动")
        self.page = page
        try:
            page.goto(target_url, wait_until="domcontentloaded")
        except Exception as exc:
            if "net::ERR_ABORTED" not in str(exc):
                raise
            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                raise exc
        return page

    def ensure_logged_in(
        self,
        page: Any,
        target_url: str,
        safety_config: dict[str, Any],
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        current_page = self._current_page(page) or page
        if not self.is_login_required(current_page, safety_config):
            return

        if safety_config.get("pause_on_login_required", True):
            poll_seconds = float(safety_config.get("login_wait_poll_seconds", 5))
            timeout_seconds = float(safety_config.get("login_wait_timeout_seconds", 0))
            started_at = time.monotonic()
            print(
                "Detected login or verification page. Complete login in the opened browser; "
                "the program will wait here and continue automatically."
            )
            while self.is_login_required(current_page, safety_config):
                if timeout_seconds > 0 and time.monotonic() - started_at >= timeout_seconds:
                    raise LoginRequiredError("Timed out waiting for manual login or verification")
                sleep(poll_seconds)
                current_page = self._current_page(current_page) or current_page
            detected_aadvid = self._query_value_from_url(self._page_url(current_page), "aadvid")
            if detected_aadvid:
                self.last_detected_aadvid = detected_aadvid
                target_url = self._replace_query_value(target_url, "aadvid", detected_aadvid)
            self.manual_login_completed = True
            self.open_target(target_url)
            current_page = self._current_page(self.page) or page
            if self.is_login_required(current_page, safety_config):
                raise LoginRequiredError("Login or verification page is still detected after manual handling")
            return

        raise LoginRequiredError("Login or verification page detected")

    def is_login_required(self, page: Any, safety_config: dict[str, Any]) -> bool:
        return any(
            self._page_requires_login(candidate, safety_config)
            for candidate in self._candidate_pages(page)
        )

    def _page_requires_login(self, page: Any, safety_config: dict[str, Any]) -> bool:
        configured_selectors = safety_config.get("login_required_selectors") or []
        selectors = [*DEFAULT_LOGIN_REQUIRED_SELECTORS, *configured_selectors]
        for selector in selectors:
            try:
                if page.locator(str(selector)).count() > 0:
                    return True
            except Exception:
                continue

        url = str(getattr(page, "url", "")).lower()
        if any(
            token in url
            for token in (
                "login",
                "signin",
                "sign-in",
                "passport",
                "verify",
                "verification",
                "captcha",
                "/auth/",
                "oauth",
                "sso",
            )
        ):
            return True

        try:
            body_text = page.locator("body").inner_text(timeout=2000)
        except Exception:
            return False

        normalized_body = body_text.lower()
        default_keywords = [
            "登录",
            "短信验证码",
            "验证码",
            "滑块验证",
            "手机验证",
            "重新登录",
            "log in",
            "login",
            "sign in",
            "signin",
            "verification",
            "verify",
            "security check",
            "captcha",
            "welcome to tiktok ads manager",
            "continue with tiktok",
            "scan qr code",
            "phone / email / username",
            "扫码登录",
            "二维码登录",
            "使用手机号/邮箱/用户名",
        ]
        configured_keywords = safety_config.get("login_required_keywords") or []
        keywords = [*default_keywords, *configured_keywords]
        return any(str(keyword).lower() in normalized_body for keyword in keywords)

    def is_tiktok_ads_ready(self, page: Any, safety_config: dict[str, Any]) -> bool:
        current_page = self._current_page(page) or page
        parsed = urlparse(self._page_url(current_page))
        if parsed.netloc.lower() != "ads.tiktok.com" or "/manage/" not in parsed.path.lower():
            return False
        configured_selectors = safety_config.get("target_ready_selectors") or []
        for selector in [*DEFAULT_TIKTOK_READY_SELECTORS, *configured_selectors]:
            try:
                if current_page.locator(str(selector)).count() > 0:
                    return True
            except Exception:
                continue
        try:
            body_text = current_page.locator("body").inner_text(timeout=2000).lower()
        except Exception:
            return False
        return any(
            marker in body_text
            for marker in (
                "推广系列",
                "自定义列",
                "campaign",
                "custom columns",
            )
        )

    def wait_for_tiktok_ads_ready(
        self,
        page: Any,
        target_url: str,
        safety_config: dict[str, Any],
        *,
        logger: Any,
        sleep: Callable[[float], None] = time.sleep,
    ) -> Any:
        poll_seconds = float(safety_config.get("login_wait_poll_seconds", 5))
        timeout_seconds = float(safety_config.get("target_ready_wait_timeout_seconds", 0))
        started_at = time.monotonic()
        waiting_logged = False
        current_page = self._current_page(page) or page
        while True:
            if self.is_login_required(current_page, safety_config):
                self.ensure_logged_in(current_page, target_url, safety_config, sleep=sleep)
                current_page = self._current_page(self.page) or current_page
                continue
            if self.is_tiktok_ads_ready(current_page, safety_config):
                self.page = current_page
                logger.event("target_page_ready", current_url=self._page_url(current_page))
                return current_page
            if timeout_seconds > 0 and time.monotonic() - started_at >= timeout_seconds:
                raise LoginRequiredError("Timed out waiting for TikTok Ads target page to become ready")
            if not waiting_logged:
                logger.event(
                    "target_page_waiting",
                    current_url=self._page_url(current_page),
                    reason="login_or_target_page_not_ready",
                )
                waiting_logged = True
            sleep(poll_seconds)
            current_page = self._current_page(current_page) or current_page

    def _candidate_pages(self, preferred: Any | None) -> list[Any]:
        pages = []
        for candidate in [preferred, self.page, *(getattr(self.context, "pages", []) or [])]:
            if candidate is None or any(candidate is existing for existing in pages):
                continue
            try:
                is_closed = getattr(candidate, "is_closed", None)
                if callable(is_closed) and is_closed():
                    continue
            except Exception:
                continue
            pages.append(candidate)
        return pages

    def _current_page(self, preferred: Any | None) -> Any | None:
        pages = self._candidate_pages(preferred)
        if preferred is not None and any(preferred is candidate for candidate in pages):
            return preferred
        if self.page is not None and any(self.page is candidate for candidate in pages):
            return self.page
        return pages[-1] if pages else None

    @staticmethod
    def _page_url(page: Any) -> str:
        try:
            return str(getattr(page, "url", ""))
        except Exception:
            return ""

    @staticmethod
    def _query_value_from_url(url: str, key: str) -> str:
        try:
            parsed = urlparse(str(url))
        except Exception:
            return ""
        for name, value in parse_qsl(parsed.query, keep_blank_values=True):
            if name == key:
                return value
        return ""

    @staticmethod
    def _replace_query_value(target_url: str, key: str, value: str) -> str:
        parsed = urlparse(target_url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query[key] = value
        return urlunparse(parsed._replace(query=urlencode(query)))

    def close(self) -> None:
        if self.context is not None:
            self.context.close()
            self.context = None
        if self.playwright is not None:
            self.playwright.stop()
            self.playwright = None


def build_launch_options(browser_config: dict[str, Any]) -> dict[str, Any]:
    profile_dir = Path(browser_config.get("profile_dir") or "profiles/browser")
    timeout_ms = int(browser_config.get("timeout_seconds") or 30) * 1000
    options: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": bool(browser_config.get("headless", False)),
        "timeout": timeout_ms,
    }
    if browser_config.get("channel"):
        options["channel"] = str(browser_config["channel"])
    if browser_config.get("args"):
        options["args"] = [str(arg) for arg in browser_config["args"]]
    return options


def ensure_profile_available(browser_config: dict[str, Any], running_chrome_count: int | None = None) -> None:
    process_name = detect_browser_process_name(browser_config)
    if process_name is None:
        return
    count = get_running_browser_process_count(process_name) if running_chrome_count is None else running_chrome_count
    if count <= 0:
        return
    browser_label = "Microsoft Edge" if process_name == "msedge.exe" else "Chrome"
    raise BrowserProfileInUseError(
        f"当前配置正在复用普通 {browser_label} 登录资料，但检测到 {browser_label} 仍在运行。"
        f"请先关闭所有 {browser_label} 窗口和后台进程，再重新启动机器人。"
        f"如果不想关闭 {browser_label}，请把 config/task.yaml 的 browser.profile_dir 改回 profiles/browser，"
        "然后在机器人打开的浏览器里单独登录一次。"
    )


def uses_normal_chrome_profile(browser_config: dict[str, Any]) -> bool:
    profile_dir = str(browser_config.get("profile_dir") or "").replace("\\", "/").lower()
    return profile_dir.endswith("/google/chrome/user data")


def detect_browser_process_name(browser_config: dict[str, Any]) -> str | None:
    profile_dir = str(browser_config.get("profile_dir") or "").replace("\\", "/").lower()
    if profile_dir.endswith("/microsoft/edge/user data"):
        return "msedge.exe"
    if profile_dir.endswith("/google/chrome/user data"):
        return "chrome.exe"
    return None


def get_running_chrome_process_count() -> int:
    return get_running_browser_process_count("chrome.exe")


def get_running_browser_process_count(process_name: str) -> int:
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {process_name}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except Exception:
        return 0
    output = completed.stdout or ""
    return sum(1 for line in output.splitlines() if process_name.lower() in line.lower())
