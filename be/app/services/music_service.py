"""Series music (CLAUDE.md §5 "Sound: ambience and music"): the library (uploads whose
rights the user confirmed, generated instrumentals), the series' default intro / bed /
outro, an episode's own choice, and what an episode's render plays.

Every change locks the series row first (`project_loading` lock order).
"""

import logging
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobType, MusicMode, MusicRole, MusicSource
from app.db.models.job import Job
from app.db.models.music_track import MusicTrack
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import (
    CostChangedError,
    FfmpegError,
    InvalidInputError,
    InvalidTransitionError,
    JobFailed,
    NotFoundError,
    PayloadTooLargeError,
)
from app.media.music import MusicBed, MusicCard, MusicMix, MusicPlan, card_duration_ms
from app.media.probe import probe_duration_ms, probe_has_audio
from app.media.title_cards import title_card_lines, wrap_card_text
from app.providers.base import MusicProvider
from app.services import storage_usage
from app.services.export_service import episode_numbers, series_episodes
from app.services.job_service import create_job
from app.services.ownership import only_visible
from app.services.project_loading import get_project, get_series
from app.services.spending import CostEstimator, check_budget
from app.services.state_machine import (
    Invalidation,
    SeriesScope,
    apply_episode_music_change,
    apply_series_music_change,
    set_music_track_status,
)
from app.storage.local import LocalStorage, detect_audio_mime_type, music_track_path

logger = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_DURATION_SECONDS = 600
# A cost the user saw and the cost now may differ by rounding in the UI only.
_COST_TOLERANCE = Decimal("0.005")
ROLE_HINTS: dict[MusicRole, str] = {
    MusicRole.intro: "A short opening theme for an animated show.",
    MusicRole.bed: "Calm background music under dialogue, even and unobtrusive, that loops well.",
    MusicRole.outro: "A short closing theme for an animated show.",
}
# Generated music plays under (or around) our voices: never any singing (§5).
INSTRUMENTAL_INSTRUCTION = "Instrumental only: no vocals, no singing, no lyrics, no spoken words."
_TRACK_FIELDS: dict[MusicRole, str] = {
    MusicRole.intro: "music_intro_track_id",
    MusicRole.bed: "music_bed_track_id",
    MusicRole.outro: "music_outro_track_id",
}
TRACK_FIELDS = frozenset(_TRACK_FIELDS.values())
SERIES_MUSIC_FIELDS = TRACK_FIELDS | {"has_music_intro_outro"}
EPISODE_MUSIC_FIELDS = TRACK_FIELDS | {"music_mode"}
# What a project (an episode, or a narration project with its own library) chooses.
PROJECT_MUSIC_FIELDS = EPISODE_MUSIC_FIELDS

# A music library belongs to a series (its episodes play it) or to a narration project.
type MusicOwner = Series | Project


def _now() -> datetime:
    return datetime.now(UTC)


def build_music_prompt(role: MusicRole, prompt: str, owner: MusicOwner) -> str:
    """The prompt sent to the music model: the role, the user's words, the show's tone (a
    series) or the video's style (a narration project), and the fixed instrumental
    instruction."""
    parts = [ROLE_HINTS[role], prompt.strip()]
    mood = owner.tone.strip() if isinstance(owner, Series) else (owner.style_prompt or "").strip()
    if mood:
        parts.append(f"Mood: {mood}.")
    parts.append(INSTRUMENTAL_INSTRUCTION)
    return "\n".join(part for part in parts if part)


def _track_path(owner: MusicOwner, track_id: uuid.UUID, mime_type: str) -> str:
    if isinstance(owner, Series):
        return music_track_path(owner.id, track_id, mime_type)
    return music_track_path(None, track_id, mime_type, project_id=owner.id)


# --- Loading and checks -------------------------------------------------------------------


