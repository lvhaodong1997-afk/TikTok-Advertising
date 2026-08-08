# Single-Click Ad Close Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make ad close verification tolerant of delayed TikTok updates without ever toggling the switch twice.

**Architecture:** Extend the wrapper verification method with configurable polling. Raise a safety pause on a confirmed still-on result so the compiled second-click branch is never reached.

**Tech Stack:** Python 3.11, pytest, PyInstaller

## Global Constraints

- One real click per close attempt.
- Default verification window is 12 seconds with a 500 ms poll interval.
- Never record a still-on ad as closed.
- Do not perform live close actions during verification.

---

### Task 1: Delayed verification and retry prevention

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

- [ ] Add failing tests for a delayed off state and a permanently on state.
- [ ] Add configurable polling and raise before the retry branch.
- [ ] Verify one mouse click and unchanged checkpoint close sets.

### Task 2: Regression and release

**Files:**
- Verify: `tests/`
- Create: `release/TikTokAdsMonitor_20260718_single_click_close_fix.zip`

- [ ] Run workflow and full test suites.
- [ ] Run Python syntax checks.
- [ ] Build and inspect an independently named ZIP.
