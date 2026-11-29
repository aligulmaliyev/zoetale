"""What paid provider calls used, for the cost ledger (CLAUDE.md §8 "Spending").

Providers report usage here as each call returns; they never touch the database. The job
runner collects the usage of a job (`collect_usage`) and records its cost afterwards, so a
billed call counts even when the job fails later (e.g. a retried validation failure).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal

from app.db.enums import CostKind


@dataclass(frozen=True)
class Usage:
    kind: CostKind
    provider: str
    model: str
    # Token counts (`input_tokens`, `output_tokens`, `thought_tokens`, per modality
    # `output_image_tokens` / `output_audio_tokens`), generated `seconds`, or `images`.
    units: dict[str, int] = field(default_factory=dict)
    # Set when the provider knows the price itself (video: seconds x price per second);
    # otherwise the cost comes from the token counts and GEMINI_PRICES.
    cost_usd: Decimal | None = None


_collected: ContextVar[list[Usage] | None] = ContextVar("usage_collected", default=None)


@contextmanager
def collect_usage() -> Iterator[list[Usage]]:
    """Collect every usage reported inside the block (this task and the tasks it awaits)."""
    collected: list[Usage] = []
    token = _collected.set(collected)
    try:
        yield collected
    finally:
        _collected.reset(token)


def report_usage(usage: Usage) -> None:
    """Record a call's usage; outside `collect_usage` (e.g. manual scripts) it is dropped."""
    collected = _collected.get()
    if collected is not None:
        collected.append(usage)
