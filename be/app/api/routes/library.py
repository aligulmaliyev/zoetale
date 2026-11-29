from fastapi import APIRouter

from app.api.deps import MemberDep, SessionDep, SettingsDep, TtsProvidersDep
from app.schemas.library import LibraryCreate, LibraryRead
from app.schemas.series import SeriesRead
from app.services import library_service
from app.services.project_loading import get_series

router = APIRouter(prefix="/library", tags=["library"])


@router.get("")
async def read_library(
    session: SessionDep, settings: SettingsDep, tts_providers: TtsProvidersDep, user: MemberDep
) -> LibraryRead:
    """The signed-in user's character library (M29), or `series: null` before it exists."""
    library = await library_service.find_library(session, user.id)
    series = None
    if library is not None:
        loaded = await get_series(session, library.id)
        series = SeriesRead.from_model(loaded, tts_providers=tts_providers)
    return LibraryRead(series=series, max_characters=settings.library_max_characters)


@router.post("")
async def create_library(
    body: LibraryCreate,
    session: SessionDep,
    settings: SettingsDep,
    tts_providers: TtsProvidersDep,
    user: MemberDep,
) -> LibraryRead:
    """Create the library if the user has none (idempotent; an existing library keeps its
    language)."""
    library = await library_service.get_or_create_library(
        session,
        owner_id=user.id,
        language=body.language,
        narrator_voice=settings.gemini_default_narrator_voice,
    )
    loaded = await get_series(session, library.id)
    return LibraryRead(
        series=SeriesRead.from_model(loaded, tts_providers=tts_providers),
        max_characters=settings.library_max_characters,
    )
