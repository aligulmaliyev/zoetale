"""Rewriting one scene's script with the text model, as the user instructs.

A `rewrite_scene` job's suggestion is its `result`: nothing changes until the user applies
it with the usual scene and line edits (which then invalidate as any edit does).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import InvalidTransitionError
from app.providers.base import (
    NARRATOR_SPEAKER,
    RewriteLine,
    RewrittenScene,
    SceneToRewrite,
    TextProvider,
)
from app.services.english_prompts import english_rewrite
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.project_loading import get_project
from app.services.project_settings import effective_settings
from app.services.script_service import check_no_script_job
from app.services.spending import FREE, CostEstimator, reserve


async def queue_scene_rewrite(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    *,
    instruction: str,
    estimator: CostEstimator = FREE,
) -> Job:
    """Queue a `rewrite_scene` job; commits. `project` must be locked. 409 while a script
    job runs, for a scene without text yet, and while this scene already has a rewrite
    queued or running."""
    await check_no_script_job(session, project)
    has_text = bool(scene.lines) if project.is_cartoon else bool(scene.narration.strip())
    if not has_text:
        raise InvalidTransitionError(
            "The scene has no text to rewrite yet.", {"scene_id": str(scene.id)}
        )
    running = await session.scalar(
        select(Job.id)
        .where(
            Job.job_type == JobType.rewrite_scene,
            Job.target_id == scene.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .limit(1)
    )
    if running is not None:
        raise InvalidTransitionError(
            "This scene is already being rewritten.", {"scene_id": str(scene.id)}
        )
    job = create_job(
        session,
        project,
        JobType.rewrite_scene,
        target_id=scene.id,
        payload={"instruction": " ".join(instruction.split())},
    )
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


def _speaker(project: Project, character_id: uuid.UUID | None) -> str:
    if character_id is None:
        return NARRATOR_SPEAKER
    names = {character.id: character.name for character in project.cast}
    return names.get(character_id, NARRATOR_SPEAKER)


def _spoken_text(project: Project, scene: Scene) -> str:
    """A scene's script as one string, for the neighbouring scenes' context."""
    if not project.is_cartoon:
        return scene.narration
    return " ".join(f"{_speaker(project, line.character_id)}: {line.text}" for line in scene.lines)


def scene_to_rewrite(project: Project, scene: Scene) -> SceneToRewrite:
    """What the rewriter sees of `scene`: its script, image prompt, and its neighbours."""
    index = project.scenes.index(scene)
    previous = project.scenes[index - 1] if index > 0 else None
    following = project.scenes[index + 1] if index + 1 < len(project.scenes) else None
    return SceneToRewrite(
        language=effective_settings(project).language,
        tone=project.series.tone if project.series is not None else "",
        narration="" if project.is_cartoon else scene.narration,
        lines=[
            RewriteLine(speaker=_speaker(project, line.character_id), text=line.text)
            for line in scene.lines
        ]
        if project.is_cartoon
        else [],
        image_prompt=scene.image_prompt,
        previous_text=_spoken_text(project, previous) if previous is not None else "",
        next_text=_spoken_text(project, following) if following is not None else "",
    )


async def produce_rewrite(
    session: AsyncSession, job: Job, *, text_provider: TextProvider
) -> RewrittenScene | None:
    """The provider call of a `rewrite_scene` job; ends the read transaction first. None
    when the scene is gone."""
    if job.project_id is None:
        raise ValueError(f"Job {job.id} has no project.")
    project = await get_project(session, job.project_id)
    scene = next((item for item in project.scenes if item.id == job.target_id), None)
    if scene is None:
        await session.commit()
        return None
    to_rewrite = scene_to_rewrite(project, scene)
    names = [character.name for character in project.scene_cast] + [
        str(subject["name"]) for subject in project.recurring_subjects
    ]
    await session.commit()
    rewrite = await text_provider.rewrite_scene(
        scene=to_rewrite, instruction=str(job.payload["instruction"])
    )
    # M34b: the image prompt is English (one more text call on a hit, best effort).
    return await english_rewrite(rewrite, names=names, text_provider=text_provider)
