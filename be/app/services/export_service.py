"""Export (CLAUDE.md §8 "Export"): a ZIP of a series' completed episodes, and compilations
of completed episodes rendered as one versioned, approvable video. Nothing here is paid:
title cards are drawn with ffmpeg only.

Every compilation change locks its series row first (`project_loading` lock order: a
series before its episodes), so compilation edits, renders, and episode reopening run one
after another.
"""

import asyncio
import logging
import time
import uuid
import zipfile
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus, JobType, ProjectStage
from app.db.models.asset import CompilationRenderAsset
from app.db.models.compilation import Compilation, CompilationEpisode
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.errors import (
    AppError,
    InvalidInputError,
    InvalidTransitionError,
    NotFoundError,
)
from app.logging_config import current_job_id, log_context
from app.media.end_card import END_CARD_FILE_NAME, END_CARD_MS, make_end_card
from app.media.ffmpeg import (
    VIDEO_SIZES_PX,
    FfmpegProgress,
    build_compilation_arguments,
    build_compilation_loudness_arguments,
    run_ffmpeg_with_progress,
)
from app.media.inputs import MediaInput
from app.media.loudness import (
    LoudnessTargets,
    measure_filter,
    measure_loudness,
    normalize_filter,
)
from app.media.probe import probe_duration_ms
from app.media.title_cards import draw_title_card, title_card_lines
from app.services.asset_versions import start_new_version
from app.services.entitlements import owner_has_end_card
from app.services.job_service import ACTIVE_JOB_STATUSES, create_job
from app.services.media_service import safe_file_stem
from app.services.ownership import only_visible
from app.services.project_loading import get_project, get_series
from app.services.render_service import DialogueGaps, build_render_subtitles
from app.services.state_machine import (
    Invalidation,
    InvalidationReason,
    check_compilation_can_change,
    invalidate_compilation_render,
    set_asset_status,
)
from app.storage.local import (
    LocalStorage,
    compilation_dir_path,
    compilation_render_path,
    export_zip_path,
    exports_dir_path,
)

logger = logging.getLogger(__name__)

EXPORT_JOB_TYPES: tuple[JobType, ...] = (JobType.export_series_zip, JobType.render_compilation)
DEFAULT_EXPORT_MAX_AGE_HOURS = 24.0
MAX_COMPILATION_EPISODES = 100
COMPILATION_TIMEOUT_SECONDS = 3600.0
COMPILATION_OUTPUT_FILE_NAME = "output.mp4"
ZIP_FILE_SUFFIX = ".zip"
# The last percent is reported by the job, once the result is saved.
MAX_RUNNING_PERCENT = 99

ProgressReporter = Callable[[int], Awaitable[None]]


# --- Loading ------------------------------------------------------------------------------


async def get_compilation(
    session: AsyncSession, compilation_id: uuid.UUID, *, for_update: bool = False
) -> tuple[Series, Compilation]:
    """The compilation and its series; `for_update` locks the series row."""
    series_id = await session.scalar(
        only_visible(
            select(Compilation.series_id).join(Series).where(Compilation.id == compilation_id),
            Series.owner_id,
        )
    )
    if series_id is None:
        raise NotFoundError("Compilation not found.", {"compilation_id": str(compilation_id)})
    series = await get_series(session, series_id, for_update=for_update)
    statement = (
        select(Compilation)
        .where(Compilation.id == compilation_id)
        .execution_options(populate_existing=True)
    )
    compilation = (await session.execute(statement)).scalar_one_or_none()
    if compilation is None:
        raise NotFoundError("Compilation not found.", {"compilation_id": str(compilation_id)})
    return series, compilation


async def list_compilations(session: AsyncSession, series_id: uuid.UUID) -> Sequence[Compilation]:
    """The series' compilations, oldest first."""
    await get_series(session, series_id)
    statement = (
        select(Compilation)
        .where(Compilation.series_id == series_id)
        .order_by(Compilation.created_at)
        .execution_options(populate_existing=True)
    )
    return (await session.scalars(statement)).all()


async def series_episodes(session: AsyncSession, series_id: uuid.UUID) -> list[Project]:
    """Every episode of the series, oldest first (its episode number is its place here)."""
    statement = (
        select(Project)
        .where(Project.series_id == series_id)
        .order_by(Project.created_at, Project.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(statement)).all())


