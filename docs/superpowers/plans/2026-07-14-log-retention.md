# Log Retention Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Keep all generated logs and screenshots for only 24 hours without deleting active safety or checkpoint state.

**Architecture:** Add an isolated log cleanup service using file modification timestamps and an explicit protected-name allowlist. Invoke it at startup and through an hourly monotonic-time scheduler in the monitor loop; cleanup errors are logged and never stop monitoring.

**Tech Stack:** Python 3, pathlib, time, pytest.

### Task 1: Cleanup Service

- [ ] Add failing tests for expiration, protected files, screenshots, empty directories, and deletion errors.
- [ ] Implement `log_cleanup.py` with `cleanup_logs(log_dir, retention_hours, now=None)`.
- [ ] Run focused tests.

### Task 2: Scheduler Integration

- [ ] Add failing tests for startup cleanup and hourly throttling.
- [ ] Integrate cleanup into `main.run_monitor` without changing workflow failure behavior.
- [ ] Add `logging.retention_hours: 24` to configuration and documentation.
- [ ] Run full tests and rebuild the EXE release.
