import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from app.api.deps import (
    ClipContextDep,
    EstimatorDep,
    MemberDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    TtsProvidersDep,
)
from app.schemas.asset import RenderAssetList, RenderAssetRead
from app.schemas.job import ImagesQueuedRead, JobList, JobRead
from app.schemas.project import (
    CastMemberCreate,
    CastMemberReplace,
    CastMemberUpdate,
    Language,
    ProjectChangeRead,
    ProjectCreate,
    ProjectList,
    ProjectRead,
    ProjectSummary,
    ProjectUpdate,
    ScriptGenerate,
    StoryOutlineRead,
)
from app.schemas.scene import SceneChangeRead, SceneCreate, SceneRead, invalidation_reads
from app.services import (
    animation_service,
    dubbing_service,
    episode_service,
    job_service,
    project_cast,
    project_service,
    render_service,
    scene_service,
    script_service,
    storyboard_service,
    voiceover_service,
)
from app.services.music_service import TRACK_FIELDS
from app.services.project_loading import get_project
from app.services.script_source import ScriptSource

router = APIRouter(prefix="/projects", tags=["projects"])


class ImagesGenerateRequest(BaseModel):
    skip_reference: bool = False


class AudioGenerateRequest(BaseModel):
    include_existing: bool = False


class RenderRequest(BaseModel):
    burn_subtitles: bool | None = Field(
        default=None,
        description="Omitted: the project's default (an episode: `is_subtitles_enabled`).",
    )
    caption_style: Literal["plain", "highlight"] = Field(
        default="plain",
        description="Burned-in subtitles as plain sentences, or short phrases whose words "
        "light up as they are spoken (`highlight`).",
    )


# PATCH fields where an explicit null means "use the series default" (episodes).
_NULLABLE_UPDATE_FIELDS = (
    frozenset({"target_duration_seconds", "is_subtitles_enabled"}) | TRACK_FIELDS
)


async def _project_read(
    session: SessionDep, project_id: uuid.UUID, tts_providers: TtsProvidersDep
) -> ProjectRead:
    """Reload after a change so the response shows every server-side effect."""
    return ProjectRead.from_model(
        await get_project(session, project_id), tts_providers=tts_providers
    )


@router.get("")
async def list_projects(session: SessionDep) -> ProjectList:
    projects = await project_service.list_projects(session)
    return ProjectList(projects=[ProjectSummary.from_model(project) for project in projects])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
    user: MemberDep,
) -> ProjectRead:
    """A narration project; episodes are created with `POST /series/{series_id}/episodes`."""
    values = body.model_dump()
    values["video_resolution"] = body.video_resolution or settings.default_video_resolution
    project = await project_service.create_project(
        session, **values, tts_providers=tts_providers, owner_id=user.id
    )
    return await _project_read(session, project.id, tts_providers)