def track_of(owner: MusicOwner, track_id: uuid.UUID) -> MusicTrack:
    track = next((item for item in owner.music_tracks if item.id == track_id), None)
    if track is None:
        raise NotFoundError("Music track not found.", {"track_id": str(track_id)})
    return track


async def get_track(
    session: AsyncSession, track_id: uuid.UUID, *, for_update: bool = False
) -> tuple[MusicOwner, MusicTrack]:
    """The track and its library's owner (a series or a narration project); `for_update`
    locks the owner's row. Another user's track is not found, like a missing one."""
    row = (
        await session.execute(
            select(MusicTrack.series_id, MusicTrack.project_id).where(MusicTrack.id == track_id)
        )
    ).first()
    series_id, project_id = row if row is not None else (None, None)
    visible: uuid.UUID | None = None
    if series_id is not None:
        visible = await session.scalar(
            only_visible(select(Series.id).where(Series.id == series_id), Series.owner_id)
        )
    elif project_id is not None:
        visible = await session.scalar(
            only_visible(select(Project.id).where(Project.id == project_id), Project.owner_id)
        )
    if visible is None:
        raise NotFoundError("Music track not found.", {"track_id": str(track_id)})
    owner: MusicOwner = (
        await get_series(session, visible, for_update=for_update)
        if series_id is not None
        else await get_project(session, visible, for_update=for_update)
    )
    return owner, track_of(owner, track_id)


def check_pick(owner: MusicOwner, track_id: uuid.UUID | None, role: MusicRole) -> None:
    """A default or a project's pick: an approved track of the library in that role (422
    for another library's track or another role, 409 for one not approved). None: no
    track."""
    if track_id is None:
        return
    track = next((item for item in owner.music_tracks if item.id == track_id), None)
    details = {"track_id": str(track_id), "role": role.value}
    if track is None:
        raise InvalidInputError("The music track does not belong to this library.", details)
    if track.role is not role:
        raise InvalidInputError(f"This track is not an {role.value} track.", details)
    if track.status is not ContentStatus.approved:
        raise InvalidTransitionError("Only an approved track can be picked.", details)


def effective_tracks(project: Project) -> dict[MusicRole, MusicTrack | None]:
    """The tracks a project plays: an episode its series' defaults, none, or its own picks
    (from the series' library); a narration project its own picks from its own library."""
    none: dict[MusicRole, MusicTrack | None] = {role: None for role in MusicRole}
    if project.music_mode is None or project.music_mode is MusicMode.off:
        return none
    series = project.series
    if project.is_cartoon:
        if series is None:
            return none
        owner: Series | Project = series if project.music_mode is MusicMode.series else project
        library = series.music_tracks
    elif project.music_mode is MusicMode.custom:
        owner, library = project, project.music_tracks
    else:
        return none
    by_id = {track.id: track for track in library}
    tracks: dict[MusicRole, MusicTrack | None] = {}
    for role, field_name in _TRACK_FIELDS.items():
        track_id = getattr(owner, field_name)
        track = by_id.get(track_id) if track_id is not None else None
        usable = (
            track is not None
            and track.status is ContentStatus.approved
            and track.file_path is not None
            and track.duration_ms is not None
        )
        tracks[role] = track if usable else None
    return tracks


# --- Upload -------------------------------------------------------------------------------


