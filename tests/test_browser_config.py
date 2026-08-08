import pytest

from browser import (
    BrowserProfileInUseError,
    BrowserManager,
    build_launch_options,
    detect_browser_process_name,
    ensure_profile_available,
)


class AbortThenLoadedPage:
    def __init__(self):
        self.url = "about:blank"
        self.wait_calls = []

    def goto(self, target_url, wait_until):
        self.url = "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1"
        raise Exception(
            'Page.goto: net::ERR_ABORTED at "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1"'
        )

    def wait_for_load_state(self, state, timeout):
        self.wait_calls.append((state, timeout))


class TextLocator:
    def __init__(self, text="", count=0):
        self.text = text
        self._count = count

    def count(self):
        return self._count

    def inner_text(self, timeout):
        return self.text


class LoginSignalPage:
    def __init__(self, url="https://ads.tiktok.com", body_text=""):
        self.url = url
        self.body_text = body_text

    def locator(self, selector):
        return TextLocator(self.body_text)


class LoginThenReadyPage(LoginSignalPage):
    def __init__(self):
        super().__init__("https://business.tiktok.com/login", "Log in")
        self.goto_calls = []

    def goto(self, target_url, wait_until):
        self.goto_calls.append((target_url, wait_until))
        self.url = target_url
        self.body_text = "推广系列 Campaign"


class SelectorLoginPage(LoginSignalPage):
    def locator(self, selector):
        count = 1 if selector == 'input[type="password"]' else 0
        return TextLocator(self.body_text, count=count)


class FakeContext:
    def __init__(self, pages):
        self.pages = pages

def test_build_launch_options_includes_channel_and_args():
    options = build_launch_options(
        {
            "profile_dir": "C:/Users/lhd/AppData/Local/Google/Chrome/User Data",
            "headless": False,
            "timeout_seconds": 30,
            "channel": "chrome",
            "args": ["--profile-directory=Default"],
        }
    )

    assert options["channel"] == "chrome"
    assert options["args"] == ["--profile-directory=Default"]
    assert options["user_data_dir"].replace("\\", "/").endswith("Google/Chrome/User Data")


def test_ensure_profile_available_rejects_running_normal_chrome_profile():
    with pytest.raises(BrowserProfileInUseError, match="关闭所有 Chrome"):
        ensure_profile_available(
            {
                "profile_dir": "C:/Users/lhd/AppData/Local/Google/Chrome/User Data",
                "args": ["--profile-directory=Default"],
            },
            running_chrome_count=1,
        )


def test_detect_browser_process_name_for_edge_profile():
    assert (
        detect_browser_process_name(
            {
                "channel": "msedge",
                "profile_dir": "C:/Users/lhd/AppData/Local/Microsoft/Edge/User Data",
            }
        )
        == "msedge.exe"
    )


def test_non_default_chrome_profile_does_not_require_closing_chrome():
    config = {
        "channel": "chrome",
        "profile_dir": "profiles/chrome-browser",
    }

    assert detect_browser_process_name(config) is None
    ensure_profile_available(config, running_chrome_count=10)


def test_open_target_tolerates_abort_after_navigation_started():
    page = AbortThenLoadedPage()
    manager = BrowserManager({})
    manager.page = page

    result = manager.open_target("https://ads.tiktok.com/i18n/manage/campaign?aadvid=1")

    assert result is page
    assert page.wait_calls == [("domcontentloaded", 5000)]


def test_login_detection_recognizes_english_verification_text():
    manager = BrowserManager({})
    page = LoginSignalPage(body_text="Security check Verification required Sign in")

    assert manager.is_login_required(page, {}) is True


def test_login_detection_keeps_default_english_keywords_when_configured_keywords_exist():
    manager = BrowserManager({})
    page = LoginSignalPage(body_text="Security check Verification required Sign in")

    assert manager.is_login_required(page, {"login_required_keywords": ["登录", "验证码"]}) is True


def test_login_detection_recognizes_tiktok_login_intermediate_domains():
    manager = BrowserManager({})
    page = LoginSignalPage(url="https://business.tiktok.com/login")

    assert manager.is_login_required(page, {}) is True


def test_login_detection_does_not_treat_logged_in_business_portal_as_login():
    manager = BrowserManager({})
    page = LoginSignalPage(
        url="https://business.tiktok.com/portal",
        body_text="TikTok Business Center Overview",
    )

    assert manager.is_login_required(page, {}) is False


