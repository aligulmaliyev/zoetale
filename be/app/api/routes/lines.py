import uuid

from fastapi import APIRouter, status

from app.api.deps import ClipContextDep, EstimatorDep, SessionDep, StorageDep, TtsProvidersDep
from app.schemas.asset import LineAudioAssetList, LineAudioAssetRead
from app.schemas.job import JobRead
from app.schemas.regenerate import SpeechRegenerate, reason_of
from app.schemas.scene import DialogueLineRead, InvalidationRead, LineChangeRead, LineUpdate
from app.services import line_service, version_reuse, voiceover_service
from app.services.project_loading import get_line

router = APIRouter(prefix="/lines", tags=["lines"])


async def _line_read(session: SessionDep, line_id: uuid.UUID) -> DialogueLineRead:
    """Reload after a change so the response shows every server-side effect."""
    _, _, line = await get_line(session, line_id)
    return DialogueLineRead.from_model(line)


@router.patch("/{line_id}")
async def update_line(line_id: uuid.UUID, body: LineUpdate, session: SessionDep) -> LineChangeRead:
    """Edit text / style / speaker / audio tags / position. Text and speaker are script (the
    scene goes back to review); every change but a move makes the line audio draft (audio
    tags only in an ElevenLabs series, where they are heard)."""
    _, _, _, invalidations = await line_service.update_line(
        session,
        line_id,
        text=body.text,
        style=body.style,
        is_speaker_set="character_id" in body.model_fields_set,
        character_id=body.character_id,
        position=body.position,
        audio_tags=body.audio_tags,
    )
    return LineChangeRead(
        line=await _line_read(session, line_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.delete("/{line_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_line(line_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> None:
    await line_service.delete_line(session, line_id, storage=storage)


@router.post("/{line_id}/audio/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_audio(
    line_id: uuid.UUID,
    session: SessionDep,
    tts_providers: TtsProvidersDep,
    estimator: EstimatorDep,
    body: SpeechRegenerate | None = None,
) -> JobRead:
    """Queue a new audio version of this line only."""
    project, scene, line = await get_line(session, line_id, for_update=True)
    job = await voiceover_service.queue_line_audio_regeneration(
        session,
        project,
        scene,
        line,
        tts_providers=tts_providers,
        estimator=estimator,
        reason=reason_of(body.reason if body else None),
    )
    return JobRead.model_validate(job)


@router.post("/{line_id}/audio/approve")
async def approve_audio(
    line_id: uuid.UUID, session: SessionDep, clip_context: ClipContextDep
) -> DialogueLineRead:
    """Approve the line's audio; once all of its scene's lines are approved, a clip the new
    length no longer fits goes back to draft."""
    await voiceover_service.approve_line(session, line_id, clip_context=clip_context)
    return await _line_read(session, line_id)


@router.get("/{line_id}/audio")
async def list_audio(line_id: uuid.UUID, session: SessionDep) -> LineAudioAssetList:
    """Every audio version of the line, newest first."""
    audio = await voiceover_service.list_line_audio(session, line_id)
    return LineAudioAssetList(audio=[LineAudioAssetRead.from_model(item) for item in audio])


@router.post("/{line_id}/audio/{asset_id}/restore")
async def restore_audio(
    line_id: uuid.UUID, asset_id: uuid.UUID, session: SessionDep
) -> LineChangeRead:
    """M36: make an older, finished audio version of the line current again; it goes back
    to review."""
    invalidations = await voiceover_service.restore_line_audio(session, line_id, asset_id)
    return LineChangeRead(
        line=await _line_read(session, line_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )


@router.post("/{line_id}/audio/reuse")
async def reuse_audio(line_id: uuid.UUID, session: SessionDep) -> LineChangeRead:
    """M36: the line's current audio, back in draft, goes back to review without a new
    generation; 409 `inputs_changed` when its text, voice, or style changed."""
    invalidations = await version_reuse.reuse_line_audio(session, line_id)
    return LineChangeRead(
        line=await _line_read(session, line_id),
        invalidations=[InvalidationRead.from_invalidation(item) for item in invalidations],
    )
