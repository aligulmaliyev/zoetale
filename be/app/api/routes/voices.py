from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import FileResponse

from app.api.deps import MemberDep, SessionDep, SettingsDep, StorageDep, TtsProvidersDep
from app.db.enums import TtsProviderName
from app.schemas.job import JobRead
from app.schemas.voice import VoiceList, VoiceRead, VoiceSampleCreate, VoiceSampleRead
from app.services import voice_sample_service

router = APIRouter(prefix="/voices", tags=["voices"])
samples_router = APIRouter(prefix="/voice-samples", tags=["voices"])


@router.get("")
async def list_voices(
    tts_providers: TtsProvidersDep,
    user: MemberDep,
    storage: StorageDep,
    settings: SettingsDep,
    provider: Annotated[
        TtsProviderName | None, Query(description="Omitted: the default provider.")
    ] = None,
    language: Annotated[str | None, Query(max_length=35, description="BCP 47, e.g. az-AZ.")] = None,
) -> VoiceList:
    """Voices of one TTS provider (cached), with your stored samples in `language`; `409` if
    that provider is not available."""
    provider_name = provider or tts_providers.default
    voices = await tts_providers.list_voices(provider_name, language)
    samples = await voice_sample_service.stored_sample_urls(
        storage,
        user.id,
        language or "en",
        voice_sample_service.engine_key(settings),
    )
    return VoiceList(
        provider=provider_name,
        voices=[
            VoiceRead(
                short_name=voice.short_name,
                locale=voice.locale,
                gender=voice.gender,
                friendly_name=voice.friendly_name,
                description=voice.description,
                sample_url=voice.preview_url or samples.get(voice.short_name),
            )
            for voice in voices
        ],
    )


@samples_router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    responses={200: {"model": VoiceSampleRead, "description": "The sample is already stored."}},
)
async def request_voice_sample(
    body: VoiceSampleCreate,
    response: Response,
    user: MemberDep,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> VoiceSampleRead:
    """Hear a prebuilt voice before choosing it: the stored sample (200), or a job that speaks
    a short sentence in `language` with it (202; a small paid TTS call with your key, made
    once and kept). 422 for a voice that is not prebuilt."""
    request = await voice_sample_service.request_sample(
        session,
        owner_id=user.id,
        voice=body.voice_name,
        language=body.language,
        engine=voice_sample_service.engine_key(settings),
        storage=storage,
    )
    if request.job is None:
        response.status_code = status.HTTP_200_OK
    return VoiceSampleRead(
        voice_name=body.voice_name,
        sample_url=request.sample_url,
        job=JobRead.model_validate(request.job) if request.job is not None else None,
    )


@samples_router.get(
    "/{voice_name}/file",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def read_voice_sample(
    voice_name: str,
    user: MemberDep,
    storage: StorageDep,
    settings: SettingsDep,
    language: Annotated[str, Query(min_length=2, max_length=35)] = "en",
) -> Response:
    """Your stored sample of a prebuilt voice (404 until one was made)."""
    relative_path = await voice_sample_service.get_sample_path(
        storage,
        owner_id=user.id,
        voice=voice_name,
        language=language,
        engine=voice_sample_service.engine_key(settings),
    )
    return storage.file_response(relative_path, media_type="audio/mpeg")
