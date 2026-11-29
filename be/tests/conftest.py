import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.api.deps import (
    get_cost_estimator,
    get_object_storage,
    get_storage,
    get_tts_providers,
    get_video_providers,
    get_voice_design_unavailable_reason,
    require_member,
)
from app.config import get_settings
from app.db import registry  # noqa: F401  (all mappers configured before any query)
from app.db.models.user import User
from app.db.session import get_session
from app.error_log import clear as clear_error_log
from app.main import create_app
from app.providers.placeholder_video import PlaceholderVideoProvider
from app.services import platform_controls
from app.services.ownership import acting_as
from app.services.spending import CostEstimator
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.storage.local import LocalStorage
from app.workers.handlers import JobContext
from tests.accounts import restore_pre_m47_baseline
from tests.factories import TEST_OWNER_ID
from tests.fakes.providers import (
    FakeImageProvider,
    FakeTextProvider,
    ToneTtsProvider,
    fake_tts_providers,
)

_ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


@pytest.fixture(autouse=True)
def fresh_platform_controls() -> None:
    """M43: the controls cache and the error ring buffer are per process; no test sees
    another's flags, engines, maintenance, or errors."""
    platform_controls.clear_cache()
    clear_error_log()


@pytest.fixture(scope="module", autouse=True)
def pre_m47_baseline_after_migrations(request: pytest.FixtureRequest) -> Iterator[None]:
    """A test module that runs the migrations again (down, then up to head) runs 0060 again,
    which opens sign-up and gives no credits at sign-up; the baseline is put back after it,
    so the tests that follow see what they were written for."""
    yield
    if "command.upgrade" in Path(str(request.path)).read_text():
        restore_pre_m47_baseline(get_settings().test_database_url)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    config = Config(_ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", get_settings().test_database_url)
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="session")
def migrated_database(alembic_config: Config) -> None:
    """Rebuild the test database schema from migrations once per run."""
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    restore_pre_m47_baseline(get_settings().test_database_url)


@pytest.fixture(scope="session")
async def engine(migrated_database: None) -> AsyncIterator[AsyncEngine]:
    test_engine = create_async_engine(get_settings().test_database_url, poolclass=NullPool)
    yield test_engine
    await test_engine.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session inside an outer transaction that is always rolled back."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "storage")


@pytest.fixture
def tts_providers() -> TtsProviders:
    """Gemini voices spoken by a real-MP3 fake; override per module if needed."""
    return fake_tts_providers(ToneTtsProvider())


# One instance for the whole run: a placeholder clip is kept in memory until it is downloaded.
video_providers = VideoProviders.only(PlaceholderVideoProvider())


def _api_client(
    session_factory: Callable[[], AsyncIterator[AsyncSession]],
    storage: LocalStorage,
    tts_providers: TtsProviders,
) -> AsyncClient:
    app = create_app()
    app.dependency_overrides[get_session] = session_factory
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_tts_providers] = lambda: tts_providers
    # M43: the admin health page never lists the developer's R2 bucket.
    app.dependency_overrides[get_object_storage] = lambda: None
    # Deterministic, whatever the developer's .env says: free estimates, placeholder video.
    app.dependency_overrides[get_cost_estimator] = CostEstimator.free
    app.dependency_overrides[get_video_providers] = lambda: video_providers
    # Signed in as the test owner (the first admin, which every factory row belongs to).
    # Sign-in, CSRF, and isolation between users are tested with real sessions.
    app.dependency_overrides[require_member] = act_as_test_owner
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1")


async def act_as_test_owner() -> AsyncIterator[User]:
    with acting_as(TEST_OWNER_ID):
        yield User(id=TEST_OWNER_ID, email="owner@example.com", acknowledgements=[])


@pytest.fixture
async def api_client(
    db_session: AsyncSession, storage: LocalStorage, tts_providers: TtsProviders
) -> AsyncIterator[AsyncClient]:
    """The API on the rolled-back test session; the job runner does not run."""

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    async with _api_client(session_override, storage, tts_providers) as async_client:
        yield async_client


@pytest.fixture
async def committed_sessionmaker(
    engine: AsyncEngine,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions that really commit (the job runner needs several connections).

    Every table is emptied afterwards.
    """
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE series, projects, jobs CASCADE"))


@pytest.fixture
async def committed_api_client(
    committed_sessionmaker: async_sessionmaker[AsyncSession],
    storage: LocalStorage,
    tts_providers: TtsProviders,
) -> AsyncIterator[AsyncClient]:
    """The API on committing sessions, for tests that also run the job runner."""

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with committed_sessionmaker() as session:
            yield session

    async with _api_client(session_override, storage, tts_providers) as async_client:
        yield async_client


@pytest.fixture
def job_context(storage: LocalStorage, tts_providers: TtsProviders) -> JobContext:
    return JobContext(
        text_provider=FakeTextProvider(),
        image_provider=FakeImageProvider(),
        tts_providers=tts_providers,
        storage=storage,
        image_semaphore=asyncio.Semaphore(3),
    )


def set_voice_design_reason(client: AsyncClient, reason: str | None) -> None:
    """Make Voice Design available (None) or not (the reason) for `client`'s app."""
    app = client._transport.app  # type: ignore[attr-defined]
    app.dependency_overrides[get_voice_design_unavailable_reason] = lambda: reason
