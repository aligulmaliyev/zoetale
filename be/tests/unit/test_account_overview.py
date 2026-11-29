"""The pure parts of the account views: estimated time left and calendar months."""

from datetime import UTC, date, datetime, timedelta, timezone

from app.services.account_overview import month_starts, remaining_seconds


def test_the_estimate_is_the_median_less_the_time_under_way() -> None:
    assert remaining_seconds([30, 50, 40], elapsed_seconds=10) == 30
    assert remaining_seconds([10, 12, 14, 100], elapsed_seconds=0, scale=8) == 104


def test_the_estimate_needs_three_samples_and_never_goes_below_zero() -> None:
    assert remaining_seconds([], elapsed_seconds=0) is None
    assert remaining_seconds([30, 40], elapsed_seconds=0) is None
    assert remaining_seconds([30, 40, 50], elapsed_seconds=90) == 0


def test_months_are_calendar_months_in_utc_oldest_first() -> None:
    assert month_starts(datetime(2026, 2, 14, tzinfo=UTC), 4) == [
        date(2025, 11, 1),
        date(2025, 12, 1),
        date(2026, 1, 1),
        date(2026, 2, 1),
    ]
    # 1 March 00:30 in UTC+2 is still February in UTC.
    late = datetime(2026, 3, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    assert month_starts(late, 1) == [date(2026, 2, 1)]
