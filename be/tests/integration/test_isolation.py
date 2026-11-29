"""Isolation between users (M21): user B can never read, change, generate with, or
download anything of user A, through any endpoint.

Every operation of the OpenAPI schema is exercised: B calls each one with A's ids (and,
where a route takes several ids, with B's own parent and A's child), with a valid body, and
must get 404, exactly as for an id that does not exist. A's world holds one of everything,
with real files, so a missing check would answer 200 (the control run proves it for every
read). A guard test fails when a route is added that this suite does not know how to call.
"""

import re
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_object_storage, get_storage
from app.config import Settings, get_settings
from app.db.enums import (
    BillingProviderName,
    CheckoutStatus,
    ContentStatus,
    DesignedVoiceStatus,
    JobStatus,
    JobType,
    MusicRole,
    MusicSource,
    NotificationAudience,
    NotificationKind,
    ShortFraming,
    TransactionKind,
    TransactionStatus,
    VoiceReplacementReason,
    VoiceSuggestionStatus,
)
from app.db.models.asset import CompilationRenderAsset
from app.db.models.billing import BillingTransaction, CheckoutSession, CreditPack
from app.db.models.character_photo import CharacterPhoto
from app.db.models.compilation import Compilation, CompilationEpisode
from app.db.models.designed_voice import DesignedVoice
from app.db.models.job import Job
from app.db.models.location import Location
from app.db.models.music_track import MusicTrack
from app.db.models.notification import Notification
from app.db.models.project import Project
from app.db.models.publish_kit import PublishKit
from app.db.models.series import Series, SeriesStyleImage
from app.db.models.short import ShortVideo
from app.db.models.voice_replacement import VoiceReplacement
from app.db.models.voice_suggestion import VoiceSuggestion
from app.db.session import get_session
from app.main import create_app
from app.services import voice_sample_service
from app.storage.local import (
    LocalStorage,
    character_photo_path,
    designed_voice_sample_path,
    export_zip_path,
    music_track_path,
    short_path,
    style_image_path,
    thumbnail_path,
    voice_preview_path,
    voice_sample_path,
    voice_suggestion_sample_path,
)
from tests.factories import (
    add_character,
    make_completed_episode,
    make_completed_project,
    make_series,
)
from tests.fakes.providers import tiny_png

A_EMAIL = "ada@example.com"
B_EMAIL = "bob@example.com"
FILE_BYTES = b"\x00" * 64
# Guards against the suite silently calling nothing (96 and 14 when written).
MIN_ATTACKS = 90
MIN_MIXED_ATTACKS = 12


# --- Two users, each with one of everything ------------------------------------------------------


@dataclass
class World:
    """A user's ids, by what the routes call them."""

    ids: dict[str, str]
    owner_id: uuid.UUID


async def _file(storage: LocalStorage, relative_path: str, data: bytes = FILE_BYTES) -> str:
    await storage.write_bytes(relative_path, data)
    return relative_path


