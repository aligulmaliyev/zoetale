"""Write the missing look descriptions of characters from their approved main designs (M34b).

Characters copied from the library, made from photos, or saved with "." may have an
approved main design and no look description (no letter in it). New ones get it by
themselves when their main design is approved; this script fills the ones made before.

  uv run python -m scripts.fill_character_descriptions                 # list, with the price
  uv run python -m scripts.fill_character_descriptions --apply          # lists; writes nothing
  uv run python -m scripts.fill_character_descriptions --apply --real   # PAID: Gemini calls

Without --real nothing is written: the placeholder text provider would put placeholder text
into real characters. With --apply --real it queues one `describe_character_design` job per
character (reserved within its series' spending limit, paid with the owner's Gemini key; in
development the server's key counts) and runs those jobs only, never anyone else's queued
work, with the configured text provider (TEXT_PROVIDER must be gemini). Each is one small
multimodal text call. A description written meanwhile is never overwritten, and filling
one sends nothing back to draft.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.db.enums import CharacterView, ContentStatus, JobStatus
from app.db.models.asset import CharacterDesignAsset
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.series import Series
from app.db.models.user import User
from app.db.session import build_engine, build_sessionmaker
from app.errors import InvalidTransitionError
from app.logging_config import configure_logging
from app.services.auth_service import normalize_email
from app.services.design_description import is_description_missing, queue_description
from app.services.job_service import ACTIVE_JOB_STATUSES
from app.services.spending import CostEstimator, design_description_estimate
from app.workers.handlers import JobContext
from app.workers.runner import JobRunner

# How long to wait for a job another runner (the dev server's) claimed first.
_WAIT_SECONDS = 180


@dataclass(frozen=True)
class Candidate:
    character_id: uuid.UUID
    name: str
    series_title: str
    is_library: bool


async def find_candidates(session: AsyncSession, owner_email: str | None) -> list[Candidate]:
    """Characters with an approved, finished main design and no look description."""
    statement = (
        select(
            Character.id,
            Character.name,
            Character.visual_description,
            Series.title,
            Series.is_library,
        )
        .join(Series, Series.id == Character.series_id)
        .join(CharacterDesignAsset, CharacterDesignAsset.character_id == Character.id)
        .where(
            CharacterDesignAsset.view == CharacterView.main,
            CharacterDesignAsset.is_current.is_(True),
            CharacterDesignAsset.status == ContentStatus.approved,
            CharacterDesignAsset.file_path.is_not(None),
        )
        .order_by(Series.title, Character.position)
    )
    if owner_email is not None:
        owner_id = await session.scalar(
            select(User.id).where(User.email == normalize_email(owner_email))
        )
        if owner_id is None:
            raise SystemExit(f"No user with the email {owner_email}.")
        statement = statement.where(Series.owner_id == owner_id)
    rows = (await session.execute(statement)).all()
    return [
        Candidate(row.id, row.name, row.title, row.is_library)
        for row in rows
        if is_description_missing(row.visual_description)
    ]


def _gemini_estimate(settings: Settings) -> Decimal:
    """One description's estimated price with Gemini, whatever TEXT_PROVIDER says."""
    priced = settings.model_copy(update={"text_provider": "gemini"})
    return design_description_estimate(CostEstimator.from_settings(priced))


async def _wait_until_done(
    sessionmaker: async_sessionmaker[AsyncSession], job_id: uuid.UUID
) -> Job | None:
    for _ in range(_WAIT_SECONDS):
        async with sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status not in ACTIVE_JOB_STATUSES:
                return job
        await asyncio.sleep(1)
    return None


async def apply(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    candidates: Sequence[Candidate],
) -> int:
    estimator = CostEstimator.from_settings(settings)
    runner = JobRunner(
        sessionmaker,
        JobContext.from_settings(settings),
        concurrency=1,
        poll_interval_seconds=settings.job_poll_interval_seconds,
        max_attempts=settings.job_max_attempts,
    )
    failures = 0
    for candidate in candidates:
        try:
            async with sessionmaker() as session:
                job = await queue_description(session, candidate.character_id, estimator)
                job_id = job.id
        except InvalidTransitionError as error:
            print(f"  skipped {candidate.name}: {error.message}")
            failures += 1
            continue
        await runner.run_job(job_id)
        finished = await _wait_until_done(sessionmaker, job_id)
        if finished is None:
            print(f"  {candidate.name}: still running after {_WAIT_SECONDS} s (job {job_id})")
            failures += 1
        elif finished.status is JobStatus.succeeded:
            written = (finished.result or {}).get("visual_description")
            print(f"  {candidate.name}: {written or 'nothing written (changed meanwhile)'}")
        else:
            print(f"  {candidate.name}: failed: {finished.error_message}")
            failures += 1
    return failures


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true", help="write the descriptions")
    parser.add_argument(
        "--real", action="store_true", help="with --apply: describe with Gemini (paid)"
    )
    parser.add_argument("--owner-email", help="only this user's characters")
    parser.add_argument("--verbose", action="store_true", help="show LOG_LEVEL logs")
    return parser.parse_args(argv)


async def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse_arguments(argv)
    settings = get_settings()
    configure_logging(settings.log_level if arguments.verbose else "WARNING")
    engine = build_engine(settings.database_url)
    sessionmaker = build_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            candidates = await find_candidates(session, arguments.owner_email)
        each = _gemini_estimate(settings)
        print(f"{len(candidates)} character(s) with an approved main design and no look:")
        for candidate in candidates:
            place = "library" if candidate.is_library else f"series “{candidate.series_title}”"
            print(f"  {candidate.character_id}  {candidate.name}  ({place})")
        if candidates:
            total = each * len(candidates)
            print(f"Estimated with Gemini: ≈ ${each:.4f} each, ≈ ${total:.4f} in all.")
        if not candidates or not arguments.apply:
            return 0
        if not arguments.real:
            print("Nothing written: add --real to describe them with Gemini (paid).")
            return 0
        if settings.text_provider != "gemini":
            print("TEXT_PROVIDER is not gemini: nothing written.", file=sys.stderr)
            return 1
        print("Describing (paid Gemini calls):")
        failures = await apply(settings, sessionmaker, candidates)
        return 1 if failures else 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
