# TikTok 广告监控自动化详细执行流程

本文档说明当前程序从启动、登录、进入 TikTok Ads、筛选、执行任务、输出日志到异常恢复的完整执行链路。

当前配置基准：

```yaml
dry_run: false
check_interval_seconds: 10
bulk_close_campaign_filter: ''
follower_cost_close_threshold: 45
bulk_close_follower_cost_threshold: 45
bulk_close_low_spend_rule_enabled: true
bulk_close_next_run_delay_seconds: 120
recharge_guard_enabled: true
enable_adgroup_copy_publish: false
close_when_switch_unknown: true
max_actions_per_day: 2000
```

说明：

- `dry_run: false` 表示真实运行，会真实执行关闭动作。
- `bulk_close_campaign_filter` 当前为空，运行前必须在 GUI 里填写保存筛选条件关键词。
- 复制发布开关 `enable_adgroup_copy_publish` 当前为关闭，是否真实复制发布取决于 GUI 配置。

## 1. 启动入口

推荐启动：

```text
start_menu.bat
```

也可以直接启动：

```text
TikTokAdsMonitorGUI.exe
```

GUI 打开后，操作人员选择需要执行的任务：

- 复制原始广告组
- 批量关闭广告

GUI 会根据任务类型准备独立运行配置和日志目录，然后拉起后台程序 `TikTokAdsMonitor.exe`。

## 2. 公共启动流程

不管执行哪个任务，都会先走公共前置流程。

### 2.1 读取配置

程序读取：

```text
config/task.yaml
```

主要读取内容：

- TikTok Ads 目标 URL
- 是否演练模式
- Chrome profile 目录
- 筛选条件关键词
- 关闭阈值
- 复制发布开关
- 充值检测配置
- 安全限制

### 2.2 启动 Chrome

程序使用专用 Chrome profile：

```text
profiles/chrome-browser
```

规则：

- 有登录态时，优先复用登录态。
- 没有登录态时，打开登录页等待人工登录。
- 不使用系统 Chrome 默认用户目录。

### 2.3 登录态判断

程序打开目标页面后判断当前是否已经登录。

如果已登录：

1. 继续识别当前广告账户。
2. 进入推广系列页面。

如果未登录：

1. 打开 TikTok 登录页。
2. 等待人工完成登录、验证码、滑块、扫码或安全验证。
3. 登录后自动继续。

当前登录等待配置：

```yaml
login_wait_timeout_seconds: 0
```

含义：可以一直等待人工登录，不会因为等待时间过长自动退出。

### 2.4 广告账户 aadvid 识别

登录后程序会识别当前页面或链接里的 `aadvid`。

处理规则：

1. 如果当前登录账号的 `aadvid` 和配置一致，继续执行。
2. 如果当前登录账号的 `aadvid` 和配置不一致，程序会把当前 `aadvid` 写回配置文件。
3. 如果登录后无法识别 `aadvid`，程序停止，避免进入错误账户或全量广告。

目标是：

```text
有登录态时直接进入配置账号
首次登录或换账号后自动识别并更新账号
识别不到账号时停止，避免误操作
```

### 2.5 语言处理

当前配置：

```yaml
force_simplified_chinese: true
language_switch_timeout_seconds: 60
```

程序会尝试把 TikTok Ads 页面切换或保持为简体中文。

如果语言切换过程中进入登录页，会停止并等待人工登录。

## 3. 保存筛选条件流程

复制原始广告组和批量关闭广告都共用同一个保存筛选条件关键词：

```yaml
bulk_close_campaign_filter
```

当前配置为空：

```yaml
bulk_close_campaign_filter: ''
```

运行前必须在 GUI 里填写。

### 3.1 页面操作逻辑

程序进入推广系列页面后：

