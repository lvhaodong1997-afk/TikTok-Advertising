# Original Ad Group Checkbox Copy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Change the independent copy launcher to copy every ad group whose normalized name does not contain `副本`, using exact row selection and the top toolbar copy action.

**Architecture:** Freeze eligible ad groups by stable virtual row ID before copying, then process one frozen task at a time through selection, toolbar copy, start-now, and publish. Persist task-level states atomically so restarts skip published tasks and pause on uncertain post-copy states. Keep the old `--copy-top3-adgroups` flag as a compatibility alias while exposing the new original-ad-group terminology in the GUI and outputs.

**Tech Stack:** Python 3.11, Playwright sync API, Tkinter, pytest, YAML, CSV/JSON state files.

## Global Constraints

- Only the independent copy launcher changes; both ad-closing workflows remain untouched.
- An original ad group is one whose whitespace-normalized name does not contain the consecutive Chinese text `副本`.
- Every eligible ad group in every running campaign is copied exactly once per completed run.
- Each operation must select exactly one row before opening the top toolbar copy action.
- Newly published copies are excluded from the frozen task list.
- Existing historical `copy_top3_state.json` and `adgroup_copy_top3_actions.csv` files are not deleted.
- No production click implementation is added without a failing regression test first.

---

### Task 1: Original-Ad-Group Eligibility And Frozen Task List

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: `_is_original_adgroup_name(name: str) -> bool`
- Produces: `_freeze_original_adgroups(adgroups: list[AdGroupRow]) -> list[AdGroupRow]`
- Consumes: `AdGroupRow.adgroup_id`, including `dom:slot-row:<id>` identities.

- [ ] **Step 1: Write failing eligibility and freeze tests**

Add tests proving that `广告组A` and `广告组 A` are eligible, `广告组A的副本1` and `副本广告组` are excluded, duplicate stable IDs collapse to one task, and same-name rows with different stable IDs remain separate.

```python
def test_freeze_original_adgroups_excludes_copy_names_and_keeps_distinct_ids():
    rows = [
        AdGroupRow("广告组A", RUNNING_STATUS, True, 0, "dom:slot-row:g1"),
        AdGroupRow("广告组A的副本1", RUNNING_STATUS, True, 1, "dom:slot-row:g2"),
        AdGroupRow("广告组A", RUNNING_STATUS, True, 2, "dom:slot-row:g3"),
    ]
    frozen = tiktok_workflow._freeze_original_adgroups(rows)
    assert [row.adgroup_id for row in frozen] == ["dom:slot-row:g1", "dom:slot-row:g3"]
```

- [ ] **Step 2: Run the focused test and confirm the missing helper failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "freeze_original_adgroups"`

Expected: FAIL because `_freeze_original_adgroups` does not exist.

- [ ] **Step 3: Implement normalized eligibility and stable-ID deduplication**

Implement helpers in `tiktok_workflow.py`. Reject rows without a stable ID in real mode later at the workflow boundary; the pure freeze helper only filters names and deduplicates keys.

```python
def _is_original_adgroup_name(name: str) -> bool:
    normalized = " ".join(str(name or "").split())
    return bool(normalized) and "副本" not in normalized


def _freeze_original_adgroups(adgroups: list[Any]) -> list[Any]:
    frozen = []
    seen = set()
    for adgroup in adgroups:
        if not _is_original_adgroup_name(adgroup.name):
            continue
        identity = str(adgroup.adgroup_id or adgroup.key)
        if identity in seen:
            continue
        seen.add(identity)
        frozen.append(adgroup)
    return frozen
```

- [ ] **Step 4: Run focused tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "original_adgroup or freeze_original_adgroups"`

Expected: PASS.

### Task 2: Exact Virtual-Row Checkbox Selection

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: `_VIRTUAL_ROW_CHECKBOX_TARGET_SCRIPT`
- Produces: `TikTokAdsWorkflow._select_single_adgroup_row(page, adgroup_name: str, row_identity: str) -> None`
- Guarantees: one matching stable row, one row checkbox, and verified selected count of exactly one.

- [ ] **Step 1: Write failing tests for checkbox selection**

Create fake pages covering an unchecked target, an already selected unrelated row, duplicate row names with different IDs, an ambiguous checkbox match, and selected-count verification failure.

```python
def test_select_single_adgroup_row_uses_stable_identity_and_verifies_one_selection(tmp_path):
    workflow = make_workflow(tmp_path)
    page = FakeVirtualCheckboxPage(target_identity="dom:slot-row:g2")
    workflow._select_single_adgroup_row(page, "same-name", "dom:slot-row:g2")
    assert page.clicked_identity == "dom:slot-row:g2"
    assert page.selected_count == 1
```

