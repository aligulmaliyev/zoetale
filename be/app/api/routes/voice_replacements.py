import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import SessionDep
from app.schemas.voice import VoiceReplacementList, VoiceReplacementRead
from app.services import voice_replacements

router = APIRouter(prefix="/voice-replacements", tags=["voices"])


@router.get("")
async def list_voice_replacements(
    session: SessionDep,
    series_id: Annotated[uuid.UUID | None, Query(description="A series' notices.")] = None,
    project_id: Annotated[
        uuid.UUID | None, Query(description="A narration project's notices.")
    ] = None,
) -> VoiceReplacementList:
    """Undismissed voice replacement notices of one series or one narration project
    (exactly one of the two, 422 otherwise), oldest first, the narrator before characters."""
    replacements = await voice_replacements.list_voice_replacements(
        session, series_id=series_id, project_id=project_id
    )
    return VoiceReplacementList(
        replacements=[VoiceReplacementRead.model_validate(item) for item in replacements]
    )


@router.post("/{replacement_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_voice_replacement(session: SessionDep, replacement_id: uuid.UUID) -> None:
    """Hide a notice (dismissing it again is allowed); 404 for an unknown notice."""
    await voice_replacements.dismiss_voice_replacement(session, replacement_id)
