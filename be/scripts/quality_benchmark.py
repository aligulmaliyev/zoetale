"""M33 quality benchmark: five fixed scenarios run to approved clips, then one table.

Each scenario is a new narration project (or, for the dialogue scenario, a new series with
two ready characters and an episode) with quality mode on. Every stage is queued as the
routes queue it and auto-approved; the jobs (the checks, automatic fixes, and redos they
queue included) are run here by the job runner's own code, so the result is what the
studio would make. The table counts, per scenario and stage, the issues the checks found by
code and severity, the automatic fixes and redos, the extra versions, and the cost (the
estimates reserved and what the ledger recorded).

Without --real every provider is a free placeholder whatever the configuration says (no
RunPod, ElevenLabs, or Gemini call can happen). With --real the configured providers are
used and the run is PAID: Gemini text, images, and speech with the owner's key, Wan clips on
RunPod. Run from be/ against a database at head:
  uv run python -m scripts.quality_benchmark                 # free, placeholders
  uv run python -m scripts.quality_benchmark --real --output plans/milestones/M33/M33-benchmark.md
  uv run python -m scripts.quality_benchmark --only nature --candidates 2
The jobs are claimed from the shared queue: run it while no server runs on the same
database, or the server's runner shares the work (both finish it).
"""

import argparse
import asyncio
import sys
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import SecretStr
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.db.enums import (
    TURNAROUND_VIEWS,
    CharacterView,
    JobStatus,
    QualityMode,
    TtsProviderName,
)
from app.db.models.asset import AudioAsset, ImageAsset, LineAudioAsset, VideoClipAsset
from app.db.models.dialogue_line import DialogueLine
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.scene import Scene
from app.db.session import build_engine, build_sessionmaker
from app.errors import AppError
from app.logging_config import configure_logging
from app.services import (
    animation_service,
    character_service,
    episode_service,
    project_service,
    script_service,
    series_service,
    storyboard_service,
    voiceover_service,
)
from app.services.animation_service import AnimationSettings, ClipContext
from app.services.project_loading import get_project, get_series_scope
from app.services.render_service import DialogueGaps
from app.services.spending import CostEstimator
from app.services.state_machine import advance_stage
from app.services.video_providers import VideoProviders
from app.services.voice_service import TtsProviders
from app.workers.handlers import JobContext
from app.workers.runner import JobRunner
from scripts.run_pipeline import SERIES_CHARACTERS, PipelineError, _owner_id


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    topic: str
    style: str
    narration_style: str
    language: str = "en-US"
    aspect_ratio: str = "16:9"
    duration_seconds: int = 30
    # A series episode with `SERIES_CHARACTERS` in its cast (else a narration project).
    is_episode: bool = False
    world: str = ""
    tone: str = ""
    audience: str = ""


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        key="nature",
        title="Bulaq",
        topic="Bulaq: a mountain spring in the Caucasus, from snowmelt to the village fountain",
        style="photorealistic nature documentary, natural light, shallow depth of field",
        narration_style="calm, warm documentary narrator",
        language="az-AZ",
    ),
    Scenario(
        key="dialogue",
        title="The kite in the tree",
        topic="Mira and Bolt find a lost kite stuck in a tall tree and argue about how to "
        "get it down, until they work together",
        style="3D animated film, soft light, rich colours",
        narration_style="warm storyteller",
        is_episode=True,
        world="A small seaside town with a windy hill and an old oak tree",
        tone="warm, funny",
        audience="children 6-10",
    ),
    Scenario(
        key="action",
        title="Storm ridge",
        topic="A mountain bike rider races down a rocky ridge trail ahead of a storm",
        style="cinematic action photography, motion blur, dramatic light",
        narration_style="tense, energetic",
        duration_seconds=25,
    ),
    Scenario(
        key="product_ad",
        title="All-day thermos",
        topic="An ad for a steel thermos that keeps tea hot for 24 hours",
        style="clean studio product photography, soft shadows, white and warm wood",
        narration_style="confident, friendly announcer",
        aspect_ratio="9:16",
        duration_seconds=20,
    ),
    Scenario(
        key="children",
        title="The moon's shapes",
        topic="Why the moon changes shape, told for small children",
        style="soft watercolour picture-book illustration",
        narration_style="gentle bedtime storyteller",
    ),
)