@router.get("/{project_id}")
async def read_project(
    project_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> ProjectRead:
    return await _project_read(session, project_id, tts_providers)


@router.patch("/{project_id}")
async def update_project(
    project_id: uuid.UUID,
    body: ProjectUpdate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectChangeRead:
    """Change settings. `invalidations` lists what became stale (a voice change makes the
    audio spoken with the old voice draft) and why. An episode takes only `title`, `topic`,
    `target_duration_seconds`, and `is_subtitles_enabled` (null: the series default)."""
    changes = {
        name: value
        for name, value in body.model_dump(exclude_unset=True).items()
        if value is not None or name in _NULLABLE_UPDATE_FIELDS
    }
    _, invalidations = await project_service.update_project(
        session, project_id, changes, tts_providers=tts_providers
    )
    project = await _project_read(session, project_id, tts_providers)
    return ProjectChangeRead(
        **project.model_dump(), invalidations=invalidation_reads(invalidations)
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    await project_service.delete_project(session, project_id, storage=storage)


@router.post("/{project_id}/advance")
async def advance_project(
    project_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> ProjectRead:
    await project_service.advance_project(session, project_id)
    return await _project_read(session, project_id, tts_providers)


@router.post("/{project_id}/script/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_script(
    project_id: uuid.UUID,
    session: SessionDep,
    estimator: EstimatorDep,
    body: ScriptGenerate | None = None,
) -> JobRead:
    """Write the script from the topic; with `source_text` or `source_url`, base it on that
    material; with `keep_wording`, split your own script (`source_text`) into scenes word
    for word and write only the image prompts (narration projects)."""
    project = await get_project(session, project_id, for_update=True)
    source = (
        ScriptSource(
            text=body.source_text.strip() if body.source_text else None,
            url=body.source_url.strip() if body.source_url else None,
            keep_wording=body.keep_wording,
        )
        if body
        else None
    )
    job = await script_service.queue_script_generation(
        session, project, estimator=estimator, source=source
    )
    return JobRead.model_validate(job)


@router.get("/{project_id}/script/outline")
async def get_script_outline(project_id: uuid.UUID, session: SessionDep) -> StoryOutlineRead | None:
    """M33: the story outline the current script was written from (English), or null."""
    project = await get_project(session, project_id)
    found = await script_service.latest_outline(session, project)
    if found is None:
        return None
    job_id, outline = found
    return StoryOutlineRead(job_id=job_id, **outline.model_dump())


class DubRequest(BaseModel):
    language: Language
    title: str | None = Field(default=None, max_length=200)


@router.post("/{project_id}/dub", status_code=status.HTTP_202_ACCEPTED)
async def dub_project(
    project_id: uuid.UUID,
    body: DubRequest,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> JobRead:
    """Make a copy of the video in another language: the narration is translated (a small
    text call), the images and clips are kept, and the audio is made again. The job belongs
    to the new project (`project_id` of the returned job)."""
    source = await get_project(session, project_id)
    job = await dubbing_service.queue_dub(
        session, source, language=body.language, title=body.title, tts_providers=tts_providers
    )
    return JobRead.model_validate(job)


@router.post("/{project_id}/script/approve")
async def approve_script(
    project_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> ProjectRead:
    await scene_service.approve_project_script(session, project_id)
    return await _project_read(session, project_id, tts_providers)


@router.post("/{project_id}/images/approve")
async def approve_images(
    project_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
    clip_context: ClipContextDep,
) -> ProjectRead:
    """Approve every scene image that waits for review (409 if none). M26: lip-sync
    scenes with several characters get their regions detected (best effort); M36: ready
    scenes get their clips when the project starts clips early."""
    await storyboard_service.approve_pending_images(
        session, project_id, estimator=estimator, clip_context=clip_context
    )
    return await _project_read(session, project_id, tts_providers)


@router.post("/{project_id}/audio/approve")
async def approve_audio(
    project_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    clip_context: ClipContextDep,
) -> ProjectRead:
    """Approve every scene audio (episode: line audio) that waits for review (409 if none);
    a clip a new audio length no longer fits goes back to draft."""
    await voiceover_service.approve_pending_audio(session, project_id, clip_context=clip_context)
    return await _project_read(session, project_id, tts_providers)


@router.post("/{project_id}/clips/approve")
async def approve_clips(
    project_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> ProjectRead:
    """Approve every scene clip that waits for review (409 if none)."""
    await animation_service.approve_pending_clips(session, project_id)
    return await _project_read(session, project_id, tts_providers)


@router.post("/{project_id}/scenes", status_code=status.HTTP_201_CREATED)
async def add_scene(
    project_id: uuid.UUID, body: SceneCreate, session: SessionDep
) -> SceneChangeRead:
    project, scene, invalidations = await scene_service.add_scene(
        session,
        project_id,
        narration=body.narration,
        image_prompt=body.image_prompt,
        position=body.position,
        character_ids=body.character_ids,
    )
    await get_project(session, project.id)
    return SceneChangeRead(
        scene=SceneRead.from_model(scene), invalidations=invalidation_reads(invalidations)
    )


@router.post("/{project_id}/images/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_images(
    project_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    estimator: EstimatorDep,
    body: ImagesGenerateRequest | None = None,
) -> ImagesQueuedRead:
    """Queue images for scenes lacking one.

    While scene 1 has no approved image, only scene 1 is queued (`is_awaiting_reference`);
    call again after approving it to queue the rest with scene 1 as the reference.
    Episode scenes use their characters' design views: every scene is queued at once
    (409 if a character shown is not ready).
    """
    project = await get_project(session, project_id, for_update=True)
    queued = await storyboard_service.queue_images(
        session,
        project,
        skip_reference=body.skip_reference if body else False,
        max_character_references=settings.image_max_character_references,
        estimator=estimator,
    )
    return ImagesQueuedRead(
        jobs=[JobRead.model_validate(job) for job in queued.jobs],
        is_awaiting_reference=queued.is_awaiting_reference,
    )


@router.post("/{project_id}/audio/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_audio(
    project_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
    body: AudioGenerateRequest | None = None,
) -> JobList:
    """Queue audio for scenes (episode: dialogue lines) lacking it (none, `draft`, or
    `failed`).

    `include_existing: true` queues a new version for every scene (line) in one transaction
    (e.g. after a voice or narration style change); `409` while any audio or the render is
    generating, or when the project's TTS provider is not available.
    """
    project = await get_project(session, project_id, for_update=True)
    jobs = await voiceover_service.queue_audio(
        session,
        project,
        tts_providers=tts_providers,
        include_existing=body.include_existing if body else False,
        estimator=estimator,
    )
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])


@router.post("/{project_id}/render", status_code=status.HTTP_202_ACCEPTED)
async def render_project(
    project_id: uuid.UUID, session: SessionDep, body: RenderRequest | None = None
) -> JobRead:
    project = await get_project(session, project_id, for_update=True)
    job = await render_service.queue_render(
        session,
        project,
        burn_subtitles=body.burn_subtitles if body else None,
        caption_style=body.caption_style if body else "plain",
    )
    return JobRead.model_validate(job)


@router.post("/{project_id}/render/approve")
async def approve_render(
    project_id: uuid.UUID, session: SessionDep, tts_providers: TtsProvidersDep
) -> ProjectRead:
    await render_service.approve_project_render(session, project_id)
    return await _project_read(session, project_id, tts_providers)


@router.get("/{project_id}/renders")
async def list_renders(project_id: uuid.UUID, session: SessionDep) -> RenderAssetList:
    """M36: every render version of the project, newest first."""
    renders = await render_service.list_renders(session, project_id)
    return RenderAssetList(renders=[RenderAssetRead.from_model(item) for item in renders])


@router.post("/{project_id}/renders/{asset_id}/restore")
async def restore_render(
    project_id: uuid.UUID,
    asset_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectChangeRead:
    """M36: make an older, finished render current again; it goes back to review (a
    completed project returns to the Render stage until it is approved)."""
    invalidations = await render_service.restore_render(session, project_id, asset_id)
    project = await _project_read(session, project_id, tts_providers)
    return ProjectChangeRead(
        **project.model_dump(), invalidations=invalidation_reads(invalidations)
    )


@router.get("/{project_id}/jobs")
async def list_project_jobs(
    project_id: uuid.UUID,
    session: SessionDep,
    status_filter: Annotated[Literal["active"] | None, Query(alias="status")] = None,
) -> JobList:
    """Newest first; `status=active` returns only queued and running jobs."""
    await get_project(session, project_id)
    jobs = await job_service.list_project_jobs(
        session, project_id, is_active_only=status_filter == "active"
    )
    return JobList(jobs=[JobRead.model_validate(job) for job in jobs])


@router.post("/{project_id}/cast")
async def add_cast_member(
    project_id: uuid.UUID,
    body: CastMemberCreate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectRead:
    """Episode: add a ready character of the series to the cast (409 if not ready).
    Narration (M34): a character of your library with an approved main design (at most 4;
    visual only)."""
    await project_cast.add_cast_member(
        session, project_id, body.character_id, tts_providers=tts_providers, look=body.look
    )
    return await _project_read(session, project_id, tts_providers)


@router.patch("/{project_id}/cast/{character_id}")
async def update_cast_member(
    project_id: uuid.UUID,
    character_id: uuid.UUID,
    body: CastMemberUpdate,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectChangeRead:
    """M34b, narration: change how a library character is drawn (`look`). The images of
    the scenes that show it go to draft (409 while one of them or the render generates);
    422 for an episode."""
    invalidations = await project_cast.set_cast_look(session, project_id, character_id, body.look)
    project = await _project_read(session, project_id, tts_providers)
    return ProjectChangeRead(
        **project.model_dump(), invalidations=invalidation_reads(invalidations)
    )


@router.post("/{project_id}/cast/{character_id}/replace")
async def replace_cast_member(
    project_id: uuid.UUID,
    character_id: uuid.UUID,
    body: CastMemberReplace,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
) -> ProjectChangeRead:
    """M37, narration: another library character takes this one's place, its scenes, and
    its name in the image prompts; those images go to draft (409 while one of them or the
    render generates); 422 for an episode."""
    invalidations = await project_cast.replace_cast_member(
        session, project_id, character_id, with_character_id=body.with_character_id
    )
    project = await _project_read(session, project_id, tts_providers)
    return ProjectChangeRead(
        **project.model_dump(), invalidations=invalidation_reads(invalidations)
    )


@router.delete("/{project_id}/cast/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_cast_member(
    project_id: uuid.UUID, character_id: uuid.UUID, session: SessionDep
) -> None:
    """409 while the character is shown in a scene (episode: or speaks a line)."""
    await project_cast.remove_cast_member(session, project_id, character_id)


@router.post("/{project_id}/reopen")
async def reopen_episode(
    project_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
) -> ProjectChangeRead:
    """Episode: reopen a completed (frozen) episode. What changed since it was completed
    (character looks and voices) goes back to draft, with the render; `invalidations`
    lists it."""
    _, invalidations = await episode_service.reopen_episode(
        session, project_id, max_character_references=settings.image_max_character_references
    )
    project = await _project_read(session, project_id, tts_providers)
    return ProjectChangeRead(
        **project.model_dump(), invalidations=invalidation_reads(invalidations)
    )
