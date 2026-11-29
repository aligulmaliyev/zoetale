"""Re-measure every stored speech file and repair its stored length (fix/mp3-duration).

Until the fix, Gemini TTS MP3s were written without their length header and `duration_ms`
was ffprobe's guess, seconds off for speech; the render cut the speech to it. This script
decodes every scene audio and line audio file (media files are only read, never rewritten)
and, in projects and episodes in progress, stores the measured length where it is more than
20 ms off, sends clips that no longer cover their scene's speech (and lip-sync clips whose
speech changed by more than 100 ms) and the render to draft through the state machine.
Completed projects and episodes are frozen: reported only. The rules:
app/services/audio_duration_repair.py.

Dry run by default: every change is made in a transaction that is rolled back, so the table
shows exactly what --apply would do. Run from be/:
  uv run python -m scripts.repair_audio_durations
  uv run python -m scripts.repair_audio_durations --apply
Voice samples (prebuilt voices, suggestions, Voice Design) store no length: nothing to repair.
"""

import argparse
import asyncio
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models.asset import AudioAsset, LineAudioAsset
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.session import get_engine, get_sessionmaker
from app.errors import AppError
from app.media.probe import probe_duration_ms
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.audio_duration_repair import (
    ProjectRepairPlan,
    SkipReason,
    SpeechKind,
    SpeechMeasurement,
    apply_project_repair,
    plan_project_repair,
)
from app.services.project_loading import get_project
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.state_machine import Invalidation
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage
from app.storage.r2 import create_storage

MEASURE_CONCURRENCY = 4


@dataclass(frozen=True)
class StoredSpeech:
    kind: SpeechKind
    asset_id: uuid.UUID
    project_id: uuid.UUID
    scene_id: uuid.UUID
    line_position: int | None
    version: int
    file_path: str


@dataclass
class Totals:
    measured: int = 0
    missing: int = 0
    unchanged: int = 0


async def _stored_speech(session: AsyncSession) -> list[StoredSpeech]:
    audio = await session.execute(
        select(AudioAsset.id, Scene.project_id, Scene.id, AudioAsset.version, AudioAsset.file_path)
        .join(Scene, Scene.id == AudioAsset.scene_id)
        .where(AudioAsset.file_path.is_not(None))
    )
    lines = await session.execute(
        select(
            LineAudioAsset.id,
            Scene.project_id,
            Scene.id,
            DialogueLine.position,
            LineAudioAsset.version,
            LineAudioAsset.file_path,
        )
        .join(DialogueLine, DialogueLine.id == LineAudioAsset.line_id)
        .join(Scene, Scene.id == DialogueLine.scene_id)
        .where(LineAudioAsset.file_path.is_not(None))
    )
    return [
        StoredSpeech(SpeechKind.audio, asset_id, project_id, scene_id, None, version, path)
        for asset_id, project_id, scene_id, version, path in audio.all()
        if path is not None
    ] + [
        StoredSpeech(SpeechKind.line_audio, asset_id, project_id, scene_id, line, version, path)
        for asset_id, project_id, scene_id, line, version, path in lines.all()
        if path is not None
    ]


async def _measure(
    items: list[StoredSpeech], storage: LocalStorage, totals: Totals
) -> dict[uuid.UUID, int]:
    """Each file's length, decoded (no lock is held meanwhile); missing files are counted."""
    semaphore = asyncio.Semaphore(MEASURE_CONCURRENCY)
    measured: dict[uuid.UUID, int] = {}

    async def measure(item: StoredSpeech) -> None:
        if not await storage.exists(item.file_path):
            totals.missing += 1
            print(f"missing file: {item.kind} {item.asset_id} ({item.file_path})")
            return
        async with semaphore:
            measured[item.asset_id] = await probe_duration_ms(storage.media_input(item.file_path))

    await asyncio.gather(*(measure(item) for item in items))
    totals.measured = len(measured)
    return measured


def _project_label(project: Project) -> str:
    title = project.title if len(project.title) <= 24 else project.title[:23] + "…"
    return f"{title} ({str(project.id)[:8]})"


def _what_went_to_draft(project: Project, invalidations: list[Invalidation]) -> dict[str, str]:
    """Per scene id (and "project"): the items sent to draft, as text."""
    clips = {
        str(scene.current_clip.id): (str(scene.id), scene.current_clip.version)
        for scene in project.scenes
        if scene.current_clip is not None
    }
    result: dict[str, str] = {}
    project_items: list[str] = []
    for invalidation in invalidations:
        if invalidation.item_type == "clip" and invalidation.item_id in clips:
            scene_id, version = clips[invalidation.item_id]
            result[scene_id] = f"clip v{version}"
        elif invalidation.item_type == "render" and project.current_render is not None:
            project_items.append(f"render v{project.current_render.version}")
        elif invalidation.item_type == "project_stage":
            project_items.append(f"stage → {project.stage.value}")
    if project_items:
        result["project"] = ", ".join(project_items)
    return result