async def upload_track(
    session: AsyncSession,
    owner: MusicOwner,
    data: bytes,
    *,
    role: MusicRole,
    title: str,
    is_rights_confirmed: bool,
    storage: LocalStorage,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Job:
    """Store an uploaded track and queue its check (`import_music`: it must play, and be
    at most MUSIC_MAX_DURATION_SECONDS). The type is detected from the content, never a
    name: 422 otherwise (also for an empty file, and without the rights confirmation);
    413 over `max_bytes`. `owner` (a series or a narration project) must be locked."""
    if not is_rights_confirmed:
        raise InvalidInputError(
            "Confirm that you hold the rights to use this music.", {"field": "rights_confirmed"}
        )
    if len(data) > max_bytes:
        raise PayloadTooLargeError(
            f"A music file is at most {max_bytes // (1024 * 1024)} MB.",
            {"max_bytes": max_bytes, "bytes": len(data)},
        )
    mime_type = detect_audio_mime_type(data)
    if mime_type is None:
        raise InvalidInputError(
            "A music file must be an MP3, WAV, or M4A file.", {"bytes": len(data)}
        )
    track = MusicTrack(
        id=uuid.uuid4(),
        role=role,
        title=title,
        source=MusicSource.upload,
        status=ContentStatus.draft,
        mime_type=mime_type,
        size_bytes=len(data),
        rights_confirmed_at=_now(),
    )
    relative_path = _track_path(owner, track.id, mime_type)
    await storage.write_bytes(relative_path, data)
    try:
        await storage_usage.reserve_upload(session, storage, owner.owner_id, len(data))
        track.file_path = relative_path
        owner.music_tracks.append(track)
        set_music_track_status(track, ContentStatus.generating)
        job = create_job(session, owner, JobType.import_music, target_id=track.id)
        await session.commit()
    except BaseException:
        await storage.remove_file(relative_path)
        raise
    return job


async def import_track(
    session: AsyncSession,
    job: Job,
    *,
    storage: LocalStorage,
    max_duration_seconds: int = DEFAULT_MAX_DURATION_SECONDS,
) -> None:
    """The `import_music` job: an uploaded track goes to review when it plays and is not
    too long; otherwise it fails for good (`JobFailed`)."""
    track = await _waiting_track(session, job)
    if track is None or track.file_path is None:
        return
    path = storage.media_input(track.file_path)
    await session.commit()

    try:
        has_audio = await probe_has_audio(path)
        duration_ms = await probe_duration_ms(path) if has_audio else 0
    except FfmpegError as error:
        raise JobFailed("The file has no playable audio.", {"track_id": str(track.id)}) from error
    if not has_audio or duration_ms <= 0:
        raise JobFailed("The file has no playable audio.", {"track_id": str(track.id)})
    if duration_ms > max_duration_seconds * 1000:
        raise JobFailed(
            f"The music is longer than {max_duration_seconds // 60} minutes.",
            {"track_id": str(track.id), "duration_ms": duration_ms},
        )

    track = await _waiting_track(session, job, for_update=True)
    if track is None:
        return
    track.duration_ms = duration_ms
    set_music_track_status(track, ContentStatus.pending_approval)


async def _waiting_track(
    session: AsyncSession, job: Job, *, for_update: bool = False
) -> MusicTrack | None:
    """The job's track while it still waits for it (generating), else None."""
    if job.target_id is None:
        return None
    owner: MusicOwner
    if job.series_id is not None:
        owner = await get_series(session, job.series_id, for_update=for_update)
    elif job.project_id is not None:
        owner = await get_project(session, job.project_id, for_update=for_update)
    else:
        return None
    track = next((item for item in owner.music_tracks if item.id == job.target_id), None)
    if track is None or track.status is not ContentStatus.generating:
        return None
    return track


async def fail_track(session: AsyncSession, job: Job, message: str) -> None:
    """A music job failed: its track fails with the message (called by the job queue)."""
    track = await _waiting_track(session, job, for_update=True)
    if track is not None:
        set_music_track_status(track, ContentStatus.failed)
        track.error_message = message


# --- Generation (paid) ----------------------------------------------------------------------


async def queue_generation(
    session: AsyncSession,
    owner: MusicOwner,
    *,
    role: MusicRole,
    title: str,
    prompt: str,
    expected_cost_usd: Decimal,
    estimator: CostEstimator,
    model: str,
    unavailable_reason: str | None,
) -> Job:
    """Queue a `generate_music` job for a new track; commits. 409 when music cannot be
    generated (with the reason), when the price is not the one the user saw
    (`cost_changed`), or past the series' spending limit (`budget_exceeded`; narration
    projects have none). `owner` must be locked."""
    if unavailable_reason is not None:
        raise InvalidTransitionError(
            f"Music cannot be generated: {unavailable_reason}", {"reason": unavailable_reason}
        )
    estimate = estimator.music()
    if abs(estimate - expected_cost_usd) > _COST_TOLERANCE:
        raise CostChangedError(
            f"Generating a track now costs ${estimate:.2f}.",
            {"estimate_usd": float(estimate), "expected_usd": float(expected_cost_usd)},
        )
    track = MusicTrack(
        id=uuid.uuid4(),
        role=role,
        title=title,
        source=MusicSource.generated,
        status=ContentStatus.draft,
        prompt_snapshot=build_music_prompt(role, prompt, owner),
        model=model,
    )
    # Checked before the job exists: its own reservation must not count against it.
    await check_budget(
        session,
        owner if isinstance(owner, Series) else owner.series,
        estimate,
        owner_id=owner.owner_id,
    )
    owner.music_tracks.append(track)
    set_music_track_status(track, ContentStatus.generating)
    job = create_job(session, owner, JobType.generate_music, target_id=track.id)
    job.estimated_cost_usd = estimate if estimate > 0 else None
    await session.commit()
    return job


async def generate_track(
    session: AsyncSession, job: Job, *, provider: MusicProvider, storage: LocalStorage
) -> None:
    """The `generate_music` job: generate, store, measure, and send to review."""
    track = await _waiting_track(session, job)
    if track is None or track.prompt_snapshot is None:
        return
    prompt, series_id, track_id = track.prompt_snapshot, track.series_id, track.id
    project_id = track.project_id
    await session.commit()

    music = await provider.generate(prompt=prompt)
    relative_path = music_track_path(series_id, track_id, music.mime_type, project_id=project_id)
    await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, music.data)
    duration_ms = await probe_duration_ms(storage.media_input(relative_path))

    track = await _waiting_track(session, job, for_update=True)
    if track is None:
        return
    track.file_path = relative_path
    track.mime_type = music.mime_type
    track.size_bytes = len(music.data)
    track.duration_ms = duration_ms
    track.model = music.model
    set_music_track_status(track, ContentStatus.pending_approval)


