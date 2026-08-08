from pathlib import Path
from io import StringIO
import time

import yaml

from copy_round_state import CopyRoundStateStore
from gui_process import (
    BotProcessController,
    TaskProcessManager,
    build_bot_command,
    prepare_instance_config,
    profile_tree_mtime,
)


class FakeProcess:
    def __init__(self):
        self.exit_code = None
        self.terminated = False
        self.pid = 12345

    def poll(self):
        if self.terminated:
            return 0
        return self.exit_code

    def terminate(self):
        self.terminated = True

    def wait(self, timeout):
        return 0


def test_process_controller_stops_packaged_process_tree(tmp_path):
    process = FakeProcess()
    killed = []

    def fake_kill_tree(pid):
        killed.append(pid)
        process.terminated = True

    controller = BotProcessController(tmp_path, popen=lambda command, **kwargs: process, tree_killer=fake_kill_tree)
    controller.start(["bot.exe"], mode="bulk_close_ads")

    controller.stop()

    assert killed == [12345]
    assert process.terminated is True
    assert controller.is_running() is False


def test_build_bot_command_uses_source_python_when_core_exe_missing(tmp_path):
    root = tmp_path
    python = root / ".venv" / "Scripts" / "python.exe"
    main = root / "main.py"
    config = root / "config" / "task.yaml"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    main.write_text("", encoding="utf-8")
    config.parent.mkdir()
    config.write_text("", encoding="utf-8")

    command = build_bot_command(root, config, mode="copy_top3")

    assert command == [
        str(python),
        str(main),
        "--config",
        str(config),
        "--copy-original-adgroups",
    ]


def test_build_bot_command_uses_copy_top3_flag_for_scheduled_copy_mode(tmp_path):
    root = tmp_path
    exe = root / "TikTokAdsMonitor.exe"
    config = root / "runtime" / "copy_top3_scheduled" / "task.yaml"
    exe.write_text("", encoding="utf-8")
    config.parent.mkdir(parents=True)
    config.write_text("", encoding="utf-8")

    command = build_bot_command(root, config, mode="copy_top3_scheduled")

    assert command == [str(exe), "--config", str(config), "--copy-original-adgroups"]


def test_build_bot_command_prefers_packaged_core_exe(tmp_path):
    root = tmp_path
    exe = root / "TikTokAdsMonitor.exe"
    config = root / "config" / "task.yaml"
    exe.write_text("", encoding="utf-8")
    config.parent.mkdir()
    config.write_text("", encoding="utf-8")

    command = build_bot_command(root, config, mode="monitor")

    assert command == [str(exe), "--config", str(config)]


def test_build_bot_command_adds_top_down_campaign_flag(tmp_path):
    root = tmp_path
    exe = root / "TikTokAdsMonitor.exe"
    config = root / "runtime" / "top_down" / "task.yaml"
    exe.write_text("", encoding="utf-8")
    config.parent.mkdir(parents=True)
    config.write_text("", encoding="utf-8")

    command = build_bot_command(root, config, mode="top_down")

    assert command == [str(exe), "--config", str(config), "--top-down-campaigns"]


def test_build_bot_command_adds_bulk_close_ads_flag(tmp_path):
    root = tmp_path
    exe = root / "TikTokAdsMonitor.exe"
    config = root / "runtime" / "bulk_close_ads" / "task.yaml"
    exe.write_text("", encoding="utf-8")
    config.parent.mkdir(parents=True)
    config.write_text("", encoding="utf-8")

    command = build_bot_command(root, config, mode="bulk_close_ads")

    assert command == [str(exe), "--config", str(config), "--bulk-close-ads"]


