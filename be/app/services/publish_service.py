"""Publish kit (§8 "Publish kit"): a title, description, tags, and chapters written by the
text model from what the scenes say, and a thumbnail drawn by the image model; the user
edits the text. Chapters take their times from the render's scene timeline and follow
YouTube's rules (the first at 0:00, at least 3, each at least 10 seconds), otherwise there
are none.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.publish_kit import PublishKit
from app.db.models.scene import Scene
from app.errors import InvalidTransitionError
from app.providers.base import (
    GeneratedChapter,
    GeneratedImage,
    GeneratedPublishKit,
    ImageProvider,
    TextProvider,
)
from app.services.character_service import read_image
from app.services.job_service import create_job, has_active_job
from app.services.project_loading import get_project
from app.services.project_settings import effective_settings
from app.services.spending import FREE, CostEstimator, reserve
from app.storage.local import LocalStorage, thumbnail_path

MIN_CHAPTERS = 3
MIN_CHAPTER_MS = 10_000


def scene_text(project: Project, scene: Scene) -> str:
    """What is said in a scene: its narration, or its lines as "Name: text"."""
    if not project.is_cartoon:
        return scene.narration
    names = {character.id: character.name for character in project.cast}
    return " ".join(
        f"{names.get(line.character_id, 'Narrator') if line.character_id else 'Narrator'}: "
        f"{line.text}"
        for line in scene.lines
    )


def chapters_from(
    generated: Sequence[GeneratedChapter], timeline: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Chapter times from the scene timeline (pure): sorted, the first moved to 0:00, one
    shorter than 10 s merged into the one before; fewer than 3 left means none."""
    if not timeline:
        return []
    starts: dict[int, str] = {}
    for chapter in sorted(generated, key=lambda item: item.first_scene):
        index = chapter.first_scene - 1
        if 0 <= index < len(timeline) and index not in starts:
            starts[index] = chapter.title.strip()
    if not starts:
        return []
    first_index = min(starts)
    starts[0] = starts.pop(first_index)
    end_ms = int(timeline[-1]["end_ms"])
    chapters: list[dict[str, Any]] = []
    for index in sorted(starts):
        start_ms = 0 if index == 0 else int(timeline[index]["start_ms"])
        if chapters and start_ms - chapters[-1]["start_ms"] < MIN_CHAPTER_MS:
            continue
        chapters.append({"start_ms": start_ms, "title": starts[index]})
    if chapters and end_ms - chapters[-1]["start_ms"] < MIN_CHAPTER_MS and len(chapters) > 1:
        chapters.pop()
    return chapters if len(chapters) >= MIN_CHAPTERS else []


async def get_kit(session: AsyncSession, project_id: uuid.UUID) -> PublishKit | None:
    project = await get_project(session, project_id)
    return await session.scalar(select(PublishKit).where(PublishKit.project_id == project.id))


async def _kit_for_update(session: AsyncSession, project: Project) -> PublishKit:
    kit = await session.scalar(
        select(PublishKit).where(PublishKit.project_id == project.id).with_for_update()
    )
    if kit is None:
        kit = PublishKit(project_id=project.id, title=project.title)
        session.add(kit)
        await session.flush()
    return kit


async def _check_one_at_a_time(session: AsyncSession, project: Project, job_type: JobType) -> None:
    if await has_active_job(session, project.id, job_type):
        raise InvalidTransitionError(
            "This is already being written; wait for it to finish.",
            details={"project_id": str(project.id), "job_type": job_type.value},
        )


async def queue_kit(
    session: AsyncSession, project: Project, *, estimator: CostEstimator = FREE
) -> Job:
    """Write the title, description, tags, and chapters (a small text call); commits. 409
    without scenes that say something, and while it is already being written."""
    if not any(scene_text(project, scene).strip() for scene in project.scenes):
        raise InvalidTransitionError(
            "Write the script first: the kit is written from what the scenes say.",
            details={"project_id": str(project.id)},
        )
    await _check_one_at_a_time(session, project, JobType.write_publish_kit)
    job = create_job(session, project, JobType.write_publish_kit)
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


