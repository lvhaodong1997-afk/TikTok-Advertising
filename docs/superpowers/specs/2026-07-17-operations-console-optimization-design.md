# Operations Console Optimization Design

## Goal

Improve runtime reliability, diagnostics, operator visibility, console usability, and packaging repeatability without changing TikTok ad-closing or copy business rules.

## Constraints

- Preserve real-run behavior and all existing workflow selectors and decisions.
- Preserve parallel monitor, top-down monitor, manual copy, and scheduled copy modes.
- Login and verification pages must remain open long enough for manual handling and continue automatically.
- Copy rounds must keep recovering until their checkpoint reports completion unless the operator stops them.
- Do not package or migrate browser login state.
- Keep the desktop implementation on Tkinter/ttk to minimize release risk.

## Design

The process supervisor will capture child output, classify process state, and apply bounded exponential restart delay while retaining unlimited recovery for incomplete copy rounds. Terminal `input()` pauses will be removed from GUI-launched workflows and replaced with browser-state polling or timed recovery events.

The log reader will expose structured records, select files by modification time, and return the newest CSV rows. The GUI will render per-task status, current progress, severity-filtered logs, latest action tables, and grouped configuration. Log refresh will preserve operator scroll position unless auto-scroll is enabled.

The console will use a neutral light operations-dashboard theme with semantic colors for live, dry-run, warning, success, and failure states. It will rely on native ttk controls, visible focus states, 4/8-pixel spacing, and stable control dimensions.

## Validation

- Project tests are collected only from `tests/`.
- Every behavior change is covered by a failing test before implementation.
- Full project tests, Python compilation, GUI self-test, core EXE help, and release build must pass.
- No real browser action is executed during automated verification.

## Deferred Risk

The complete TikTok workflow currently exists only as `tiktok_workflow_compiled.pyc`. It must not be replaced by guessed or partial decompiled source. Source recovery is a separate migration requiring behavioral parity against the existing test suite and dry-run browser evidence before activation.
