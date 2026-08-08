# Operations Console Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a reliable, readable Tkinter operations console with correct recent-log views, per-task process status, controlled restart recovery, and repeatable packaging.

**Architecture:** Keep the existing automation core and executable split. Add focused process-event and log-record interfaces consumed by a reorganized GUI; preserve runtime configuration cloning and workflow checkpoints.

**Tech Stack:** Python 3.11, Tkinter/ttk, Playwright, PyYAML, pytest, PyInstaller.

## Global Constraints

- Do not change TikTok close/copy decision rules or selectors.
- Do not perform real browser actions during verification.
- Do not package login profiles.
- Use test-first changes and preserve all existing tests.

---

### Task 1: Test and packaging baseline

**Files:**
- Create: `pytest.ini`
- Modify: `build_exe.ps1`
- Test: `tests/test_build_exe_script.py`

- [ ] Add a failing test requiring project-only test collection.
- [ ] Add `pytest.ini` with `testpaths = tests` and make the build invoke `pytest tests -q`.
- [ ] Run the build-script test and full project test suite.

### Task 2: Non-interactive pause and restart policy

**Files:**
- Modify: `main.py`
- Modify: `gui_process.py`
- Test: `tests/test_main_tiktok_route.py`
- Test: `tests/test_gui_process.py`

- [ ] Add failing tests proving GUI workflows never call `input()` and restart delays increase after repeated exits.
- [ ] Replace terminal pauses with browser polling or timed recovery events.
- [ ] Add restart attempt, delay, exit code, and running duration fields to process events.
- [ ] Run focused and full tests.

### Task 3: Correct structured log data

**Files:**
- Modify: `gui_log_viewer.py`
- Test: `tests/test_gui_log_viewer.py`

- [ ] Add failing tests for newest-file-by-mtime, newest CSV rows, structured JSON fields, and multi-instance source labels.
- [ ] Implement recent structured record and CSV APIs without loading unrelated old files.
- [ ] Run focused and full tests.

### Task 4: Operations console redesign

**Files:**
- Create: `gui_theme.py`
- Modify: `gui_app.py`
- Modify: `gui_config.py`
- Test: `tests/test_gui_app.py`
- Test: `tests/test_gui_config.py`

- [ ] Add failing tests for task presentation, process-event formatting, and additional operator settings.
- [ ] Add the neutral light theme and grouped settings.
- [ ] Add independent task rows, per-task stop controls, current progress, log filtering, auto-scroll control, and structured result tables.
- [ ] Preserve real-run confirmation and scheduled copy behavior.
- [ ] Run focused and full tests plus GUI self-test.

### Task 5: Runtime storage and release verification

**Files:**
- Modify: `log_cleanup.py`
- Modify: `.gitignore`
- Modify: `USER_MANUAL.md`
- Modify: `build_exe.ps1`
- Test: `tests/test_log_cleanup.py`

- [ ] Add failing tests for safe browser-cache cleanup boundaries and protected runtime state.
- [ ] Add opt-in cache cleanup that never deletes cookies, login data, checkpoints, or current logs.
- [ ] Update operator documentation and ignored generated directories.
- [ ] Run all tests, compile checks, build both executables, and run non-browser smoke tests.

### Task 6: Compiled workflow recovery assessment

**Files:**
- Inspect: `tiktok_workflow_compiled.pyc`
- Inspect: `recovered/`
- Document: `docs/superpowers/specs/2026-07-17-workflow-source-recovery-assessment.md`

- [ ] Inventory available code objects and decompiler outputs.
- [ ] Compare recoverable public interfaces with workflow tests.
- [ ] Keep the compiled module active unless full parity can be proven.
- [ ] Document a safe migration path and remaining blocker.
