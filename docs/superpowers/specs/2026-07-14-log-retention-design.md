# 日志保留一天设计

## 目标

自动清理 `logs` 目录中修改时间超过 24 小时的运行日志、广告关闭明细、截图及废弃断点，防止连续运行长期占用磁盘。

## 范围

可清理内容：日期 JSONL 日志、`closed_ads_*.jsonl`、`screenshots` 下的文件和空目录、`round_checkpoint.rejected-*.json`。

永久保护：`state.json`、`round_checkpoint.json`、`bot.lock`、当前进程正在写入且修改时间未超过 24 小时的文件。`profiles` 不在 `logs` 内，也不参与清理。

## 调度与错误处理

程序启动时立即执行一次，连续运行期间最多每小时执行一次。保留时长由 `logging.retention_hours` 配置，默认 `24`。单个文件删除失败时继续处理其他文件，并记录 `log_cleanup_failed`；成功结束记录 `log_cleanup_finished`，包含扫描数、删除文件数、删除目录数和释放字节数。清理异常不得暂停广告工作流。

## 测试

覆盖过期文件删除、受保护文件保留、新文件保留、截图空目录删除、删除失败容错，以及主循环定时触发。