def test_login_detection_recognizes_same_domain_password_form():
    manager = BrowserManager({})
    page = SelectorLoginPage(
        url="https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        body_text="Welcome to TikTok Ads Manager",
    )

    assert manager.is_login_required(page, {}) is True


def test_login_detection_checks_new_login_tab_in_persistent_context():
    manager = BrowserManager({})
    dashboard = LoginSignalPage(
        url="https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        body_text="推广系列 Campaign",
    )
    login_tab = LoginSignalPage(
        url="https://business.tiktok.com/login",
        body_text="Log in",
    )
    manager.context = FakeContext([dashboard, login_tab])

    assert manager.is_login_required(dashboard, {}) is True


def test_wait_for_tiktok_ads_ready_keeps_waiting_until_page_is_ready(monkeypatch):
    manager = BrowserManager({})
    page = LoginSignalPage(
        url="https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        body_text="Loading",
    )
    manager.page = page
    ready_checks = iter([False, False, True])
    sleeps = []
    events = []
    logger = type("Logger", (), {"event": lambda self, name, **fields: events.append((name, fields))})()
    monkeypatch.setattr(manager, "is_login_required", lambda page, safety_config: False)
    monkeypatch.setattr(manager, "is_tiktok_ads_ready", lambda page, safety_config: next(ready_checks))

    result = manager.wait_for_tiktok_ads_ready(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        {"login_wait_poll_seconds": 0},
        logger=logger,
        sleep=sleeps.append,
    )

    assert result is page
    assert sleeps == [0, 0]
    assert [name for name, _ in events] == ["target_page_waiting", "target_page_ready"]


def test_ensure_logged_in_redirects_to_target_after_manual_login(monkeypatch):
    manager = BrowserManager({})
    page = LoginThenReadyPage()
    manager.page = page
    checks = iter([True, False, False])
    sleeps = []
    monkeypatch.setattr(manager, "is_login_required", lambda page, safety_config: next(checks))

    manager.ensure_logged_in(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        {"login_wait_poll_seconds": 0},
        sleep=sleeps.append,
    )

    assert sleeps == []
    assert page.goto_calls == [("https://ads.tiktok.com/i18n/manage/campaign?aadvid=1", "domcontentloaded")]
    assert page.url == "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1"


def test_ensure_logged_in_preserves_aadvid_from_dashboard_after_manual_login(monkeypatch):
    manager = BrowserManager({})
    page = LoginThenReadyPage()
    manager.page = page
    checks = {"count": 0}

    def login_check(page, safety_config):
        checks["count"] += 1
        if checks["count"] == 1:
            return True
        if page.url == "https://business.tiktok.com/login":
            page.url = "https://ads.tiktok.com/i18n/dashboard?aadvid=9000000000000000001&is_from_login=1"
            page.body_text = "Ads Manager Dashboard"
            return False
        return False

    monkeypatch.setattr(manager, "is_login_required", login_check)

    manager.ensure_logged_in(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000002&st=2026-07-16&et=2026-07-22",
        {"login_wait_poll_seconds": 0},
        sleep=lambda _: None,
    )

    assert page.goto_calls == [
        (
            "https://ads.tiktok.com/i18n/manage/campaign?aadvid=9000000000000000001&st=2026-07-16&et=2026-07-22",
            "domcontentloaded",
        )
    ]
    assert manager.last_detected_aadvid == "9000000000000000001"


def test_ensure_logged_in_waits_without_input_until_login_clears(monkeypatch):
    manager = BrowserManager({})
    page = LoginThenReadyPage()
    manager.page = page
    checks = iter([True, True, False, False])
    sleeps = []
    monkeypatch.setattr(manager, "is_login_required", lambda page, safety_config: next(checks))
    monkeypatch.setattr("builtins.input", lambda: (_ for _ in ()).throw(AssertionError("input must not be called")))

    manager.ensure_logged_in(
        page,
        "https://ads.tiktok.com/i18n/manage/campaign?aadvid=1",
        {"login_wait_poll_seconds": 0},
        sleep=sleeps.append,
    )

    assert sleeps == [0]
    assert page.goto_calls == [("https://ads.tiktok.com/i18n/manage/campaign?aadvid=1", "domcontentloaded")]