1. 点击页面表格里的“搜索并筛选”。
2. 不向输入框输入文字。
3. 等待保存筛选条件下拉列表出现。
4. 用 GUI 里填写的关键词匹配保存筛选条件名称。
5. 点击匹配到的保存筛选条件。
6. 等待表格刷新。

### 3.2 匹配失败处理

如果关键词为空或匹配不到保存筛选条件：

```text
程序停止本轮
不进入全量广告
不执行关闭或复制动作
```

这是防误操作保护。

## 4. 复制原始广告组详细流程

任务入口名称：

```text
复制原始广告组
```

核心目标：

```text
先复制上轮已关停登记的广告组
再扫描当前筛选范围下的原始广告组
按 11000 粉成本阈值关停
登记给下一轮复制
```

### 4.1 进入流程

1. 完成公共登录、账号、语言流程。
2. 进入推广系列页面。
3. 应用保存筛选条件。
4. 读取当前筛选范围下的推广系列数量。
5. 根据推广系列数量推进复制调度计数。

### 4.2 先处理上轮待复制广告组

程序先检查断点和复制状态里是否存在：

```text
pending_adgroup_copies
```

如果存在待复制广告组，则优先处理。

复制流程：

1. 根据上轮记录找到广告组。
2. 勾选广告组行复选框。
3. 点击顶部“复制”按钮。
4. 确认复制弹窗。
5. 进入复制后的广告组编辑页。
6. 设置开始时间为“此刻”。
7. 点击“全部发布”。
8. 标记该广告组复制完成。
9. 写入 `adgroup_copy_original_actions.csv`。

### 4.3 待复制广告组找不到时

如果复制阶段找不到唯一广告组复选框，程序不会强行点击。

当前处理：

1. 记录日志：

```text
adgroup_copy_retry_deferred
```

2. 保留该广告组在待复制队列。
3. 不把任务标成永久失败。
4. 本轮继续执行后续流程。
5. 下轮再次优先重试复制。

### 4.4 切换到广告组页签

处理完上轮待复制队列后：

1. 切换到“广告组”页签。
2. 等待广告组表格加载。
3. 确保使用自定义列预设。
4. 确认 `11000粉成本` 列可见。
5. 点击 `11000粉成本` 降序排序。

如果不能确认降序：

```text
停止本轮
不执行广告组关停
```

### 4.5 广告组扫描规则

程序扫描当前筛选范围下的广告组。

跳过规则：

```text
广告组名称包含“副本” -> 跳过
```

只处理：

```text
广告组名称不包含“副本”的原始广告组
```

### 4.6 原始广告组关停规则

当前复制流程关停阈值：

```yaml
follower_cost_close_threshold: 45
```

判断规则：

```text
原始广告组 11000粉成本 >= 45
并且状态/开关满足可关停条件
则关闭广告组
```

当前配置：

```yaml
close_when_switch_unknown: true
```

含义：

```text
如果开关状态识别不明确，允许继续按规则处理
但真实点击后仍会校验，避免重复乱点
```

### 4.7 关停后登记复制

广告组关停成功后：

1. 写入广告组记录。
2. 标记该广告组为已关停。
3. 加入待复制队列。
4. 持久化到断点文件。
5. 本轮不立即复制这个刚关停的广告组。
6. 下一轮启动时优先复制。

最终顺序：

```text
本轮：关停并登记
下轮：优先复制并发布
```

### 4.8 复制发布开关

当前配置：

```yaml
enable_adgroup_copy_publish: false
```

含义：

- 关闭时：不执行真实复制发布。
- 打开时：会对待复制广告组执行复制、设置此刻、全部发布。

## 5. 批量关闭广告详细流程

任务入口名称：

```text
批量关闭广告
```

核心目标：

```text
在保存筛选条件范围内进入广告页
按广告层规则批量关闭广告
```

### 5.1 进入流程

1. 完成公共登录、账号、语言流程。
2. 进入推广系列页面。
3. 应用保存筛选条件。
4. 检查页面是否出现余额或预算不足提示。