- [ ] **Step 2: Run focused tests and confirm failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "select_single_adgroup_row"`

Expected: FAIL because the selector method is missing.

- [ ] **Step 3: Implement the virtual-table checkbox target script**

The script must locate `cell-<id>_ad_name` or `cell-<id>_adgroup_name`, obtain its visible descendant rectangle, traverse the virtual table and Shadow DOM for visible checkbox controls on the same vertical row, exclude header and draft rows, and return success only for one unambiguous candidate. Return structured reasons such as `stable_slot_identity_not_found`, `row_checkbox_not_found`, and `row_checkbox_ambiguous`.

- [ ] **Step 4: Implement clear, select, and verify behavior**

`_select_single_adgroup_row` first reads all selected row checkboxes, clears unrelated selections one at a time, clicks the exact target if unchecked, then polls until both the target checkbox is checked and the page selection badge reports exactly one selected item. Any ambiguity raises `WorkflowPauseError` before toolbar actions.

- [ ] **Step 5: Run checkbox tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "checkbox or select_single_adgroup_row"`

Expected: PASS.

### Task 3: Top Toolbar Copy Action And Existing Publish Flow

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: `_TOP_TOOLBAR_COPY_TARGET_SCRIPT`
- Replaces: virtual-table behavior inside `_click_adgroup_copy_action_with_stable_identity`
- Reuses: `_confirm_adgroup_copy_modal`, `_set_copied_adgroup_start_now`, `_publish_copied_adgroup`.

- [ ] **Step 1: Write failing toolbar-flow tests**

Assert the order is `select exact row -> verify one selected -> click top copy -> confirm modal -> set start now -> publish`, and verify no hover or horizontal reveal script runs for virtual rows.

```python
assert workflow.actions == [
    ("select", "dom:slot-row:g1"),
    ("toolbar_copy", None),
    ("copy_modal", None),
    ("start_now", None),
    ("publish", None),
]
```

- [ ] **Step 2: Confirm the existing hover implementation fails the new test**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "toolbar_copy"`

Expected: FAIL because virtual rows still attempt the hover action.

- [ ] **Step 3: Implement exact selection followed by top toolbar copy**

For `dom:slot-row:*` identities, call `_select_single_adgroup_row` and then locate a visible top toolbar command whose normalized text is exactly `复制`. Reject menu items, modal buttons, row-hover actions, and multiple matches. Keep the conventional row-action fallback only for non-virtual legacy tables.

- [ ] **Step 4: Run copy and publish workflow tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "copy_and_publish_adgroup or toolbar_copy"`

Expected: PASS.

### Task 4: Task-Level Checkpoint And Restart Protection

**Files:**
- Modify: `copy_round_state.py`
- Modify: `main.py`
- Modify: `tiktok_workflow.py`
- Test: `tests/test_copy_round_state.py`
- Test: `tests/test_main_tiktok_route.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Extends: `CopyRoundStateStore.freeze_tasks(tasks: list[dict])`
- Extends: `CopyRoundStateStore.update_task(task_key: str, status: str, **fields)`
- Extends: persisted statuses `pending`, `selected`, `copy_modal_opened`, `copy_confirmed`, `publish_started`, `published`, `failed`.

- [ ] **Step 1: Write failing atomic checkpoint tests**

Test initial freezing, task updates, published-task skipping, and preservation of existing tasks when the process restarts.

- [ ] **Step 2: Run checkpoint tests and confirm failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_copy_round_state.py -q`

Expected: FAIL because task-level methods are missing.

- [ ] **Step 3: Extend `CopyRoundStateStore` atomically**

Keep the existing temporary-file replace behavior. Store tasks by `campaign_id|adgroup_id`, preserve timestamps and retry counts, and never downgrade `published` to an earlier status.

- [ ] **Step 4: Integrate checkpoint transitions with copy actions**

Freeze all eligible tasks before the first real copy. Save transitions immediately before and after each irreversible step. On `copy_confirmed` or `publish_started` recovery, require evidence of the expected new ad group; if evidence is absent or ambiguous, raise `WorkflowPauseError` instead of copying again.