@dataclass
class Result:
    """What one scenario made and found."""

    scenario: Scenario
    project_id: uuid.UUID | None = None
    series_id: uuid.UUID | None = None
    scenes: int = 0
    reached: str = "-"
    error: str | None = None
    # (stage, code, severity) -> count
    issues: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    image_fixes: int = 0
    image_fixes_skipped: int = 0
    audio_redos: int = 0
    audio_redos_skipped: int = 0
    candidates: int = 0
    extra_versions: int = 0
    estimated_usd: Decimal = Decimal(0)
    recorded_usd: Decimal = Decimal(0)
    unpriced_calls: int = 0


def placeholder_settings(settings: Settings) -> Settings:
    """Every provider a free placeholder and every paid key and endpoint empty, so nothing
    paid can be called whatever the configuration says."""
    return settings.model_copy(
        update={
            "text_provider": "placeholder",
            "image_provider": "placeholder",
            "tts_provider": "placeholder",
            "video_provider": "placeholder",
            "music_provider": "placeholder",
            "elevenlabs_engine": "off",
            "ambience_provider": "off",
            "gemini_api_key": SecretStr(""),
            "elevenlabs_api_key": SecretStr(""),
            "runpod_api_key": SecretStr(""),
            "runpod_endpoint_wan_i2v": "",
            "runpod_endpoint_talking_head": "",
            "runpod_endpoint_foley": "",
            "object_storage_endpoint": "",
            "video_poll_interval_seconds": 0.5,
        }
    )


class Bench:
    """The database, the runner, and the estimates one benchmark run shares."""

    def __init__(
        self,
        settings: Settings,
        sessionmaker: async_sessionmaker[AsyncSession],
        owner_id: uuid.UUID,
    ) -> None:
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.owner_id = owner_id
        self.estimator = CostEstimator.from_settings(settings)
        self.tts_providers = TtsProviders.from_settings(settings, settings.gemini_api_key)
        self.clip_context = ClipContext(
            video_providers=VideoProviders.from_settings(settings),
            estimator=self.estimator,
            animation=AnimationSettings.from_settings(settings),
            gaps=DialogueGaps(
                same_speaker_ms=settings.dialogue_line_gap_ms,
                speaker_change_ms=settings.dialogue_speaker_change_gap_ms,
            ),
        )
        self.runner = JobRunner(
            sessionmaker,
            JobContext.from_settings(settings),
            concurrency=settings.job_concurrency,
            poll_interval_seconds=settings.job_poll_interval_seconds,
            max_attempts=settings.job_max_attempts,
        )

    async def drain(self) -> None:
        """Run queued jobs (and every job they queue) until none of the owner's is active.
        Never recovers or touches running jobs of anyone else."""

        async def worker() -> None:
            while True:
                if await self.runner.run_next() is not None:
                    continue
                async with self.sessionmaker() as session:
                    active = await session.scalar(
                        select(func.count())
                        .select_from(Job)
                        .where(
                            Job.owner_id == self.owner_id,
                            Job.status.in_([JobStatus.queued, JobStatus.running]),
                        )
                    )
                if not active:
                    return
                await asyncio.sleep(0.5)

        await asyncio.gather(*(worker() for _ in range(self.settings.job_concurrency)))

    async def advance(self, project_id: uuid.UUID) -> None:
        async with self.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            advance_stage(project)
            await session.commit()


async def run_scenario(
    bench: Bench, scenario: Scenario, quality: QualityMode, candidates: int
) -> Result:
    result = Result(scenario)
    stage = "setup"
    try:
        project_id = await _create(bench, scenario, quality, candidates, result)
        result.project_id = project_id

        stage = "script"
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            await script_service.queue_script_generation(
                session, project, estimator=bench.estimator
            )
        await bench.drain()
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            script_service.approve_all_scripts(project)
            advance_stage(project)
            result.scenes = len(project.scenes)
            await session.commit()
        result.reached = stage

        stage = "images"
        await _images(bench, project_id, is_episode=scenario.is_episode)
        await bench.advance(project_id)
        result.reached = stage

        stage = "speech"
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            await voiceover_service.queue_audio(
                session, project, tts_providers=bench.tts_providers, estimator=bench.estimator
            )
        await bench.drain()
        async with bench.sessionmaker() as session:
            await voiceover_service.approve_pending_audio(
                session, project_id, clip_context=bench.clip_context
            )
        await bench.advance(project_id)
        result.reached = stage

        stage = "clips"
        await _clips(bench, project_id)
        await bench.advance(project_id)
        result.reached = stage
    except (AppError, PipelineError) as error:
        result.error = f"{stage}: {error}"
    await _measure(bench, result)
    return result


