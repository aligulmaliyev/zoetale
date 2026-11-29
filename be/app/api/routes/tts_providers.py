from fastapi import APIRouter

from app.api.deps import TtsProvidersDep
from app.schemas.voice import TtsProviderList, TtsProviderRead
from app.services.generation_access import current_access, unavailable_code

router = APIRouter(prefix="/tts-providers", tags=["voices"])


@router.get("")
async def list_tts_providers(tts_providers: TtsProvidersDep) -> TtsProviderList:
    """Every TTS provider; unavailable ones carry the reason (e.g. GEMINI_API_KEY not set).
    M28: a platform provider (ElevenLabs) is unavailable to a role that may not use it."""
    access = current_access()
    role_reason = access.platform_engine_reason() if access is not None else None
    providers: list[TtsProviderRead] = []
    for status in tts_providers.statuses():
        reason = status.unavailable_reason
        if reason is None and status.is_platform:
            reason = role_reason
        providers.append(
            TtsProviderRead(
                name=status.name,
                is_available=reason is None,
                unavailable_reason=reason,
                unavailable_code=unavailable_code(reason),
                is_default=status.name == tts_providers.default,
                is_platform=status.is_platform,
            )
        )
    return TtsProviderList(providers=providers)