async def _build_world(
    db_session: AsyncSession, storage: LocalStorage, owner_id: uuid.UUID, tag: str
) -> World:
    """A narration project and a series (characters, an episode, a compilation, music, a
    style image, voice candidates and suggestions, jobs, a replacement notice), every
    asset with a file."""
    project = make_completed_project()
    project.owner_id = owner_id
    series, episode, ada, _ = make_completed_episode()
    series.owner_id = owner_id
    episode.owner_id = owner_id
    series.voice_name = "Kore"
    db_session.add_all([project, series, episode])
    await db_session.flush()

    scene = project.scenes[0]
    image, audio, clip = scene.current_image, scene.current_audio, scene.current_clip
    render, episode_render = project.current_render, episode.current_render
    episode_scene = episode.scenes[0]
    line = episode_scene.lines[0]
    line_audio = line.current_audio
    design = ada.current_designs[0]
    assert image and audio and clip and render and episode_render and line_audio
    base = f"iso/{tag}"
    image.file_path = await _file(storage, f"{base}/image.png", tiny_png())
    audio.file_path = await _file(storage, f"{base}/audio.mp3")
    audio.subtitle_path = await _file(
        storage, f"{base}/audio.srt", b"1\n00:00:00,000 --> 00:00:01,000\nHi\n"
    )
    clip.file_path = await _file(storage, f"{base}/clip.mp4")
    clip.duration_ms = 4000
    clip.ambience_path = await _file(storage, f"{base}/clip.ambience.m4a")
    render.file_path = await _file(storage, f"{base}/render.mp4")
    episode_render.file_path = await _file(storage, f"{base}/episode.mp4")
    line_audio.file_path = await _file(storage, f"{base}/line.mp3")
    design.file_path = await _file(storage, f"{base}/design.png", tiny_png())

    compilation = Compilation(
        series_id=series.id,
        title="Best of",
        episode_links=[CompilationEpisode(project_id=episode.id, position=0)],
        current_render=None,
    )
    db_session.add(compilation)
    await db_session.flush()
    compilation_render = CompilationRenderAsset(
        compilation_id=compilation.id,
        version=1,
        is_current=True,
        status=ContentStatus.approved,
        render_snapshot=[],
        file_path=await _file(storage, f"{base}/compilation.mp4"),
    )
    track = MusicTrack(
        id=uuid.uuid4(),
        series_id=series.id,
        role=MusicRole.bed,
        title="Bed",
        source=MusicSource.upload,
        status=ContentStatus.approved,
        mime_type="audio/mpeg",
        duration_ms=30000,
    )
    track.file_path = await _file(storage, music_track_path(series.id, track.id, "audio/mpeg"))
    style_image = SeriesStyleImage(
        id=uuid.uuid4(), series_id=series.id, position=0, mime_type="image/png", file_path=""
    )
    style_image.file_path = await _file(
        storage, style_image_path(series.id, style_image.id, "image/png"), tiny_png()
    )
    candidate = DesignedVoice(
        id=uuid.uuid4(),
        owner_id=owner_id,
        voice_id=f"voice_{tag}",
        status=DesignedVoiceStatus.candidate,
        series_id=series.id,
        character_id=ada.id,
        prompt="A warm voice.",
    )
    candidate.sample_path = await _file(
        storage, designed_voice_sample_path(series.id, candidate.id)
    )
    suggestion = VoiceSuggestion(
        id=uuid.uuid4(),
        character_id=ada.id,
        job_id=uuid.uuid4(),
        voice_name="Achernar",
        rank=1,
        reason="Warm.",
        sample_text="Hello.",
        status=VoiceSuggestionStatus.open,
        sample_path="",
    )
    suggestion.sample_path = await _file(
        storage, voice_suggestion_sample_path(series.id, ada.id, suggestion.id)
    )
    preview_job = Job(
        id=uuid.uuid4(),
        owner_id=owner_id,
        series_id=series.id,
        job_type=JobType.preview_voice,
        status=JobStatus.succeeded,
        target_id=ada.id,
        # M33: counted by GET /account/regenerations (each user sees only their own one).
        payload={"regenerate_reason": {"code": "voice", "note": ""}},
    )
    await _file(storage, voice_preview_path(series.id, ada.id, preview_job.id))
    export_job = Job(
        id=uuid.uuid4(),
        owner_id=owner_id,
        series_id=series.id,
        job_type=JobType.export_series_zip,
        status=JobStatus.succeeded,
        payload={},
    )
    await _file(storage, export_zip_path(series.id, export_job.id))
    replacement = VoiceReplacement(
        owner_id=owner_id,
        series_id=series.id,
        previous_voice="en-US-AriaNeural",
        new_voice="Kore",
        reason=VoiceReplacementReason.edge_tts_removed,
    )
    location = Location(
        id=uuid.uuid4(),
        series_id=series.id,
        position=0,
        name="Harbor",
        description="A small harbor.",
        mime_type="image/png",
        file_path=await _file(storage, f"{base}/location.png", tiny_png()),
    )
    short = ShortVideo(
        id=uuid.uuid4(),
        project_id=project.id,
        scene_ids=[str(project.scenes[0].id)],
        framing=ShortFraming.blur,
        status=ContentStatus.pending_approval,
    )
    short.file_path = await _file(storage, short_path(project.id, short.id))
    photo = CharacterPhoto(
        id=uuid.uuid4(), character_id=ada.id, position=0, mime_type="image/png", file_path=""
    )
    photo.file_path = await _file(
        storage, character_photo_path(series.id, ada.id, photo.id, "image/png"), tiny_png()
    )
    library = make_series()
    library.owner_id = owner_id
    library.is_library = True
    library_character = add_character(library, "Luna")
    library_character.style_prompt = "paper cut-out"
    db_session.add(library)
    await db_session.flush()
    for library_design in library_character.current_designs:
        library_design.file_path = await _file(
            storage, f"{base}/library-{library_design.view.value}.png", tiny_png()
        )
    kit = PublishKit(project_id=project.id, title="Kit", tags=[], chapters=[])
    kit.thumbnail_path = await _file(
        storage, thumbnail_path(project.id, uuid.uuid4(), "image/png"), tiny_png()
    )
    db_session.add_all(
        [
            photo,
            short,
            kit,
            location,
            compilation_render,
            track,
            style_image,
            candidate,
            suggestion,
            preview_job,
            export_job,
            replacement,
        ]
    )
    await db_session.flush()
    # M42: an open checkout of one's own (a credit pack: the migration seeds them).
    pack = await db_session.scalar(select(CreditPack).order_by(CreditPack.credits).limit(1))
    assert pack is not None
    checkout = CheckoutSession(
        user_id=owner_id,
        provider=BillingProviderName.fake,
        status=CheckoutStatus.open,
        credit_pack_id=pack.id,
    )
    db_session.add(checkout)
    # M52: a paid credit pack with its invoice (another user's invoice answers 404).
    payment = BillingTransaction(
        user_id=owner_id,
        provider=BillingProviderName.fake,
        external_id=f"txn_isolation_{tag}",
        kind=TransactionKind.credit_pack,
        status=TransactionStatus.completed,
        amount_usd=pack.amount_usd,
        credit_pack_id=pack.id,
        credits=pack.credits,
        invoice_url=f"https://invoices.example/{tag}.pdf",
        billed_at=datetime.now(UTC),
    )
    db_session.add(payment)
    # M51: a notification for this user alone (another user's answers 404).
    notification = Notification(
        kind=NotificationKind.announcement,
        audience=NotificationAudience.user,
        user_id=owner_id,
        title={"en": "Hi", "az": "Salam"},
        body={"en": "Just you.", "az": "Yalnız siz."},
        data={},
    )
    db_session.add(notification)
    await db_session.flush()
    # A voice sample of one's own (another voice for each world, so another user's is 404).
    sample_voice = "Kore" if tag == "a" else "Puck"
    await _file(
        storage,
        voice_sample_path(
            owner_id, voice_sample_service.engine_key(_settings()), "en", sample_voice
        ),
    )
    return World(
        owner_id=owner_id,
        ids={
            "project_id": str(project.id),
            "episode_id": str(episode.id),
            "scene_id": str(scene.id),
            "episode_scene_id": str(episode_scene.id),
            "line_id": str(line.id),
            "series_id": str(series.id),
            "character_id": str(ada.id),
            "image": str(image.id),
            "audio": str(audio.id),
            "clip": str(clip.id),
            "render": str(render.id),
            "design": str(design.id),
            "line_audio": str(line_audio.id),
            "compilation_id": str(compilation.id),
            "compilation_render": str(compilation_render.id),
            "track_id": str(track.id),
            "image_id": str(style_image.id),
            "candidate_id": str(candidate.id),
            "suggestion_id": str(suggestion.id),
            "preview_job": str(preview_job.id),
            "export_job": str(export_job.id),
            "replacement_id": str(replacement.id),
            "location_id": str(location.id),
            "voice_name": sample_voice,
            "short_id": str(short.id),
            "photo_id": str(photo.id),
            "library_id": str(library.id),
            "library_character_id": str(library_character.id),
            "checkout_id": str(checkout.id),
            "notification_id": str(notification.id),
            "transaction_id": str(payment.id),
        },
    )