async def _create(
    bench: Bench, scenario: Scenario, quality: QualityMode, candidates: int, result: Result
) -> uuid.UUID:
    settings = bench.settings
    voice = settings.gemini_default_narrator_voice
    async with bench.sessionmaker() as session:
        if not scenario.is_episode:
            project = await project_service.create_project(
                session,
                title=scenario.title,
                topic=scenario.topic,
                language=scenario.language,
                voice_name=voice,
                tts_provider=TtsProviderName.gemini,
                narration_style=scenario.narration_style,
                aspect_ratio=scenario.aspect_ratio,
                target_duration_seconds=scenario.duration_seconds,
                style_prompt=scenario.style,
                tts_providers=bench.tts_providers,
                video_resolution=settings.default_video_resolution,
                quality_mode=quality,
                image_candidates=candidates,
                owner_id=bench.owner_id,
            )
            return project.id
        series = await series_service.create_series(
            session,
            owner_id=bench.owner_id,
            title=f"{scenario.title} (benchmark)",
            world_description=scenario.world,
            tone=scenario.tone,
            target_audience=scenario.audience,
            language=scenario.language,
            aspect_ratio=scenario.aspect_ratio,
            style_prompt=scenario.style,
            tts_provider=TtsProviderName.gemini,
            voice_name=voice,
            narration_style=scenario.narration_style,
            target_episode_duration_seconds=scenario.duration_seconds,
            is_subtitles_enabled=False,
            tts_providers=bench.tts_providers,
            video_resolution=settings.default_video_resolution,
            quality_mode=quality,
            image_candidates=candidates,
        )
        await session.commit()
        series_id = series.id
    result.series_id = series_id
    character_ids = [await _ready_character(bench, series_id, *item) for item in SERIES_CHARACTERS]
    async with bench.sessionmaker() as session:
        episode = await episode_service.create_episode(
            session,
            series_id,
            title=scenario.title,
            topic=scenario.topic,
            character_ids=character_ids,
            target_duration_seconds=None,
            is_subtitles_enabled=None,
            tts_providers=bench.tts_providers,
        )
        await session.commit()
        return episode.id


async def _ready_character(
    bench: Bench, series_id: uuid.UUID, name: str, personality: str, look: str
) -> uuid.UUID:
    """A character with its main design and turnaround made by the queue and approved."""
    async with bench.sessionmaker() as session:
        _, character = await character_service.add_character(
            session,
            series_id,
            name=name,
            personality=personality,
            visual_description=look,
            voice_name=None,
            voice_style="",
            tts_providers=bench.tts_providers,
        )
        await session.commit()
        character_id = character.id
    for views in ([CharacterView.main], list(TURNAROUND_VIEWS)):
        async with bench.sessionmaker() as session:
            scope = await get_series_scope(session, series_id, for_update=True)
            character = next(item for item in scope.series.characters if item.id == character_id)
            if views == [CharacterView.main]:
                await character_service.queue_design(
                    session, scope, character, CharacterView.main, estimator=bench.estimator
                )
            else:
                await character_service.queue_turnaround(
                    session, scope, character, estimator=bench.estimator
                )
        await bench.drain()
        for view in views:
            async with bench.sessionmaker() as session:
                await character_service.approve_design(session, character_id, view)
    print(f"  {name}: main design and turnaround approved")
    return character_id


async def _images(bench: Bench, project_id: uuid.UUID, *, is_episode: bool) -> None:
    """Narration: scene 1 first, approved, then the rest with it as reference (the UI's two
    steps); an episode queues every scene at once."""
    async with bench.sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        queued = await storyboard_service.queue_images(
            session,
            project,
            max_character_references=bench.settings.image_max_character_references,
            estimator=bench.estimator,
        )
    await bench.drain()
    if queued.is_awaiting_reference and not is_episode:
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id)
            first = project.scenes[0].id
        async with bench.sessionmaker() as session:
            await storyboard_service.approve_scene_image(session, first, estimator=bench.estimator)
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            await storyboard_service.queue_images(session, project, estimator=bench.estimator)
        await bench.drain()
    async with bench.sessionmaker() as session:
        await storyboard_service.approve_pending_images(
            session, project_id, estimator=bench.estimator
        )
    await bench.drain()