# --- Review, delete -------------------------------------------------------------------------


async def approve_track(session: AsyncSession, track_id: uuid.UUID) -> MusicTrack:
    _, track = await get_track(session, track_id, for_update=True)
    set_music_track_status(track, ContentStatus.approved)
    await session.commit()
    return track


async def delete_track(
    session: AsyncSession, track_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete a track and its file. 409 while it is being made, or while the series, any of
    its episodes (completed ones included), or the narration project plays it."""
    owner, track = await get_track(session, track_id, for_update=True)
    details = {"track_id": str(track.id)}
    if track.status is ContentStatus.generating:
        raise InvalidTransitionError("The track is still being made.", details)
    if any(getattr(owner, field_name) == track.id for field_name in TRACK_FIELDS):
        raise InvalidTransitionError(
            "The series plays this track by default; pick another one first."
            if isinstance(owner, Series)
            else "The project plays this track; pick another one first.",
            details,
        )
    if isinstance(owner, Series):
        picked_by = await session.scalar(
            select(Project.id)
            .where(
                Project.series_id == owner.id,
                or_(*(getattr(Project, field_name) == track.id for field_name in TRACK_FIELDS)),
            )
            .limit(1)
        )
        if picked_by is not None:
            raise InvalidTransitionError(
                "An episode plays this track; pick another one there first.",
                {**details, "project_id": str(picked_by)},
            )
    file_path = track.file_path
    owner.music_tracks.remove(track)
    await session.delete(track)
    await session.commit()
    if file_path is not None:
        await storage.remove_file(file_path)


# --- Choosing the music ----------------------------------------------------------------------


def apply_series_music(scope: SeriesScope, changes: Mapping[str, Any]) -> list[Invalidation]:
    """Change the series' default tracks or `has_music_intro_outro` (validated); the
    renders of the episodes in progress that play them go to draft. Mutates the series;
    the caller commits."""
    series = scope.series
    changed = {name: value for name, value in changes.items() if getattr(series, name) != value}
    if not changed:
        return []
    for role, field_name in _TRACK_FIELDS.items():
        if field_name in changed:
            check_pick(series, changed[field_name], role)
    affected = [
        episode
        for episode in scope.episodes
        if episode.music_mode is MusicMode.series
        or ("has_music_intro_outro" in changed and episode.music_mode is MusicMode.custom)
    ]
    invalidations = apply_series_music_change(scope, affected)
    for name, value in changed.items():
        setattr(series, name, value)
    return invalidations


def apply_project_music(project: Project, changes: Mapping[str, Any]) -> list[Invalidation]:
    """Change a project's `music_mode` or its own picks (validated); its render goes to
    draft. An episode picks from its series' library (`series`, `off`, `custom`); a
    narration project from its own (`off`, `custom`). Mutates the project; the caller
    commits."""
    changed = {name: value for name, value in changes.items() if getattr(project, name) != value}
    if not changed:
        return []
    mode = changed.get("music_mode", project.music_mode)
    if project.is_cartoon:
        if project.series is None:
            raise InvalidInputError("The episode has no series.", {})
        if mode is None:
            raise InvalidInputError("An episode's music mode cannot be empty.", {})
        library: MusicOwner = project.series
    else:
        if mode is MusicMode.series:
            raise InvalidInputError(
                "A narration project has no series music; use its own tracks (custom).", {}
            )
        library = project
    for role, field_name in _TRACK_FIELDS.items():
        if field_name in changed:
            check_pick(library, changed[field_name], role)
    invalidations = apply_episode_music_change(project)
    for name, value in changed.items():
        setattr(project, name, value)
    return invalidations


# --- The render -------------------------------------------------------------------------------


async def render_music_plan(
    session: AsyncSession, project: Project, *, mix: MusicMix
) -> MusicPlan | None:
    """What the render plays for music (None: nothing). An episode: intro and outro only
    when the series has them switched on; the intro card names the series and the episode
    (its number in the series), the outro card the series. A narration project: its own
    picks; both cards name the video."""
    tracks = effective_tracks(project)
    if not any(tracks.values()):
        return None
    series = project.series
    if project.is_cartoon and series is not None:
        number = episode_numbers(await series_episodes(session, series.id)).get(project.id, 1)
        series_lines = wrap_card_text(series.title)
        intro_lines = [*series_lines, *title_card_lines(series.language, number, project.title)]
        outro_lines = series_lines
        has_cards = series.has_music_intro_outro
        background = series.style_images[0].file_path if series.style_images else None
    else:
        intro_lines = outro_lines = wrap_card_text(project.title)
        has_cards = True
        background = None

    def card(role: MusicRole, lines: list[str]) -> MusicCard | None:
        track = tracks[role]
        if track is None or not has_cards:
            return None
        return MusicCard(
            track_id=str(track.id),
            path=track.file_path or "",
            duration_ms=card_duration_ms(track.duration_ms or 0, mix.intro_max_seconds),
            lines=tuple(lines),
        )

    bed_track = tracks[MusicRole.bed]
    return MusicPlan(
        intro=card(MusicRole.intro, intro_lines),
        bed=(
            MusicBed(
                track_id=str(bed_track.id),
                path=bed_track.file_path or "",
                track_duration_ms=bed_track.duration_ms or 0,
            )
            if bed_track is not None
            else None
        ),
        outro=card(MusicRole.outro, outro_lines),
        background_path=background,
        mix=mix,
    )