def _settings() -> Settings:
    return get_settings().model_copy(
        update={
            "app_env": "development",
            "dev_login_enabled": True,
            "allowed_emails": [A_EMAIL, B_EMAIL, "carol@example.com"],
            "initial_admin_email": "",
            "public_base_url": "http://app.test",
            # M52: the test provider whatever the developer's `.env` names (no call leaves).
            "billing_provider": "fake",
        }
    )


def _client(db_session: AsyncSession, storage: LocalStorage) -> AsyncClient:
    app = create_app(_settings())

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override

    app.dependency_overrides[get_object_storage] = lambda: None
    app.dependency_overrides[get_storage] = lambda: storage
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1")


async def _sign_in(client: AsyncClient, email: str, *, confirm_age: bool = True) -> uuid.UUID:
    response = await client.post("/auth/dev-login", json={"email": email})
    assert response.status_code == 200, response.text
    if confirm_age:
        confirmed = await client.post(
            "/auth/confirm-age", headers={"X-CSRF-Token": client.cookies["csrf"]}
        )
        assert confirmed.status_code == 200, confirmed.text
    return uuid.UUID(response.json()["id"])


@dataclass
class Setup:
    alice: AsyncClient
    bob: AsyncClient
    a: World
    b: World


@pytest.fixture
async def setup(db_session: AsyncSession, storage: LocalStorage) -> AsyncIterator[Setup]:
    async with _client(db_session, storage) as alice, _client(db_session, storage) as bob:
        a_id = await _sign_in(alice, A_EMAIL)
        b_id = await _sign_in(bob, B_EMAIL)
        yield Setup(
            alice=alice,
            bob=bob,
            a=await _build_world(db_session, storage, a_id, "a"),
            b=await _build_world(db_session, storage, b_id, "b"),
        )


# --- Every operation, and how to call it ---------------------------------------------------------

