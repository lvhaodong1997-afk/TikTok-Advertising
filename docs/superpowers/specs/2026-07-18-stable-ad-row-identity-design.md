# Stable Ad Row Identity Design

## Goal

Prevent multiple TikTok ad rows from collapsing into one item when the ad ID column is empty and names are duplicated, while preserving safe targeting for real close actions.

## Design

- Enrich visible DOM rows with a stable identity from `data-row-key`, ad-specific data attributes, or an ad link URL.
- Use that identity as the `AdRow.ad_id` fallback only when the visible ad ID is missing.
- Merge nested DOM candidates that carry the same stable identity, but retain different rows with the same display name when their stable identities differ.
- During close and post-close verification, target the row by the same stable identity first and use the existing name lookup only when no stable identity exists.
- If duplicate names cannot be given distinct stable identities, do not manufacture identities from row indexes. The existing incomplete-scan pause remains active.

## Safety

- Stable identity extraction is read-only.
- Row indexes and occurrence counters are not accepted as persistent identities.
- A stable identity must resolve to exactly one visible row before a switch can be clicked. Zero or multiple matches cause a workflow pause.
- Existing status, threshold, switch-state, checkpoint, and action-limit checks remain unchanged.

## Verification

- Regression tests cover two same-name ads with different row keys, duplicate nested DOM candidates with the same row key, stable-ID switch targeting, and ambiguous stable-ID targeting.
- Focused tests run before the full test suite.
- No live close, copy, or publish action is used for verification.
