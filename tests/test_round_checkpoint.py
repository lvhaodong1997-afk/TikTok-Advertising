import json

import pytest

from round_checkpoint import CheckpointContext, RoundCheckpointError, RoundCheckpointStore


def _context(*, dry_run=False, threshold=45.0):
    return CheckpointContext(
        target_url="https://ads.tiktok.com/i18n/manage/campaign?aadvid=123&st=2026-07-08&et=2026-07-14",
        dry_run=dry_run,
        threshold_usd=threshold,
        close_when_switch_unknown=True,
    )


def test_store_creates_and_resumes_running_checkpoint(tmp_path):
    path = tmp_path / "round_checkpoint.json"
    store = RoundCheckpointStore(path)

    first = store.start_or_resume(_context())
    first.state.checked_ads.add("c1|g1|a1")
    first.state.ad_records["c1|g1|a1"] = {"result": "skipped"}
    store.save(first.state)

    resumed = RoundCheckpointStore(path).start_or_resume(_context())

    assert first.resumed is False
    assert resumed.resumed is True
    assert resumed.state.round_id == first.state.round_id
    assert resumed.state.checked_ads == {"c1|g1|a1"}
    assert resumed.state.ad_records["c1|g1|a1"]["result"] == "skipped"


def test_completed_checkpoint_starts_a_fresh_round(tmp_path):
    store = RoundCheckpointStore(tmp_path / "round_checkpoint.json")
    first = store.start_or_resume(_context())
    first.state.checked_ads.add("c1|g1|a1")
    store.complete(first.state)

    second = store.start_or_resume(_context())

    assert second.resumed is False
    assert second.state.round_id == first.state.round_id + 1
    assert second.state.checked_ads == set()


def test_incompatible_context_archives_old_checkpoint(tmp_path):
    path = tmp_path / "round_checkpoint.json"
    store = RoundCheckpointStore(path)
    first = store.start_or_resume(_context(threshold=45))
    first.state.checked_ads.add("c1|g1|a1")
    store.save(first.state)

    replacement = store.start_or_resume(_context(threshold=50))

    assert replacement.resumed is False
    assert replacement.rejected_reason == "context_mismatch"
    assert replacement.state.checked_ads == set()
    assert len(list(tmp_path.glob("round_checkpoint.rejected-*.json"))) == 1


def test_corrupt_checkpoint_is_archived_and_replaced(tmp_path):
    path = tmp_path / "round_checkpoint.json"
    path.write_text("{broken", encoding="utf-8")

    result = RoundCheckpointStore(path).start_or_resume(_context())

    assert result.resumed is False
    assert result.rejected_reason == "invalid_json"
    assert len(list(tmp_path.glob("round_checkpoint.rejected-*.json"))) == 1
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "running"


def test_structurally_invalid_checkpoint_is_archived_and_replaced(tmp_path):
    path = tmp_path / "round_checkpoint.json"
    context = _context()
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "round_id": 7,
                "status": "running",
                "context_fingerprint": context.fingerprint,
                "checked_ads": 123,
            }
        ),
        encoding="utf-8",
    )

    result = RoundCheckpointStore(path).start_or_resume(context)

    assert result.resumed is False
    assert result.rejected_reason == "invalid_schema"
    assert result.state.round_id == 8
    assert result.state.checked_ads == set()


def test_atomic_save_failure_raises_checkpoint_error(tmp_path, monkeypatch):
    store = RoundCheckpointStore(tmp_path / "round_checkpoint.json")
    result = store.start_or_resume(_context())

    def fail_replace(self, target):
        raise OSError("disk full")

    monkeypatch.setattr("round_checkpoint.Path.replace", fail_replace)

    with pytest.raises(RoundCheckpointError, match="disk full"):
        store.save(result.state)
