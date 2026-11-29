import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ClipSource, ContentStatus, JobStatus, JobType, SceneShot
from app.db.models.character import Character
from app.db.models.dialogue_line import DialogueLine
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.errors import (
    InvalidInputError,
    InvalidTransitionError,
    ProviderError,
    ProviderValidationError,
)
from app.providers.base import (
    DEFAULT_WORDS_PER_SECOND,
    MAX_NARRATION_CAST,
    NARRATOR_SPEAKER,
    CastMember,
    EpisodeRecap,
    GeneratedEpisodeScene,
    GeneratedEpisodeScript,
    GeneratedScene,
    GeneratedScript,
    OutlineBrief,
    ScriptBrief,
    StoryOutline,
    TextProvider,
)
from app.services.english_prompts import english_script
from app.services.job_service import create_job, has_active_job
from app.services.project_settings import effective_settings
from app.services.script_source import ScriptSource, split_script
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    apply_scenes_changed,
    check_scenes_can_change,
    set_script_status,
)

logger = logging.getLogger(__name__)

# M36: 4-5 seconds of speech per scene (§8): shorter Wan clips are cheaper and faster.
SECONDS_PER_SCENE = 5.0
# An episode scene holds one or two short lines; ~5 s, like a narration scene (M36).
CARTOON_SECONDS_PER_SCENE = 5.0
MIN_SCENES_PER_PROJECT = 3
MAX_SCENES_PER_PROJECT = 20

type ProducedScript = GeneratedScript | GeneratedEpisodeScript


@dataclass(frozen=True)
class WrittenScript:
    """A script job's provider work: the script, and the outline it was written from
    (M33; None for the user's own words, or when the outline call failed)."""

    script: ProducedScript
    outline: StoryOutline | None = None


def scene_count_for_duration(
    target_duration_seconds: int,
    max_scenes: int | None = None,
    *,
    seconds_per_scene: float = SECONDS_PER_SCENE,
) -> int:
    """Scenes for a target duration, clamped to 3-20 and to `max_scenes` (never below 3)."""
    count = round(target_duration_seconds / seconds_per_scene)
    count = max(MIN_SCENES_PER_PROJECT, min(MAX_SCENES_PER_PROJECT, count))
    if max_scenes is not None:
        count = max(MIN_SCENES_PER_PROJECT, min(count, max_scenes))
    return count


def check_can_generate_script(project: Project) -> None:
    """(Re)generating replaces every scene, so it is allowed only while nothing depends on them.

    Allowed when the project has no scenes, or when no scene script is approved and no
    scene has an image or audio version (episode: no line audio either). Otherwise 409:
    the user edits scenes instead. An episode without a cast is spoken by the narrator.
    """
    check_scenes_can_change(project)
    for scene in project.scenes:
        if project.is_cartoon and any(line.current_audio is not None for line in scene.lines):
            raise InvalidTransitionError(
                "Lines already have audio; edit the scenes instead of regenerating.",
                details={"project_id": str(project.id), "scene_id": str(scene.id)},
            )
        if scene.script_status is ContentStatus.approved:
            raise InvalidTransitionError(
                "Scene scripts are already approved; edit the scenes instead of regenerating.",
                details={"project_id": str(project.id), "scene_id": str(scene.id)},
            )
        if scene.current_image is not None or scene.current_audio is not None:
            raise InvalidTransitionError(
                "Scenes already have images or audio; edit the scenes instead of regenerating.",
                details={"project_id": str(project.id), "scene_id": str(scene.id)},
            )


async def check_no_script_job(session: AsyncSession, project: Project) -> None:
    """Scenes may not change while a script job is queued or running: it replaces them."""
    if await has_active_job(session, project.id, JobType.generate_script) or await has_active_job(
        session, project.id, JobType.dub_project
    ):
        raise InvalidTransitionError(
            "The script is being generated; wait until it finishes.",
            details={"project_id": str(project.id)},
        )


