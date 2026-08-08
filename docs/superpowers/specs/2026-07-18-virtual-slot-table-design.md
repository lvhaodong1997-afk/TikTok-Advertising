# Virtual Slot Table Design

## Goal

Use TikTok virtual-table `slot` metadata as the primary row source so campaign paid follows and same-name ad identities remain readable when semantic DOM rows are unavailable.

## Data Source

TikTok renders cells as `slot="cell-<row-id>_<field>"`. The row ID is stable across virtual scrolling. Supported fields include campaign, adgroup, and creative names/statuses, `switch`, `stat_cost`, `ad_net_follow`, and `custom_metric_*`.

## Behavior

- Collect slot cells and their visible descendant geometry in the virtual snapshot script.
- Group cells by row ID and map known fields to existing Chinese column names.
- Write `dom:slot-row:<row-id>` into the requested entity ID column.
- Treat slot rows as authoritative when they contain a readable name; retain geometric extraction as fallback.
- Resolve ad switches through `cell-<row-id>_switch` for stable-ID close and verification.
- Parse paid follows from `ad_net_follow`; zero is valid and missing/non-numeric values remain unreadable.
- Remove only legacy blank-ad-ID checkpoint records in the current campaign/adgroup scope when stable ad IDs first appear.
- Exclude draft and summary slot rows.

## Safety

- Never use virtual row indexes as persistent identities.
- Require exactly one switch for a stable slot row before clicking.
- Keep existing status, threshold, action-limit, and incomplete-scan pauses.
- Verification uses tests and read-only browser inspection; no live close, copy, or publish action.
