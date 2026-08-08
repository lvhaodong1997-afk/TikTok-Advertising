# Workflow Source Recovery Assessment

## Current artifact

- Active artifact: `tiktok_workflow_compiled.pyc`
- Python bytecode: CPython 3.11
- Embedded source path: `C:\Users\lhd\Documents\广告监控自动化\tiktok_workflow.py`
- Embedded source size: 267,764 bytes
- Discovered code objects: 184
- Main class line span: approximately line 268 through line 3,407

## Recovery result

The available decompyle3 and Decompyle++ outputs are incomplete. They recover imports and constants, then emit invalid constructs such as `<NODE:12>()` and malformed function signatures. The recovered files cannot be parsed, tested, or used as a production replacement.

The compiled module remains the only behaviorally complete workflow implementation. The current `tiktok_workflow.py` wrapper loads that artifact and applies the tested copy-top-three recovery override.

## Decision

Do not replace the compiled workflow in the active package. A partial rewrite could change selectors, checkpoint identity, completeness checks, close decisions, copy/publish ordering, or safety pauses and could therefore perform incorrect real actions.

## Safe migration path

1. Recover the original source from a backup, editor history, previous machine, archive, or source-control copy.
2. Verify that all 184 expected code objects and public helpers are represented.
3. Run the complete project test suite against the source module.
4. Run a multi-round dry-run with navigation enabled and compare event sequences, checkpoint state, campaign/ad-group/ad counts, and screenshots against the compiled baseline.
5. Run copy-top-three in dry-run and verify campaign coverage and completion state without copy or publish clicks.
6. Only after parity is demonstrated, remove the `.pyc` data inclusion from `build_exe.ps1` and package the restored source.

## Remaining blocker

The original complete source is not present in this workspace. Automated bytecode decompilation is insufficient for a safety-equivalent replacement.