async def compilations_with_episode(
    session: AsyncSession, project_id: uuid.UUID
) -> list[Compilation]:
    """The compilations an episode belongs to (the caller holds its series' lock)."""
    statement = (
        select(Compilation)
        .join(CompilationEpisode, CompilationEpisode.compilation_id == Compilation.id)
        .where(CompilationEpisode.project_id == project_id)
        .order_by(Compilation.created_at)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(statement)).unique().all())


def episode_numbers(episodes: Sequence[Project]) -> dict[uuid.UUID, int]:
    """Each episode's number in the series: its place among all episodes, oldest first
    (`episodes` as `series_episodes` returns them)."""
    return {episode.id: number for number, episode in enumerate(episodes, start=1)}


async def episode_numbers_of(
    session: AsyncSession, project_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """The numbers `episode_numbers(series_episodes(...))` gives these projects (the same
    order: creation, then id), counted in SQL without loading any episode; narration
    projects are left out."""
    if not project_ids:
        return {}
    ids = list(project_ids)
    their_series = select(Project.series_id).where(
        Project.id.in_(ids), Project.series_id.is_not(None)
    )
    numbered = (
        select(
            Project.id.label("id"),
            func.row_number()
            .over(partition_by=Project.series_id, order_by=(Project.created_at, Project.id))
            .label("number"),
        )
        .where(Project.series_id.in_(their_series))
        .subquery()
    )
    rows = await session.execute(
        select(numbered.c.id, numbered.c.number).where(numbered.c.id.in_(ids))
    )
    return {project_id: int(number) for project_id, number in rows}


def is_exportable(episode: Project) -> bool:
    """A completed episode whose approved current render has a file."""
    render = episode.current_render
    return (
        episode.stage is ProjectStage.completed
        and render is not None
        and render.status is ContentStatus.approved
        and render.file_path is not None
    )


# --- Compilations: create, edit, delete ---------------------------------------------------


def _check_episode_ids(
    episodes: Sequence[Project],
    project_ids: Sequence[uuid.UUID],
    *,
    kept_ids: frozenset[uuid.UUID] = frozenset(),
) -> None:
    """422 for an empty list, a repeated episode, or an episode of another series; 409 for
    a newly added episode that is not completed (episodes already in the compilation may
    stay while reopened)."""
    if not project_ids:
        raise InvalidInputError("A compilation needs at least one episode.", {})
    if len(set(project_ids)) != len(project_ids):
        raise InvalidInputError("Each episode can be in a compilation once.", {})
    if len(project_ids) > MAX_COMPILATION_EPISODES:
        raise InvalidInputError(
            f"A compilation has at most {MAX_COMPILATION_EPISODES} episodes.", {}
        )
    by_id = {episode.id: episode for episode in episodes}
    for project_id in project_ids:
        episode = by_id.get(project_id)
        if episode is None:
            raise InvalidInputError(
                "The episode does not belong to this series.", {"project_id": str(project_id)}
            )
        if project_id not in kept_ids and not is_exportable(episode):
            raise InvalidTransitionError(
                f"Episode '{episode.title}' is not completed; only completed episodes can be "
                "added to a compilation.",
                {"project_id": str(project_id)},
            )


async def create_compilation(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    title: str,
    project_ids: Sequence[uuid.UUID],
    has_title_cards: bool,
    title_card_seconds: int,
) -> Compilation:
    """A compilation of completed episodes of the series, in the given order."""
    series = await get_series(session, series_id, for_update=True)
    _check_episode_ids(await series_episodes(session, series.id), project_ids)
    compilation = Compilation(
        series_id=series.id,
        title=title,
        has_title_cards=has_title_cards,
        title_card_seconds=title_card_seconds,
        episode_links=[
            CompilationEpisode(project_id=project_id, position=position)
            for position, project_id in enumerate(project_ids)
        ],
        current_render=None,
    )
    session.add(compilation)
    await session.commit()
    return compilation


# A change of any of these changes the video: the current render goes to draft.
_VIDEO_FIELDS = frozenset({"project_ids", "has_title_cards", "title_card_seconds"})
UPDATABLE_FIELDS = _VIDEO_FIELDS | {"title"}


async def update_compilation(
    session: AsyncSession, compilation_id: uuid.UUID, changes: dict[str, Any]
) -> tuple[Compilation, list[Invalidation]]:
    """Edit the title, the episodes and their order, or the title cards.

    Anything but the title changes the video: the current render goes to draft (409 while
    it is generating). Added episodes must be completed.
    """
    unknown = set(changes) - UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"Not updatable: {sorted(unknown)}")
    series, compilation = await get_compilation(session, compilation_id, for_update=True)
    changed = {
        name: value
        for name, value in changes.items()
        if (compilation.project_ids if name == "project_ids" else getattr(compilation, name))
        != value
    }
    is_video_changed = bool(set(changed) & _VIDEO_FIELDS)
    if is_video_changed:
        check_compilation_can_change(compilation)
    if "project_ids" in changed:
        project_ids: list[uuid.UUID] = list(changed.pop("project_ids"))
        _check_episode_ids(
            await series_episodes(session, series.id),
            project_ids,
            kept_ids=frozenset(compilation.project_ids),
        )
        _set_episodes(compilation, project_ids)
    for name, value in changed.items():
        setattr(compilation, name, value)
    invalidations = (
        invalidate_compilation_render(compilation, InvalidationReason.compilation_edited)
        if is_video_changed
        else []
    )
    await session.commit()
    return compilation, invalidations