API_PREFIX = "/api/v1"
_PARAM = re.compile(r"\{(\w+)\}")
# Operations without an id in the path: each is either about the signed-in user's own data
# (lists and creation: checked separately below) or not about anyone's data.
NO_ID_OPERATIONS: dict[tuple[str, str], str] = {
    ("GET", "/health"): "public",
    ("GET", "/auth/config"): "public: how the sign-in page may sign in",
    ("POST", "/public/waitlist"): "public: the landing page's request for access",
    ("GET", "/public/catalog"): "public: plans and credit packs for the landing (test_billing)",
    ("GET", "/auth/google/login"): "public: starts the sign-in",
    ("GET", "/auth/google/callback"): "public: ends the sign-in",
    ("POST", "/auth/dev-login"): "public in development: the sign-in",
    ("POST", "/auth/admin/login"): "public: the admin panel's password step (test_admin_auth)",
    ("POST", "/auth/admin/login/totp"): "public: the admin panel's code step (test_admin_auth)",
    ("GET", "/auth/admin/security"): "the signed-in admin's own settings (test_admin_auth)",
    ("POST", "/auth/admin/password"): "the signed-in admin's own password (test_admin_auth)",
    ("POST", "/auth/admin/totp/setup"): "the signed-in admin's own TOTP (test_admin_auth)",
    ("POST", "/auth/admin/totp/enable"): "the signed-in admin's own TOTP (test_admin_auth)",
    ("POST", "/auth/admin/totp/disable"): "the signed-in admin's own TOTP (test_admin_auth)",
    ("POST", "/auth/admin/dev-login"): "public in development: the admin sign-in (test_admin)",
    ("GET", "/auth/admin/me"): "the signed-in admin (test_admin)",
    ("POST", "/auth/admin/logout"): "public: ends the admin panel's session (test_admin)",
    ("GET", "/auth/me"): "the signed-in user",
    ("POST", "/auth/confirm-age"): "the signed-in user",
    ("POST", "/auth/logout"): "the signed-in user",
    ("POST", "/auth/logout-all"): "the signed-in user",
    ("GET", "/projects"): "own list (checked below)",
    ("GET", "/review-queue"): "own list (checked below)",
    ("POST", "/projects"): "creates an own project",
    ("GET", "/series"): "own list (checked below)",
    ("GET", "/library"): "own library (checked below)",
    ("POST", "/library"): "creates an own library (checked below)",
    ("POST", "/series"): "creates an own series",
    ("GET", "/voices"): "global: the provider's voices (with one's own samples)",
    ("POST", "/voice-samples"): "the signed-in user's own voice samples",
    ("GET", "/tts-providers"): "global: provider availability",
    ("GET", "/video-pricing"): "global: prices",
    ("GET", "/audio-mix"): "global: mix levels",
    ("GET", "/voice-design"): "global: Voice Design availability and the stored count",
    ("GET", "/voice-replacements"): "own notices by series or project (checked below)",
    (
        "GET",
        "/account/gemini-terms",
    ): "the signed-in user (the terms and their own acknowledgement)",
    ("POST", "/account/gemini-terms/acknowledge"): "the signed-in user",
    ("GET", "/account/api-key"): "the signed-in user's own key (test_api_keys)",
    ("PUT", "/account/api-key"): "the signed-in user's own key (test_api_keys)",
    ("DELETE", "/account/api-key"): "the signed-in user's own key (test_api_keys)",
    ("DELETE", "/account"): "the signed-in user's own account (test_account_deletion)",
    ("GET", "/account/storage"): "the signed-in user's storage",
    ("GET", "/account/cleanup"): "the signed-in user's old versions (test_deletion)",
    ("POST", "/account/cleanup"): "the signed-in user's old versions only (test_deletion)",
    ("GET", "/account/voice-samples"): "the signed-in user's voice samples",
    ("DELETE", "/account/voice-samples"): "the signed-in user's voice samples",
    ("POST", "/deletions/preview"): "ids in the body, another user's not found (test_deletion)",
    ("POST", "/deletions"): "ids in the body, another user's skipped (test_deletion)",
    ("GET", "/account/jobs"): "own jobs (checked below and in test_account_overview)",
    ("GET", "/account/spending"): "own costs (checked below and in test_account_overview)",
    ("GET", "/account/overview"): "own counts (checked below and in test_account_overview)",
    ("GET", "/account/regenerations"): "own regenerations by reason (checked below)",
    ("GET", "/account/events"): "own events (checked below and in test_account_overview)",
    # M42: billing reads and changes act on the signed-in user's own account only.
    ("GET", "/billing/catalog"): "global: plans and credit packs",
    ("GET", "/billing/me"): "the signed-in user's plan and credits (test_billing)",
    ("GET", "/features"): "the signed-in user's disabled features (test_platform_controls)",
    (
        "GET",
        "/status",
    ): "global maintenance and paused engines; announcements for the user (test_platform_controls)",
    ("GET", "/billing/credits"): "the signed-in user's credit history (test_billing)",
    ("GET", "/billing/transactions"): "the signed-in user's payments (test_billing)",
    ("GET", "/billing/portal"): "the signed-in user's own portal link (test_billing)",
    ("POST", "/billing/checkout"): "creates an own checkout (test_billing)",
    ("POST", "/billing/subscription/change"): "the signed-in user's subscription (test_billing)",
    ("POST", "/billing/subscription/cancel"): "the signed-in user's subscription (test_billing)",
    ("POST", "/billing/subscription/resume"): "the signed-in user's subscription (test_billing)",
    # M47: gifts belong to nobody; a claim or a code adds credits to the caller only.
    ("GET", "/gifts/available"): "the gift offered to the signed-in user (test_gifts)",
    ("POST", "/gifts/claim"): "a global gift, claimed for the signed-in user only (test_gifts)",
    ("POST", "/gifts/redeem"): "a gift code, redeemed for the signed-in user only (test_gifts)",
    ("GET", "/public/gift"): "public: the landing's launch gift band (test_gifts)",
    # M50: the link's signed token names the user (test_emails); the reader's own settings.
    ("GET", "/email/unsubscribe"): "public: a signed unsubscribe link, read only (test_emails)",
    ("POST", "/email/unsubscribe"): "public: a signed one-click unsubscribe (test_emails)",
    ("GET", "/account/email-preferences"): "the signed-in user's email settings",
    # M51: the signed-in user's own notification states (test_notifications).
    ("GET", "/notifications"): "the notifications the signed-in user may see (test_notifications)",
    ("POST", "/notifications/seen"): "marks the signed-in user's own states (test_notifications)",
    ("POST", "/notifications/read-all"): "the signed-in user's own states (test_notifications)",
    ("PUT", "/account/email-preferences"): "the signed-in user's email settings",
}
# M34: a narration project to create (with library characters in `character_ids`).
NEW_PROJECT = {
    "title": "Volcanoes",
    "topic": "How volcanoes work",
    "language": "en-US",
    "voice_name": "Kore",
    "aspect_ratio": "16:9",
    "target_duration_seconds": 30,
    "style_prompt": "watercolor",
}
# M52: reads that answer a redirect to someone else's file (the payment provider's invoice).
REDIRECT_READS = {("GET", "/billing/transactions/{transaction_id}/invoice")}

