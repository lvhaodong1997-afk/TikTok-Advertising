# Ad Group Scope Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the workflow before it enters an ad group belonging to another campaign.

**Architecture:** Add fail-closed scope validation around the existing ad-group loop. Validate rows before counting or clicking them, and revalidate after returning from ad details.

**Tech Stack:** Python, pytest, Playwright page abstraction

## Global Constraints

- Do not change advertisement close eligibility rules.
- Permit at most one scope reset before raising `WorkflowPauseError`.
- Never click an ad-group row whose name does not belong to the active campaign.

---

### Task 1: Reproduce Cross-Campaign Row Handling

**Files:**
- Modify: `tests/test_tiktok_workflow.py`

- [x] Add a workflow test with a mixed ad-group list.
- [x] Assert the foreign row is never clicked and the workflow pauses.
- [x] Run the focused test and confirm it fails for the existing behavior.

### Task 2: Implement Fail-Closed Scope Validation

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

- [x] Validate every ad-group row before marking it processed.
- [x] Reset the campaign scope once on mismatch.
- [x] Raise `WorkflowPauseError` when scope remains invalid.
- [x] Revalidate after returning from ad details.
- [x] Run the focused tests and confirm they pass.

### Task 3: Regression Verification

**Files:**
- Test: `tests/test_tiktok_workflow.py`

- [x] Add coverage for valid ad-group rows.
- [x] Run the full test suite.
- [x] Inspect the final diff for unrelated changes.

### Task 4: Standalone Round Summary

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

- [x] Track campaigns only after their row is successfully entered.
- [x] Output `round_execution_summary` with campaign and advertisement counts.
- [x] Verify the summary with a focused workflow test.
