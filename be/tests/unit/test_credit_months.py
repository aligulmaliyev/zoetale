"""fix/yearly-credits: the credit months of a yearly period (pure). A month starts on the
same day of the month as the period, the month's last day when it is shorter, and never
drifts; a 365-day period has exactly twelve."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

import pytest

from app.services.billing_service import (
    add_months,
    credit_month_index,
    credit_month_start,
    refund_coverage,
    refunded_month_credits,
)


def _at(year: int, month: int, day: int, hour: int = 10) -> datetime:
    return datetime(year, month, day, hour, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("months", "expected"),
    [
        (0, _at(2027, 1, 31)),
        (1, _at(2027, 2, 28)),
        (2, _at(2027, 3, 31)),
        (3, _at(2027, 4, 30)),
        (11, _at(2027, 12, 31)),
        (12, _at(2028, 1, 31)),
        (13, _at(2028, 2, 29)),
        (-1, _at(2026, 12, 31)),
    ],
)
def test_a_month_later_is_the_same_day_or_the_month_s_last(months: int, expected: datetime) -> None:
    assert add_months(_at(2027, 1, 31), months) == expected


def test_the_day_never_drifts_after_a_short_month() -> None:
    february = add_months(_at(2027, 1, 31), 1)

    assert february.day == 28
    # Counted from the start, not from February's 28th.
    assert add_months(_at(2027, 1, 31), 2).day == 31
    assert add_months(february, 1).day == 28


def test_the_month_s_start_inside_the_period() -> None:
    start = _at(2027, 1, 31)
    end = start + timedelta(days=365)

    assert credit_month_start(start, end, start - timedelta(seconds=1)) is None
    assert credit_month_start(start, end, start) == start
    assert credit_month_start(start, end, _at(2027, 2, 28) - timedelta(seconds=1)) == start
    assert credit_month_start(start, end, _at(2027, 2, 28)) == _at(2027, 2, 28)
    assert credit_month_start(start, end, _at(2027, 3, 31, hour=9)) == _at(2027, 2, 28)
    assert credit_month_start(start, end, _at(2027, 3, 31)) == _at(2027, 3, 31)
    assert credit_month_start(start, end, end - timedelta(seconds=1)) == _at(2027, 12, 31)
    assert credit_month_start(start, end, end) is None


@pytest.mark.parametrize(
    "start",
    [_at(2027, 1, 1), _at(2027, 1, 31), _at(2027, 8, 30), _at(2028, 2, 29), _at(2027, 12, 31)],
)
def test_a_year_long_period_has_exactly_twelve_credit_months(start: datetime) -> None:
    end = start + timedelta(days=365)
    starts = set()
    moment = start
    while moment < end:
        month_start = credit_month_start(start, end, moment)
        assert month_start is not None and month_start <= moment
        starts.add(month_start)
        moment += timedelta(hours=6)

    assert sorted(starts) == [add_months(start, months) for months in range(12)]


def test_months_are_counted_in_utc() -> None:
    baku = timezone(timedelta(hours=4))
    # 1 February 02:00 in Baku is 31 January 22:00 UTC.
    start = datetime(2027, 2, 1, 2, 0, tzinfo=baku)
    end = start + timedelta(days=365)

    assert credit_month_start(start, end, _at(2027, 3, 1)) == datetime(
        2027, 2, 28, 22, 0, tzinfo=UTC
    )


def test_a_period_no_longer_than_a_month_has_only_its_start() -> None:
    # The fake provider's 30-day period from the 1st of February outlasts February.
    start = _at(2027, 2, 1)
    end = start + timedelta(days=30)

    assert credit_month_start(start, end, _at(2027, 3, 2)) == start
    assert credit_month_start(start, start + timedelta(days=31), _at(2027, 3, 2)) == start
    assert credit_month_start(start, start + timedelta(days=32), _at(2027, 3, 2)) == _at(2027, 3, 1)


# --- M52: what a refund covers ---------------------------------------------------------------


@pytest.mark.parametrize(("months", "index"), [(0, 0), (1, 1), (5, 5), (11, 11)])
def test_a_credit_month_s_index_counts_from_the_period_s_start(months: int, index: int) -> None:
    start = _at(2027, 1, 31)
    assert credit_month_index(start, add_months(start, months)) == index
    assert credit_month_index(start, add_months(start, months) + timedelta(days=3)) == index


def test_a_month_s_index_never_runs_ahead_of_a_shorter_month() -> None:
    # The second month of a period starting on the 31st begins on the 28th of February.
    start = _at(2027, 1, 31)
    assert credit_month_index(start, _at(2027, 2, 28)) == 1
    assert credit_month_index(start, _at(2027, 2, 27)) == 0


@pytest.mark.parametrize(
    ("index", "before", "after", "covered"),
    [
        # A monthly period: exactly the share refunded.
        (0, Fraction(0), Fraction(1), Fraction(1)),
        (0, Fraction(0), Fraction(1, 2), Fraction(1, 2)),
        (0, Fraction(1, 2), Fraction(1), Fraction(1, 2)),
    ],
)
def test_a_monthly_period_is_covered_by_the_share_refunded(
    index: int, before: Fraction, after: Fraction, covered: Fraction
) -> None:
    assert refund_coverage(index, 1, before, after) == covered


def test_a_yearly_refund_covers_the_end_of_the_year_first() -> None:
    half = [refund_coverage(month, 12, Fraction(0), Fraction(1, 2)) for month in range(12)]
    assert half == [Fraction(0)] * 6 + [Fraction(1)] * 6
    rest = [refund_coverage(month, 12, Fraction(1, 2), Fraction(1)) for month in range(12)]
    assert rest == [Fraction(1)] * 6 + [Fraction(0)] * 6
    # A twenty-fourth of the year: half of the last month.
    assert refund_coverage(11, 12, Fraction(0), Fraction(1, 24)) == Fraction(1, 2)
    assert refund_coverage(10, 12, Fraction(0), Fraction(1, 24)) == 0


def test_the_credits_a_refund_takes_are_rounded_down() -> None:
    def taken(granted: int, refunded: str, paid: str = "29.00", period: str = "29.00") -> int:
        return refunded_month_credits(
            granted,
            index=0,
            months=1,
            payment_usd=Decimal(paid),
            refunded_before_usd=Decimal(0),
            refunded_after_usd=Decimal(refunded),
            period_paid_usd=Decimal(period),
        )

    assert taken(3500, "29.00") == 3500
    assert taken(3500, "10.00") == 1206  # 1,206.9
    assert taken(3500, "0.01") == 1  # 1.2
    assert taken(3500, "0.00") == 0
    # An upgrade's proration paid $17 of the period's $29: the $12 payment's refund takes
    # its part of the month's credits only.
    assert taken(3500, "12.00", paid="12.00") == 1448  # 1,448.3
    assert taken(0, "29.00") == 0