async def produce_kit(project: Project, *, text_provider: TextProvider) -> GeneratedPublishKit:
    """The provider call; touches no database state."""
    return await text_provider.write_publish_kit(
        title=project.title,
        topic=project.topic,
        language=effective_settings(project).language,
        scenes=[scene_text(project, scene) for scene in project.scenes],
    )


async def save_kit(session: AsyncSession, project: Project, generated: GeneratedPublishKit) -> None:
    """Write the kit's text (the thumbnail stays); the runner commits."""
    kit = await _kit_for_update(session, project)
    render = project.current_render
    timeline = render.scene_timeline if render is not None and render.scene_timeline else []
    kit.title = generated.title.strip()
    kit.description = generated.description.strip()
    kit.tags = list(generated.tags)
    kit.chapters = chapters_from(generated.chapters, timeline)


async def update_kit(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    title: str | None,
    description: str | None,
    tags: list[str] | None,
    chapters: list[dict[str, Any]] | None,
) -> PublishKit:
    """Edit the kit's text; commits."""
    project = await get_project(session, project_id, for_update=True)
    kit = await _kit_for_update(session, project)
    if title is not None:
        kit.title = title.strip()
    if description is not None:
        kit.description = description.strip()
    if tags is not None:
        kit.tags = [tag.strip() for tag in tags if tag.strip()]
    if chapters is not None:
        kit.chapters = sorted(chapters, key=lambda item: int(item["start_ms"]))
    await session.commit()
    return kit


async def queue_thumbnail(
    session: AsyncSession, project: Project, *, estimator: CostEstimator = FREE
) -> Job:
    """Draw a thumbnail (one image call); commits. 409 without an approved scene image to
    start from, and while one is already being drawn."""
    first = project.scenes[0] if project.scenes else None
    image = first.current_image if first is not None else None
    if image is None or image.status is not ContentStatus.approved:
        raise InvalidTransitionError(
            "Approve the first scene's image first: the thumbnail starts from it.",
            details={"project_id": str(project.id)},
        )
    await _check_one_at_a_time(session, project, JobType.generate_thumbnail)
    job = create_job(session, project, JobType.generate_thumbnail)
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


def thumbnail_prompt(*, title: str, style_prompt: str) -> str:
    """Unlike scene images, a thumbnail carries its title as large text."""
    style = f"Visual style: {style_prompt.strip()}. " if style_prompt.strip() else ""
    return (
        f"{style}A video thumbnail built from the reference image: keep its main subject "
        "large and recognizable, bold composition, strong contrast, vivid but natural colours. "
        f"Add the title in large, bold, highly readable letters: “{title.strip()}”. "
        "Spell it exactly; no other text, no logos, no watermarks."
    )


async def produce_thumbnail(
    session: AsyncSession, project: Project, *, image_provider: ImageProvider, storage: LocalStorage
) -> GeneratedImage:
    """The image call, from the kit's (or project's) title and scene 1's approved image."""
    kit = await get_kit(session, project.id)
    title = kit.title if kit is not None and kit.title else project.title
    first = project.scenes[0] if project.scenes else None
    image = first.current_image if first is not None else None
    if image is None or image.file_path is None or image.status is not ContentStatus.approved:
        raise InvalidTransitionError("The first scene's image is no longer approved.", details={})
    reference = await read_image(storage, image.file_path)
    settings = effective_settings(project)
    await session.commit()
    return await image_provider.generate_image(
        prompt=thumbnail_prompt(title=title, style_prompt=settings.style_prompt),
        aspect_ratio=settings.aspect_ratio,
        reference_image=reference,
    )


async def save_thumbnail(
    session: AsyncSession,
    project: Project,
    job: Job,
    image: GeneratedImage,
    storage: LocalStorage,
) -> None:
    relative_path = thumbnail_path(project.id, job.id, image.mime_type)
    await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, image.data)
    kit = await _kit_for_update(session, project)
    kit.thumbnail_path = relative_path
