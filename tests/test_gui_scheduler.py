from gui_scheduler import CopyTop3IntervalScheduler


def test_copy_top3_scheduler_starts_when_interval_is_due():
    now = [1000.0]
    scheduler = CopyTop3IntervalScheduler(now=lambda: now[0])
    scheduler.configure(enabled=True, interval_minutes=1)

    assert scheduler.should_start(is_running=False) is False

    now[0] = 1060.0

    assert scheduler.should_start(is_running=False) is True


def test_copy_top3_scheduler_does_not_start_when_disabled_or_running():
    now = [1000.0]
    scheduler = CopyTop3IntervalScheduler(now=lambda: now[0])
    scheduler.configure(enabled=True, interval_minutes=1)
    now[0] = 1060.0

    assert scheduler.should_start(is_running=True) is False

    scheduler.configure(enabled=False, interval_minutes=1)

    assert scheduler.should_start(is_running=False) is False


def test_copy_top3_scheduler_reschedules_after_start():
    now = [1000.0]
    scheduler = CopyTop3IntervalScheduler(now=lambda: now[0])
    scheduler.configure(enabled=True, interval_minutes=1)
    now[0] = 1060.0

    scheduler.mark_started()

    assert scheduler.should_start(is_running=False) is False
    now[0] = 1120.0
    assert scheduler.should_start(is_running=False) is True