PUBLIC_OPERATIONS = {key for key, reason in NO_ID_OPERATIONS.items() if reason.startswith("public")}
# A valid body for every operation that takes one (ids in bodies are checked below).
JSON_BODIES: dict[tuple[str, str], Callable[[World], dict[str, Any]]] = {
    ("POST", "/projects/{project_id}/shorts"): lambda w: {"scene_ids": [w.ids["scene_id"]]},
    ("POST", "/billing/fake/sessions/{checkout_id}/complete"): lambda w: {"outcome": "declined"},
    ("PATCH", "/projects/{project_id}/publish-kit"): lambda w: {"title": "Changed"},
    ("POST", "/projects/{project_id}/dub"): lambda w: {"language": "az-AZ"},
    ("PATCH", "/projects/{project_id}"): lambda w: {"title": "Changed"},
    ("POST", "/projects/{project_id}/scenes"): lambda w: {
        "narration": "Hi.",
        "image_prompt": "A hill.",
    },
    ("POST", "/projects/{project_id}/images/generate"): lambda w: {},
    ("POST", "/projects/{project_id}/audio/generate"): lambda w: {},
    ("POST", "/projects/{project_id}/render"): lambda w: {},
    ("POST", "/projects/{project_id}/cast"): lambda w: {"character_id": w.ids["character_id"]},
    ("PATCH", "/projects/{project_id}/cast/{character_id}"): lambda w: {"look": "library"},
    ("POST", "/projects/{project_id}/cast/{character_id}/replace"): lambda w: {
        "with_character_id": w.ids["library_character_id"]
    },
    ("PATCH", "/series/{series_id}"): lambda w: {"title": "Changed"},
    ("POST", "/series/{series_id}/characters"): lambda w: {
        "name": "Zed",
        "visual_description": "A fox.",
    },
    ("POST", "/series/{series_id}/characters/draft"): lambda w: {"phrase": "fox"},
    ("POST", "/series/{series_id}/characters/from-library"): lambda w: {
        "library_character_id": w.ids["library_character_id"],
        "look": "library",
        "name": "Luna copy",
    },
    ("POST", "/characters/{character_id}/save-to-library"): lambda w: {"name": "Ada saved"},
    ("POST", "/characters/{character_id}/library/update"): lambda w: {"look": "library"},
    ("POST", "/characters/{character_id}/designs/main/from-photo"): lambda w: {
        "photo_id": w.ids["photo_id"]
    },
    ("POST", "/series/{series_id}/episodes"): lambda w: {
        "title": "New",
        "topic": "A day.",
        "character_ids": [w.ids["character_id"]],
    },
    ("PATCH", "/scenes/{scene_id}"): lambda w: {"image_prompt": "Changed."},
    ("POST", "/scenes/{scene_id}/split"): lambda w: {"at": 1},
    ("POST", "/scenes/{scene_id}/rewrite"): lambda w: {"instruction": "Shorter."},
    ("PATCH", "/scenes/{scene_id}/image/regions"): lambda w: {
        "regions": [{"character_id": w.ids["character_id"], "box": [0, 0, 1000, 500]}]
    },
    ("POST", "/series/{series_id}/locations/from-scene"): lambda w: {
        "scene_id": w.ids["episode_scene_id"],
        "name": "Copied place",
    },
    ("PATCH", "/locations/{location_id}"): lambda w: {"description": "Changed."},
    ("POST", "/scenes/{scene_id}/lines"): lambda w: {"text": "Hello."},
    ("PATCH", "/characters/{character_id}"): lambda w: {"personality": "Kind."},
    ("POST", "/characters/{character_id}/voice/preview"): lambda w: {},
    ("POST", "/characters/{character_id}/voice/design"): lambda w: {},
    ("POST", "/characters/{character_id}/voice/suggest"): lambda w: {},
    ("PATCH", "/lines/{line_id}"): lambda w: {"text": "Changed."},
    ("POST", "/projects/{project_id}/motion-prompts/generate"): lambda w: {},
    ("POST", "/projects/{project_id}/clips/generate"): lambda w: {"expected_cost_usd": 0},
    ("PUT", "/projects/{project_id}/auto-clips"): lambda w: {"is_enabled": False},
    ("POST", "/scenes/{scene_id}/clip/regenerate"): lambda w: {"expected_cost_usd": 0},
    ("POST", "/scenes/{scene_id}/clips/{asset_id}/continue"): lambda w: {"expected_cost_usd": 0},
    ("POST", "/scenes/{scene_id}/clips/{asset_id}/ambience/generate"): lambda w: {
        "expected_cost_usd": 0
    },
    ("POST", "/series/{series_id}/compilations"): lambda w: {
        "title": "Mine",
        "project_ids": [w.ids["episode_id"]],
    },
    ("PATCH", "/compilations/{compilation_id}"): lambda w: {"title": "Changed"},
    ("POST", "/series/{series_id}/music/generate"): lambda w: {
        "role": "bed",
        "title": "Bed",
        "prompt": "Calm.",
        "expected_cost_usd": 0,
    },
    ("POST", "/projects/{project_id}/music/generate"): lambda w: {
        "role": "bed",
        "title": "Bed",
        "prompt": "Calm.",
        "expected_cost_usd": 0,
    },
}
MULTIPART_BODIES: dict[tuple[str, str], tuple[dict[str, str], dict[str, Any]]] = {
    ("POST", "/series/{series_id}/style-images"): (
        {},
        {"file": ("style.png", tiny_png(), "image/png")},
    ),
    ("POST", "/series/{series_id}/music/upload"): (
        {"role": "bed", "title": "Bed", "rights_confirmed": "true"},
        {"file": ("bed.mp3", b"ID3" + FILE_BYTES, "audio/mpeg")},
    ),
    ("POST", "/series/{series_id}/locations"): (
        {"name": "Uploaded place"},
        {"file": ("place.png", tiny_png(), "image/png")},
    ),
    ("POST", "/scenes/{scene_id}/image/upload"): (
        {"likeness_consent": "true"},
        {"file": ("photo.png", tiny_png(), "image/png")},
    ),
    ("POST", "/scenes/{scene_id}/clip/upload"): (
        {},
        {"file": ("clip.mp4", FILE_BYTES, "video/mp4")},
    ),
    ("POST", "/projects/{project_id}/music/upload"): (
        {"role": "bed", "title": "Bed", "rights_confirmed": "true"},
        {"file": ("bed.mp3", b"ID3" + FILE_BYTES, "audio/mpeg")},
    ),
    ("POST", "/series/{series_id}/characters/from-photos"): (
        {"name": "Pictured", "likeness_consent": "true"},
        {"files": ("me.png", tiny_png(), "image/png")},
    ),
    ("POST", "/characters/{character_id}/photos"): (
        {"likeness_consent": "true"},
        {"files": ("me.png", tiny_png(), "image/png")},
    ),
}
ASSET_TYPES = {
    "images": "image",
    "audio": "audio",
    "renders": "render",
    "character-designs": "design",
    "line-audio": "line_audio",
    "clips": "clip",
    "compilation-renders": "compilation_render",
}


def _operations() -> list[tuple[str, str, dict[str, Any]]]:
    """Every route but the admin panel's (M38): those act as no user and answer 404 to
    everyone but an admin session; `test_admin` calls every one of them. The development
    route that fails on purpose (M41) is left out too."""
    spec = create_app(_settings()).openapi()
    return [
        (method.upper(), path.removeprefix(API_PREFIX), operation)
        for path, operations in spec["paths"].items()
        for method, operation in operations.items()
        if not path.startswith(f"{API_PREFIX}/admin/")
        # M41: fails on purpose for everyone, in development only (`test_request_ids`).
        and not path.startswith(f"{API_PREFIX}/dev/")
        # M42: the payment provider's webhooks carry no session, only a signature checked
        # per provider (`test_billing_webhooks`).
        and not path.startswith(f"{API_PREFIX}/billing/webhooks/")
        # M50: Resend's webhook, signed the same way (`test_emails`).
        and not path.startswith(f"{API_PREFIX}/webhooks/")
    ]