async def queue_script_generation(
    session: AsyncSession,
    project: Project,
    *,
    estimator: CostEstimator = FREE,
    source: ScriptSource | None = None,
) -> Job:
    """Validate and queue a `generate_script` job; commits. `project` must be locked.
    409 past the series' spending limit. With a `source`: the user's own script kept word
    for word (`keep_wording`; narration projects only, 3 to 20 scenes, else 422), or text or
    a web page the script is based on."""
    check_can_generate_script(project)
    await check_no_script_job(session, project)
    source = source or ScriptSource()
    if source.keep_wording:
        if project.is_cartoon:
            raise InvalidInputError(
                "An episode's lines are written for its cast; base it on your text instead.",
                {"project_id": str(project.id)},
            )
        if not source.text:
            raise InvalidInputError("Paste your script to keep its words.", {})
        try:
            split_script(source.text)
        except ValueError as error:
            raise InvalidInputError(str(error), {}) from None
    job = create_job(session, project, JobType.generate_script, payload=source.payload())
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


# How many earlier episodes the episode writer is told about (the most recent ones).
MAX_EPISODE_RECAPS = 10


async def previous_episodes(session: AsyncSession, project: Project) -> list[EpisodeRecap]:
    """The series' episodes made before `project`, numbered by creation like everywhere
    (ZIP names, title cards), oldest first, at most the last MAX_EPISODE_RECAPS."""
    if project.series_id is None:
        return []
    rows = (
        await session.execute(
            select(Project.id, Project.title, Project.topic)
            .where(Project.series_id == project.series_id)
            .order_by(Project.created_at, Project.id)
        )
    ).all()
    earlier: list[EpisodeRecap] = []
    for number, (episode_id, title, topic) in enumerate(rows, start=1):
        if episode_id == project.id:
            break
        earlier.append(EpisodeRecap(number=number, title=title, synopsis=topic))
    return earlier[-MAX_EPISODE_RECAPS:]


async def produce_script(
    project: Project,
    *,
    text_provider: TextProvider,
    max_scenes: int | None = None,
    previously: Sequence[EpisodeRecap] = (),
    source: ScriptSource | None = None,
    words_per_second: float = DEFAULT_WORDS_PER_SECOND,
    review: bool = False,
) -> WrittenScript:
    """The provider calls; touch no database state. An episode's script is written for
    its cast, with the series' world, tone, and audience, continuing `previously`. The
    user's own script (`source.keep_wording`) keeps its words: it is split into scenes and
    only the image prompts are written; other source text is material the writer uses.

    M32: the writer plans speech with the voices' measured pace (`words_per_second`);
    `review` sends a written draft through one more pass (`SCRIPT_REVIEW_PASS`), best
    effort: a failed review keeps the draft. The user's own words are never reviewed.

    M33: a written script first gets an outline (the hook, beats, landing, and one line per
    scene), best effort: a failed outline call writes the script without one.

    M34b: image prompts and subject descriptions holding non-English words are made
    English with one more text call (`english_script`), best effort."""
    source = source or ScriptSource()
    names = [member.name for member in _cast_members(project)]
    if _keeps_wording(project, source):
        written = await _write(
            project,
            text_provider=text_provider,
            scene_count=0,
            previously=previously,
            source=source,
            words_per_second=words_per_second,
        )
        return WrittenScript(
            script=await english_script(written, names=names, text_provider=text_provider)
        )
    scene_count = _scene_count(project, max_scenes)
    outline = await _outline(
        project,
        text_provider=text_provider,
        scene_count=scene_count,
        previously=previously,
        source=source,
    )
    draft = await _write(
        project,
        text_provider=text_provider,
        scene_count=scene_count,
        previously=previously,
        source=source,
        words_per_second=words_per_second,
        outline=outline,
    )
    if review:
        draft = await _review(project, draft, text_provider, words_per_second)
    draft = await english_script(draft, names=names, text_provider=text_provider)
    return WrittenScript(script=draft, outline=outline)


