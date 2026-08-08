import json

from gui_log_viewer import latest_log_lines, read_csv_preview, read_latest_csv_preview, read_recent_log_records


def test_latest_log_lines_reads_latest_jsonl_as_readable_text(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "2026-07-16.jsonl").write_text('{"event":"old"}\n', encoding="utf-8")
    (log_dir / "2026-07-17.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"timestamp": "2026-07-17T10:00:00", "event": "bot_start"}, ensure_ascii=False),
                json.dumps({"timestamp": "2026-07-17T10:01:00", "event": "round_execution_summary", "message": "完成"}, ensure_ascii=False),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    lines = latest_log_lines(log_dir, limit=1)

    assert lines == ["2026-07-17T10:01:00 | round_execution_summary | 完成"]


def test_read_csv_preview_handles_utf8_sig_csv(tmp_path):
    csv_path = tmp_path / "daily_summary.csv"
    csv_path.write_text("日期,执行次数\n2026-07-17,2\n", encoding="utf-8-sig")

    preview = read_csv_preview(csv_path)

    assert preview == [["日期", "执行次数"], ["2026-07-17", "2"]]


def test_read_latest_csv_preview_finds_instance_logs(tmp_path):
    log_dir = tmp_path / "logs"
    instance_dir = log_dir / "instances" / "top_down"
    instance_dir.mkdir(parents=True)
    (instance_dir / "adgroup_copy_actions.csv").write_text("推广系列,广告组\nc1,g1\n", encoding="utf-8-sig")

    preview = read_latest_csv_preview(log_dir, "adgroup_copy_actions.csv")

    assert preview == [["推广系列", "广告组"], ["c1", "g1"]]


def test_read_csv_preview_returns_header_and_latest_rows(tmp_path):
    csv_path = tmp_path / "actions.csv"
    csv_path.write_text("时间,动作\n10:00,a\n10:01,b\n10:02,c\n10:03,d\n", encoding="utf-8-sig")

    preview = read_csv_preview(csv_path, limit=3)

    assert preview == [["时间", "动作"], ["10:02", "c"], ["10:03", "d"]]


def test_latest_log_lines_uses_file_modification_time_across_instances(tmp_path):
    log_dir = tmp_path / "logs"
    old_dir = log_dir / "instances" / "monitor"
    new_dir = log_dir / "instances" / "top_down"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)
    old_file = old_dir / "2026-07-17.jsonl"
    new_file = new_dir / "2026-07-16.jsonl"
    old_file.write_text('{"timestamp":"2026-07-17T10:00:00","event":"old"}\n', encoding="utf-8")
    new_file.write_text('{"timestamp":"2026-07-17T11:00:00","event":"new"}\n', encoding="utf-8")
    old_file.touch()
    new_file.touch()
    import os
    os.utime(old_file, (1, 1))
    os.utime(new_file, (2, 2))

    assert latest_log_lines(log_dir, limit=1) == ["2026-07-17T11:00:00 | new"]


def test_recent_log_records_include_source_severity_and_context(tmp_path):
    log_dir = tmp_path / "logs" / "instances" / "copy_top3"
    log_dir.mkdir(parents=True)
    (log_dir / "2026-07-17.jsonl").write_text(
        json.dumps(
            {
                "timestamp": "2026-07-17T12:00:00",
                "event": "workflow_paused",
                "campaign_name": "campaign-a",
                "adgroup_name": "group-b",
                "error": "页面异常",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    records = read_recent_log_records(tmp_path / "logs", limit=10)

    assert records == [
        {
            "timestamp": "2026-07-17T12:00:00",
            "event": "workflow_paused",
            "severity": "error",
            "source": "copy_top3",
            "campaign": "campaign-a",
            "adgroup": "group-b",
            "message": "页面异常",
        }
    ]


def test_recent_log_records_preserve_bulk_close_round_numbers(tmp_path):
    log_dir = tmp_path / "logs" / "instances" / "bulk_close_ads"
    log_dir.mkdir(parents=True)
    (log_dir / "2026-07-25.jsonl").write_text(
        json.dumps(
            {
                "timestamp": "2026-07-25T10:30:00",
                "event": "bulk_close_ads_finished",
                "scanned_ads": 56,
                "matched_ads": 7,
                "closed_ads": 3,
                "failed_ads": 1,
                "suspected_missing": False,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    records = read_recent_log_records(tmp_path / "logs", limit=10)

    assert records[0]["scanned_ads"] == 56
    assert records[0]["matched_ads"] == 7
    assert records[0]["closed_ads"] == 3
    assert records[0]["failed_ads"] == 1