### 5.2 充值检测

当前配置：

```yaml
recharge_guard_enabled: true
recharge_url: https://tt-biz-adm.newrate.net/account
recharge_cooldown_minutes: 30
recharge_wait_poll_seconds: 30
recharge_wait_timeout_minutes: 0
```

如果页面命中余额/预算不足关键词：

1. 打开充值页面。
2. 写入充值事件日志。
3. 停止本轮广告关闭。
4. 不继续关闭广告。

当前程序只负责打开充值页面，不默认执行全自动充值。

### 5.3 切换广告页签

如果未触发充值保护：

1. 切换到“广告”页签。
2. 等待广告表格加载。
3. 确认广告表格处于广告层。
4. 确认 `11000粉成本` 列可见。
5. 点击 `11000粉成本` 降序排序。

如果不能确认降序：

```text
停止本轮
不执行广告关闭
```

### 5.4 广告关闭规则

当前批量关闭阈值：

```yaml
bulk_close_follower_cost_threshold: 45
```

规则 1：

```text
广告 11000粉成本 >= 45
关闭广告
```

当前低消耗规则开启：

```yaml
bulk_close_low_spend_rule_enabled: true
```

规则 2：

```text
0.01 <= 消耗 <= 0.5
并且 11000粉成本 > 阈值 - 5
关闭广告
```

当前阈值是 45，所以规则 2 实际为：

```text
0.01 <= 消耗 <= 0.5
并且 11000粉成本 > 40
关闭广告
```

### 5.5 可关闭状态

批量关闭广告允许处理以下状态：

```text
投放中
部分投放受限
```

如果广告状态不在允许范围内，程序会跳过。

### 5.6 扫描完整性保护

程序要求先确认 `11000粉成本` 降序。

扫描时会：

1. 读取当前可见广告行。
2. 记录已扫描广告。
3. 继续向下滚动表格。
4. 点击下一页，如果存在。
5. 如果总数未扫完，会尝试恢复滚动。
6. 如果仍疑似漏扫，会写入异常日志并停止本轮。

如果已确认降序，并且扫描到的最后一个 `11000粉成本` 已低于可关闭窗口，程序可以判断“可关闭成本范围已覆盖”，避免因为虚拟表格总数显示异常而误判。

### 5.7 输出文件

批量关闭广告会写入：

```text
logs/bulk_close_ads_summary.csv
logs/bulk_close_ads_round_summary.csv
```

内容包括：

- 扫描广告数
- 命中关闭数
- 成功关闭数
- 跳过数
- 失败数
- 是否疑似漏扫
- 是否检测到充值
- 每条广告的关闭/跳过原因

### 5.8 自动下一轮

当前配置：

```yaml
bulk_close_next_run_delay_seconds: 120
```

含义：

```text
批量关闭广告本轮结束后，等待 120 秒再启动下一轮
```

## 6. 普通监控流程

除独立的“复制原始广告组”和“批量关闭广告”入口外，程序仍保留普通监控流程。

普通监控流程使用：

```yaml
check_interval_seconds: 10
```

含义：

```text
每轮结束后等待 10 秒再执行下一轮
```

普通监控会按项目原有的推广系列、广告组、广告层级执行检查和关闭逻辑。当前日常主要使用 GUI 里的两个独立入口。

## 7. 安全和异常恢复

当前安全配置：

```yaml
max_actions_per_day: 2000
max_failures_before_pause: 3
workflow_recovery_delay_seconds: 30
auto_restart_on_failures: true
```

含义：

- 每天最多允许 2000 次动作。
- 连续失败达到 3 次后进入暂停/恢复逻辑。
- 工作流异常恢复等待 30 秒。
- GUI 进程管理器会按任务类型自动拉起下一轮。

## 8. 关键日志事件说明

### 8.1 保存筛选相关

