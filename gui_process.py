from __future__ import annotations

import shutil
import subprocess
import sys
import time
import queue
import threading
import os
from pathlib import Path
from typing import Callable

import yaml


PopenFactory = Callable[..., subprocess.Popen]
TimeFactory = Callable[[], float]
CompletionCheck = Callable[[], bool]
ProcessTreeKiller = Callable[[int], None]


def build_bot_command(root: str | Path, config_path: str | Path, *, mode: str) -> list[str]:
    root_path = Path(root)
    config = Path(config_path)
    core_exe = root_path / "TikTokAdsMonitor.exe"
    if core_exe.exists():
        command = [str(core_exe), "--config", str(config)]
    else:
        python = root_path / ".venv" / "Scripts" / "python.exe"
        main_py = root_path / "main.py"
        command = [str(python if python.exists() else Path(sys.executable)), str(main_py), "--config", str(config)]
    if mode in {"copy_top3", "copy_top3_scheduled"}:
        command.append("--copy-original-adgroups")
    elif mode == "bulk_close_ads":
        command.append("--bulk-close-ads")
    elif mode == "top_down":
        command.append("--top-down-campaigns")
    elif mode != "monitor":
        raise ValueError(f"Unknown run mode: {mode}")
    return command


def prepare_instance_config(
    root: str | Path,
    base_config_path: str | Path,
    *,
    instance_id: str,
    use_shared_profile: bool = False,
    refresh_profile: bool = False,
) -> Path:
    root_path = Path(root)
    base_path = Path(base_config_path)
    data = yaml.safe_load(base_path.read_text(encoding="utf-8")) or {}
    data.setdefault("browser", {})
    instance_log_dir = f"logs/instances/{instance_id}"
    data["log_dir"] = instance_log_dir
    data["lock_file"] = f"{instance_log_dir}/bot.lock"
    data["state_file"] = f"{instance_log_dir}/state.json"
    data["round_checkpoint_file"] = f"{instance_log_dir}/round_checkpoint.json"
    data["copy_top3_state_file"] = f"{instance_log_dir}/copy_top3_state.json"
    data["copy_original_state_file"] = f"{instance_log_dir}/copy_original_state.json"
    data["screenshot_dir"] = f"{instance_log_dir}/screenshots"
    source_profile = str(data["browser"].get("profile_dir") or "profiles/chrome-browser")
    if use_shared_profile:
        data["browser"]["profile_dir"] = source_profile
        data["browser"]["profile_source_dir"] = source_profile
        data["browser"]["profile_mode"] = "shared"
    else:
        target_profile = f"profiles/chrome-browser-{instance_id}"
        _clone_profile(root_path, source_profile, target_profile, refresh_if_stale=refresh_profile)
        data["browser"]["profile_dir"] = target_profile
        data["browser"]["profile_source_dir"] = source_profile
        data["browser"]["profile_mode"] = "isolated"
    runtime_config = root_path / "runtime" / instance_id / "task.yaml"
    runtime_config.parent.mkdir(parents=True, exist_ok=True)
    runtime_config.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return runtime_config


def _clone_profile_once(root: Path, source_profile: str, target_profile: str) -> None:
    _clone_profile(root, source_profile, target_profile, refresh_if_stale=False)


def _clone_profile(root: Path, source_profile: str, target_profile: str, *, refresh_if_stale: bool) -> None:
    source = root / source_profile
    target = root / target_profile
    if not source.exists():
        return
    if target.exists():
        if not refresh_if_stale or profile_tree_mtime(target) >= profile_tree_mtime(source):
            return
        _remove_profile_clone(root, target)
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, ignore=_ignore_chrome_lock_files)


def profile_tree_mtime(path: str | Path) -> float:
    profile_path = Path(path)
    if not profile_path.exists():
        return 0.0
    latest = profile_path.stat().st_mtime
    for child in profile_path.rglob("*"):
        try:
            latest = max(latest, child.stat().st_mtime)
        except OSError:
            continue
    return latest


def _remove_profile_clone(root: Path, target: Path) -> None:
    resolved_root = (root / "profiles").resolve()
    resolved_target = target.resolve()
    if resolved_root not in resolved_target.parents:
        raise RuntimeError(f"Refusing to remove profile outside profiles directory: {target}")
    shutil.rmtree(resolved_target)


def _ignore_chrome_lock_files(directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name.startswith("Singleton")}
    ignored.update({"lockfile", "LOCK", "LOCKFILE"} & set(names))
    return ignored