async def _clips(bench: Bench, project_id: uuid.UUID) -> None:
    """Motion prompts, then one clip per scene at the price shown (a scene that cannot get
    one is reported and the others still made), then every clip approved."""
    async with bench.sessionmaker() as session:
        project = await get_project(session, project_id, for_update=True)
        await animation_service.queue_motion_prompts(
            session, project, include_existing=False, estimator=bench.estimator
        )
    await bench.drain()
    async with bench.sessionmaker() as session:
        project = await get_project(session, project_id)
        scene_ids = [scene.id for scene in project.scenes]
    total = Decimal(0)
    problems: list[str] = []
    for number, scene_id in enumerate(scene_ids, start=1):
        async with bench.sessionmaker() as session:
            project = await get_project(session, project_id, for_update=True)
            scene = next(item for item in project.scenes if item.id == scene_id)
            estimate = animation_service.estimate_scene(project, scene, bench.clip_context)
            try:
                await animation_service.queue_clip_regeneration(
                    session,
                    project,
                    scene,
                    bench.clip_context,
                    expected_cost_usd=estimate.cost_usd,
                )
                total += estimate.cost_usd
            except AppError as error:
                await session.rollback()
                problems.append(f"scene {number}: {error}")
    print(f"  clips queued (about ${total:.2f})")
    await bench.drain()
    async with bench.sessionmaker() as session:
        await animation_service.approve_pending_clips(session, project_id)
    if problems:
        raise PipelineError("; ".join(problems))


async def _measure(bench: Bench, result: Result) -> None:
    """Count the checks' findings, the automatic work, the versions, and the costs."""
    if result.project_id is None:
        return
    async with bench.sessionmaker() as session:
        scene_ids = select(Scene.id).where(Scene.project_id == result.project_id)
        images = (
            await session.scalars(select(ImageAsset).where(ImageAsset.scene_id.in_(scene_ids)))
        ).all()
        audio: list[AudioAsset | LineAudioAsset] = [
            *(
                await session.scalars(select(AudioAsset).where(AudioAsset.scene_id.in_(scene_ids)))
            ).all(),
            *(
                await session.scalars(
                    select(LineAudioAsset).where(
                        LineAudioAsset.line_id.in_(
                            select(DialogueLine.id).where(DialogueLine.scene_id.in_(scene_ids))
                        )
                    )
                )
            ).all(),
        ]
        clips = (
            await session.scalars(
                select(VideoClipAsset).where(VideoClipAsset.scene_id.in_(scene_ids))
            )
        ).all()
        owners = [Job.project_id == result.project_id]
        costs = [GenerationCost.project_id == result.project_id]
        if result.series_id is not None:
            owners.append(Job.series_id == result.series_id)
            costs.append(
                (GenerationCost.series_id == result.series_id) & GenerationCost.project_id.is_(None)
            )
        result.estimated_usd = await session.scalar(
            select(func.coalesce(func.sum(Job.estimated_cost_usd), 0)).where(or_(*owners))
        ) or Decimal(0)
        result.recorded_usd = await session.scalar(
            select(func.coalesce(func.sum(GenerationCost.cost_usd), 0)).where(or_(*costs))
        ) or Decimal(0)
        result.unpriced_calls = (
            await session.scalar(
                select(func.count())
                .select_from(GenerationCost)
                .where(or_(*costs), GenerationCost.cost_usd.is_(None))
            )
            or 0
        )

    for image in images:
        review: dict[str, Any] = image.review or {}
        stage = "image" if image.kind == "scene" else "end frame"
        for issue in review.get("issues", []):
            result.issues[(stage, issue.get("code", "?"), issue.get("severity", "minor"))] += 1
        result.image_fixes += bool(review.get("is_auto_fix"))
        result.image_fixes_skipped += "auto_fix_skipped" in review
        result.candidates += "candidate" in review
    for take in audio:
        review = take.review or {}
        pitch = review.get("pitch") or {}
        speech = review.get("speech") or {}
        if pitch.get("is_flagged"):
            result.issues[("speech", "pitch", "flag")] += 1
        for code in ("skipped", "extra", "misread"):
            if speech.get(code):
                result.issues[("speech", code, "flag")] += 1
        if speech.get("is_cut_off"):
            result.issues[("speech", "cut_off", "flag")] += 1
        result.audio_redos += "redo_of" in review
        result.audio_redos_skipped += "redo_skipped" in review
    for clip in clips:
        for issue in (clip.review or {}).get("issues", []):
            result.issues[("clip", issue.get("code", "?"), issue.get("severity", "minor"))] += 1

    def extra(assets: Sequence[Any], key: str) -> int:
        owners_seen = {(getattr(asset, key), getattr(asset, "kind", None)) for asset in assets}
        return len(assets) - len(owners_seen)

    result.extra_versions = (
        extra(images, "scene_id")
        + extra([a for a in audio if isinstance(a, AudioAsset)], "scene_id")
        + extra([a for a in audio if isinstance(a, LineAudioAsset)], "line_id")
        + extra(clips, "scene_id")
    )


