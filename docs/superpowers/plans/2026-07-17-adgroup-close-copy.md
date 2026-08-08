# Adgroup Close And Copy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close ad groups whose ads are all off, then copy and publish those ad groups before the current polling round completes.

**Architecture:** Extend the existing per-round checkpoint state with adgroup action records and a pending copy queue. Evaluate the all-ads-off condition only after a complete ad scan, close the adgroup from the adgroup list, then process pending copies before round summary and checkpoint completion.

**Tech Stack:** Python 3.11, Playwright sync API, pytest, PyInstaller release packaging.

## Global Constraints

- Existing campaign, adgroup, ad safety checks remain higher priority than the new logic.
- Copy must happen before the round is marked complete.
- Already copied and published adgroups must not be copied again after restart.
- New CSV outputs append rows and do not block the workflow when locked.

---

### Task 1: Persist adgroup lifecycle state

**Files:**
- Modify: `round_checkpoint.py`
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: `PollingRoundState.adgroup_records`, `pending_adgroup_copies`, `copied_adgroups`, and mark helpers.

- [ ] Add failing tests for checkpoint restoration of adgroup action state.
- [ ] Add dataclass fields and save/load support.
- [ ] Verify targeted tests pass.

### Task 2: Detect all-off adgroups and close them

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: complete ad scan state and `AdRow.switch_on`.
- Produces: `adgroup_close_actions.csv` append rows and pending copy records.

- [ ] Add failing tests for all-off evaluation and non-trigger cases.
- [ ] Add `_maybe_close_adgroup_after_ads`, `_close_adgroup`, and CSV append.
- [ ] Verify targeted tests pass.

### Task 3: Copy and publish before round completion

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: pending adgroup copy records.
- Produces: `adgroup_copy_actions.csv` append rows and copied state.

- [ ] Add failing tests that `run_round` processes pending copies before summary and checkpoint completion.
- [ ] Add Playwright helpers for row copy, modal confirm, start-now, and publish.
- [ ] Verify targeted tests and full suite pass.

### Task 4: Package release

**Files:**
- Generated: `release/TikTokAdsMonitor.zip`

- [ ] Run full tests through `build_exe.ps1`.
- [ ] Verify release config remains `dry_run: false`.
- [ ] Verify packaged exe responds to `--help`.