def _scene_count(project: Project, max_scenes: int | None) -> int:
    seconds = effective_settings(project).target_duration_seconds
    if project.is_cartoon:
        return scene_count_for_duration(
            seconds, max_scenes, seconds_per_scene=CARTOON_SECONDS_PER_SCENE
        )
    return scene_count_for_duration(seconds, max_scenes)


async def _outline(
    project: Project,
    *,
    text_provider: TextProvider,
    scene_count: int,
    previously: Sequence[EpisodeRecap],
    source: ScriptSource,
) -> StoryOutline | None:
    settings = effective_settings(project)
    series = project.series
    brief = OutlineBrief(
        topic=project.topic,
        language=settings.language,
        scene_count=scene_count,
        target_duration_seconds=settings.target_duration_seconds,
        cast=_cast_members(project),
        world_description=series.world_description if series is not None else "",
        tone=series.tone if series is not None else "",
        target_audience=series.target_audience if series is not None else "",
        previously=previously,
        source_text=source.text,
        is_episode=project.is_cartoon,
    )
    try:
        return await text_provider.write_outline(brief=brief)
    except ProviderError as error:
        logger.warning("Story outline failed; the script is written without one: %s", error)
        return None


def _keeps_wording(project: Project, source: ScriptSource) -> bool:
    return source.keep_wording and bool(source.text) and not project.is_cartoon


async def _review(
    project: Project,
    draft: ProducedScript,
    text_provider: TextProvider,
    words_per_second: float,
) -> ProducedScript:
    settings = effective_settings(project)
    brief = ScriptBrief(
        topic=project.topic,
        language=settings.language,
        target_duration_seconds=settings.target_duration_seconds,
        words_per_second=words_per_second,
        cast=_cast_members(project),
        is_episode=project.is_cartoon,
    )
    try:
        if isinstance(draft, GeneratedEpisodeScript):
            return await text_provider.review_episode_script(draft=draft, brief=brief)
        return await text_provider.review_script(draft=draft, brief=brief)
    except ProviderError as error:
        logger.warning("Script review failed; the draft is kept: %s", error)
        return draft


def _cast_members(project: Project) -> list[CastMember]:
    """An episode's cast, or (M34) a narration project's library characters."""
    return [
        CastMember(
            name=character.name,
            personality=character.personality,
            visual_description=character.visual_description,
        )
        for character in project.scene_cast
    ]


async def _write(
    project: Project,
    *,
    text_provider: TextProvider,
    scene_count: int,
    previously: Sequence[EpisodeRecap],
    source: ScriptSource,
    words_per_second: float,
    outline: StoryOutline | None = None,
) -> ProducedScript:
    settings = effective_settings(project)
    if source.text and _keeps_wording(project, source):
        narrations = split_script(source.text)
        pictures = await text_provider.write_image_prompts(
            narrations=narrations,
            topic=project.topic,
            language=settings.language,
            cast=_cast_members(project),
        )
        return GeneratedScript(
            title=project.title,
            recurring_subjects=pictures.recurring_subjects,
            scenes=[
                GeneratedScene(
                    narration=narration,
                    image_prompt=picture.image.joined(),
                    subject_names=picture.subject_names,
                    character_names=picture.character_names,
                    has_background_crowd=picture.has_background_crowd,
                )
                for narration, picture in zip(narrations, pictures.scenes, strict=True)
            ],
        )
    if not project.is_cartoon:
        return await text_provider.generate_script(
            topic=project.topic,
            language=settings.language,
            scene_count=scene_count,
            target_duration_seconds=settings.target_duration_seconds,
            source_text=source.text,
            words_per_second=words_per_second,
            outline=outline,
            cast=_cast_members(project),
        )
    series = project.series
    if series is None:
        raise ValueError(f"Episode {project.id} has no series.")
    return await text_provider.generate_episode_script(
        topic=project.topic,
        language=settings.language,
        scene_count=scene_count,
        target_duration_seconds=settings.target_duration_seconds,
        cast=_cast_members(project),
        world_description=series.world_description,
        tone=series.tone,
        target_audience=series.target_audience,
        previously=previously,
        source_text=source.text,
        words_per_second=words_per_second,
        outline=outline,
    )