def _set_episodes(compilation: Compilation, project_ids: list[uuid.UUID]) -> None:
    """Keep the links of episodes that stay (only their position changes), drop the
    others, and add new ones: a removed and re-added row would break the unique
    (compilation, episode) constraint within one flush."""
    links = {link.project_id: link for link in compilation.episode_links}
    for project_id, link in links.items():
        if project_id not in project_ids:
            compilation.episode_links.remove(link)
    for position, project_id in enumerate(project_ids):
        kept = links.get(project_id)
        if kept is None:
            compilation.episode_links.append(
                CompilationEpisode(project_id=project_id, position=position)
            )
        else:
            kept.position = position
    compilation.episode_links.sort(key=lambda item: item.position)


async def delete_compilation(
    session: AsyncSession, compilation_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete the compilation and its render files; 409 while it is being rendered."""
    series, compilation = await get_compilation(session, compilation_id, for_update=True)
    check_compilation_can_change(compilation)
    await session.delete(compilation)
    await session.commit()
    await storage.remove_dir(compilation_dir_path(series.id, compilation_id))


async def invalidate_compilations_of(
    session: AsyncSession, project_id: uuid.UUID, *, check_only: bool = False
) -> list[Invalidation]:
    """An episode leaves `completed` (reopened) or is deleted: the current render of every
    compilation it is in goes to draft (`episode_changed`). 409 (and nothing changed)
    while one of them is being rendered. With `check_only`, only checks. The caller holds
    the series lock."""
    compilations = await compilations_with_episode(session, project_id)
    for compilation in compilations:
        check_compilation_can_change(compilation)
    if check_only:
        return []
    invalidations: list[Invalidation] = []
    for compilation in compilations:
        invalidations += invalidate_compilation_render(
            compilation, InvalidationReason.episode_changed
        )
    return invalidations


async def has_active_export_job(session: AsyncSession, series_id: uuid.UUID) -> bool:
    """Whether a ZIP export or a compilation render of the series is queued or running
    (they read the episodes' render files)."""
    statement = select(Job.id).where(
        Job.series_id == series_id,
        Job.job_type.in_(EXPORT_JOB_TYPES),
        Job.status.in_(ACTIVE_JOB_STATUSES),
    )
    return await session.scalar(statement.limit(1)) is not None


# --- Compilation render -------------------------------------------------------------------


@dataclass(frozen=True)
class CompilationEpisodeMedia:
    """One episode of a compilation render: its number in the series (by creation, as in
    the ZIP), title, and approved render."""

    number: int
    title: str
    render_id: uuid.UUID
    render_path: str
    duration_ms: int
    # M45: the render ends with its own end card, left out of the compilation.
    has_end_card: bool = False

    @property
    def joined_ms(self) -> int:
        """How much of the render the compilation plays."""
        return self.duration_ms - END_CARD_MS if self.has_end_card else self.duration_ms


@dataclass(frozen=True)
class CompilationInputs:
    """Everything a compilation render reads, gathered while the series is loaded."""

    series_id: uuid.UUID
    compilation_id: uuid.UUID
    language: str
    width_px: int
    height_px: int
    has_title_cards: bool
    title_card_seconds: int
    background_path: str | None
    episodes: tuple[CompilationEpisodeMedia, ...]
    # M45: one Zoetale end card at the end.
    has_end_card: bool = False

    @property
    def render_snapshot(self) -> list[str]:
        return [str(episode.render_id) for episode in self.episodes]

    @property
    def total_ms(self) -> int:
        cards_ms = self.title_card_seconds * 1000 if self.has_title_cards else 0
        end_card_ms = END_CARD_MS if self.has_end_card else 0
        return end_card_ms + sum(episode.joined_ms + cards_ms for episode in self.episodes)


async def _load_episodes(session: AsyncSession, project_ids: Sequence[uuid.UUID]) -> list[Project]:
    return [await get_project(session, project_id) for project_id in project_ids]


async def compilation_inputs(
    session: AsyncSession, series: Series, compilation: Compilation, *, has_end_card: bool = False
) -> CompilationInputs:
    """What a render of the compilation is made from. 409 for a compilation without
    episodes or with an episode that is not completed (with an approved render).
    `has_end_card`: the render version's (M45)."""
    if not compilation.episode_links:
        raise InvalidTransitionError(
            "The compilation has no episodes.", {"compilation_id": str(compilation.id)}
        )
    numbers = episode_numbers(await series_episodes(session, series.id))
    media: list[CompilationEpisodeMedia] = []
    for episode in await _load_episodes(session, compilation.project_ids):
        render = episode.current_render
        if not is_exportable(episode) or render is None or render.file_path is None:
            raise InvalidTransitionError(
                f"Episode '{episode.title}' is not completed; complete it (or remove it from "
                "the compilation) before rendering.",
                {"project_id": str(episode.id)},
            )
        media.append(
            CompilationEpisodeMedia(
                number=numbers[episode.id],
                title=episode.title,
                render_id=render.id,
                render_path=render.file_path,
                duration_ms=render.duration_ms or 0,
                has_end_card=render.has_end_card,
            )
        )
    width_px, height_px = VIDEO_SIZES_PX[series.video_resolution.value][
        "9:16" if series.aspect_ratio == "9:16" else "16:9"
    ]
    return CompilationInputs(
        series_id=series.id,
        compilation_id=compilation.id,
        language=series.language,
        width_px=width_px,
        height_px=height_px,
        has_title_cards=compilation.has_title_cards,
        title_card_seconds=compilation.title_card_seconds,
        background_path=series.style_images[0].file_path if series.style_images else None,
        episodes=tuple(media),
        has_end_card=has_end_card,
    )


async def queue_compilation_render(session: AsyncSession, compilation_id: uuid.UUID) -> Job:
    """Queue a `render_compilation` job with a new `generating` render version; commits.
    409 unless every episode is completed, or while a render is generating."""
    series, compilation = await get_compilation(session, compilation_id, for_update=True)
    inputs = await compilation_inputs(session, series, compilation)
    render = await start_new_version(
        session,
        compilation,
        compilation,
        CompilationRenderAsset(
            render_snapshot=inputs.render_snapshot,
            # M45: decided now, kept on the version.
            has_end_card=await owner_has_end_card(session, series.owner_id),
        ),
    )
    job = create_job(
        session,
        series,
        JobType.render_compilation,
        target_id=render.id,
        payload={"compilation_id": str(compilation.id), "version": render.version},
    )
    await session.commit()
    return job


async def load_waiting_render(
    session: AsyncSession, job: Job, *, for_update: bool = False
) -> tuple[Series, Compilation, CompilationRenderAsset] | None:
    """The compilation and the job's render version, or None if it no longer waits for the
    job (finished, replaced, or gone)."""
    if job.target_id is None:
        return None
    compilation_id = await session.scalar(
        select(CompilationRenderAsset.compilation_id).where(
            CompilationRenderAsset.id == job.target_id
        )
    )
    if compilation_id is None:
        return None
    series, compilation = await get_compilation(session, compilation_id, for_update=for_update)
    render = compilation.current_render
    if (
        render is None
        or render.id != job.target_id
        or render.status is not ContentStatus.generating
    ):
        return None
    return series, compilation, render


async def produce_compilation(
    inputs: CompilationInputs,
    *,
    storage: LocalStorage,
    on_progress: ProgressReporter | None = None,
    loudness: LoudnessTargets | None = None,
) -> Path:
    """Render the compilation into its `tmp/` and return the MP4 path; its final mix is
    normalized to `loudness` (two passes, as the episode render). Touches no database
    state; call `cleanup_compilation` afterwards, whatever happens."""
    targets = loudness or LoudnessTargets()
    tmp_dir = await storage.reset_workspace(_compilation_workspace(inputs.compilation_id))
    with log_context(series_id=str(inputs.series_id)):
        parts: list[MediaInput] = []
        # M45: an episode render's own end card is cut off (None: played whole).
        part_end_ms: list[int | None] = []
        for episode in inputs.episodes:
            if inputs.has_title_cards:
                parts.append(await _title_card(inputs, episode, storage, tmp_dir))
                part_end_ms.append(None)
            parts.append(storage.media_input(episode.render_path))
            part_end_ms.append(episode.joined_ms if episode.has_end_card else None)
        end_card_at_ms: int | None = None
        if inputs.has_end_card:
            end_card_at_ms = inputs.total_ms - END_CARD_MS
            parts.append(
                await make_end_card(
                    output_path=tmp_dir / END_CARD_FILE_NAME,
                    width_px=inputs.width_px,
                    height_px=inputs.height_px,
                )
            )
            part_end_ms.append(None)

        total_ms = max(1, inputs.total_ms)

        async def on_join_progress(update: FfmpegProgress) -> None:
            if on_progress is not None and update.out_time_ms is not None:
                percent = int(100 * update.out_time_ms / total_ms)
                await on_progress(min(MAX_RUNNING_PERCENT, max(0, percent)))

        measured = await measure_loudness(
            build_compilation_loudness_arguments(
                part_paths=parts, measure_filter=measure_filter(targets), part_end_ms=part_end_ms
            ),
            timeout_seconds=COMPILATION_TIMEOUT_SECONDS,
        )
        output_path = tmp_dir / COMPILATION_OUTPUT_FILE_NAME
        await run_ffmpeg_with_progress(
            build_compilation_arguments(
                part_paths=parts,
                output_path=output_path,
                width_px=inputs.width_px,
                height_px=inputs.height_px,
                audio_filter=normalize_filter(targets, measured),
                part_end_ms=part_end_ms,
                fade_out_end_ms=end_card_at_ms,
            ),
            timeout_seconds=COMPILATION_TIMEOUT_SECONDS,
            on_progress=on_join_progress,
        )
        return output_path


async def _title_card(
    inputs: CompilationInputs,
    episode: CompilationEpisodeMedia,
    storage: LocalStorage,
    tmp_dir: Path,
) -> Path:
    """The card before an episode: "{Episode word} {n}: {title}" in the series language."""
    return await draw_title_card(
        lines=title_card_lines(inputs.language, episode.number, episode.title),
        card_dir=tmp_dir / f"card-{episode.number:03d}",
        width_px=inputs.width_px,
        height_px=inputs.height_px,
        duration_seconds=inputs.title_card_seconds,
        # A still looped by the image2 demuxer: fetched (`storage/media_access.py`).
        background_path=(
            await storage.fetch_to_tmp(inputs.background_path, tmp_dir)
            if inputs.background_path is not None
            else None
        ),
    )


async def save_compilation_render(
    series: Series,
    compilation: Compilation,
    render: CompilationRenderAsset,
    inputs: CompilationInputs,
    output: Path,
    storage: LocalStorage,
) -> None:
    """Publish the MP4 (removing a crashed attempt's leftover), measure it, record the
    episode renders used, and move to `pending_approval`."""
    relative_path = compilation_render_path(series.id, compilation.id, render.version)
    if render.file_path is None:
        await storage.remove_orphan_file(relative_path)
    duration_ms = await probe_duration_ms(output)
    await storage.move_into_place(output, relative_path)
    render.file_path = relative_path
    render.duration_ms = duration_ms
    render.render_snapshot = inputs.render_snapshot
    set_asset_status(compilation, render, ContentStatus.pending_approval)


async def cleanup_compilation(
    series_id: uuid.UUID, compilation_id: uuid.UUID, storage: LocalStorage
) -> None:
    await storage.remove_workspace(_compilation_workspace(compilation_id))


def _compilation_workspace(compilation_id: uuid.UUID) -> str:
    """M49: the work dir, `tmp/jobs/{job_id}/` (outside a job: `compilation-{id}`)."""
    return current_job_id() or f"compilation-{compilation_id}"


async def approve_compilation_render(
    session: AsyncSession, compilation_id: uuid.UUID
) -> Compilation:
    """Approve the current compilation render (409 unless it is waiting for review)."""
    _, compilation = await get_compilation(session, compilation_id, for_update=True)
    render = compilation.current_render
    if render is None:
        raise NotFoundError(
            "The compilation has no render.", {"compilation_id": str(compilation.id)}
        )
    set_asset_status(compilation, render, ContentStatus.approved)
    await session.commit()
    return compilation


# --- Series ZIP ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ZipEntry:
    """One completed episode in the ZIP: `{NN} - {title}` with its render and subtitles
    (the render's SRT file, or SRT text rebuilt for an older render)."""

    stem: str
    video_path: str
    subtitle_path: str | None
    subtitle_text: str | None


def zip_entry_stem(number: int, title: str, *, width: int = 2) -> str:
    """`{NN} - {title}` with the title made safe (`safe_file_stem`), e.g. `03 - Quzu`."""
    return f"{number:0{width}d} - {safe_file_stem(title, fallback='episode')}"


def zip_file_name(series_title: str) -> str:
    return f"{safe_file_stem(series_title, fallback='series')}-episodes{ZIP_FILE_SUFFIX}"


async def queue_series_zip(session: AsyncSession, series_id: uuid.UUID) -> Job:
    """Queue an `export_series_zip` job; commits. 409 when no episode is completed or
    while another export of the series is queued or running."""
    series = await get_series(session, series_id, for_update=True)
    if not any(is_exportable(episode) for episode in await series_episodes(session, series.id)):
        raise InvalidTransitionError(
            "The series has no completed episode to export.", {"series_id": str(series.id)}
        )
    statement = select(Job.id).where(
        Job.series_id == series.id,
        Job.job_type == JobType.export_series_zip,
        Job.status.in_(ACTIVE_JOB_STATUSES),
    )
    if await session.scalar(statement.limit(1)) is not None:
        raise InvalidTransitionError(
            "A ZIP of this series is already being made.", {"series_id": str(series.id)}
        )
    job = create_job(session, series, JobType.export_series_zip)
    await session.commit()
    return job


async def zip_entries(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    storage: LocalStorage,
    gaps: DialogueGaps | None = None,
) -> tuple[Series, list[ZipEntry]]:
    """Every completed episode's approved render, in creation order, numbered by its place
    among all the series' episodes. 409 when none is completed."""
    series = await get_series(session, series_id)
    episodes = await series_episodes(session, series.id)
    width = max(2, len(str(len(episodes))))
    numbers = episode_numbers(episodes)
    entries: list[ZipEntry] = []
    for listed in episodes:
        if not is_exportable(listed):
            continue
        episode = await get_project(session, listed.id)
        render = episode.current_render
        if render is None or render.file_path is None:
            continue
        subtitle_text: str | None = None
        if render.subtitle_path is None:
            try:
                subtitle_text = await build_render_subtitles(episode, storage, gaps=gaps)
            except AppError as error:
                logger.warning("Could not rebuild the subtitles of %s: %s", episode.id, error)
        entries.append(
            ZipEntry(
                stem=zip_entry_stem(numbers[episode.id], episode.title, width=width),
                video_path=render.file_path,
                subtitle_path=render.subtitle_path,
                subtitle_text=subtitle_text,
            )
        )
    if not entries:
        raise InvalidTransitionError(
            "The series has no completed episode to export.", {"series_id": str(series.id)}
        )
    return series, entries


async def write_series_zip(
    series_id: uuid.UUID,
    job_id: uuid.UUID,
    entries: Sequence[ZipEntry],
    *,
    storage: LocalStorage,
    on_progress: ProgressReporter | None = None,
) -> int:
    """Write the ZIP (stored, not compressed: MP4 is already compressed) in the job's work
    dir, publish it at `export_zip_path`, and delete the series' older ZIPs. Returns its
    size in bytes. M49: every render is streamed from storage into the ZIP, never copied
    first."""
    relative_path = export_zip_path(series_id, job_id)
    # A rerun after a crash: nothing references the file yet.
    await storage.remove_orphan_file(relative_path)
    async with storage.workspace(str(job_id)) as work:
        temporary = work / f"{job_id}{ZIP_FILE_SUFFIX}"
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED) as archive:
            for index, entry in enumerate(entries):
                await storage.write_into_zip(archive, entry.video_path, f"{entry.stem}.mp4")
                if entry.subtitle_path is not None:
                    await storage.write_into_zip(archive, entry.subtitle_path, f"{entry.stem}.srt")
                elif entry.subtitle_text:
                    await asyncio.to_thread(
                        archive.writestr, f"{entry.stem}.srt", entry.subtitle_text
                    )
                if on_progress is not None:
                    await on_progress(min(MAX_RUNNING_PERCENT, 100 * (index + 1) // len(entries)))
        size = (await asyncio.to_thread(temporary.stat)).st_size
        await storage.move_into_place(temporary, relative_path)
    await _delete_other_zips(storage, series_id, keep=PurePosixPath(relative_path).name)
    return size


async def _delete_other_zips(storage: LocalStorage, series_id: uuid.UUID, *, keep: str) -> None:
    for path in await storage.list_dir_files(exports_dir_path(series_id)):
        name = PurePosixPath(path).name
        if name.endswith(ZIP_FILE_SUFFIX) and name != keep:
            await storage.remove_file(path)


@dataclass(frozen=True)
class ExportFile:
    # M49: the stored relative path (served by `LocalStorage.file_response`).
    relative_path: str
    download_name: str


async def get_export_file(
    session: AsyncSession, series_id: uuid.UUID, job_id: uuid.UUID, *, storage: LocalStorage
) -> ExportFile:
    """The ZIP of a succeeded export job of the series; 404 for another job, one that has
    not succeeded, or a ZIP deleted since (a newer export, or older than the limit)."""
    series = await get_series(session, series_id)
    job = await session.get(Job, job_id)
    if (
        job is None
        or job.series_id != series.id
        or job.job_type is not JobType.export_series_zip
        or job.status is not JobStatus.succeeded
    ):
        raise NotFoundError("Export not found.", {"job_id": str(job_id)})
    relative_path = export_zip_path(series.id, job.id)
    if not await storage.exists(relative_path):
        raise NotFoundError(
            "The ZIP is no longer available; export again.", {"job_id": str(job_id)}
        )
    return ExportFile(relative_path=relative_path, download_name=zip_file_name(series.title))


async def delete_expired_remote_exports(
    session: AsyncSession,
    storage: LocalStorage,
    *,
    max_age_hours: float,
    now: datetime | None = None,
) -> int:
    """M49, media in R2: delete the series ZIPs older than `max_age_hours` (by the object's
    time). Only the series that made a ZIP in the last `max_age_hours` + 7 days are looked
    at (a ZIP folder is tiny; listing every series' files would not be). Returns how many
    were deleted."""
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(hours=max_age_hours)
    series_ids = await session.scalars(
        select(Job.series_id)
        .where(
            Job.job_type == JobType.export_series_zip,
            Job.series_id.is_not(None),
            Job.created_at >= cutoff - timedelta(days=7),
        )
        .distinct()
    )
    deleted = 0
    for series_id in series_ids:
        if series_id is None:
            continue
        for path, modified in await storage.list_dir_modified(exports_dir_path(series_id)):
            if path.endswith(ZIP_FILE_SUFFIX) and modified is not None and modified < cutoff:
                await storage.remove_file(path)
                deleted += 1
    return deleted


def delete_expired_exports(
    storage: LocalStorage, *, max_age_hours: float, now: float | None = None
) -> int:
    """Delete series ZIPs older than `max_age_hours` (by modification time); blocking, run
    it in a thread. Returns how many were deleted."""
    cutoff = (time.time() if now is None else now) - max_age_hours * 3600
    deleted = 0
    for path in storage.root.glob(f"series/*/exports/*{ZIP_FILE_SUFFIX}"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                deleted += 1
        except FileNotFoundError:
            continue
    return deleted
