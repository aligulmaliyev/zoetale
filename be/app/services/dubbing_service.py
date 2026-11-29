"""Dubbing (§8 "Dubbing"): a narration project's copy in another language.

The copy keeps every setting but the language, and its scenes keep their images and clips
(the files are shared, never changed): only the narration is translated (one text call)
and the audio is made again in the new language. The copied scripts, images, and clips
wait for review again; a clip whose new audio no longer fits goes back to draft when that
audio is approved, as always. Episodes are not dubbed: their language belongs to the series.
"""

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    AmbientMode,
    ContentStatus,
    JobType,
    MouthMotion,
    QualityMode,
    VideoResolution,
)
from app.db.models.asset import ImageAsset, VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.errors import InvalidInputError, InvalidTransitionError
from app.providers.base import TextProvider
from app.services.job_service import create_job, has_active_job
from app.services.project_service import create_project
from app.services.state_machine import set_asset_status
from app.services.voice_service import TtsProviders
from app.storage.local import (
    LocalStorage,
    clip_ambience_path,
    clip_path,
    image_path,
    mime_type_for_path,
)


def _primary(language: str) -> str:
    return language.split("-")[0].lower()


async def queue_dub(
    session: AsyncSession,
    source: Project,
    *,
    language: str,
    title: str | None,
    tts_providers: TtsProviders,
) -> Job:
    """Create the copy (at the Script stage, empty until the job fills it) and queue the
    `dub_project` job on it; commits. 422 for an episode or the same language; 409 unless
    every scene has an approved image."""
    if source.is_cartoon or source.language is None:
        raise InvalidInputError(
            "Episodes are dubbed with their series; dub a narration project.",
            {"project_id": str(source.id)},
        )
    if _primary(language) == _primary(source.language):
        raise InvalidInputError("Choose another language than the video's.", {})
    if not source.scenes or any(
        scene.current_image is None or scene.current_image.status is not ContentStatus.approved
        for scene in source.scenes
    ):
        raise InvalidTransitionError(
            "Approve every scene's image first: the dubbed copy keeps them.",
            details={"project_id": str(source.id)},
        )
    copy = await create_project(
        session,
        title=(title or f"{source.title} ({language})").strip()[:200],
        topic=source.topic,
        language=language,
        voice_name=source.voice_name or "",
        tts_provider=source.tts_provider,
        narration_style=source.narration_style or "",
        speech_pace=source.speech_pace,
        aspect_ratio=source.aspect_ratio or "16:9",
        target_duration_seconds=source.target_duration_seconds or 60,
        style_prompt=source.style_prompt or "",
        tts_providers=tts_providers,
        video_resolution=source.video_resolution or VideoResolution.p720,
        mouth_motion=source.mouth_motion or MouthMotion.closed,
        ambient_mode=source.ambient_mode or AmbientMode.drop,
        quality_mode=source.quality_mode or QualityMode.off,
        image_candidates=source.image_candidates or 1,
        owner_id=source.owner_id,
        commit=False,
    )
    # M33: the same recurring subjects (the copy keeps the source's images).
    copy.recurring_subjects = [dict(subject) for subject in source.recurring_subjects]
    # M34: the same library characters, copied as they are (no new checks: the images
    # that show them are shared).
    copy.library_cast_links = [
        ProjectCharacter(
            character_id=link.character_id,
            character=link.character,
            position=link.position,
            look=link.look,
        )
        for link in source.library_cast_links
    ]
    job = create_job(
        session,
        copy,
        JobType.dub_project,
        payload={"source_project_id": str(source.id), "language": language},
    )
    await session.commit()
    return job


async def produce_translations(
    source: Project, *, language: str, text_provider: TextProvider
) -> list[str]:
    """The provider call; touches no database state."""
    return await text_provider.translate_texts(
        texts=[scene.narration for scene in source.scenes],
        source_language=source.language or "en",
        target_language=language,
    )