def _id_for(path: str, param: str, world: World) -> str:
    """The id of `world` a path parameter names in this route."""
    ids = world.ids
    match param:
        case "project_id":
            is_episode_route = "/cast" in path or path.endswith("/reopen")
            return ids["episode_id" if is_episode_route else "project_id"]
        case "scene_id":
            is_episode_route = "/lines" in path or "/image/regions" in path
            return ids["episode_scene_id" if is_episode_route else "scene_id"]
        case "asset_id":
            kind = next(
                (
                    kind
                    for marker, kind in (
                        ("/images/", "image"),
                        # M36: line audio before scene audio (its path has both).
                        ("/lines/", "line_audio"),
                        ("/audio/", "audio"),
                        ("/renders/", "render"),
                        ("/clips/", "clip"),
                        ("/designs/", "design"),
                    )
                    if marker in path
                ),
                None,
            )
            if kind is None:
                raise KeyError(f"No asset kind for {path}")
            return ids[kind]
        case "job_id":
            return ids["export_job" if "/exports/" in path else "preview_job"]
        case "view":
            return "main"
        case _:
            return ids[param]


@dataclass(frozen=True)
class Call:
    method: str
    url: str
    route: tuple[str, str]
    json: dict[str, Any] | None
    data: dict[str, str] | None
    files: dict[str, Any] | None


def _calls(target: World, parent: World | None = None) -> list[Call]:
    """Every id-bearing operation with `target`'s ids; with `parent`, the first id of a
    route with several comes from `parent` instead (someone's own parent, another's child)."""
    calls: list[Call] = []
    for method, path, _ in _operations():
        params = _PARAM.findall(path)
        id_params = [param for param in params if param not in ("view", "asset_type")]
        if not id_params or (parent is not None and len(id_params) < 2):
            continue
        route = (method, path)
        asset_types = list(ASSET_TYPES) if "asset_type" in params else [None]
        for asset_type in asset_types:
            url = path
            for param in params:
                if param == "asset_type":
                    value = str(asset_type)
                elif param == "asset_id" and asset_type is not None:
                    value = target.ids[ASSET_TYPES[asset_type]]
                else:
                    world = parent if parent is not None and param == id_params[0] else target
                    value = _id_for(path, param, world)
                url = url.replace("{" + param + "}", value, 1)
            multipart = MULTIPART_BODIES.get(route)
            body = JSON_BODIES.get(route)
            calls.append(
                Call(
                    method=method,
                    url=url,
                    route=route,
                    json=body(target) if body is not None else None,
                    data=multipart[0] if multipart else None,
                    files=multipart[1] if multipart else None,
                )
            )
    return calls


async def _send(client: AsyncClient, call: Call, *, with_csrf: bool = True) -> Response:
    headers = (
        {"X-CSRF-Token": client.cookies["csrf"]} if with_csrf and "csrf" in client.cookies else {}
    )
    return await client.request(
        call.method, call.url, json=call.json, data=call.data, files=call.files, headers=headers
    )


# --- The guard -----------------------------------------------------------------------------------


def test_every_route_is_covered_by_this_suite() -> None:
    """A new route must be classified here (and callable) before it can be merged."""
    world = World(
        owner_id=uuid.uuid4(),
        ids={
            key: str(uuid.uuid4())
            for key in (
                "project_id",
                "episode_id",
                "scene_id",
                "episode_scene_id",
                "line_id",
                "series_id",
                "character_id",
                "image",
                "audio",
                "clip",
                "render",
                "design",
                "line_audio",
                "compilation_id",
                "compilation_render",
                "track_id",
                "image_id",
                "candidate_id",
                "suggestion_id",
                "preview_job",
                "export_job",
                "replacement_id",
                "location_id",
                "voice_name",
                "short_id",
                "photo_id",
                "library_id",
                "library_character_id",
                "checkout_id",
                "notification_id",
                "transaction_id",
            )
        },
    )
    operations = _operations()
    without_ids = {(method, path) for method, path, _ in operations if not _PARAM.findall(path)}
    assert without_ids == set(NO_ID_OPERATIONS), (
        "Classify every route without an id in NO_ID_OPERATIONS: "
        f"unlisted {sorted(without_ids - set(NO_ID_OPERATIONS))}, "
        f"gone {sorted(set(NO_ID_OPERATIONS) - without_ids)}"
    )
    for method, path, operation in operations:
        for param in _PARAM.findall(path):
            if param not in ("asset_type", "asset_id") or not path.startswith("/assets/"):
                _id_for(path, param, world)  # raises for a parameter this suite cannot fill
        body = operation.get("requestBody")
        if body is not None and body.get("required") and _PARAM.findall(path):
            assert (method, path) in JSON_BODIES or (method, path) in MULTIPART_BODIES, (
                f"Give {method} {path} a valid body in JSON_BODIES or MULTIPART_BODIES"
            )
    assert set(ASSET_TYPES) == set(re.findall(r"'([\w-]+)'", str(_asset_type_enum(operations)))), (
        "Every media asset type must be in ASSET_TYPES"
    )


def _asset_type_enum(operations: list[tuple[str, str, dict[str, Any]]]) -> list[str]:
    for _, path, operation in operations:
        if path == "/assets/{asset_type}/{asset_id}/file":
            parameter = next(
                item for item in operation["parameters"] if item["name"] == "asset_type"
            )
            return list(parameter["schema"]["enum"])
    raise AssertionError("The media route is gone")


# --- Isolation -----------------------------------------------------------------------------------


