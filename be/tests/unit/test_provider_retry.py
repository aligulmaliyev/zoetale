import pytest

from app.errors import ProviderPermanentError, ProviderTransientError, ProviderValidationError
from app.providers.retry import backoff_delay_seconds, call_with_retry


class _Operation:
    """Raises the queued errors in order, then returns "ok"."""

    def __init__(self, *errors: Exception) -> None:
        self._errors = list(errors)
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        if self._errors:
            raise self._errors.pop(0)
        return "ok"


class _RecordingSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


async def test_transient_error_is_retried_until_success() -> None:
    operation = _Operation(ProviderTransientError("429"), ProviderTransientError("503"))
    sleep = _RecordingSleep()

    result = await call_with_retry(
        operation, operation_name="test", max_attempts=3, base_delay_seconds=1.0, sleep=sleep
    )

    assert result == "ok"
    assert operation.calls == 3
    assert len(sleep.delays) == 2
    assert 0.5 <= sleep.delays[0] <= 1.0
    assert 1.0 <= sleep.delays[1] <= 2.0


async def test_transient_error_is_raised_when_attempts_run_out() -> None:
    operation = _Operation(*(ProviderTransientError("timeout") for _ in range(3)))
    sleep = _RecordingSleep()

    with pytest.raises(ProviderTransientError):
        await call_with_retry(operation, operation_name="test", max_attempts=3, sleep=sleep)

    assert operation.calls == 3
    assert len(sleep.delays) == 2


@pytest.mark.parametrize(
    "error",
    [ProviderPermanentError("400"), ProviderValidationError("bad json"), ValueError("bug")],
)
async def test_non_transient_errors_are_not_retried(error: Exception) -> None:
    operation = _Operation(error)
    sleep = _RecordingSleep()

    with pytest.raises(type(error)):
        await call_with_retry(operation, operation_name="test", max_attempts=3, sleep=sleep)

    assert operation.calls == 1
    assert sleep.delays == []


def test_backoff_delay_doubles_and_is_capped() -> None:
    delays = [
        backoff_delay_seconds(attempt, base_delay_seconds=1.0, max_delay_seconds=5.0)
        for attempt in range(1, 6)
    ]

    assert delays == [1.0, 2.0, 4.0, 5.0, 5.0]