async def save_script(
    session: AsyncSession,
    project: Project,
    script: ProducedScript,
    *,
    allows_lip_sync: bool = False,
) -> list[Scene]:
    """Replace the project's scenes with the generated ones; scenes start
    `pending_approval`. An episode's lines and scene characters refer to its cast, and
    (M32) its scenes keep the shot plan and get a clip source from it (`clip_source_for`).

    Re-checks the regeneration rule; does not commit.
    """
    check_can_generate_script(project)
    project.scenes.clear()
    await session.flush()
    if isinstance(script, GeneratedEpisodeScript):
        _save_episode_script(project, script, allows_lip_sync=allows_lip_sync)
    else:
        # M34: the library characters by name; a recurring subject named like one of them
        # is that character (its look comes from its views, never a second description).
        cast_by_name = {
            character.name.strip().casefold(): character for character in project.library_cast
        }
        # M33: the recurring subjects, each with an id the scenes refer to.
        subjects = [
            {
                "id": str(uuid.uuid4()),
                "name": subject.name.strip(),
                "description": subject.description.strip(),
            }
            for subject in script.recurring_subjects
            if subject.name.strip().casefold() not in cast_by_name
        ]
        id_by_name = {subject["name"].casefold(): subject["id"] for subject in subjects}
        project.recurring_subjects = subjects
        for position, generated in enumerate(script.scenes):
            shown = _narration_characters(generated, cast_by_name)
            project.scenes.append(
                Scene(
                    position=position,
                    narration=generated.narration,
                    image_prompt=generated.image_prompt,
                    has_background_crowd=generated.has_background_crowd,
                    subject_ids=list(
                        dict.fromkeys(
                            id_by_name[name.strip().casefold()]
                            for name in generated.subject_names
                            if name.strip().casefold() in id_by_name
                        )
                    ),
                    image_assets=[],
                    audio_assets=[],
                    clip_assets=[],
                    current_image=None,
                    current_audio=None,
                    current_clip=None,
                    current_end_frame=None,
                    lines=[],
                    character_links=[
                        SceneCharacter(character_id=character.id, position=link_position)
                        for link_position, character in enumerate(shown)
                    ],
                )
            )
    await session.flush()
    apply_scenes_changed(project)
    return list(project.scenes)


def _narration_characters(
    scene: GeneratedScene, cast_by_name: dict[str, Character]
) -> list[Character]:
    """M34: the library characters a narration scene shows, in order: its `character_names`,
    then any recurring subject it names that is a cast member (at most four). A name outside
    the cast (the cast changed while the script was written) fails the job."""
    shown: list[Character] = []
    for name in scene.character_names:
        character = _cast_member(name, cast_by_name)
        if character not in shown:
            shown.append(character)
    for name in scene.subject_names:
        subject = cast_by_name.get(name.strip().casefold())
        if subject is not None and subject not in shown:
            shown.append(subject)
    return shown[:MAX_NARRATION_CAST]


def clip_source_for(scene: GeneratedEpisodeScene, *, allows_lip_sync: bool) -> ClipSource:
    """M32: the clip source the shot plan suggests. Dialogue seen on screen is lip-synced
    when the server has the talking head and the owner may use it; a wide (establishing)
    shot is a free camera move; everything else is an AI clip. The user can change it."""
    if scene.has_dialogue_on_screen and allows_lip_sync:
        return ClipSource.lip_sync
    if scene.shot is SceneShot.wide:
        return ClipSource.camera
    return ClipSource.ai