async def _owned_state(db_session: AsyncSession, owner_id: uuid.UUID) -> dict[str, object]:
    """What would show a change to a user's data."""
    db_session.expire_all()
    projects = (
        await db_session.execute(
            select(Project.id, Project.title, Project.stage, Project.music_mode)
            .where(Project.owner_id == owner_id)
            .order_by(Project.id)
        )
    ).all()
    series = (
        await db_session.execute(
            select(Series.id, Series.title).where(Series.owner_id == owner_id).order_by(Series.id)
        )
    ).all()
    jobs = await db_session.scalar(select(func.count(Job.id)).where(Job.owner_id == owner_id))
    compilations = (
        await db_session.execute(
            select(Compilation.id, Compilation.title)
            .join(Series)
            .where(Series.owner_id == owner_id)
            .order_by(Compilation.id)
        )
    ).all()
    tracks = await db_session.scalar(
        select(func.count(MusicTrack.id))
        .join(Series, Series.id == MusicTrack.series_id)
        .where(Series.owner_id == owner_id)
    )
    return {
        "projects": [tuple(row) for row in projects],
        "series": [tuple(row) for row in series],
        "jobs": jobs,
        "compilations": [tuple(row) for row in compilations],
        "tracks": tracks,
    }


async def test_the_owner_can_read_everything_the_suite_attacks(setup: Setup) -> None:
    """The control run: every read with the owner's own ids succeeds, so the 404s below
    come from the ownership checks, not from a broken fixture."""
    for call in _calls(setup.a):
        if call.method != "GET":
            continue
        response = await _send(setup.alice, call)
        # M52: an invoice is a redirect to the provider's file.
        expected = (303,) if call.route in REDIRECT_READS else (200, 206)
        assert response.status_code in expected, (call.url, response.status_code, response.text)


async def test_another_users_ids_are_not_found_everywhere(
    setup: Setup, db_session: AsyncSession
) -> None:
    before = await _owned_state(db_session, setup.a.owner_id)
    calls = _calls(setup.a)
    assert len(calls) >= MIN_ATTACKS  # every id-bearing route, media files per asset type
    failures = []
    for call in calls:
        response = await _send(setup.bob, call)
        if response.status_code != 404:
            failures.append((call.method, call.url, response.status_code, response.text[:200]))
    assert failures == []
    assert await _owned_state(db_session, setup.a.owner_id) == before


async def test_another_users_child_under_ones_own_parent_is_not_found(
    setup: Setup, db_session: AsyncSession
) -> None:
    before = await _owned_state(db_session, setup.a.owner_id)
    calls = _calls(setup.a, parent=setup.b)
    assert len(calls) >= MIN_MIXED_ATTACKS
    failures = []
    for call in calls:
        response = await _send(setup.bob, call)
        if response.status_code != 404:
            failures.append((call.method, call.url, response.status_code, response.text[:200]))
    assert failures == []
    assert await _owned_state(db_session, setup.a.owner_id) == before


async def test_lists_show_only_ones_own(setup: Setup) -> None:
    projects = (await setup.bob.get("/projects")).json()["projects"]
    series = (await setup.bob.get("/series")).json()["series"]

    assert [item["id"] for item in projects] == [setup.b.ids["project_id"]]
    # M29: the character library is a series of its own, never listed with the shows.
    assert [item["id"] for item in series] == [setup.b.ids["series_id"]]
    library = (await setup.bob.get("/library")).json()["series"]
    assert library["id"] == setup.b.ids["library_id"]
    assert [item["id"] for item in library["characters"]] == [setup.b.ids["library_character_id"]]
    created = await setup.bob.post(
        "/library", json={"language": "en-US"}, headers={"X-CSRF-Token": setup.bob.cookies["csrf"]}
    )
    assert created.status_code == 200 and created.json()["series"]["id"] == library["id"]
    queue = (await setup.bob.get("/review-queue")).json()["projects"]
    assert {item["id"] for item in queue} <= {setup.b.ids["project_id"], setup.b.ids["episode_id"]}
    for query in (
        f"series_id={setup.a.ids['series_id']}",
        f"project_id={setup.a.ids['project_id']}",
    ):
        response = await setup.bob.get(f"/voice-replacements?{query}")
        assert response.status_code == 404, query
    own = await setup.bob.get(f"/voice-replacements?series_id={setup.b.ids['series_id']}")
    assert own.status_code == 200 and len(own.json()["replacements"]) == 1
    # The account-wide views: only one's own jobs and events.
    b_jobs = {setup.b.ids["preview_job"], setup.b.ids["export_job"]}
    recent = (await setup.bob.get("/account/jobs?status=recent")).json()["jobs"]
    assert {item["id"] for item in recent} == b_jobs
    assert (await setup.bob.get("/account/jobs")).json()["jobs"] == []
    events = (await setup.bob.get("/account/events")).json()["events"]
    assert {item["id"] for item in events} == b_jobs | {setup.b.ids["replacement_id"]}
    overview = await setup.bob.get("/account/overview")
    assert overview.status_code == 200 and overview.json()["running"] == 0
    spending = await setup.bob.get("/account/spending")
    assert spending.status_code == 200 and spending.json()["current_month_usd"] == 0
    # M33: each world has one regeneration with a reason; bob sees only his.
    regenerations = (await setup.bob.get("/account/regenerations")).json()
    assert regenerations == {"reasons": [{"code": "voice", "count": 1}], "total": 1}


