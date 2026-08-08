# Round Checkpoint Resume Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist an in-progress TikTok Ads polling round so a restarted process rescans from the campaign list while skipping ads already completed in that logical round.

**Architecture:** Add a focused `round_checkpoint.py` module that owns schema validation, context fingerprints, atomic persistence, and lifecycle transitions. `TikTokAdsWorkflow` receives a checkpoint-backed `PollingRoundState`; it persists only after stable milestones and completes the checkpoint only after the full round summary is emitted.

**Tech Stack:** Python 3, dataclasses, JSON, pathlib, hashlib, pytest, Playwright-based existing workflow.

## Global Constraints

- Recovery must never depend on the browser's previous page, scroll, or pagination position.
- Platform IDs are primary keys; hierarchical names are fallback keys.
- `dry_run` and live execution checkpoints are incompatible.
- A failed checkpoint write must pause the workflow before another real click.
- A new scheduled round after normal completion must evaluate all ads again.
- Existing single-instance locking remains the concurrency boundary.

---

### Task 1: Atomic Checkpoint Store

**Files:**
- Create: `round_checkpoint.py`
- Create: `tests/test_round_checkpoint.py`

**Interfaces:**
- Produces: `CheckpointContext`, `RoundCheckpointStore`, `RoundCheckpointError`.
- Produces: `RoundCheckpointStore.start_or_resume(context) -> PollingRoundState-compatible data`, `save(state)`, and `complete(state)`.

- [ ] Write failing tests for new checkpoint creation, atomic save/load, completed checkpoint creating a new round, incompatible context rejection with archived file, and corrupt JSON rejection.
- [ ] Run `\.venv\Scripts\python.exe -m pytest tests/test_round_checkpoint.py -q` and verify failures are caused by the missing module.
- [ ] Implement the versioned JSON schema, SHA-256 context fingerprint, temporary-file `Path.replace` save, archive naming, and lifecycle methods.
- [ ] Run the focused tests and verify they pass.

### Task 2: Workflow State Persistence

**Files:**
- Modify: `tiktok_workflow.py`
- Modify: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: checkpoint store lifecycle from Task 1.
- Produces: `PollingRoundState` serialization and persistence after completed campaign, ad group, checked ad, and confirmed close milestones.

- [ ] Write failing tests proving a restored state skips an already checked ad, incomplete campaign/ad group work is revisited, and checkpoint save failures raise `WorkflowPauseError`.
- [ ] Run the focused tests and verify the expected failures.
- [ ] Add checkpoint-aware state construction and milestone persistence without marking campaign/ad group completion before child traversal finishes.
- [ ] Run the focused tests and verify they pass.

### Task 3: Crash-After-Click Recovery

**Files:**
- Modify: `tiktok_workflow.py`
- Modify: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: persisted checked/closed ad keys.
- Produces: `ad_close_recovered_already_off` event and a completed ad record when an eligible, not-yet-checkpointed ad is already off after restart.

- [ ] Write a failing test that presents an eligible off ad absent from the checkpoint and asserts no click occurs, recovery is logged, and state is persisted.
- [ ] Run the focused test and verify the expected failure.
- [ ] Implement already-off recovery before any close click while retaining normal eligibility and scope checks.
- [ ] Run the focused test and related close tests.

### Task 4: Main Loop Lifecycle and Cumulative Summary

**Files:**
- Modify: `main.py`
- Modify: `tiktok_workflow.py`
- Modify: `tests/test_main_tiktok_route.py`
- Modify: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: `RoundCheckpointStore` and current config.
- Produces: resume/reject/create/complete events and summaries containing cumulative plus current-process counts.

- [ ] Write failing tests for restart resuming the same logical round and normal completion causing the next scheduled run to start fresh.
- [ ] Run focused tests and verify expected failures.
- [ ] Wire checkpoint context and store into TikTok workflow startup, complete only after successful full scan, and include cumulative counts in `round_execution_summary`.
- [ ] Run focused main/workflow tests.

### Task 5: Packaging and Full Verification

**Files:**
- Modify: `build_exe.ps1` only if PyInstaller does not discover the new module automatically.
- Modify: `README.md`
- Modify: `EXE_RELEASE_README.md`
- Test: `tests/test_build_exe_script.py`

**Interfaces:**
- Consumes: all previous tasks.
- Produces: portable EXE package that creates `logs/round_checkpoint.json` beside the executable working directory.

- [ ] Add failing documentation/build assertions for the checkpoint module and recovery behavior where appropriate.
- [ ] Update operational documentation and packaging only as required by those tests.
- [ ] Run `\.venv\Scripts\python.exe -m pytest -q`.
- [ ] Run `powershell -ExecutionPolicy Bypass -File .\build_exe.ps1`.
- [ ] Inspect `release\TikTokAdsMonitor.zip` contents and run a non-destructive EXE startup/help check.
