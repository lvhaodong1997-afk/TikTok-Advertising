from __future__ import annotations

import argparse
import json
import msvcrt
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import parse_qs, urlparse

from copy_round_state import CopyRoundStateStore
from gui_config import GuiConfigError, GuiConfigValues, load_gui_config, save_gui_config
from gui_log_viewer import read_latest_csv_preview, read_recent_log_records
from gui_process import TaskProcessManager, build_bot_command, prepare_instance_config
from gui_scheduler import CopyTop3IntervalScheduler
from gui_theme import FONT_MONO, PALETTE, apply_theme


LOG_FILES = {
    "广告组复制": "adgroup_copy_actions.csv",
    "复制原始广告组": "adgroup_copy_original_actions.csv",
    "批量关闭广告": "bulk_close_ads_summary.csv",
    "充值守卫": "recharge_events.csv",
}

TASK_DEFINITIONS = [
    ("copy_top3", "复制原始广告组", "按 11000 粉成本关停广告组，下次启动先复制已关停项"),
    ("bulk_close_ads", "批量关闭广告", "筛选范围内按广告层规则批量关闭"),
]

TASK_SETTING_TABS = {
    "copy_top3": "复制规则",
    "bulk_close_ads": "批量关闭",
}

SEVERITY_LABELS = {
    "info": "信息",
    "success": "成功",
    "warning": "警告",
    "error": "异常",
}

BULK_LOW_SPEND_RULE_TEXT = "启用低消耗规则"
BULK_LOW_SPEND_RULE_HELP_TEXT = "消耗 0.01-0.5，且 11000粉成本 > 阈值-5 时关闭广告"

LOG_QUICK_FILTERS = (
    "全部",
    "只看异常",
    "只看关闭成功",
    "只看跳过原因",
    "只看等待/登录",
)

LOG_PRIMARY_LAYOUT = {
    "sidebar_width": 370,
    "sidebar_column_weight": 0,
    "log_column_weight": 1,
    "log_row_weight": 1,
    "task_panel_location": "sidebar",
    "settings_access": "modal",
}


class GuiAlreadyRunningError(RuntimeError):
    pass


class GuiSingleInstanceLock:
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
            raise GuiAlreadyRunningError("操作台已经打开，请不要重复启动") from exc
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


