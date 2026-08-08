# TikTok 广告 11000 粉成本监控机器人

单机版 Python + Playwright 网页自动化机器人。程序复用人工登录后的浏览器 profile，不绕过短信验证码、验证码或滑块验证；检测到登录失效时会暂停并提示人工处理。

当前默认工作流是 `tiktok_ads`：先把自定义列切到 `中视频预设选项`，再按推广系列 -> 广告组 -> 广告执行；推广系列按筛选结果从最后一条开始处理；广告层级关闭 `11000粉成本 >= 45` 且仍在投放的广告。

## 安装

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

默认配置使用本机 Google Chrome：`browser.channel: "chrome"`。如果以后改回 Playwright 自带 Chromium，可以删除 `browser.channel`，并执行：

```powershell
python -m playwright install chromium
```

## 配置

编辑 `config/task.yaml`：

- `task.workflow`：默认 `tiktok_ads`。
- `task.target_url`：TikTok 广告管理平台推广系列页面。
- `task.check_interval_seconds`：每轮轮询间隔。
- `task.dry_run`：默认 `true`。允许安全导航和排序，但不会关闭广告开关。
- `tiktok_ads.follower_cost_close_threshold`：`11000粉成本` 关闭阈值，默认 `45`。
- `tiktok_ads.navigate_in_dry_run`：dry-run 时是否允许点击名称、切换层级和排序，默认 `true`。
- `safety.max_actions_per_day`：每日最大真实点击次数。
- `safety.max_failures_before_pause`：连续失败达到阈值后暂停。
- `logging.retention_hours`：日志、关闭明细和截图保留时长，当前为 `24` 小时。

当前配置使用 Google Chrome 程序，但采用机器人专用资料夹：

```yaml
browser:
  channel: "chrome"
  profile_dir: "profiles/chrome-browser"
```

第一次运行时，需要在机器人打开的 Chrome 窗口里手动登录 TikTok。登录态会保存在 `profiles/chrome-browser`，后续运行会复用。

不要把 `profile_dir` 改成普通 Chrome 的默认目录 `C:/Users/lhd/AppData/Local/Google/Chrome/User Data`。Chrome 会拒绝 Playwright 对默认资料目录开启远程调试，典型错误是：

```text
DevTools remote debugging requires a non-default data directory.
```

如果看到这个错误，把 `profile_dir` 改回 `profiles/chrome-browser`，然后在机器人浏览器里单独登录一次。

## 运行

最方便的方式是双击：

```text
start_menu.bat
```

菜单里可以选择：

- 单轮 dry-run
- 连续 dry-run
- 正式运行
- 打开日志目录

只想快速跑一轮 dry-run，也可以双击：

```text
run_once_dry.bat
```

PowerShell 方式：

```powershell
.\.venv\Scripts\Activate.ps1
python main.py --config config/task.yaml
```

首次运行会打开可视化 Chromium。请手动完成账号登录和短信验证码验证。登录态保存在 `profiles/browser`，后续重启会复用。

建议先只执行一轮 dry-run，检查日志和截图里的识别结果：

```powershell
python main.py --config config/task.yaml --once
```

确认识别正确后，把 `config/task.yaml` 中的 `task.dry_run` 改为 `false`，再正式连续运行。

## 输出

- JSONL 日志：`logs/YYYY-MM-DD.jsonl`
- 本轮审计报告：`logs/round_audit_*_round_*.json`
- 广告跳过决策明细：`logs/ad_decisions_YYYY-MM-DD.jsonl`
- 安全状态：`logs/state.json`
- 当前轮次断点：`logs/round_checkpoint.json`
- 截图：`logs/screenshots/YYYYMMDD/*.png`

程序启动时会立即清理一次日志，连续运行期间每小时检查一次。修改时间超过 `logging.retention_hours` 的运行日志、`closed_ads_*.jsonl`、截图和废弃断点会被删除；`state.json`、`round_checkpoint.json` 和 `bot.lock` 永久保留。

## 异常重启与断点续跑

- 连续模式进程异常退出后，`run.ps1` 和 EXE 便携版菜单会自动重新启动程序。
- 状态为 `running` 的断点会在重启后恢复，程序重新从推广系列列表扫描，并跳过本轮已经检查完成的广告。
- 关闭广告前先写入 `close_started`；如果点击后立即崩溃，重启时发现开关已经关闭，会补记为 `ad_close_recovered_already_off`。如果 TikTok 自定义开关仍无法暴露状态，会补记为 `ad_close_recovered_click_unverified` 并禁止再次点击，避免把已关闭广告重新打开。
- 只有完整扫描并输出轮次汇总后，断点才会标记为 `completed`。正常等待间隔后的下一轮会重新评估全部广告。
- 广告账户、日期范围、dry-run 模式或关闭阈值变化时，旧的运行中断点不会继续使用，并会归档为 `logs/round_checkpoint.rejected-*.json`。

## 安全行为

- 不处理、不识别、不绕过验证码。
- 当前页面不是 `ads.tiktok.com` 时暂停。
- `dry_run=true` 时不关闭广告开关、不计入每日点击次数。
- 只有广告层级、`11000粉成本 >= 45`、状态为 `投放中` 且开关开启时，才允许关闭广告。
- 每轮进入层级处理前会先确认自定义列为 `中视频预设选项`，确保广告层级能读取 `11000粉成本`。
- 找不到层级标签、表格列、`11000粉成本`、登录失效或验证码出现时暂停。