def _rows(
    project: Project,
    plan: ProjectRepairPlan,
    items: dict[uuid.UUID, StoredSpeech],
    stored_ms: dict[uuid.UUID, int | None],
    invalidations: list[Invalidation],
) -> list[tuple[str, ...]]:
    positions = {scene.id: scene.position + 1 for scene in project.scenes}
    drafts = _what_went_to_draft(project, invalidations)
    rows: list[tuple[str, ...]] = []
    for fix in sorted(
        plan.fixes,
        key=lambda fix: (
            positions.get(fix.measurement.scene_id, 0),
            items[fix.asset_id].line_position or 0,
            fix.measurement.version,
        ),
    ):
        item = items[fix.asset_id]
        name = (
            f"audio v{item.version}"
            if item.line_position is None
            else f"line {item.line_position + 1} v{item.version}"
        )
        notes: list[str] = []
        if plan.skipped is SkipReason.completed:
            notes.append("completed: report only")
        elif plan.skipped is SkipReason.busy:
            notes.append("busy: skipped, run again")
        elif fix.is_current:
            notes += [
                text for key in (str(item.scene_id), "project") if (text := drafts.pop(key, None))
            ]
        else:
            notes.append("old version")
        rows.append(
            (
                _project_label(project),
                str(positions.get(item.scene_id, "?")),
                name + (" *" if fix.is_current else ""),
                str(stored_ms[fix.asset_id]),
                str(fix.measurement.measured_ms),
                "; ".join(notes) or "-",
            )
        )
    return rows


def _print_table(rows: list[tuple[str, ...]]) -> None:
    header = ("project", "scene", "item (* current)", "old ms", "new ms", "to draft")
    widths = [max(len(row[index]) for row in [header, *rows]) for index in range(len(header))]
    numeric = {1, 3, 4}
    for row in [header, *rows]:
        cells = [
            cell.rjust(width) if index in numeric else cell.ljust(width)
            for index, (cell, width) in enumerate(zip(row, widths, strict=True))
        ]
        print("  ".join(cells).rstrip())


async def repair(*, apply: bool) -> int:
    settings = get_settings()
    storage = create_storage(settings)
    context = ClipContext(
        video_providers=VideoProviders.from_settings(settings),
        estimator=CostEstimator.free(),
        animation=AnimationSettings.from_settings(settings),
        gaps=DialogueGaps(
            same_speaker_ms=settings.dialogue_line_gap_ms,
            speaker_change_ms=settings.dialogue_speaker_change_gap_ms,
        ),
    )
    sessionmaker = get_sessionmaker()
    totals = Totals()
    async with sessionmaker() as session:
        stored = await _stored_speech(session)
        project_order = list(await session.scalars(select(Project.id).order_by(Project.created_at)))
    measured = await _measure(stored, storage, totals)
    by_project: dict[uuid.UUID, list[StoredSpeech]] = defaultdict(list)
    for item in stored:
        if item.asset_id in measured:
            by_project[item.project_id].append(item)

    rows: list[tuple[str, ...]] = []
    for project_id in project_order:
        items = {item.asset_id: item for item in by_project.get(project_id, [])}
        if not items:
            continue
        async with sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            ids = list(items)
            assets: dict[uuid.UUID, AudioAsset | LineAudioAsset] = {
                asset.id: asset
                for asset in await session.scalars(select(AudioAsset).where(AudioAsset.id.in_(ids)))
            }
            assets |= {
                asset.id: asset
                for asset in await session.scalars(
                    select(LineAudioAsset).where(LineAudioAsset.id.in_(ids))
                )
            }
            stored_ms = {asset_id: asset.duration_ms for asset_id, asset in assets.items()}
            measurements = [
                SpeechMeasurement(
                    item.kind,
                    item.asset_id,
                    item.scene_id,
                    item.version,
                    stored_ms[item.asset_id],
                    measured[item.asset_id],
                )
                for item in items.values()
                if item.asset_id in assets
            ]
            plan = plan_project_repair(project, measurements, context)
            invalidations = apply_project_repair(project, plan, assets)
            rows += _rows(project, plan, items, stored_ms, invalidations)
            totals.unchanged += len(measurements) - len(plan.fixes)
            if apply:
                await session.commit()
            else:
                await session.rollback()

    print(
        f"{'APPLIED' if apply else 'DRY RUN (nothing written)'}: {totals.measured} files "
        f"measured, {totals.unchanged} within 20 ms, {len(rows)} off, {totals.missing} missing."
    )
    if rows:
        _print_table(rows)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    arguments = parser.parse_args()

    async def run() -> int:
        try:
            return await repair(apply=arguments.apply)
        except AppError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        finally:
            await get_engine().dispose()

    sys.exit(asyncio.run(run()))


if __name__ == "__main__":
    main()