class MonitorGui(tk.Tk):
    def __init__(self, root_dir: Path | None = None) -> None:
        super().__init__()
        self.root_dir = root_dir or app_root()
        self.config_path = self.root_dir / "config" / "task.yaml"
        self.log_dir = self.root_dir / "logs"
        self.process_manager = TaskProcessManager(
            self.root_dir,
            restart_delay_seconds_by_mode={"bulk_close_ads": 120},
        )
        self.title("TikTok 广告监控操作台")
        self.geometry("1360x820")
        self.minsize(1080, 680)
        apply_theme(self)

        self.values = load_gui_config(self.config_path)
        self.vars = self._create_vars(self.values)
        self.copy_top3_scheduler = CopyTop3IntervalScheduler()
        self._configure_copy_top3_scheduler(self.values)
        self.process_manager.set_restart_delay(
            "bulk_close_ads",
            self.values.bulk_close_next_run_delay_seconds,
        )

        self.status_var = tk.StringVar(value="未启动")
        self.mode_var = tk.StringVar(value="无运行任务")
        self.run_badge_var = tk.StringVar()
        self.account_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.severity_var = tk.StringVar(value="全部")
        self.log_quick_filter_var = tk.StringVar(value="全部")
        self.auto_scroll_var = tk.BooleanVar(value=True)
        self.task_status_vars = {mode: tk.StringVar(value="未启动") for mode, _, _ in TASK_DEFINITIONS}
        self.task_result_vars = {mode: tk.StringVar(value="最近结果：暂无") for mode, _, _ in TASK_DEFINITIONS}
        self.last_round_var = tk.StringVar(value="最近一轮：暂无")
        self.task_status_labels: dict[str, ttk.Label] = {}
        self.metric_vars = {
            "bulk_scanned": tk.StringVar(value="0"),
            "bulk_matched": tk.StringVar(value="0"),
            "bulk_closed": tk.StringVar(value="0"),
            "bulk_failed": tk.StringVar(value="0"),
            "errors": tk.StringVar(value="0"),
        }
        self.task_buttons: dict[str, tuple[ttk.Button, ttk.Button]] = {}
        self.settings_notebook: ttk.Notebook | None = None
        self.settings_tabs: dict[str, ttk.Frame] = {}
        self.settings_window: tk.Toplevel | None = None
        self.result_trees: dict[str, ttk.Treeview] = {}

        self._build_ui()
        self._update_header_context()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._refresh_status()
        self._refresh_logs()

    def _create_vars(self, values: GuiConfigValues) -> dict[str, tk.Variable]:
        return {
            "target_url": tk.StringVar(value=values.target_url),
            "check_interval_seconds": tk.StringVar(value=str(values.check_interval_seconds)),
            "dry_run": tk.BooleanVar(value=values.dry_run),
            "date_range_days": tk.StringVar(value=str(values.date_range_days)),
            "follower_cost_close_threshold": tk.StringVar(value=str(values.follower_cost_close_threshold)),
            "bulk_close_campaign_filter": tk.StringVar(value=values.bulk_close_campaign_filter),
            "bulk_close_follower_cost_threshold": tk.StringVar(value=str(values.bulk_close_follower_cost_threshold)),
            "bulk_close_low_spend_rule_enabled": tk.BooleanVar(value=values.bulk_close_low_spend_rule_enabled),
            "bulk_close_next_run_delay_seconds": tk.StringVar(value=str(values.bulk_close_next_run_delay_seconds)),
            "recharge_guard_enabled": tk.BooleanVar(value=values.recharge_guard_enabled),
            "recharge_url": tk.StringVar(value=values.recharge_url),
            "recharge_cooldown_minutes": tk.StringVar(value=str(values.recharge_cooldown_minutes)),
            "recharge_wait_poll_seconds": tk.StringVar(value=str(values.recharge_wait_poll_seconds)),
            "recharge_wait_timeout_minutes": tk.StringVar(value=str(values.recharge_wait_timeout_minutes)),
            "enable_campaign_paid_follow_close": tk.BooleanVar(value=values.enable_campaign_paid_follow_close),
            "campaign_paid_follow_close_threshold": tk.StringVar(value=str(values.campaign_paid_follow_close_threshold)),
            "enable_adgroup_copy_publish": tk.BooleanVar(value=values.enable_adgroup_copy_publish),
            "copy_top_adgroups_per_campaign": tk.StringVar(value=str(values.copy_top_adgroups_per_campaign)),
            "copy_top3_schedule_enabled": tk.BooleanVar(value=values.copy_top3_schedule_enabled),
            "copy_top3_schedule_interval_minutes": tk.StringVar(value=str(values.copy_top3_schedule_interval_minutes)),
            "force_simplified_chinese": tk.BooleanVar(value=values.force_simplified_chinese),
            "language_switch_timeout_seconds": tk.StringVar(value=str(values.language_switch_timeout_seconds)),
            "timeout_seconds": tk.StringVar(value=str(values.timeout_seconds)),
            "max_actions_per_day": tk.StringVar(value=str(values.max_actions_per_day)),
            "retention_hours": tk.StringVar(value=str(values.retention_hours)),
            "max_failures_before_pause": tk.StringVar(value=str(values.max_failures_before_pause)),
            "workflow_recovery_delay_seconds": tk.StringVar(value=str(values.workflow_recovery_delay_seconds)),
            "login_wait_poll_seconds": tk.StringVar(value=str(values.login_wait_poll_seconds)),
            "cleanup_browser_cache": tk.BooleanVar(value=values.cleanup_browser_cache),
            "browser_cache_retention_hours": tk.StringVar(value=str(values.browser_cache_retention_hours)),
        }

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._build_header()

        content = ttk.Frame(self, padding=12)
        content.grid(row=1, column=0, sticky="nsew")
        content.columnconfigure(0, weight=LOG_PRIMARY_LAYOUT["sidebar_column_weight"])
        content.columnconfigure(1, weight=LOG_PRIMARY_LAYOUT["log_column_weight"])
        content.rowconfigure(0, weight=1)

        sidebar = ttk.Frame(content, width=LOG_PRIMARY_LAYOUT["sidebar_width"])
        sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)
        self._build_task_panel(sidebar)

        workspace = ttk.Frame(content)
        workspace.grid(row=0, column=1, sticky="nsew")
        workspace.columnconfigure(0, weight=1)
        workspace.rowconfigure(1, weight=LOG_PRIMARY_LAYOUT["log_row_weight"])
        self._build_metrics_panel(workspace)
        self._build_log_panel(workspace)

    def _build_header(self) -> None:
        header = ttk.Frame(self, style="Header.TFrame", padding=(16, 11))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="TikTok 广告监控操作台", style="HeaderTitle.TLabel").grid(row=0, column=0, rowspan=2, sticky="w")
        ttk.Label(header, textvariable=self.mode_var, style="HeaderMeta.TLabel").grid(row=0, column=1, sticky="e", padx=(20, 12))
        ttk.Label(header, textvariable=self.account_var, style="HeaderMeta.TLabel").grid(row=1, column=1, sticky="e", padx=(20, 12))
        self.run_badge = ttk.Label(header, textvariable=self.run_badge_var, style="Dry.TLabel")
        self.run_badge.grid(row=0, column=2, rowspan=2, sticky="e")

    def _build_config_panel(self, parent: ttk.Frame) -> None:
        notebook = ttk.Notebook(parent)
        self.settings_notebook = notebook
        self.settings_tabs = {}
        notebook.grid(row=2, column=0, sticky="nsew")

        basic = self._settings_tab(notebook, "基础")
        self.settings_tabs["基础"] = basic
        self._add_field(basic, 0, "目标 URL", "target_url")
        self._add_field(basic, 1, "执行间隔（秒）", "check_interval_seconds")
        self._add_field(basic, 2, "统计日期范围（天）", "date_range_days")
        self._add_field(basic, 3, "浏览器超时（秒）", "timeout_seconds")
        ttk.Checkbutton(basic, text="演练模式（不执行关闭或发布）", variable=self.vars["dry_run"]).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(10, 4)
        )

        rules = self._settings_tab(notebook, "关停规则")
        self.settings_tabs["关停规则"] = rules
        self._add_field(rules, 0, "11000 粉成本关闭阈值", "follower_cost_close_threshold")
        ttk.Checkbutton(
            rules,
            text="启用推广系列付费关注数关停",
            variable=self.vars["enable_campaign_paid_follow_close"],
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self._add_field(rules, 2, "付费关注数关闭阈值", "campaign_paid_follow_close_threshold")
        self._add_field(rules, 3, "每日最大动作数", "max_actions_per_day")

        bulk = self._settings_tab(notebook, "批量关闭")
        self.settings_tabs["批量关闭"] = bulk
        self._add_field(bulk, 0, "推广系列筛选关键词", "bulk_close_campaign_filter")
        self._add_field(bulk, 1, "批量关闭 11000 粉成本阈值", "bulk_close_follower_cost_threshold")
        ttk.Checkbutton(
            bulk,
            text=BULK_LOW_SPEND_RULE_TEXT,
            variable=self.vars["bulk_close_low_spend_rule_enabled"],
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Label(
            bulk,
            text=BULK_LOW_SPEND_RULE_HELP_TEXT,
            style="Help.TLabel",
            wraplength=315,
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self._add_field(bulk, 4, "批量关闭每轮间隔（秒）", "bulk_close_next_run_delay_seconds")
        ttk.Checkbutton(
            bulk,
            text="检测到余额/预算不足时打开充值页面",
            variable=self.vars["recharge_guard_enabled"],
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self._add_field(bulk, 6, "充值页面 URL", "recharge_url")
        self._add_field(bulk, 7, "充值页重复打开冷却（分钟）", "recharge_cooldown_minutes")
        self._add_field(bulk, 8, "充值后检测间隔（秒）", "recharge_wait_poll_seconds")
        self._add_field(bulk, 9, "充值等待超时（分钟，0为一直等）", "recharge_wait_timeout_minutes")

        copy = self._settings_tab(notebook, "复制规则")
        self.settings_tabs["复制规则"] = copy
        self._add_field(copy, 0, "复制流程关停阈值（11000粉成本）", "follower_cost_close_threshold")
        ttk.Checkbutton(
            copy,
            text="主监控启用广告组复制发布",
            variable=self.vars["enable_adgroup_copy_publish"],
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Checkbutton(
            copy,
            text="启用定时复制原始广告组",
            variable=self.vars["copy_top3_schedule_enabled"],
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self._add_field(copy, 3, "定时复制间隔（分钟）", "copy_top3_schedule_interval_minutes")

        safety = self._settings_tab(notebook, "安全")
        self.settings_tabs["安全"] = safety
        self._add_field(safety, 0, "连续失败阈值", "max_failures_before_pause")
        self._add_field(safety, 1, "工作流恢复等待（秒）", "workflow_recovery_delay_seconds")
        self._add_field(safety, 2, "登录检测间隔（秒）", "login_wait_poll_seconds")
        ttk.Checkbutton(
            safety,
            text="启动前强制切换简体中文",
            variable=self.vars["force_simplified_chinese"],
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self._add_field(safety, 4, "语言切换等待（秒）", "language_switch_timeout_seconds")
        self._add_field(safety, 5, "日志保留时间（小时）", "retention_hours")
        ttk.Checkbutton(
            safety,
            text="启动时清理浏览器缓存（不清登录态）",
            variable=self.vars["cleanup_browser_cache"],
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self._add_field(safety, 7, "浏览器缓存保留（小时）", "browser_cache_retention_hours")

        buttons = ttk.Frame(parent, style="Surface.TFrame")
        buttons.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        buttons.columnconfigure(0, weight=1)
        ttk.Button(buttons, text="保存配置", style="Primary.TButton", command=self.save_config).grid(row=0, column=0, sticky="ew")

    def _build_settings_window(self, window: tk.Toplevel) -> None:
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)
        content = ttk.Frame(window, style="Surface.TFrame", padding=12)
        content.grid(row=0, column=0, sticky="nsew")
        content.rowconfigure(2, weight=1)
        content.columnconfigure(0, weight=1)
        ttk.Label(content, text="配置参数", style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            content,
            text="先确认真实/演练模式，再填写当前任务需要的参数。保存后启动任务会使用这些配置。",
            style="Muted.TLabel",
            wraplength=450,
        ).grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self._build_config_panel(content)

    def _open_settings_window(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.deiconify()
            self.settings_window.lift()
            self.settings_window.focus_force()
            return
        window = tk.Toplevel(self)
        self.settings_window = window
        window.title("参数配置")
        window.geometry("520x640")
        window.minsize(480, 560)
        window.configure(background=PALETTE["background"])

        window.protocol("WM_DELETE_WINDOW", self._close_settings_window)
        self._build_settings_window(window)

    def _close_settings_window(self) -> None:
        window = self.settings_window
        self.settings_notebook = None
        self.settings_tabs = {}
        self.settings_window = None
        if window is None:
            return
        try:
            if window.winfo_exists():
                window.destroy()
        except tk.TclError:
            return

    @staticmethod
    def _settings_tab(notebook: ttk.Notebook, title: str) -> ttk.Frame:
        frame = ttk.Frame(notebook, style="Surface.TFrame", padding=10)
        frame.columnconfigure(0, weight=1)
        notebook.add(frame, text=title)
        return frame

    def _add_field(self, parent: ttk.Frame, row: int, label: str, key: str) -> None:
        ttk.Label(parent, text=label, style="Muted.TLabel").grid(row=row, column=0, sticky="w", pady=(7, 2))
        ttk.Entry(parent, textvariable=self.vars[key]).grid(row=row, column=1, sticky="ew", padx=(10, 0), pady=(7, 2))
        parent.columnconfigure(1, weight=1)

    def _build_task_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="运行任务", padding=10)
        frame.grid(row=0, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        for row, (mode, label, description) in enumerate(TASK_DEFINITIONS):
            item = ttk.Frame(frame, style="Card.TFrame", padding=(10, 8))
            item.grid(row=row, column=0, sticky="ew", pady=5)
            item.columnconfigure(0, weight=1)
            item.columnconfigure(1, weight=0)
            ttk.Label(item, text=label, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
            status_label = ttk.Label(item, textvariable=self.task_status_vars[mode], style="StatusIdle.TLabel", width=10)
            status_label.grid(row=0, column=1, sticky="e", padx=(8, 0))
            ttk.Label(item, text=description, style="CardMuted.TLabel", wraplength=300).grid(
                row=1, column=0, columnspan=2, sticky="w", pady=(3, 0)
            )
            ttk.Label(item, textvariable=self.task_result_vars[mode], style="CardMuted.TLabel", wraplength=300).grid(
                row=2, column=0, columnspan=2, sticky="w", pady=(2, 0)
            )
            self.task_status_labels[mode] = status_label
            actions = ttk.Frame(item, style="Card.TFrame")
            actions.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
            for column in range(3):
                actions.columnconfigure(column, weight=1)
            settings = ttk.Button(actions, text="参数", command=lambda selected=mode: self.show_task_settings(selected))
            settings.grid(row=0, column=0, sticky="ew", padx=(0, 6))
            start = ttk.Button(actions, text="启动", style="Primary.TButton", command=lambda selected=mode: self.start_task(selected))
            start.grid(row=0, column=1, sticky="ew", padx=(0, 6))
            stop = ttk.Button(actions, text="停止", style="Danger.TButton", command=lambda selected=mode: self.stop_task(selected))
            stop.grid(row=0, column=2, sticky="ew")
            stop.configure(state="disabled")
            self.task_buttons[mode] = (start, stop)

        footer = ttk.Frame(frame, style="Surface.TFrame")
        footer.grid(row=len(TASK_DEFINITIONS), column=0, sticky="ew", pady=(8, 0))
        footer.columnconfigure(0, weight=1)
        footer.columnconfigure(1, weight=1)
        ttk.Label(footer, textvariable=self.status_var, style="Muted.TLabel", wraplength=310).grid(
            row=0, column=0, columnspan=2, sticky="ew"
        )
        ttk.Button(footer, text="停止全部", command=self.stop_all).grid(row=1, column=0, sticky="ew", pady=(6, 0), padx=(0, 6))
        ttk.Button(footer, text="打开日志目录", command=self.open_logs).grid(row=1, column=1, sticky="ew", pady=(6, 0))

    def _build_metrics_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="最近 300 条日志", padding=8)
        frame.grid(row=0, column=0, sticky="ew")
        metrics = [
            ("bulk_scanned", "批量扫描"),
            ("bulk_matched", "命中规则"),
            ("bulk_closed", "成功关闭"),
            ("bulk_failed", "关闭失败"),
            ("errors", "异常"),
        ]
        for column, (key, label) in enumerate(metrics):
            frame.columnconfigure(column, weight=1)
            cell = ttk.Frame(frame, style="Surface.TFrame", padding=(8, 3))
            cell.grid(row=0, column=column, sticky="ew")
            ttk.Label(cell, textvariable=self.metric_vars[key], style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w")
            ttk.Label(cell, text=label, style="Muted.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Label(frame, textvariable=self.last_round_var, style="RoundSummary.TLabel").grid(
            row=1,
            column=0,
            columnspan=len(metrics),
            sticky="ew",
            pady=(8, 0),
        )

    def _build_log_panel(self, parent: ttk.Frame) -> None:
        notebook = ttk.Notebook(parent)
        notebook.grid(row=1, column=0, sticky="nsew", pady=(10, 0))

        live = ttk.Frame(notebook, padding=8)
        live.columnconfigure(0, weight=1)
        live.rowconfigure(1, weight=1)
        tools = ttk.Frame(live)
        tools.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        tools.columnconfigure(4, weight=1)
        ttk.Label(tools, text="快捷").grid(row=0, column=0, padx=(0, 5))
        quick_filter = ttk.Combobox(
            tools,
            textvariable=self.log_quick_filter_var,
            values=LOG_QUICK_FILTERS,
            state="readonly",
            width=12,
        )
        quick_filter.grid(row=0, column=1, padx=(0, 8))
        ttk.Label(tools, text="级别").grid(row=0, column=2, padx=(0, 5))
        severity = ttk.Combobox(tools, textvariable=self.severity_var, values=("全部", "信息", "成功", "警告", "异常"), state="readonly", width=8)
        severity.grid(row=0, column=3, padx=(0, 8))
        ttk.Entry(tools, textvariable=self.search_var).grid(row=0, column=4, sticky="ew")
        ttk.Checkbutton(tools, text="自动滚动", variable=self.auto_scroll_var).grid(row=0, column=5, padx=(8, 0))

        columns = ("time", "severity", "source", "stage", "object", "message")
        self.log_tree = ttk.Treeview(live, columns=columns, show="headings", selectmode="browse")
        headings = {"time": "时间", "severity": "状态", "source": "任务", "stage": "流程", "object": "对象", "message": "摘要"}
        widths = {"time": 78, "severity": 58, "source": 110, "stage": 110, "object": 220, "message": 520}
        for name in columns:
            self.log_tree.heading(name, text=headings[name])
            self.log_tree.column(name, width=widths[name], minwidth=50, stretch=name in {"object", "message"})
        self.log_tree.tag_configure("error", foreground=PALETTE["danger"])
        self.log_tree.tag_configure("warning", foreground=PALETTE["warning"])
        self.log_tree.tag_configure("success", foreground=PALETTE["success"])
        self.log_tree.grid(row=1, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(live, orient="vertical", command=self.log_tree.yview)
        horizontal = ttk.Scrollbar(live, orient="horizontal", command=self.log_tree.xview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal.grid(row=2, column=0, sticky="ew")
        self.log_tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        notebook.add(live, text="实时日志")

        for title in LOG_FILES:
            frame = ttk.Frame(notebook, padding=8)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(0, weight=1)
            tree = ttk.Treeview(frame, show="headings")
            tree.grid(row=0, column=0, sticky="nsew")
            vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
            horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
            vertical.grid(row=0, column=1, sticky="ns")
            horizontal.grid(row=1, column=0, sticky="ew")
            tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
            self.result_trees[title] = tree
            notebook.add(frame, text=title)

    def read_values(self) -> GuiConfigValues:
        return GuiConfigValues(
            target_url=str(self.vars["target_url"].get()).strip(),
            check_interval_seconds=int(str(self.vars["check_interval_seconds"].get()).strip()),
            dry_run=bool(self.vars["dry_run"].get()),
            follower_cost_close_threshold=float(str(self.vars["follower_cost_close_threshold"].get()).strip()),
            bulk_close_campaign_filter=str(self.vars["bulk_close_campaign_filter"].get()).strip(),
            bulk_close_follower_cost_threshold=float(str(self.vars["bulk_close_follower_cost_threshold"].get()).strip()),
            bulk_close_low_spend_rule_enabled=bool(self.vars["bulk_close_low_spend_rule_enabled"].get()),
            bulk_close_next_run_delay_seconds=int(str(self.vars["bulk_close_next_run_delay_seconds"].get()).strip()),
            recharge_guard_enabled=bool(self.vars["recharge_guard_enabled"].get()),
            recharge_url=str(self.vars["recharge_url"].get()).strip(),
            recharge_cooldown_minutes=int(str(self.vars["recharge_cooldown_minutes"].get()).strip()),
            recharge_wait_poll_seconds=int(str(self.vars["recharge_wait_poll_seconds"].get()).strip()),
            recharge_wait_timeout_minutes=int(str(self.vars["recharge_wait_timeout_minutes"].get()).strip()),
            enable_campaign_paid_follow_close=bool(self.vars["enable_campaign_paid_follow_close"].get()),
            campaign_paid_follow_close_threshold=int(str(self.vars["campaign_paid_follow_close_threshold"].get()).strip()),
            enable_adgroup_copy_publish=bool(self.vars["enable_adgroup_copy_publish"].get()),
            copy_top_adgroups_per_campaign=int(str(self.vars["copy_top_adgroups_per_campaign"].get()).strip()),
            copy_top3_schedule_enabled=bool(self.vars["copy_top3_schedule_enabled"].get()),
            copy_top3_schedule_interval_minutes=int(str(self.vars["copy_top3_schedule_interval_minutes"].get()).strip()),
            force_simplified_chinese=bool(self.vars["force_simplified_chinese"].get()),
            language_switch_timeout_seconds=int(str(self.vars["language_switch_timeout_seconds"].get()).strip()),
            timeout_seconds=int(str(self.vars["timeout_seconds"].get()).strip()),
            max_actions_per_day=int(str(self.vars["max_actions_per_day"].get()).strip()),
            date_range_days=int(str(self.vars["date_range_days"].get()).strip()),
            retention_hours=int(str(self.vars["retention_hours"].get()).strip()),
            max_failures_before_pause=int(str(self.vars["max_failures_before_pause"].get()).strip()),
            workflow_recovery_delay_seconds=int(str(self.vars["workflow_recovery_delay_seconds"].get()).strip()),
            login_wait_poll_seconds=int(str(self.vars["login_wait_poll_seconds"].get()).strip()),
            cleanup_browser_cache=bool(self.vars["cleanup_browser_cache"].get()),
            browser_cache_retention_hours=int(str(self.vars["browser_cache_retention_hours"].get()).strip()),
        )

    def save_config(self) -> bool:
        try:
            values = self.read_values()
            save_gui_config(self.config_path, values)
            self.values = values
            self._configure_copy_top3_scheduler(values)
            self.process_manager.set_restart_delay("bulk_close_ads", values.bulk_close_next_run_delay_seconds)
        except (GuiConfigError, ValueError) as exc:
            messagebox.showerror("配置错误", str(exc))
            return False
        self.status_var.set("配置已保存")
        self._update_header_context()
        self._close_settings_window()
        return True

    def _refresh_target_url_from_disk_if_stale(self) -> bool:
        try:
            disk_values = load_gui_config(self.config_path)
        except Exception:
            return False
        current_target = str(self.vars["target_url"].get()).strip()
        loaded_target = str(getattr(self.values, "target_url", "") or "").strip()
        disk_target = str(disk_values.target_url or "").strip()
        if not disk_target or disk_target == current_target:
            return False
        if current_target and current_target != loaded_target:
            return False
        self.vars["target_url"].set(disk_target)
        self.values.target_url = disk_target
        status_var = self.__dict__.get("status_var")
        if status_var is not None:
            status_var.set("宸蹭粠閰嶇疆鏂囦欢鍒锋柊鐩爣 URL")
        if "account_var" in self.__dict__:
            self._update_header_context()
        return True

    def start_task(self, mode: str, *, confirm_live: bool = True) -> bool:
        self._refresh_target_url_from_disk_if_stale()
        if not self.save_config():
            return False
        values = self.read_values()
        if confirm_live and not values.dry_run:
            if not messagebox.askyesno("确认真实运行", _format_live_start_confirmation(mode)):
                return False
        use_shared_profile = _should_use_shared_profile(
            self.process_manager,
            scheduled_modes={"copy_top3_scheduled"},
        )
        runtime_config = prepare_instance_config(
            self.root_dir,
            self.config_path,
            instance_id=mode,
            use_shared_profile=use_shared_profile,
            refresh_profile=not use_shared_profile,
        )
        command = build_bot_command(self.root_dir, runtime_config, mode=mode)
        try:
            self.process_manager.start(
                mode,
                command,
                auto_restart=_should_auto_restart(mode),
                completion_check=self._completion_check_for_mode(mode),
            )
        except Exception as exc:
            messagebox.showerror("启动失败", str(exc))
            return False
        display_mode = "copy_top3" if mode == "copy_top3_scheduled" else mode
        if display_mode in self.task_status_vars:
            self._set_task_status(display_mode, "正在启动")
        self.status_var.set("任务已启动")
        return True

    def stop_task(self, mode: str) -> None:
        self.process_manager.stop(mode)
        if mode in self.task_status_vars:
            self._set_task_status(mode, "已停止，不会自动恢复")
        self.status_var.set(f"{_mode_label(mode)}已停止")

    def stop_all(self) -> None:
        self.process_manager.stop_all()
        for mode in self.task_status_vars:
            self._set_task_status(mode, "已停止，不会自动恢复")
        self.status_var.set("全部任务已停止")
        self.mode_var.set("无运行任务")

    def show_task_settings(self, mode: str) -> None:
        tab_name = TASK_SETTING_TABS.get(mode, "基础")
        self._open_settings_window()
        notebook = self.settings_notebook
        tab = self.settings_tabs.get(tab_name)
        if notebook is not None and tab is not None:
            notebook.select(tab)
        self.status_var.set(f"已切换到{_mode_label(mode)}相关参数")

    def open_logs(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(self.log_dir)

    def _configure_copy_top3_scheduler(self, values: GuiConfigValues) -> None:
        self.copy_top3_scheduler.configure(
            enabled=values.copy_top3_schedule_enabled,
            interval_minutes=values.copy_top3_schedule_interval_minutes,
        )

    def _completion_check_for_mode(self, mode: str):
        if mode not in {"copy_top3", "copy_top3_scheduled"}:
            return None
        state_path = self.root_dir / "logs" / "instances" / mode / "copy_original_state.json"
        return lambda: CopyRoundStateStore(state_path).is_completed()

    def _maybe_start_scheduled_copy_top3(self) -> None:
        if not self.copy_top3_scheduler.should_start(is_running=self.process_manager.is_active("copy_top3_scheduled")):
            return
        if self.start_task("copy_top3_scheduled", confirm_live=False):
            self.copy_top3_scheduler.mark_started()

    def _refresh_status(self) -> None:
        self._maybe_start_scheduled_copy_top3()
        events = self.process_manager.poll_restarts()
        for output in self.process_manager.drain_output():
            output_mode = str(output.get("mode") or "")
            display_mode = "copy_top3" if output_mode == "copy_top3_scheduled" else output_mode
            status = _status_from_output_line(str(output.get("line") or ""))
            if status and display_mode in self.task_status_vars:
                self._set_task_status(display_mode, status)
        running = set(self.process_manager.running_modes())
        active = set(running)
        if self.process_manager.is_active("copy_top3_scheduled"):
            active.add("copy_top3_scheduled")

        for mode, _, _ in TASK_DEFINITIONS:
            active_for_row = mode in active or (mode == "copy_top3" and "copy_top3_scheduled" in active)
            start, stop = self.task_buttons[mode]
            start.configure(state="disabled" if active_for_row else "normal")
            stop.configure(state="normal" if active_for_row else "disabled")
            if mode in running or (mode == "copy_top3" and "copy_top3_scheduled" in running):
                self._set_task_status(mode, "运行中")

        for event in events:
            event_mode = str(event.get("mode") or "")
            display_mode = "copy_top3" if event_mode == "copy_top3_scheduled" else event_mode
            if display_mode in self.task_status_vars:
                self._set_task_status(display_mode, _format_process_event(event).replace(_mode_label(event_mode), "", 1))

        if active:
            labels = [_mode_label(mode) for mode in sorted(active)]
            self.mode_var.set("运行中：" + "、".join(labels))
            self.status_var.set(f"{len(active)} 个任务处于运行或恢复状态")
        elif not events and self.status_var.get() == "任务已启动":
            self.mode_var.set("无运行任务")
        self.after(1000, self._refresh_status)

    def _set_task_status(self, mode: str, text: str) -> None:
        self.task_status_vars[mode].set(text)
        label = self.task_status_labels.get(mode)
        if label is None:
            return
        label.configure(style=_task_status_style(text))

    def _refresh_logs(self) -> None:
        records = read_recent_log_records(self.log_dir, limit=300)
        self._update_metrics(records)
        self._update_task_results(records)
        severity = self.severity_var.get()
        quick_filter = self.log_quick_filter_var.get()
        search = self.search_var.get().strip().lower()
        visible = []
        for record in records:
            if not _log_quick_filter_matches(quick_filter, record):
                continue
            if severity != "全部" and SEVERITY_LABELS.get(record["severity"]) != severity:
                continue
            haystack = _log_record_search_text(record).lower()
            if search and search not in haystack:
                continue
            visible.append(record)
        self._render_log_records(visible)

        for title, filename in LOG_FILES.items():
            self._render_csv_tree(self.result_trees[title], read_latest_csv_preview(self.log_dir, filename, limit=200))
        self.after(2500, self._refresh_logs)

    def _render_log_records(self, records: list[dict[str, str]]) -> None:
        children = self.log_tree.get_children()
        if children:
            self.log_tree.delete(*children)
        for record in records:
            target = " / ".join(item for item in (record["campaign"], record["adgroup"]) if item)
            self.log_tree.insert(
                "",
                "end",
                values=(
                    record["timestamp"][11:19] or record["timestamp"],
                    SEVERITY_LABELS.get(record["severity"], record["severity"]),
                    _mode_label(record["source"]),
                    _log_stage_label(record["event"]),
                    target,
                    _compact_log_message(record),
                ),
                tags=(record["severity"],),
            )
        if records and self.auto_scroll_var.get():
            self.log_tree.see(self.log_tree.get_children()[-1])

    @staticmethod
    def _render_csv_tree(tree: ttk.Treeview, rows: list[list[str]]) -> None:
        children = tree.get_children()
        if children:
            tree.delete(*children)
        if not rows:
            tree.configure(columns=("empty",))
            tree.heading("empty", text="暂无记录")
            tree.column("empty", width=300, stretch=True)
            return
        headers = rows[0]
        columns = tuple(f"c{index}" for index in range(len(headers)))
        tree.configure(columns=columns)
        for column, header in zip(columns, headers):
            tree.heading(column, text=header)
            tree.column(column, width=max(110, min(280, len(header) * 18)), stretch=True)
        for row in rows[1:]:
            tree.insert("", "end", values=row)

    def _update_metrics(self, records: list[dict[str, str]]) -> None:
        latest_bulk_close = next(
            (record for record in reversed(records) if record.get("event") == "bulk_close_ads_finished"),
            None,
        )
        if latest_bulk_close:
            self.metric_vars["bulk_scanned"].set(str(_record_int(latest_bulk_close, "scanned_ads")))
            self.metric_vars["bulk_matched"].set(str(_record_int(latest_bulk_close, "matched_ads")))
            self.metric_vars["bulk_closed"].set(str(_record_int(latest_bulk_close, "closed_ads")))
            self.metric_vars["bulk_failed"].set(str(_record_int(latest_bulk_close, "failed_ads")))
        else:
            self.metric_vars["bulk_scanned"].set("0")
            self.metric_vars["bulk_matched"].set("0")
            self.metric_vars["bulk_closed"].set("0")
            self.metric_vars["bulk_failed"].set("0")
        self.metric_vars["errors"].set(str(sum(record["severity"] == "error" for record in records)))

    def _update_task_results(self, records: list[dict[str, str]]) -> None:
        for record in reversed(records):
            event = record["event"]
            if event == "bulk_close_ads_finished":
                status = _status_from_record(record)
                self.task_result_vars["bulk_close_ads"].set(f"最近结果：{status}")
                self.last_round_var.set(f"最近一轮：{status}")
                return
            if event in {"round_execution_summary", "copy_top_adgroups_finished", "copy_original_adgroups_finished"}:
                source = str(record.get("source") or "")
                mode = "copy_top3" if "copy" in event else source
                if mode in self.task_result_vars:
                    self.task_result_vars[mode].set("最近结果：本轮已完成")
                self.last_round_var.set(f"最近一轮：{_mode_label(mode)} 本轮已完成")
                return

    def _update_header_context(self) -> None:
        dry_run = bool(self.vars["dry_run"].get())
        self.run_badge_var.set("演练模式" if dry_run else "真实运行")
        self.run_badge.configure(style="Dry.TLabel" if dry_run else "Live.TLabel")
        self.account_var.set(f"广告账户：{_account_id(str(self.vars['target_url'].get()))}")

    def _on_close(self) -> None:
        if self.process_manager.running_modes():
            if not messagebox.askyesno("关闭操作台", "仍有任务正在运行。关闭操作台并停止全部任务？"):
                return
            self.process_manager.stop_all()
        self.destroy()


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _account_id(target_url: str) -> str:
    values = parse_qs(urlparse(target_url).query).get("aadvid") or []
    if not values:
        return "未识别"
    account_id = values[0]
    if len(account_id) <= 8:
        return account_id
    return f"{account_id[:4]}...{account_id[-4:]}"


def _format_live_start_confirmation(mode: str) -> str:
    return (
        f"本次将真实执行：{_mode_label(mode)}。\n\n"
        "程序可能会真实关闭广告或发布复制结果，不是演练。确认启动？"
    )


def _language_switch_failure_status(record: dict) -> str:
    details = record.get("result") or record.get("last_result") or record
    if not isinstance(details, dict):
        details = {}
    reason = str(details.get("reason") or details.get("action") or record.get("reason") or record.get("action") or "")
    if reason in {"business_menu_not_opened", "open_business_launcher", "language_launcher_not_found"}:
        return "语言切换失败：左上角入口未打开菜单"
    if reason == "user_more_button_not_found":
        return "语言切换失败：账号卡片更多按钮未找到"
    if reason in {"language_menu_item_not_found", "language_dialog_not_found", "simplified_chinese_option_not_found"}:
        return "语言切换失败：语言菜单未找到简体中文选项"
    return "语言切换失败：请查看截图和日志"


def _status_from_record(record: dict) -> str | None:
    event = str(record.get("event") or "")
    if event in {"tiktok_language_switch_failed", "tiktok_language_switch_step_failed"}:
        return _language_switch_failure_status(record)
    if event == "bulk_close_ads_incomplete":
        scanned = _record_int(record, "scanned_ads")
        total = _record_int(record, "total_ads")
        return f"本轮未完整：扫描 {scanned}/{total}，将重新拉起扫描"
    if event == "bulk_close_ads_finished":
        if _record_bool(record, "recharge_required"):
            return "本轮停止：检测到余额/预算不足，已打开充值页"
        scanned = _record_int(record, "scanned_ads")
        closed = _record_int(record, "closed_ads")
        failed = _record_int(record, "failed_ads")
        suspected = _record_bool(record, "suspected_missing")
        return f"本轮完成：扫描 {scanned}，关闭 {closed}，失败 {failed}，疑似漏扫 {'是' if suspected else '否'}"
    if event in {"round_execution_summary", "copy_top_adgroups_finished", "copy_original_adgroups_finished"}:
        return "本轮已完成"
    return None


def _status_from_output_line(line: str) -> str | None:
    try:
        record = json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(record, dict):
        return None
    event = str(record.get("event") or "")
    if event in {"manual_intervention_waiting", "paused_login_required"}:
        return "等待登录或验证"
    if event == "manual_intervention_resumed":
        return "登录完成，正在恢复"
    if event == "target_page_waiting":
        return "等待登录或推广页面就绪"
    if event == "target_page_ready":
        return "推广页面已就绪"
    if event == "recharge_guard_triggered":
        return "检测到余额/预算不足，正在打开充值页"
    if event == "recharge_page_opened":
        return "充值页面已打开"
    if event == "recharge_waiting":
        return "等待充值：充值页已打开"
    if event == "recharge_resolved":
        return "充值提示已消失，等待下一轮"
    if event == "recharge_wait_timeout":
        return "充值等待超时，本轮停止"
    if event in {"tiktok_language_switch_failed", "tiktok_language_switch_step_failed"}:
        return _language_switch_failure_status(record)
    if event in {"workflow_paused", "round_error", "copy_top3_failed", "copy_original_failed"}:
        message = str(record.get("error") or record.get("message") or "运行异常")
        return f"异常：{message[:60]}"
    if event == "workflow_auto_restart_requested":
        return "异常恢复处理中"
    if event in {
        "round_execution_summary",
        "copy_top_adgroups_finished",
        "copy_original_adgroups_finished",
        "bulk_close_ads_finished",
        "bulk_close_ads_incomplete",
    }:
        return _status_from_record(record)
    return None


def _record_int(record: dict, key: str) -> int:
    try:
        return int(float(record.get(key) or 0))
    except (TypeError, ValueError):
        return 0


def _record_bool(record: dict, key: str) -> bool:
    value = record.get(key)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "是"}


def _log_quick_filter_matches(filter_name: str, record: dict) -> bool:
    if filter_name in {"", "全部"}:
        return True
    event = str(record.get("event") or "")
    severity = str(record.get("severity") or "")
    message = str(record.get("message") or "")
    if filter_name == "只看异常":
        return severity == "error" or "异常" in message or "失败" in message
    if filter_name == "只看关闭成功":
        return event in {"ad_closed", "bulk_close_ad_closed", "ad_switch_close_verified"}
    if filter_name == "只看跳过原因":
        return "skipped" in event or "跳过" in message
    if filter_name == "只看等待/登录":
        return event in {
            "manual_intervention_waiting",
            "paused_login_required",
            "target_page_waiting",
            "manual_intervention_resumed",
        } or "等待" in message or "登录" in message
    return True


def _log_record_search_text(record: dict) -> str:
    parts: list[str] = []
    for value in record.values():
        if isinstance(value, (dict, list, tuple)):
            parts.append(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        elif value is None:
            continue
        else:
            parts.append(str(value))
    return " ".join(parts)


def _log_stage_label(event: str) -> str:
    normalized = str(event or "").lower()
    if "language" in normalized:
        return "语言切换"
    if normalized.startswith("bulk_close") or "ad_table_guard" in normalized:
        return "批量关闭"
    if "recharge" in normalized:
        return "充值"
    if "login" in normalized or "manual_intervention" in normalized or "target_page" in normalized:
        return "登录/页面"
    if "copy" in normalized or "adgroup_copy" in normalized:
        return "广告组复制"
    if "restart" in normalized:
        return "自动恢复"
    if "finished" in normalized or "summary" in normalized:
        return "本轮结果"
    if "start" in normalized or "runtime_context" in normalized:
        return "启动"
    if "paused" in normalized or "failed" in normalized or "error" in normalized:
        return "异常"
    return "运行"


def _compact_log_message(record: dict, *, limit: int = 150) -> str:
    status = _status_from_record(record)
    if status:
        text = status
    else:
        text = str(record.get("message") or record.get("event") or "")
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _should_auto_restart(mode: str) -> bool:
    return mode in {"monitor", "top_down", "copy_top3", "copy_top3_scheduled", "bulk_close_ads"}


def _should_use_shared_profile(process_manager, *, scheduled_modes: set[str] | None = None) -> bool:
    active = set(process_manager.running_modes())
    for mode in scheduled_modes or set():
        if process_manager.is_active(mode):
            active.add(mode)
    return not active


def _task_status_style(text: str) -> str:
    if "异常" in text or "失败" in text:
        return "StatusError.TLabel"
    if "运行中" in text or "启动" in text or "恢复" in text:
        return "StatusRunning.TLabel"
    if "下一轮" in text or "等待" in text or "本轮已完成" in text:
        return "StatusWaiting.TLabel"
    if "已停止" in text or "未启动" in text:
        return "StatusIdle.TLabel"
    if "完成" in text:
        return "StatusSuccess.TLabel"
    return "StatusIdle.TLabel"


def _format_process_event(event: dict) -> str:
    mode = str(event.get("mode") or "")
    label = _mode_label(mode)
    event_name = event.get("event")
    if event_name == "next_run_scheduled":
        seconds = int(event.get("restart_in_seconds") or 0)
        return f"{label}本轮已完成，下一轮将在{seconds}秒后执行"
    if event_name == "restart_scheduled":
        seconds = int(event.get("restart_in_seconds") or 0)
        attempt = int(event.get("restart_attempt") or 0)
        if attempt:
            return f"{label}异常退出，第{attempt}次恢复将在{seconds}秒后执行"
        return f"{label}异常退出，{seconds}秒后重启"
    if event_name == "next_run_started":
        return f"{label}下一轮已启动"
    if event_name == "restarted":
        return f"{label}已自动重启"
    if event_name == "completed":
        return f"{label}本轮已完成"
    if event_name == "exited":
        code = event.get("exit_code")
        return f"{label}已结束" if code in (None, 0) else f"{label}异常结束（代码 {code}）"
    return f"{label}状态已更新"


def _mode_label(mode: str) -> str:
    return {
        "monitor": "正常监控（从下往上）",
        "top_down": "正常监控（从上往下）",
        "copy_top3": "复制原始广告组",
        "copy_top3_scheduled": "定时复制原始广告组",
        "bulk_close_ads": "批量关闭广告",
        "main": "主进程",
    }.get(mode, mode)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TikTok 广告监控操作台")
    parser.add_argument("--self-test", action="store_true", help="验证 GUI 依赖可导入")
    args = parser.parse_args(argv)
    if args.self_test:
        load_gui_config(app_root() / "config" / "task.yaml")
        return 0
    try:
        with GuiSingleInstanceLock(app_root() / "runtime" / "gui.lock"):
            app = MonitorGui()
            app.mainloop()
    except GuiAlreadyRunningError as exc:
        try:
            messagebox.showwarning("操作台已打开", str(exc))
        except Exception:
            print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