def test_prepare_instance_config_isolates_lock_checkpoint_and_browser_profile(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    base_config.parent.mkdir()
    base_config.write_text(
        yaml.safe_dump(
            {
                "task": {"target_url": "https://ads.tiktok.com/i18n/manage/campaign", "dry_run": True},
                "browser": {"profile_dir": "profiles/chrome-browser"},
                "tiktok_ads": {},
                "safety": {},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    runtime_config = prepare_instance_config(root, base_config, instance_id="top_down")
    data = yaml.safe_load(runtime_config.read_text(encoding="utf-8"))

    assert runtime_config == root / "runtime" / "top_down" / "task.yaml"
    assert data["lock_file"] == "logs/instances/top_down/bot.lock"
    assert data["state_file"] == "logs/instances/top_down/state.json"
    assert data["round_checkpoint_file"] == "logs/instances/top_down/round_checkpoint.json"
    assert data["copy_top3_state_file"] == "logs/instances/top_down/copy_top3_state.json"
    assert data["copy_original_state_file"] == "logs/instances/top_down/copy_original_state.json"
    assert data["screenshot_dir"] == "logs/instances/top_down/screenshots"
    assert data["log_dir"] == "logs/instances/top_down"
    assert data["browser"]["profile_dir"] == "profiles/chrome-browser-top_down"


def test_prepare_instance_config_clones_main_profile_once_when_target_missing(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    base_profile = root / "profiles" / "chrome-browser"
    base_profile.mkdir(parents=True)
    (base_profile / "Cookies").write_text("login-cookie", encoding="utf-8")
    (base_profile / "SingletonLock").write_text("locked", encoding="utf-8")
    base_config.parent.mkdir()
    base_config.write_text(
        yaml.safe_dump(
            {
                "task": {"target_url": "https://ads.tiktok.com/i18n/manage/campaign", "dry_run": True},
                "browser": {"profile_dir": "profiles/chrome-browser"},
                "tiktok_ads": {},
                "safety": {},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    prepare_instance_config(root, base_config, instance_id="copy_top3")

    target_profile = root / "profiles" / "chrome-browser-copy_top3"
    assert (target_profile / "Cookies").read_text(encoding="utf-8") == "login-cookie"
    assert not (target_profile / "SingletonLock").exists()


def test_prepare_instance_config_does_not_overwrite_existing_instance_profile(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    base_profile = root / "profiles" / "chrome-browser"
    target_profile = root / "profiles" / "chrome-browser-top_down"
    base_profile.mkdir(parents=True)
    target_profile.mkdir(parents=True)
    (base_profile / "Cookies").write_text("source-cookie", encoding="utf-8")
    (target_profile / "Cookies").write_text("existing-cookie", encoding="utf-8")
    base_config.parent.mkdir()
    base_config.write_text(
        yaml.safe_dump(
            {
                "task": {"target_url": "https://ads.tiktok.com/i18n/manage/campaign", "dry_run": True},
                "browser": {"profile_dir": "profiles/chrome-browser"},
                "tiktok_ads": {},
                "safety": {},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    prepare_instance_config(root, base_config, instance_id="top_down")

    assert (target_profile / "Cookies").read_text(encoding="utf-8") == "existing-cookie"


def test_prepare_instance_config_can_use_main_profile_for_single_task(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    base_config.parent.mkdir()
    base_config.write_text(
        yaml.safe_dump(
            {
                "task": {"target_url": "https://ads.tiktok.com/i18n/manage/campaign", "dry_run": True},
                "browser": {"profile_dir": "profiles/chrome-browser"},
                "tiktok_ads": {},
                "safety": {},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    runtime_config = prepare_instance_config(root, base_config, instance_id="bulk_close_ads", use_shared_profile=True)
    data = yaml.safe_load(runtime_config.read_text(encoding="utf-8"))

    assert data["browser"]["profile_dir"] == "profiles/chrome-browser"


def test_prepare_instance_config_rebuilds_stale_instance_profile_when_requested(tmp_path):
    root = tmp_path
    base_config = root / "config" / "task.yaml"
    base_profile = root / "profiles" / "chrome-browser"
    target_profile = root / "profiles" / "chrome-browser-bulk_close_ads"
    base_profile.mkdir(parents=True)
    target_profile.mkdir(parents=True)
    (base_profile / "Cookies").write_text("fresh-cookie", encoding="utf-8")
    (target_profile / "Cookies").write_text("stale-cookie", encoding="utf-8")
    old_time = time.time() - 1000
    new_time = time.time()
    (target_profile / "Cookies").touch()
    (base_profile / "Cookies").touch()
    import os

    os.utime(target_profile / "Cookies", (old_time, old_time))
    os.utime(target_profile, (old_time, old_time))
    os.utime(base_profile / "Cookies", (new_time, new_time))
    os.utime(base_profile, (new_time, new_time))
    base_config.parent.mkdir()
    base_config.write_text(
        yaml.safe_dump(
            {
                "task": {"target_url": "https://ads.tiktok.com/i18n/manage/campaign", "dry_run": True},
                "browser": {"profile_dir": "profiles/chrome-browser"},
                "tiktok_ads": {},
                "safety": {},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    prepare_instance_config(root, base_config, instance_id="bulk_close_ads", refresh_profile=True)

    assert (target_profile / "Cookies").read_text(encoding="utf-8") == "fresh-cookie"
    assert profile_tree_mtime(target_profile) >= profile_tree_mtime(base_profile) - 1


def test_process_controller_tracks_running_process(tmp_path):
    class FakeProcess:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None if not self.terminated else 0

        def terminate(self):
            self.terminated = True

        def wait(self, timeout):
            return 0

    created = []

    def fake_popen(command, **kwargs):
        created.append((command, kwargs))
        return FakeProcess()

    controller = BotProcessController(tmp_path, popen=fake_popen)
    controller.start(["bot.exe", "--config", "config/task.yaml"], mode="monitor")

    assert controller.is_running() is True
    assert controller.mode == "monitor"
    controller.stop()
    assert controller.is_running() is False
    assert created[0][0] == ["bot.exe", "--config", "config/task.yaml"]


def test_task_process_manager_allows_different_modes_to_run_in_parallel(tmp_path):
    class FakeProcess:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None if not self.terminated else 0

        def terminate(self):
            self.terminated = True

        def wait(self, timeout):
            return 0

    created = []

    def fake_popen(command, **kwargs):
        created.append(command)
        return FakeProcess()

    manager = TaskProcessManager(tmp_path, popen=fake_popen)
    manager.start("monitor", ["bot.exe"])
    manager.start("top_down", ["bot.exe", "--top-down-campaigns"])

    assert manager.running_modes() == ["monitor", "top_down"]
    assert created == [["bot.exe"], ["bot.exe", "--top-down-campaigns"]]

    try:
        manager.start("monitor", ["bot.exe"])
    except RuntimeError as exc:
        assert "monitor" in str(exc)
    else:
        raise AssertionError("same mode should not start twice")


def test_task_process_manager_blocks_same_mode_from_second_gui_instance(tmp_path):
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    first = TaskProcessManager(tmp_path, popen=fake_popen)
    second = TaskProcessManager(tmp_path, popen=fake_popen)

    first.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"])

    try:
        second.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"])
    except RuntimeError as exc:
        assert "bulk_close_ads is already running" in str(exc)
    else:
        raise AssertionError("second GUI instance should not start the same mode")

    assert len(created) == 1


def test_task_process_manager_releases_mode_lock_after_exit_is_handled(tmp_path):
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    first = TaskProcessManager(tmp_path, popen=fake_popen)
    second = TaskProcessManager(tmp_path, popen=fake_popen)

    first.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"], auto_restart=False)
    created[0].exit_code = 0
    assert first.poll_restarts() == [{"mode": "bulk_close_ads", "event": "exited", "exit_code": 0}]

    second.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"])

    assert len(created) == 2


def test_task_process_manager_restarts_auto_restart_mode_after_delay(tmp_path):
    now = [100.0]
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append((command, process))
        return process

    manager = TaskProcessManager(tmp_path, popen=fake_popen, now=lambda: now[0], restart_delay_seconds=5)
    manager.start("monitor", ["bot.exe"], auto_restart=True)
    created[0][1].exit_code = 1

    events = manager.poll_restarts()

    assert events == [
        {
            "mode": "monitor",
            "event": "restart_scheduled",
            "exit_code": 1,
            "restart_in_seconds": 5,
            "restart_attempt": 1,
        }
    ]
    assert len(created) == 1

    now[0] = 104.9
    assert manager.poll_restarts() == []
    assert len(created) == 1

    now[0] = 105.0
    events = manager.poll_restarts()

    assert events == [{"mode": "monitor", "event": "restarted", "restart_attempt": 1}]
    assert len(created) == 2
    assert created[1][0] == ["bot.exe"]


def test_task_process_manager_uses_mode_specific_restart_delay(tmp_path):
    now = [100.0]
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append((command, process))
        return process

    manager = TaskProcessManager(
        tmp_path,
        popen=fake_popen,
        now=lambda: now[0],
        restart_delay_seconds=5,
        restart_delay_seconds_by_mode={"bulk_close_ads": 120},
    )
    manager.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"], auto_restart=True)
    created[0][1].exit_code = 0

    events = manager.poll_restarts()

    assert events[0]["event"] == "next_run_scheduled"
    assert events[0]["restart_in_seconds"] == 120
    now[0] = 219.9
    assert manager.poll_restarts() == []
    now[0] = 220.0
    assert manager.poll_restarts() == [{"mode": "bulk_close_ads", "event": "next_run_started"}]


def test_task_process_manager_can_update_mode_restart_delay(tmp_path):
    now = [100.0]
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append((command, process))
        return process

    manager = TaskProcessManager(
        tmp_path,
        popen=fake_popen,
        now=lambda: now[0],
        restart_delay_seconds=5,
        restart_delay_seconds_by_mode={"bulk_close_ads": 120},
    )
    manager.set_restart_delay("bulk_close_ads", 30)
    manager.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"], auto_restart=True)
    created[0][1].exit_code = 0

    events = manager.poll_restarts()

    assert events[0]["event"] == "next_run_scheduled"
    assert events[0]["restart_in_seconds"] == 30
    now[0] = 129.9
    assert manager.poll_restarts() == []
    now[0] = 130.0
    assert manager.poll_restarts() == [{"mode": "bulk_close_ads", "event": "next_run_started"}]


def test_task_process_manager_keeps_abnormal_restart_event_for_failures(tmp_path):
    now = [100.0]
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append((command, process))
        return process

    manager = TaskProcessManager(tmp_path, popen=fake_popen, now=lambda: now[0], restart_delay_seconds=5)
    manager.start("bulk_close_ads", ["bot.exe", "--bulk-close-ads"], auto_restart=True)
    created[0][1].exit_code = 1

    assert manager.poll_restarts() == [
        {
            "mode": "bulk_close_ads",
            "event": "restart_scheduled",
            "exit_code": 1,
            "restart_in_seconds": 5,
            "restart_attempt": 1,
        }
    ]


def test_task_process_manager_does_not_restart_one_time_mode(tmp_path):
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    manager = TaskProcessManager(tmp_path, popen=fake_popen, restart_delay_seconds=5)
    manager.start("copy_top3", ["bot.exe", "--copy-top3-adgroups"], auto_restart=False)
    created[0].exit_code = 1

    assert manager.poll_restarts() == [{"mode": "copy_top3", "event": "exited", "exit_code": 1}]
    assert len(created) == 1


def test_task_process_manager_manual_stop_disables_restart(tmp_path):
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    manager = TaskProcessManager(tmp_path, popen=fake_popen, restart_delay_seconds=5)
    manager.start("top_down", ["bot.exe", "--top-down-campaigns"], auto_restart=True)
    manager.stop_all()

    assert manager.poll_restarts() == []
    assert len(created) == 1


def test_task_process_manager_restarts_until_completion_state_is_written(tmp_path):
    now = [100.0]
    created = []
    state_path = tmp_path / "copy_top3_state.json"

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    manager = TaskProcessManager(tmp_path, popen=fake_popen, now=lambda: now[0], restart_delay_seconds=5)
    manager.start(
        "copy_top3",
        ["bot.exe", "--copy-top3-adgroups"],
        auto_restart=True,
        completion_check=lambda: CopyRoundStateStore(state_path).is_completed(),
    )
    created[0].exit_code = 1

    assert manager.poll_restarts() == [
        {
            "mode": "copy_top3",
            "event": "restart_scheduled",
            "exit_code": 1,
            "restart_in_seconds": 5,
            "restart_attempt": 1,
        }
    ]
    assert manager.is_active("copy_top3") is True

    now[0] = 105.0
    assert manager.poll_restarts() == [{"mode": "copy_top3", "event": "restarted", "restart_attempt": 1}]
    assert len(created) == 2

    CopyRoundStateStore(state_path).start("run-1")
    CopyRoundStateStore(state_path).complete(campaigns_executed=1, copied_adgroups=3)
    created[1].exit_code = 0

    assert manager.poll_restarts() == [{"mode": "copy_top3", "event": "completed"}]
    assert len(created) == 2


def test_task_process_manager_increases_restart_delay_after_repeated_failures(tmp_path):
    now = [100.0]
    created = []

    def fake_popen(command, **kwargs):
        process = FakeProcess()
        created.append(process)
        return process

    manager = TaskProcessManager(
        tmp_path,
        popen=fake_popen,
        now=lambda: now[0],
        restart_delay_seconds=5,
        max_restart_delay_seconds=60,
    )
    manager.start("monitor", ["bot.exe"], auto_restart=True)
    created[0].exit_code = 1

    first = manager.poll_restarts()
    assert first[0]["restart_in_seconds"] == 5
    assert first[0]["restart_attempt"] == 1

    now[0] = 105.0
    restarted = manager.poll_restarts()
    assert restarted[0]["restart_attempt"] == 1
    created[1].exit_code = 1

    now[0] = 106.0
    second = manager.poll_restarts()
    assert second[0]["restart_in_seconds"] == 10
    assert second[0]["restart_attempt"] == 2


def test_process_controller_captures_child_output(tmp_path):
    class OutputProcess(FakeProcess):
        def __init__(self):
            super().__init__()
            self.stdout = StringIO("first line\nsecond line\n")

    controller = BotProcessController(tmp_path, popen=lambda command, **kwargs: OutputProcess())
    controller.start(["bot.exe"], mode="monitor")

    lines = []
    for _ in range(20):
        lines.extend(controller.drain_output())
        if len(lines) == 2:
            break
        time.sleep(0.01)

    assert lines == ["first line", "second line"]
