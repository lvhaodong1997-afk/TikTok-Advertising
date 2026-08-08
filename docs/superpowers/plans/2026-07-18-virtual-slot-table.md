# Virtual Slot Table Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reliably parse TikTok virtual rows by stable slot row IDs and use the same IDs for metrics, checkpoints, and ad switch targeting.

**Architecture:** Extend the existing wrapper scripts to return slot cells, then override the compiled virtual-row builder with a tested Python aggregator. Keep the compiled geometry parser as fallback and scope checkpoint migration to legacy blank-ID records only.

**Tech Stack:** Python 3.11, Playwright page evaluation, pytest, PyInstaller

## Global Constraints

- Do not modify `tiktok_workflow_compiled.pyc`.
- Do not perform live close, copy, or publish actions during verification.
- Do not use row indexes as identities.
- Keep existing safety pauses when identity or required metrics remain unreadable.

---

### Task 1: Slot row parser

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

- [ ] Add failing tests for same-name creative rows, paid follows including zero, and draft exclusion.
- [ ] Run focused tests and confirm the compiled geometry parser cannot satisfy them.
- [ ] Add slot-cell collection and row aggregation with geometry fallback.
- [ ] Run focused tests and confirm they pass.

### Task 2: Stable action and checkpoint integration

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

- [ ] Add failing tests for slot switch lookup markers and scoped legacy checkpoint migration.
- [ ] Add slot switch resolution and current-scope migration.
- [ ] Run all workflow tests.

### Task 3: Verification and release

**Files:**
- Verify: `tests/`
- Create: `release/TikTokAdsMonitor_20260718_virtual_slot_fix.zip`

- [ ] Run the complete test suite and syntax checks.
- [ ] Inspect the current TikTok page read-only to verify slot IDs and paid-follow fields.
- [ ] Build a separately named release package and inspect ZIP contents.