def _save_episode_script(
    project: Project, script: GeneratedEpisodeScript, *, allows_lip_sync: bool
) -> None:
    """Scenes with lines and character links, matched to the cast by name (ignoring case).

    A name outside the cast (the cast changed while the script was written) fails the job:
    the writer never adds characters.
    """
    cast_by_name = {character.name.strip().casefold(): character for character in project.cast}
    for position, generated_scene in enumerate(script.scenes):
        shown: list[Character] = []
        for name in generated_scene.character_names:
            character = _cast_member(name, cast_by_name)
            if character not in shown:
                shown.append(character)
        project.scenes.append(
            Scene(
                position=position,
                narration="",
                image_prompt=generated_scene.image_prompt,
                shot=generated_scene.shot,
                has_dialogue_on_screen=generated_scene.has_dialogue_on_screen,
                has_background_crowd=generated_scene.has_background_crowd,
                clip_source=clip_source_for(generated_scene, allows_lip_sync=allows_lip_sync),
                image_assets=[],
                audio_assets=[],
                clip_assets=[],
                current_image=None,
                current_audio=None,
                current_clip=None,
                current_end_frame=None,
                lines=[
                    DialogueLine(
                        position=line_position,
                        character_id=_speaker_id(line.speaker, cast_by_name),
                        text=line.text,
                        style=line.style,
                        audio_tags=list(dict.fromkeys(str(tag) for tag in line.audio_tags)),
                        audio_assets=[],
                        current_audio=None,
                    )
                    for line_position, line in enumerate(generated_scene.lines)
                ],
                character_links=[
                    SceneCharacter(character_id=character.id, position=link_position)
                    for link_position, character in enumerate(shown)
                ],
            )
        )


def _cast_member(name: str, cast_by_name: dict[str, Character]) -> Character:
    character = cast_by_name.get(name.strip().casefold())
    if character is None:
        raise ProviderValidationError(
            f"The script names '{name}', who is not in the project's cast.",
            {"name": name, "cast": sorted(cast_by_name)},
        )
    return character


def _speaker_id(speaker: str, cast_by_name: dict[str, Character]) -> uuid.UUID | None:
    if speaker.strip().casefold() == NARRATOR_SPEAKER:
        return None
    return _cast_member(speaker, cast_by_name).id


async def latest_outline(
    session: AsyncSession, project: Project
) -> tuple[uuid.UUID, StoryOutline] | None:
    """M33: the outline of the project's latest succeeded script job, or None (the user's
    own words, a failed outline call, or a script from before M33)."""
    job = await session.scalar(
        select(Job)
        .where(
            Job.project_id == project.id,
            Job.job_type == JobType.generate_script,
            Job.status == JobStatus.succeeded,
        )
        .order_by(Job.finished_at.desc().nulls_last(), Job.created_at.desc())
        .limit(1)
    )
    raw = (job.result or {}).get("outline") if job is not None else None
    if job is None or not isinstance(raw, dict):
        return None
    try:
        return job.id, StoryOutline.model_validate(raw)
    except ValueError:
        return None


async def generate_script(
    session: AsyncSession,
    project: Project,
    *,
    text_provider: TextProvider,
    max_scenes: int | None = None,
) -> list[Scene]:
    """Generate the script and create its scenes in one go (CLI); commits."""
    check_can_generate_script(project)
    written = await produce_script(project, text_provider=text_provider, max_scenes=max_scenes)
    scenes = await save_script(session, project, written.script)
    await session.commit()
    return scenes


def approve_scene_script(project: Project, scene: Scene) -> None:
    """409 for an episode scene without lines: there is nothing to approve yet."""
    if project.is_cartoon and not scene.lines:
        raise InvalidTransitionError(
            "Add at least one line to the scene before approving it.",
            details={"scene_id": str(scene.id)},
        )
    set_script_status(project, scene, ContentStatus.approved)


def approve_all_scripts(project: Project) -> None:
    for scene in project.scenes:
        if scene.script_status is not ContentStatus.approved:
            approve_scene_script(project, scene)