- [ ] **Step 5: Run restart tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_copy_round_state.py tests\test_main_tiktok_route.py tests\test_tiktok_workflow.py -q -k "copy or checkpoint or published"`

Expected: PASS.

### Task 5: Replace First-Three Scheduling With All Original Ad Groups

**Files:**
- Modify: `tiktok_workflow.py`
- Test: `tests/test_tiktok_workflow.py`

**Interfaces:**
- Produces: `run_copy_original_adgroups(page, target_url: str, *, dry_run: bool)`
- Compatibility alias: `run_copy_top3_adgroups = run_copy_original_adgroups`

- [ ] **Step 1: Replace the old first-three expectation with a failing all-original test**

The fixture must include more than three eligible rows, at least two names containing `副本`, and duplicate names with distinct stable IDs. Assert every eligible stable ID is copied and every copy-name ID is skipped.

- [ ] **Step 2: Run the focused workflow test**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q -k "copies_all_original_adgroups"`

Expected: FAIL because the current workflow stops at the configured limit.

- [ ] **Step 3: Implement a frozen-list campaign worker**

Read all pages and virtual-scroll positions before copying, freeze every eligible stable row, then execute only frozen tasks. Remove `copy_top_adgroups_per_campaign` from execution decisions. Log excluded `副本` rows and campaign totals.

- [ ] **Step 4: Run workflow tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_tiktok_workflow.py -q`

Expected: PASS.

### Task 6: CLI, GUI, Instance Paths, And Output Names

**Files:**
- Modify: `main.py`
- Modify: `gui_app.py`
- Modify: `gui_process.py`
- Modify: `gui_config.py`
- Modify: `start_copy_top3.bat`
- Modify: `release_start_copy_top3.bat`
- Modify: `config/task.yaml`
- Test: `tests/test_main_tiktok_route.py`
- Test: `tests/test_gui_app.py`
- Test: `tests/test_gui_process.py`
- Test: `tests/test_gui_config.py`
- Test: `tests/test_run_scripts.py`
- Test: `tests/test_log_cleanup.py`

**Interfaces:**
- New primary CLI flag: `--copy-original-adgroups`
- Compatibility CLI flag: `--copy-top3-adgroups`
- New state path: `copy_original_state.json`
- New action CSV: `adgroup_copy_original_actions.csv`

- [ ] **Step 1: Write failing naming and routing tests**

Assert both CLI flags route to the same workflow, the GUI label is `复制原始广告组`, the per-campaign count field is removed from the visible copy settings, and instance configuration uses the new state filename.

- [ ] **Step 2: Run focused application tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_main_tiktok_route.py tests\test_gui_app.py tests\test_gui_process.py tests\test_gui_config.py tests\test_run_scripts.py tests\test_log_cleanup.py -q`

Expected: FAIL on old names and paths.

- [ ] **Step 3: Implement compatibility routing and new display names**

Keep internal mode IDs where changing them would break existing scheduler state, but show `复制原始广告组` and `定时复制原始广告组`. Route both command-line flags to `run_copy_original_adgroups`. Stop saving or validating `copy_top_adgroups_per_campaign`; tolerate the old YAML key without using it.

- [ ] **Step 4: Run focused application tests**

Run the same six-file pytest command.

Expected: PASS.

### Task 7: Full Verification And Controlled Live Run

**Files:**
- Verify: `tiktok_workflow.py`
- Verify: `copy_round_state.py`
- Verify: `main.py`
- Verify: `gui_app.py`
- Verify: `gui_process.py`
- Verify: `tests/`

- [ ] **Step 1: Run syntax checks**

Run: `.\.venv\Scripts\python.exe -m py_compile tiktok_workflow.py copy_round_state.py main.py gui_app.py gui_process.py`

Expected: exit code 0.

- [ ] **Step 2: Run the complete test suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass with zero failures.

- [ ] **Step 3: Confirm no competing workflow process**

Inspect `Win32_Process` for `main.py`, the packaged executable, and the copy profile. Do not start the copy run while another workflow owns the profile.

- [ ] **Step 4: Run one real original-ad-group copy task and inspect evidence**

Use the existing independent login profile and `--copy-original-adgroups`. Confirm the first task records exact stable row selection, one selected item, copy modal confirmation, start-now, and publish success.

- [ ] **Step 5: Continue the same checkpointed run to completion**

Monitor `adgroup_copy_original_actions.csv` and `copy_original_state.json` until every frozen eligible task is `published` and the round is `completed`. If an uncertain post-copy state occurs, stop safely and report it rather than retrying blindly.

- [ ] **Step 6: Re-run tests after any live-discovered compatibility fix**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass with zero failures.
