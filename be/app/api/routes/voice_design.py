from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep, VoiceDesignUnavailableDep
from app.schemas.voice_design import VoiceDesignStatusRead
from app.services import voice_design_service
from app.services.generation_access import unavailable_code

router = APIRouter(prefix="/voice-design", tags=["voices"])


@router.get("")
async def read_voice_design_status(
    session: SessionDep, settings: SettingsDep, unavailable_reason: VoiceDesignUnavailableDep
) -> VoiceDesignStatusRead:
    """Whether Voice Design is configured, and how many designed voices are stored on
    Google against its per-project limit."""
    return VoiceDesignStatusRead(
        is_available=unavailable_reason is None,
        unavailable_reason=unavailable_reason,
        unavailable_code=unavailable_code(unavailable_reason),
        stored_count=await voice_design_service.stored_voice_count(session),
        max_stored_voices=settings.voice_design_max_stored_voices,
        max_candidates_per_character=voice_design_service.MAX_OPEN_CANDIDATES,
        candidate_max_age_days=settings.voice_candidate_max_age_days,
    )
