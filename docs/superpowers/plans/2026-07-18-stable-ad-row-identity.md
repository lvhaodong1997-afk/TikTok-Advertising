# Stable Ad Row Identity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reliably distinguish and safely target same-name TikTok ads when the visible ad ID column is empty.

**Architecture:** Patch the compiled workflow through the existing Python wrapper. Extend DOM extraction with stable row metadata, consume it in `AdRow` parsing, and scope switch lookup to the same identity during close and verification.

**Tech Stack:** Python 3.11, Playwright page evaluation, pytest

## Global Constraints

- Do not modify `tiktok_workflow_compiled.pyc`.
- Do not use row index or occurrence count as a stable identity.
- Preserve safety pause when row identity is ambiguous.
- Do not perform live close, copy, or publish actions during verification.

---

### Task 1: Stable row extraction and parsing

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: stable identity metadata in extracted row dictionaries and `AdRow.ad_id` fallback values.

- [ ] Add failing tests for same-name rows with different stable keys and nested candidates with the same key.
- [ ] Run the focused tests and confirm they fail because stable identity is not extracted.
- [ ] Add stable row identity extraction and parsing in the wrapper.
- [ ] Run the focused tests and confirm they pass.

### Task 2: Identity-scoped switch targeting

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: `AdRow.ad_id` stable identity fallback from Task 1.
- Produces: `_active_ad_row_identity` close context and identity-aware switch lookup.

- [ ] Add failing tests proving a stable ID selects one same-name row and an ambiguous ID pauses.
- [ ] Run the focused tests and confirm they fail under name-only targeting.
- [ ] Wrap `_close_ad`, `_click_row_switch`, and `_confirm_ad_closed` so all three use the same active row identity.
- [ ] Run the focused tests and confirm they pass.

### Task 3: Regression verification

**Files:**
- Verify: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Consumes: all behavior from Tasks 1 and 2.

- [ ] Run all workflow tests.
- [ ] Run the complete pytest suite.
- [ ] Inspect the final diff for unrelated changes and unsafe row-index fallback logic.