def render_table(
    results: Sequence[Result], *, is_real: bool, quality: QualityMode, candidates: int
) -> str:
    mode = "real providers (paid)" if is_real else "placeholders (free)"
    lines = [
        "# M33 quality benchmark",
        "",
        f"Providers: {mode}. Quality mode: {quality}. Image candidates: {candidates}.",
        "",
        "| Scenario | Scenes | Reached | Issues (major / minor / speech flags) | Image fixes "
        "(skipped) | Speech redos (skipped) | Candidates | Extra versions | Estimated | "
        "Recorded |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for result in results:
        major = sum(n for (_, _, severity), n in result.issues.items() if severity == "major")
        minor = sum(n for (_, _, severity), n in result.issues.items() if severity == "minor")
        flags = sum(n for (_, _, severity), n in result.issues.items() if severity == "flag")
        unpriced = f" (+{result.unpriced_calls} unpriced)" if result.unpriced_calls else ""
        lines.append(
            f"| {result.scenario.key} | {result.scenes} | {result.reached} | "
            f"{major} / {minor} / {flags} | {result.image_fixes} ({result.image_fixes_skipped}) "
            f"| {result.audio_redos} ({result.audio_redos_skipped}) | {result.candidates} | "
            f"{result.extra_versions} | ${result.estimated_usd:.2f} | "
            f"${result.recorded_usd:.2f}{unpriced} |"
        )
    total_estimated = sum((r.estimated_usd for r in results), Decimal(0))
    total_recorded = sum((r.recorded_usd for r in results), Decimal(0))
    lines += [
        f"| **Total** | {sum(r.scenes for r in results)} | | | "
        f"{sum(r.image_fixes for r in results)} | {sum(r.audio_redos for r in results)} | "
        f"{sum(r.candidates for r in results)} | {sum(r.extra_versions for r in results)} | "
        f"${total_estimated:.2f} | ${total_recorded:.2f} |",
        "",
        "## Issues by stage, code, and severity",
        "",
        "| Scenario | Stage | Code | Severity | Count |",
        "|---|---|---|---|---|",
    ]
    rows = [
        (result.scenario.key, *key, count)
        for result in results
        for key, count in sorted(result.issues.items())
    ]
    lines += [f"| {k} | {stage} | {code} | {sev} | {n} |" for k, stage, code, sev, n in rows]
    if not rows:
        lines.append("| - | - | - | - | 0 |")
    errors = [result for result in results if result.error]
    if errors:
        lines += ["", "## Stopped", ""]
        lines += [f"- {result.scenario.key}: {result.error}" for result in errors]
    ids = [
        f"- {r.scenario.key}: project {r.project_id}"
        + (f", series {r.series_id}" if r.series_id else "")
        for r in results
    ]
    lines += ["", "## Projects", "", *ids, ""]
    return "\n".join(lines)


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="use the configured providers: PAID (Gemini with the owner's key, Wan on RunPod)",
    )
    parser.add_argument("--only", choices=[s.key for s in SCENARIOS], action="append")
    parser.add_argument("--quality-mode", choices=["on", "off"], default="on")
    parser.add_argument("--candidates", type=int, choices=[1, 2], default=1)
    parser.add_argument("--owner-email", help="whose work it becomes; default: the first admin")
    parser.add_argument("--output", type=Path, help="also write the table to this file")
    parser.add_argument("--verbose", action="store_true", help="show LOG_LEVEL logs")
    return parser.parse_args(argv)


async def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse_arguments(argv)
    configured = get_settings()
    settings = configured if arguments.real else placeholder_settings(configured)
    configure_logging(settings.log_level if arguments.verbose else "WARNING")
    quality = QualityMode(arguments.quality_mode)
    scenarios = [s for s in SCENARIOS if not arguments.only or s.key in arguments.only]
    engine = build_engine(settings.database_url)
    sessionmaker = build_sessionmaker(engine)
    results: list[Result] = []
    try:
        async with sessionmaker() as session:
            owner_id = await _owner_id(session, arguments.owner_email)
        bench = Bench(settings, sessionmaker, owner_id)
        for scenario in scenarios:
            print(f"[{scenario.key}] {scenario.title}")
            result = await run_scenario(bench, scenario, quality, arguments.candidates)
            status = f"stopped at {result.error}" if result.error else "clips approved"
            print(f"  {result.scenes} scenes, {status}")
            results.append(result)
    except PipelineError as error:
        print(f"Benchmark failed: {error}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    table = render_table(
        results, is_real=arguments.real, quality=quality, candidates=arguments.candidates
    )
    print()
    print(table)
    if arguments.output is not None:
        arguments.output.write_text(table + "\n", encoding="utf-8")
    return 1 if any(result.error for result in results) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
