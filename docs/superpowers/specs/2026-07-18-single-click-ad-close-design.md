# Single-Click Ad Close Design

## Goal

Prevent a delayed TikTok switch update from causing a second toggle click that can reopen an ad.

## Behavior

- Perform exactly one real switch click per close attempt.
- Poll the same stable ad row for up to 12 seconds at 500 ms intervals.
- Return success immediately when the switch becomes off.
- If the switch remains on for the whole window, log the evidence and raise a workflow pause before the compiled retry click can run.
- Keep the checkpoint record as `close_started`; do not add the ad to checked or closed sets.
- Preserve the existing pending-verification behavior when a custom switch exposes no readable state.

## Safety

- No automatic second toggle click.
- Existing stable row ID targeting, action limits, screenshots, and checkpoint persistence remain active.
- Verification uses fake pages and read-only DOM inspection only.
