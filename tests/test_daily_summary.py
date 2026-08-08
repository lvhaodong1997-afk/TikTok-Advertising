from datetime import date

from daily_summary import DailySummary


def test_daily_summary_counts_rounds_and_closed_ads(tmp_path):
    summary = DailySummary(tmp_path / "daily_summary.csv")
    today = date(2026, 7, 16)

    summary.record_round_finished(today)
    summary.record_ad_closed(today)
    summary.record_ad_closed(today)
    summary.record_round_finished(today)

    assert (tmp_path / "daily_summary.csv").read_text(encoding="utf-8") == (
        "日期,执行次数,关闭广告条数\n"
        "2026-07-16,2,2\n"
    )


def test_daily_summary_updates_only_the_matching_date(tmp_path):
    summary_path = tmp_path / "daily_summary.csv"
    summary_path.write_text(
        "日期,执行次数,关闭广告条数\n"
        "2026-07-15,3,5\n",
        encoding="utf-8",
    )
    summary = DailySummary(summary_path)

    summary.record_ad_closed(date(2026, 7, 16))

    assert summary_path.read_text(encoding="utf-8") == (
        "日期,执行次数,关闭广告条数\n"
        "2026-07-15,3,5\n"
        "2026-07-16,0,1\n"
    )
