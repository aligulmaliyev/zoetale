"""M34b: a character's missing look description, written from its approved main design.

A character copied from the library, made from photos, or saved with a placeholder (".")
may have an approved main design but no `visual_description`. Scene images and the image
check read that description, and the character form asked the user to type one, which sent
every approved view back to draft. Now a `describe_character_design` job writes it from the
approved main (one small multimodal text call, reserved like other text work). It describes
what is already approved, so filling it invalidates nothing; it never overwrites a
description the user wrote meanwhile.

Queued by itself (best effort: never refuses the change that triggered it; skipped without
the user's key or past the spending limit) when a main design is approved, when a library
character is copied into a series, and when a character is saved to the library;
`scripts/fill_character_descriptions.py` queues it for the characters made before.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CharacterView, ContentStatus, JobType
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.series import Series
from app.errors import BudgetExceededError, InvalidTransitionError
from app.providers.base import GeneratedImage, TextProvider
from app.services.generation_access import current_access
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.project_loading import get_character
from app.services.spending import (
    CostEstimator,
    check_budget,
    design_description_estimate,
    reserve,
)
from app.storage.local import LocalStorage, mime_type_for_path


def is_description_missing(text: str) -> bool:
    """No letter at all: empty, or a placeholder such as "." typed to get past a form."""
    return not any(char.isalpha() for char in text)


def needs_description(character: Character) -> bool:
    """An approved, finished main design and no look description."""
    main = character.current_design(CharacterView.main)
    return (
        is_description_missing(character.visual_description)
        and main is not None
        and main.status is ContentStatus.approved
        and main.file_path is not None
    )


async def active_description(session: AsyncSession, character_id: uuid.UUID) -> Job | None:
    return await session.scalar(
        select(Job)
        .where(
            Job.job_type == JobType.describe_character_design,
            Job.target_id == character_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .limit(1)
    )


def _description_job(session: AsyncSession, series: Series, character: Character) -> Job:
    main = character.current_design(CharacterView.main)
    if main is None:
        raise ValueError(f"Character {character.id} has no main design.")
    return create_job(
        session,
        series,
        JobType.describe_character_design,
        target_id=character.id,
        payload={"character_id": str(character.id), "design_id": str(main.id)},
    )


async def queue_description_if_needed(
    session: AsyncSession, series: Series, character: Character, estimator: CostEstimator
) -> Job | None:
    """Queue a description when the character needs one (the caller commits). Best effort:
    nothing is queued while one is active, without the user's key, or past the limit."""
    if not needs_description(character) or await active_description(session, character.id):
        return None
    access = current_access()
    if access is not None and (
        access.job_needs_key(JobType.describe_character_design) and not access.has_key
    ):
        return None
    try:
        await check_budget(
            session, series, design_description_estimate(estimator), owner_id=series.owner_id
        )
    except BudgetExceededError:
        return None
    job = _description_job(session, series, character)
    await reserve(session, series, [job], estimator)
    return job


async def queue_description(
    session: AsyncSession, character_id: uuid.UUID, estimator: CostEstimator
) -> Job:
    """Queue a description, saying why when it cannot (the fill script); commits. 409 when
    the character has a description, no approved main design, or one is being written;
    `budget_exceeded` past the series' limit."""
    scope, character = await get_character(session, character_id, for_update=True)
    if not needs_description(character):
        raise InvalidTransitionError(
            "The character has a look description or no approved main design.",
            {"character_id": str(character_id)},
        )
    if await active_description(session, character.id) is not None:
        raise InvalidTransitionError(
            "A description is already being written.", {"character_id": str(character_id)}
        )
    job = _description_job(session, scope.series, character)
    await reserve(session, scope.series, [job], estimator)
    await session.commit()
    return job


async def describe_design(
    session: AsyncSession, job: Job, *, text_provider: TextProvider, storage: LocalStorage
) -> str | None:
    """The `describe_character_design` job: read the approved main design (no lock held
    during the call), then write the description unless the character got one meanwhile
    or its main design is no longer the approved version the job was queued for. Returns
    the description written, or None."""
    character_id = job.target_id
    design_id = str(job.payload.get("design_id", ""))
    if character_id is None:
        return None
    _, character = await get_character(session, character_id)
    main = character.current_design(CharacterView.main)
    if not needs_description(character) or main is None or str(main.id) != design_id:
        await session.commit()
        return None
    if main.file_path is None:
        await session.commit()
        return None
    design = GeneratedImage(
        data=await storage.read_bytes(main.file_path),
        mime_type=mime_type_for_path(main.file_path),
    )
    name = character.name
    await session.commit()

    answer = await text_provider.describe_character_design(name=name, design=design)

    _, character = await get_character(session, character_id, for_update=True)
    main = character.current_design(CharacterView.main)
    if not needs_description(character) or main is None or str(main.id) != design_id:
        return None
    character.visual_description = answer.visual_description.strip()
    return character.visual_description