- `bulk_close_campaign_filter_applied`：保存筛选条件已应用。
- `bulk_close_campaign_filter_failed`：保存筛选条件匹配失败。
- `copy_original_campaign_filter_required`：复制入口未配置筛选关键词。
- `bulk_close_campaign_filter_required`：批量关闭入口未配置筛选关键词。

### 8.2 排序相关

- `bulk_close_follower_cost_sort_planned`：准备点击 `11000粉成本` 降序。
- `bulk_close_follower_cost_sort_verified`：降序确认成功。
- `bulk_close_follower_cost_sort_failed`：降序确认失败。
- `copy_original_follower_cost_sort_required`：复制入口未确认降序，停止本轮。

### 8.3 复制原始广告组相关

- `copy_original_adgroups_started`：复制原始广告组任务开始。
- `copy_original_pending_adgroups_due_now`：本轮存在待复制广告组。
- `adgroup_copy_retry_deferred`：复制时没找到唯一复选框，保留下轮重试。
- `copy_original_adgroup_copy_name_skipped`：广告组名称带“副本”，跳过。
- `copy_original_adgroup_threshold_skipped`：广告组未达到阈值，跳过。
- `copy_original_adgroup_threshold_scan_finished`：广告组阈值扫描结束。
- `copy_original_adgroups_finished`：复制原始广告组任务结束。

### 8.4 批量关闭广告相关

- `bulk_close_ads_started`：批量关闭广告开始。
- `bulk_close_ad_planned`：演练模式下计划关闭。
- `bulk_close_ad_skipped`：广告跳过。
- `bulk_close_ad_failed`：广告关闭失败。
- `bulk_close_ads_scan_incomplete`：疑似未完整扫描。
- `bulk_close_ads_finished`：本轮结束。

### 8.5 充值相关

- `recharge_guard_checked`：已检查充值条件。
- `recharge_guard_triggered`：命中余额/预算不足。
- `recharge_page_opened`：充值页面已打开。
- `recharge_event_write_failed`：充值事件写入失败。

## 9. 最终执行顺序总览

### 9.1 复制原始广告组

```text
启动 GUI
-> 启动复制原始广告组任务
-> 读取配置
-> 启动专用 Chrome
-> 复用登录态或等待人工登录
-> 识别 aadvid 并修正配置
-> 确保简体中文
-> 打开推广系列页面
-> 应用保存筛选条件
-> 处理上轮待复制广告组
-> 切换广告组页签
-> 确认 11000粉成本列
-> 点击 11000粉成本降序
-> 扫描广告组
-> 跳过副本广告组
-> 按阈值关闭原始广告组
-> 登记到下轮待复制队列
-> 写日志和断点
-> 本轮结束
```

### 9.2 批量关闭广告

```text
启动 GUI
-> 启动批量关闭广告任务
-> 读取配置
-> 启动专用 Chrome
-> 复用登录态或等待人工登录
-> 识别 aadvid 并修正配置
-> 确保简体中文
-> 打开推广系列页面
-> 应用保存筛选条件
-> 检查余额/预算不足
-> 未触发充值时切换广告页签
-> 确认广告表格 ready
-> 确认 11000粉成本列
-> 点击 11000粉成本降序
-> 扫描广告列表
-> 按规则关闭广告
-> 写明细和本轮汇总
-> 等待 120 秒
-> 自动下一轮
```

## 10. 当前最重要的操作提醒

1. 运行前必须填写“推广系列筛选关键词”。
2. 保存筛选条件必须先在 TikTok Ads 页面里创建好。
3. 复制原始广告组只处理名称不带“副本”的广告组。
4. 批量关闭广告必须确认 `11000粉成本` 降序后才会执行关闭。
5. 当前复制发布开关是关闭的，需要真实复制发布时要在 GUI 里打开。
6. 当前批量关闭广告每轮间隔是 120 秒。
7. 当前普通监控间隔是 10 秒。
8. 当前是 `dry_run: false`，属于真实运行。