async def fill_copy(
    session: AsyncSession,
    source: Project,
    copy: Project,
    translations: Sequence[str],
    storage: LocalStorage,
) -> None:
    """Scenes with the translated narration, the source's current images and clips shared
    as new versions waiting for review; nothing if the copy already has scenes (a rerun).
    The runner commits."""
    if copy.scenes:
        return
    for position, (scene, narration) in enumerate(zip(source.scenes, translations, strict=True)):
        new_scene = Scene(
            position=position,
            narration=narration,
            image_prompt=scene.image_prompt,
            subject_ids=list(scene.subject_ids),
            motion_prompt=scene.motion_prompt,
            clip_source=scene.clip_source,
            ambient_mode=scene.ambient_mode,
            has_background_crowd=scene.has_background_crowd,
            image_assets=[],
            audio_assets=[],
            clip_assets=[],
            current_image=None,
            current_audio=None,
            current_clip=None,
            current_end_frame=None,
            lines=[],
            # M34: the copy shows the same library characters (its cast is copied with it).
            character_links=[
                SceneCharacter(character_id=link.character_id, position=link.position)
                for link in scene.character_links
            ],
        )
        copy.scenes.append(new_scene)
    await session.flush()
    for scene, new_scene in zip(source.scenes, copy.scenes, strict=True):
        image = await _share_image(session, copy, scene, new_scene, storage)
        if image is not None:
            await _share_clip(session, copy, scene, new_scene, image, storage)


async def _share_image(
    session: AsyncSession, copy: Project, scene: Scene, new_scene: Scene, storage: LocalStorage
) -> ImageAsset | None:
    source_image = scene.current_image
    if source_image is None or source_image.file_path is None:
        return None
    relative_path = image_path(copy.id, new_scene.id, 1, mime_type_for_path(source_image.file_path))
    await storage.remove_orphan_file(relative_path)
    await storage.share_file(source_image.file_path, relative_path)
    image = ImageAsset(
        scene_id=new_scene.id,
        version=1,
        is_current=True,
        prompt_snapshot=source_image.prompt_snapshot,
        reference_snapshot=[{"type": "dubbed_from", "id": str(source_image.id)}],
        file_path=relative_path,
    )
    session.add(image)
    new_scene.current_image = image
    await session.flush()
    set_asset_status(copy, image, ContentStatus.generating)
    set_asset_status(copy, image, ContentStatus.pending_approval)
    return image


async def _share_clip(
    session: AsyncSession,
    copy: Project,
    scene: Scene,
    new_scene: Scene,
    image: ImageAsset,
    storage: LocalStorage,
) -> None:
    source_clip = scene.current_clip
    if (
        source_clip is None
        or source_clip.file_path is None
        or source_clip.status is not ContentStatus.approved
    ):
        return
    relative_path = clip_path(copy.id, new_scene.id, 1)
    await storage.remove_orphan_file(relative_path)
    await storage.share_file(source_clip.file_path, relative_path)
    ambience_path: str | None = None
    if source_clip.ambience_path is not None:
        ambience_path = clip_ambience_path(copy.id, new_scene.id, 1)
        await storage.remove_orphan_file(ambience_path)
        await storage.share_file(source_clip.ambience_path, ambience_path)
    clip = VideoClipAsset(
        scene_id=new_scene.id,
        version=1,
        is_current=True,
        prompt_snapshot=source_clip.prompt_snapshot,
        reference_snapshot=[{"type": "scene_image", "id": str(image.id)}],
        provider=source_clip.provider,
        model=source_clip.model,
        resolution=source_clip.resolution,
        segment_seconds=list(source_clip.segment_seconds),
        target_duration_ms=source_clip.target_duration_ms,
        estimated_cost_usd=Decimal(0),
        duration_ms=source_clip.duration_ms,
        file_path=relative_path,
        ambience_path=ambience_path,
        generation=source_clip.generation,
    )
    session.add(clip)
    new_scene.current_clip = clip
    await session.flush()
    set_asset_status(copy, clip, ContentStatus.generating)
    set_asset_status(copy, clip, ContentStatus.pending_approval)


async def is_dubbing(session: AsyncSession, project_id: uuid.UUID) -> bool:
    return await has_active_job(session, project_id, JobType.dub_project)