class BotProcessController:
    def __init__(
        self,
        root: str | Path,
        *,
        popen: PopenFactory = subprocess.Popen,
        tree_killer: ProcessTreeKiller | None = None,
    ) -> None:
        self.root = Path(root)
        self._popen = popen
        self._tree_killer = tree_killer or _kill_process_tree
        self._process = None
        self.mode = ""
        self._output_queue: queue.Queue[str] = queue.Queue()

    def start(self, command: list[str], *, mode: str) -> None:
        if self.is_running():
            raise RuntimeError("task is already running")
        self._process = self._popen(
            command,
            cwd=str(self.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=_creation_flags(),
        )
        self.mode = mode
        output = getattr(self._process, "stdout", None)
        if output is not None:
            threading.Thread(target=self._pump_output, args=(output,), daemon=True).start()

    def stop(self) -> None:
        if self._process is None:
            return
        if self._process.poll() is None:
            pid = getattr(self._process, "pid", None)
            if pid:
                try:
                    self._tree_killer(int(pid))
                except Exception:
                    self._terminate_process()
            else:
                self._terminate_process()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    self._process.kill()
                except Exception:
                    pass
        self._process = None
        self.mode = ""

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def exit_code(self) -> int | None:
        if self._process is None:
            return None
        return self._process.poll()

    def drain_output(self) -> list[str]:
        lines = []
        while True:
            try:
                lines.append(self._output_queue.get_nowait())
            except queue.Empty:
                return lines

    def _pump_output(self, output) -> None:
        try:
            for line in output:
                text = str(line).rstrip("\r\n")
                if text:
                    self._output_queue.put(text)
        except (OSError, ValueError):
            return

    def _terminate_process(self) -> None:
        try:
            self._process.terminate()
        except Exception:
            return


class TaskProcessManager:
    def __init__(
        self,
        root: str | Path,
        *,
        popen: PopenFactory = subprocess.Popen,
        tree_killer: ProcessTreeKiller | None = None,
        now: TimeFactory = time.monotonic,
        restart_delay_seconds: int = 5,
        restart_delay_seconds_by_mode: dict[str, int] | None = None,
        max_restart_delay_seconds: int = 300,
        stable_run_reset_seconds: int = 300,
    ) -> None:
        self.root = Path(root)
        self._popen = popen
        self._tree_killer = tree_killer
        self._now = now
        self._restart_delay_seconds = restart_delay_seconds
        self._restart_delay_seconds_by_mode = {
            str(mode): max(1, int(delay))
            for mode, delay in (restart_delay_seconds_by_mode or {}).items()
        }
        self._max_restart_delay_seconds = max(restart_delay_seconds, max_restart_delay_seconds)
        self._stable_run_reset_seconds = max(1, stable_run_reset_seconds)
        self._controllers: dict[str, BotProcessController] = {}
        self._tasks: dict[str, dict] = {}
        self._mode_locks: dict[str, Path] = {}

    def set_restart_delay(self, mode: str, seconds: int) -> None:
        self._restart_delay_seconds_by_mode[str(mode)] = max(1, int(seconds))

    def start(
        self,
        mode: str,
        command: list[str],
        *,
        auto_restart: bool = False,
        completion_check: CompletionCheck | None = None,
    ) -> None:
        controller = self._controllers.get(mode)
        if controller is None:
            controller = BotProcessController(self.root, popen=self._popen, tree_killer=self._tree_killer)
            self._controllers[mode] = controller
        if controller.is_running():
            raise RuntimeError(f"{mode} is already running")
        lock_path = self._acquire_mode_lock(mode, command)
        try:
            controller.start(command, mode=mode)
            self._write_mode_lock(lock_path, mode, command, child_pid=getattr(controller._process, "pid", None))
        except Exception:
            self._release_mode_lock(mode)
            raise
        self._tasks[mode] = {
            "command": list(command),
            "auto_restart": auto_restart,
            "completion_check": completion_check,
            "manually_stopped": False,
            "exit_handled": False,
            "restart_scheduled": False,
            "next_restart_at": None,
            "exit_code": None,
            "restart_attempt": 0,
            "restart_event": None,
            "started_at": self._now(),
        }

    def stop(self, mode: str) -> None:
        task = self._tasks.get(mode)
        if task is not None:
            task["manually_stopped"] = True
            task["restart_scheduled"] = False
            task["next_restart_at"] = None
            task["restart_event"] = None
        controller = self._controllers.get(mode)
        if controller is not None:
            controller.stop()
        self._release_mode_lock(mode)

    def stop_all(self) -> None:
        for mode in list(self._controllers):
            self.stop(mode)

    def is_running(self, mode: str) -> bool:
        controller = self._controllers.get(mode)
        return bool(controller and controller.is_running())

    def is_active(self, mode: str) -> bool:
        if self.is_running(mode):
            return True
        task = self._tasks.get(mode)
        return bool(task and task.get("restart_scheduled") and not task.get("manually_stopped"))

    def running_modes(self) -> list[str]:
        return [mode for mode, controller in self._controllers.items() if controller.is_running()]

    def drain_output(self) -> list[dict[str, str]]:
        output = []
        for mode, controller in self._controllers.items():
            output.extend({"mode": mode, "line": line} for line in controller.drain_output())
        return output

    def poll_restarts(self) -> list[dict]:
        events = []
        current_time = self._now()
        for mode, task in self._tasks.items():
            controller = self._controllers.get(mode)
            if controller is None or controller.is_running() or task.get("manually_stopped"):
                continue

            exit_code = controller.exit_code()
            if exit_code is None:
                continue

            if task["auto_restart"]:
                completion_check = task.get("completion_check")
                if completion_check is not None and completion_check():
                    task["exit_code"] = exit_code
                    task["exit_handled"] = True
                    task["restart_scheduled"] = False
                    task["next_restart_at"] = None
                    self._release_mode_lock(mode)
                    events.append({"mode": mode, "event": "completed"})
                    continue

                if not task["restart_scheduled"]:
                    normal_cycle = exit_code == 0
                    started_at = float(task.get("started_at") or current_time)
                    if normal_cycle:
                        task["restart_attempt"] = 0
                    else:
                        if current_time - started_at >= self._stable_run_reset_seconds:
                            task["restart_attempt"] = 0
                        task["restart_attempt"] += 1
                    base_restart_delay = self._restart_delay_seconds_by_mode.get(mode, self._restart_delay_seconds)
                    max_restart_delay = max(base_restart_delay, self._max_restart_delay_seconds)
                    restart_delay = min(
                        base_restart_delay * (2 ** max(task["restart_attempt"] - 1, 0)),
                        max_restart_delay,
                    )
                    task["exit_code"] = exit_code
                    task["exit_handled"] = True
                    task["restart_scheduled"] = True
                    task["next_restart_at"] = current_time + restart_delay
                    task["restart_event"] = "next_run_scheduled" if normal_cycle else "restart_scheduled"
                    event = {
                        "mode": mode,
                        "event": task["restart_event"],
                        "exit_code": exit_code,
                        "restart_in_seconds": restart_delay,
                    }
                    if not normal_cycle:
                        event["restart_attempt"] = task["restart_attempt"]
                    events.append(event)
                    continue

                if current_time < task["next_restart_at"]:
                    continue

                controller.start(task["command"], mode=mode)
                task["exit_code"] = None
                task["exit_handled"] = False
                task["restart_scheduled"] = False
                task["next_restart_at"] = None
                task["started_at"] = current_time
                event_name = "next_run_started" if task.get("restart_event") == "next_run_scheduled" else "restarted"
                task["restart_event"] = None
                event = {"mode": mode, "event": event_name}
                if event_name == "restarted":
                    event["restart_attempt"] = task["restart_attempt"]
                events.append(event)
                continue

            if not task["exit_handled"]:
                task["exit_code"] = exit_code
                task["exit_handled"] = True
                self._release_mode_lock(mode)
                events.append({"mode": mode, "event": "exited", "exit_code": exit_code})
        return events

    def _lock_path_for_mode(self, mode: str) -> Path:
        safe_mode = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in str(mode))
        return self.root / "runtime" / "task_locks" / f"{safe_mode}.lock"

    def _acquire_mode_lock(self, mode: str, command: list[str]) -> Path:
        lock_path = self._lock_path_for_mode(mode)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        if lock_path.exists():
            if self._mode_lock_is_stale(lock_path):
                try:
                    lock_path.unlink()
                except OSError:
                    pass
            if lock_path.exists():
                raise RuntimeError(f"{mode} is already running")
        self._write_mode_lock(lock_path, mode, command, child_pid=None)
        self._mode_locks[mode] = lock_path
        return lock_path

    def _write_mode_lock(self, lock_path: Path, mode: str, command: list[str], *, child_pid: int | None) -> None:
        data = {
            "mode": mode,
            "owner_pid": os.getpid(),
            "child_pid": int(child_pid) if child_pid else None,
            "command": list(command),
            "created_at": time.time(),
        }
        lock_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def _release_mode_lock(self, mode: str) -> None:
        lock_path = self._mode_locks.pop(mode, None) or self._lock_path_for_mode(mode)
        try:
            if lock_path.exists():
                lock_path.unlink()
        except OSError:
            pass

    def _mode_lock_is_stale(self, lock_path: Path) -> bool:
        try:
            age_seconds = time.time() - lock_path.stat().st_mtime
        except OSError:
            return True
        if age_seconds < 30:
            return False
        try:
            data = yaml.safe_load(lock_path.read_text(encoding="utf-8")) or {}
        except Exception:
            return age_seconds > 300
        pids = [data.get("owner_pid"), data.get("child_pid")]
        live_pids = [int(pid) for pid in pids if str(pid or "").isdigit() and _process_exists(int(pid))]
        return not live_pids


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_process_tree(pid: int) -> None:
    if sys.platform.startswith("win"):
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    subprocess.run(
        ["kill", "-TERM", str(pid)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