async def test_another_users_ids_in_a_body_are_refused(setup: Setup) -> None:
    """Ids inside a body (a cast member, a compilation's episode, a music pick) must belong
    to one's own series too."""
    a, b = setup.a.ids, setup.b.ids
    attempts = [
        (
            "POST",
            f"/series/{b['series_id']}/episodes",
            {"title": "x", "topic": "y", "character_ids": [a["character_id"]]},
        ),
        ("POST", f"/projects/{b['episode_id']}/cast", {"character_id": a["character_id"]}),
        (
            "POST",
            f"/series/{b['series_id']}/compilations",
            {"title": "x", "project_ids": [a["episode_id"]]},
        ),
        ("PATCH", f"/compilations/{b['compilation_id']}", {"project_ids": [a["episode_id"]]}),
        ("PATCH", f"/series/{b['series_id']}", {"music_bed_track_id": a["track_id"]}),
        (
            "PATCH",
            f"/projects/{b['episode_id']}",
            {"music_mode": "custom", "music_bed_track_id": a["track_id"]},
        ),
        ("PATCH", f"/scenes/{b['episode_scene_id']}", {"character_ids": [a["character_id"]]}),
        (
            "POST",
            f"/scenes/{b['episode_scene_id']}/lines",
            {"text": "Hi.", "character_id": a["character_id"]},
        ),
        (
            "POST",
            f"/series/{b['series_id']}/characters/from-library",
            {"library_character_id": a["library_character_id"]},
        ),
        (
            "POST",
            f"/characters/{b['character_id']}/designs/main/from-photo",
            {"photo_id": a["photo_id"]},
        ),
        # M34: library characters in narration projects.
        (
            "POST",
            f"/projects/{b['project_id']}/cast",
            {"character_id": a["library_character_id"]},
        ),
        ("POST", "/projects", {**NEW_PROJECT, "character_ids": [a["library_character_id"]]}),
        ("PATCH", f"/scenes/{b['scene_id']}", {"character_ids": [a["library_character_id"]]}),
        # M37: another user's library character never replaces a cast member.
        (
            "POST",
            f"/projects/{b['project_id']}/cast/{b['library_character_id']}/replace",
            {"with_character_id": a["library_character_id"]},
        ),
    ]
    for method, url, body in attempts:
        response = await setup.bob.request(
            method, url, json=body, headers={"X-CSRF-Token": setup.bob.cookies["csrf"]}
        )
        assert response.status_code in (404, 409, 422), (method, url, response.status_code)
        assert a["character_id"] not in response.text or response.status_code != 200


async def test_narration_casts_hold_only_ones_own_library_characters(setup: Setup) -> None:
    """M34: another user's library character never joins, creates, or appears in one's
    narration project; `usage` lists only one's own projects."""
    a, b = setup.a.ids, setup.b.ids
    bob_csrf = {"X-CSRF-Token": setup.bob.cookies["csrf"]}
    alice_csrf = {"X-CSRF-Token": setup.alice.cookies["csrf"]}
    strangers = [a["library_character_id"]]
    bob_projects = (await setup.bob.get("/projects")).json()["projects"]

    cast = await setup.bob.post(
        f"/projects/{b['project_id']}/cast",
        json={"character_id": a["library_character_id"]},
        headers=bob_csrf,
    )
    created = await setup.bob.post(
        "/projects", json={**NEW_PROJECT, "character_ids": strangers}, headers=bob_csrf
    )
    shown = await setup.bob.patch(
        f"/scenes/{b['scene_id']}", json={"character_ids": strangers}, headers=bob_csrf
    )
    usage = await setup.bob.get(f"/characters/{a['library_character_id']}/usage")

    assert (cast.status_code, created.status_code, shown.status_code) == (404, 404, 422)
    assert usage.status_code == 404
    assert (await setup.bob.get("/projects")).json()["projects"] == bob_projects

    for client, world, csrf in ((setup.alice, a, alice_csrf), (setup.bob, b, bob_csrf)):
        joined = await client.post(
            f"/projects/{world['project_id']}/cast",
            json={"character_id": world["library_character_id"]},
            headers=csrf,
        )
        assert joined.status_code == 200, joined.text
        assert [member["id"] for member in joined.json()["library_cast"]] == [
            world["library_character_id"]
        ]
    alice_usage = (await setup.alice.get(f"/characters/{a['library_character_id']}/usage")).json()
    assert [item["project_id"] for item in alice_usage["narration_projects"]] == [a["project_id"]]


# --- Signed out, not confirmed, no CSRF ----------------------------------------------------------


async def test_every_route_needs_a_session(
    setup: Setup, db_session: AsyncSession, storage: LocalStorage
) -> None:
    async with _client(db_session, storage) as anonymous:
        failures = []
        for method, path, _ in _operations():
            if (method, path) in PUBLIC_OPERATIONS:
                continue
            url = path
            for param in _PARAM.findall(path):
                if param == "asset_type":
                    value = "images"
                elif param == "asset_id" and path.startswith("/assets/"):
                    value = setup.a.ids["image"]
                else:
                    value = _id_for(path, param, setup.a)
                url = url.replace("{" + param + "}", value, 1)
            response = await anonymous.request(method, url, json={})
            if response.status_code != 401:
                failures.append((method, path, response.status_code))
    assert failures == []


async def test_nothing_works_before_the_age_confirmation(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    async with _client(db_session, storage) as carol:
        await _sign_in(carol, "carol@example.com", confirm_age=False)
        listed = await carol.get("/projects")
        me = await carol.get("/auth/me")

    assert listed.status_code == 403
    assert listed.json()["error"]["details"]["reason"] == "age_not_confirmed"
    assert me.status_code == 200 and me.json()["is_age_confirmed"] is False


async def test_a_change_needs_the_csrf_token_and_the_apps_origin(setup: Setup) -> None:
    url = f"/projects/{setup.a.ids['project_id']}"

    no_token = await setup.alice.patch(url, json={"title": "x"})
    foreign = await setup.alice.patch(
        url,
        json={"title": "x"},
        headers={"X-CSRF-Token": setup.alice.cookies["csrf"], "Origin": "https://evil.example"},
    )
    bobs_token = await setup.alice.patch(
        url, json={"title": "x"}, headers={"X-CSRF-Token": setup.bob.cookies["csrf"]}
    )
    allowed = await setup.alice.patch(
        url, json={"title": "Renamed"}, headers={"X-CSRF-Token": setup.alice.cookies["csrf"]}
    )

    assert [no_token.status_code, foreign.status_code, bobs_token.status_code] == [403, 403, 403]
    assert allowed.status_code == 200 and allowed.json()["title"] == "Renamed"
