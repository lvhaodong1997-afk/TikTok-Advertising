import json

from copy_round_state import CopyRoundStateStore


def test_copy_round_state_marks_running_and_completed(tmp_path):
    path = tmp_path / "copy_top3_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-17T17:00:00")

    store.start("run-1")

    running = json.loads(path.read_text(encoding="utf-8"))
    assert running["run_id"] == "run-1"
    assert running["status"] == "running"
    assert running["started_at"] == "2026-07-17T17:00:00"
    assert running["finished_at"] is None
    assert store.is_completed() is False

    store.complete(campaigns_executed=2, copied_adgroups=6)

    completed = json.loads(path.read_text(encoding="utf-8"))
    assert completed["status"] == "completed"
    assert completed["finished_at"] == "2026-07-17T17:00:00"
    assert completed["campaigns_executed"] == 2
    assert completed["copied_adgroups"] == 6
    assert store.is_completed() is True


def test_copy_round_state_missing_or_running_is_not_completed(tmp_path):
    store = CopyRoundStateStore(tmp_path / "copy_top3_state.json")

    assert store.is_completed() is False

    store.start("run-2")

    assert store.is_completed() is False


def test_copy_round_state_fail_marks_failed_with_finished_time(tmp_path):
    path = tmp_path / "copy_top3_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-17T18:30:00")
    store.start("run-3")

    store.fail("Page.goto: net::ERR_CONNECTION_CLOSED")

    failed = json.loads(path.read_text(encoding="utf-8"))
    assert failed["status"] == "failed"
    assert failed["finished_at"] == "2026-07-17T18:30:00"
    assert failed["last_error"] == "Page.goto: net::ERR_CONNECTION_CLOSED"
    assert store.is_completed() is False


def test_copy_round_state_freezes_tasks_and_updates_one_atomically(tmp_path):
    path = tmp_path / "copy_original_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-18T15:30:00")
    store.start("run-original-1")

    store.freeze_tasks(
        [
            {
                "task_key": "c1|g1",
                "campaign_name": "campaign-a",
                "adgroup_name": "adgroup-a",
                "adgroup_id": "dom:slot-row:g1",
            },
            {
                "task_key": "c1|g2",
                "campaign_name": "campaign-a",
                "adgroup_name": "adgroup-b",
                "adgroup_id": "dom:slot-row:g2",
            },
        ]
    )
    store.update_task("c1|g1", "selected", selected_count=1)
    store.update_task("c1|g1", "published", new_adgroup_name="adgroup-a 副本1")
    store.update_task("c1|g1", "selected", selected_count=1)

    payload = store._read()
    assert payload["tasks"]["c1|g1"]["status"] == "published"
    assert payload["tasks"]["c1|g1"]["new_adgroup_name"] == "adgroup-a 副本1"
    assert payload["tasks"]["c1|g2"]["status"] == "pending"


def test_copy_round_state_start_resumes_incomplete_frozen_tasks(tmp_path):
    path = tmp_path / "copy_original_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-18T15:31:00")
    store.start("run-original-1")
    store.freeze_tasks(
        [
            {
                "task_key": "c1|g1",
                "campaign_name": "campaign-a",
                "adgroup_name": "adgroup-a",
                "adgroup_id": "dom:slot-row:g1",
            }
        ]
    )
    store.fail("browser closed")

    store.start("run-original-2")

    resumed = store._read()
    assert resumed["run_id"] == "run-original-1"
    assert resumed["status"] == "running"
    assert resumed["resume_count"] == 1
    assert resumed["tasks"]["c1|g1"]["status"] == "pending"


def test_copy_round_state_start_resumes_completed_file_with_incomplete_tasks(tmp_path):
    path = tmp_path / "copy_original_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-18T15:32:00")
    store.start("run-original-1")
    store.freeze_tasks(
        [
            {
                "task_key": "c1|g1",
                "campaign_name": "campaign-a",
                "adgroup_name": "adgroup-a",
                "adgroup_id": "dom:slot-row:g1",
            }
        ]
    )
    payload = store._read()
    payload["status"] = "completed"
    payload["finished_at"] = "2026-07-18T15:31:00"
    store._write(payload)

    store.start("run-original-2")

    resumed = store._read()
    assert resumed["run_id"] == "run-original-1"
    assert resumed["status"] == "running"
    assert resumed["finished_at"] is None
    assert resumed["resume_count"] == 1
    assert resumed["tasks"]["c1|g1"]["status"] == "pending"


def test_copy_round_state_complete_rejects_incomplete_tasks(tmp_path):
    path = tmp_path / "copy_original_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-18T15:33:00")
    store.start("run-original-1")
    store.freeze_tasks(
        [
            {
                "task_key": "c1|g1",
                "campaign_name": "campaign-a",
                "adgroup_name": "adgroup-a",
                "adgroup_id": "dom:slot-row:g1",
            }
        ]
    )

    try:
        store.complete(campaigns_executed=0, copied_adgroups=0)
    except RuntimeError as exc:
        assert "incomplete copy tasks" in str(exc)
    else:
        raise AssertionError("complete should reject pending tasks")

    payload = store._read()
    assert payload["status"] == "running"
    assert payload["tasks"]["c1|g1"]["status"] == "pending"


def test_copy_round_state_can_abandon_stale_tasks_before_completion(tmp_path):
    path = tmp_path / "copy_original_state.json"
    store = CopyRoundStateStore(path, now=lambda: "2026-07-18T15:34:00")
    store.start("run-original-1")
    store.freeze_tasks(
        [
            {
                "task_key": "stale-campaign|old-adgroup",
                "campaign_name": "old-campaign",
                "adgroup_name": "old-adgroup",
                "adgroup_id": "dom:slot-row:old",
            }
        ]
    )

    store.abandon_tasks(["stale-campaign|old-adgroup"], reason="outside current copy scope")
    store.complete(campaigns_executed=1, copied_adgroups=0)

    payload = store._read()
    assert payload["status"] == "completed"
    assert payload["tasks"]["stale-campaign|old-adgroup"]["status"] == "abandoned"
    assert payload["tasks"]["stale-campaign|old-adgroup"]["abandon_reason"] == "outside current copy scope"
