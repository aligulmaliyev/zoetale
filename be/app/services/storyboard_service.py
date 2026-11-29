import asyncio
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    CastLook,
    CharacterView,
    ClipSource,
    ContentStatus,
    JobType,
    ProjectStage,
)
from app.db.models.asset import ImageAsset
from app.db.models.character import Character
from app.db.models.job import Job
from app.db.models.location import Location
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import (
    AppError,
    InvalidInputError,
    InvalidTransitionError,
    JobFailed,
    NotFoundError,
    PayloadTooLargeError,
)
from app.logging_config import log_context
from app.media.thumbnails import write_thumbnail
from app.prompts.loader import load_prompt
from app.providers.base import AspectRatio, GeneratedImage, ImageProvider
from app.services import storage_usage
from app.services.animation_service import ClipContext
from app.services.asset_versions import (
    add_version,
    list_versions,
    mark_failed,
    restore_version,
    start_new_version,
)
from app.services.auto_clips import start_ready_clips
from app.services.character_regions import queue_detection_if_needed
from app.services.character_service import (
    approved_views,
    has_approved_designs,
    has_approved_main,
    load_style_references,
    read_image,
)
from app.services.job_service import create_job
from app.services.project_loading import get_project, get_scene
from app.services.project_settings import effective_settings
from app.services.reference_selection import (
    ReferenceView,
    ShownCharacter,
    select_reference_views,
)
from app.services.regenerate_reasons import (
    IMAGE_REASONS,
    RegenerateReason,
    check_reason,
    image_correction,
    reason_payload,
    with_correction,
)
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    Invalidation,
    check_end_frame_not_generating,
    check_scenes_can_change,
    check_stage_reached,
    set_asset_status,
)
from app.storage.local import LocalStorage, detect_image_mime_type, image_path

logger = logging.getLogger(__name__)

# Nano Banana 2 takes up to 4 images of characters (IMAGE_MAX_CHARACTER_REFERENCES).
DEFAULT_MAX_CHARACTER_REFERENCES = 4


@dataclass(frozen=True)
class PromptCharacter:
    """A character in an episode scene's prompt: its look and which references show it."""

    name: str
    visual_description: str
    views: Sequence[CharacterView] = ()
    # M34b, narration: drawn in the project's style or its library views' own style.
    look: CastLook | None = None


@dataclass(frozen=True)
class SceneReferences:
    """What an image generation sends, read when it starts, and its snapshot."""

    reference_image: GeneratedImage | None = None
    character_references: Sequence[GeneratedImage] = ()
    style_references: Sequence[GeneratedImage] = ()
    snapshot: Sequence[dict[str, str]] = ()
    # An edit sends only the image being edited (`reference_image`), in either format.
    is_edit: bool = False
    # M32: a line added to the prompt when the job starts (continuity with the previous
    # scene's image), so `prompt_snapshot` stays the exact prompt sent.
    prompt_note: str = ""


# M32: an episode scene whose speakers are seen speaking (lip-sync needs their faces).
# M36-0: also every lip-sync scene (narration too), framed close so that no empty lower
# foreground invites the talking head to bring a hand into it.
DIALOGUE_FACES_LINE = (
    "The speaking characters face the camera, framed chest-up (a medium close-up); their "
    "faces and mouths are clearly visible. Their hands rest clearly inside the frame or "
    "are out of it, and they fill the lower part of the frame, with no empty foreground "
    "below them."
)
# M32: the previous scene's approved image, sent after the setting reference image.
CONTINUITY_NOTE = (
    "Continuity: the reference image after the setting reference image is the previous "
    "scene, in the same place moments earlier. Keep the place, its light, and every "
    "character's clothes consistent with it, framed as this scene describes."
)
# M34: a narration scene showing library characters sends scene 1's approved image after
# their design views (the cast block says those come first).
FIRST_SCENE_NOTE = (
    "The reference image after the character reference images is this video's first "
    "scene: keep its look (style, palette, light). The characters come from their own "
    "reference images."
)


MAX_EDIT_INSTRUCTION_LENGTH = 500


def build_image_prompt(
    *,
    style_prompt: str,
    image_prompt: str,
    aspect_ratio: AspectRatio,
    characters: Sequence[PromptCharacter] = (),
    setting: str = "",
    is_dialogue_on_screen: bool = False,
    subjects: Sequence[tuple[str, str]] = (),
    characters_prompt: str = "cartoon_scene_characters",
    has_background_crowd: bool = False,
    allow_kit_text: bool = False,
) -> str:
    """Style + scene description + setting (an episode scene's location) + characters
    (name, look, and the reference views that show it, in reference-image order; M34 a
    narration scene's library characters use `narration_scene_characters`) + (M33) the
    recurring subjects it shows (release 1.9: the description only), word for word + (M32)
    the speaking faces for on-screen dialogue (M36-0: and every lip-sync scene, framed
    chest-up) + aspect-ratio and no-text rules (§8). M36: "only the listed characters";
    M37: with one character or none, nobody else and closed doors. Release 1.9:
    `has_background_crowd` allows a crowd far behind the main subjects instead
    (`others_lines`); `allow_kit_text` lets clothing carry numbers and names (`text_rule`)."""
    rules = image_rules(aspect_ratio, allow_kit_text=allow_kit_text)
    cast = (
        load_prompt(characters_prompt).format(
            characters="\n".join(_cast_line(character, style_prompt) for character in characters)
        )
        if characters
        else ""
    )
    parts = [
        f"Style: {style_prompt.strip()}" if style_prompt.strip() else "",
        f"Scene: {image_prompt.strip()}",
        f"Setting (shown in the setting reference image): {setting.strip()}"
        if setting.strip()
        else "",
        cast,
        # Release 1.9: the description only; a name (a real player's, a club's) is what
        # gets an image blocked, and the picture needs only the look.
        *(f"{RECURRING_SUBJECT_LINE} {description.strip()}" for _, description in subjects),
        DIALOGUE_FACES_LINE if is_dialogue_on_screen else "",
        rules,
        *others_lines(len(characters), has_background_crowd=has_background_crowd),
    ]
    return "\n\n".join(part for part in parts if part)


ONLY_LISTED_CHARACTERS_LINE = "Only the listed characters appear; nobody else is in the frame."
NO_OTHERS_LINE = "No one else anywhere in the picture; any doors are closed."
# Release 1.9: a stadium or a market keeps its crowd, far back and out of focus.
MAIN_SUBJECTS_LINE = "Only the listed characters are the main subjects."
BACKGROUND_CROWD_LINE = (
    "Background crowd allowed: spectators far behind the main subjects, softly out of "
    "focus; nobody else near the main subjects."
)


def others_lines(character_count: int, *, has_background_crowd: bool) -> list[str]:
    """Who else may be in the picture (pure). M36: an extra person (over a shoulder, in a
    crowd) is the most common flaw of a scene with characters: only the listed ones. M37: an
    empty edge or an open door is where the video model brings a stranger in: with one
    character or none, nobody else. Release 1.9: a scene with a background crowd keeps its
    crowd far back instead (with characters: they are the main subjects)."""
    if has_background_crowd:
        return (
            [MAIN_SUBJECTS_LINE, BACKGROUND_CROWD_LINE]
            if character_count
            else [BACKGROUND_CROWD_LINE]
        )
    return [
        ONLY_LISTED_CHARACTERS_LINE if character_count else "",
        NO_OTHERS_LINE if character_count <= 1 else "",
    ]


RECURRING_SUBJECT_LINE = (
    "Recurring subject (draw it exactly as described, the same in every scene):"
)


def scene_subjects(project: Project, scene: Scene) -> list[tuple[str, str]]:
    """M33: (name, description) of each recurring subject the scene shows, in the project's
    order; episodes have none. M34: a subject named like a character the scene shows is
    left out: the character's look comes from its views and the cast block."""
    shown = set(scene.subject_ids)
    names = {character.name.strip().casefold() for character in characters_in(project, scene)}
    return [
        (subject["name"], subject["description"])
        for subject in project.recurring_subjects
        if subject["id"] in shown and subject["name"].strip().casefold() not in names
    ]


NO_TEXT_RULE = "No text, no captions, no watermarks, no logos."
# Release 1.9: a narration project about football keeps its kits' numbers and names.
KIT_TEXT_RULE = (
    "No captions, no watermarks, no logos; numbers and names printed on clothing are allowed."
)


def text_rule(*, allow_kit_text: bool) -> str:
    return KIT_TEXT_RULE if allow_kit_text else NO_TEXT_RULE


def image_rules(aspect_ratio: AspectRatio, *, allow_kit_text: bool) -> str:
    """The frame and no-text rules every scene image (and every edit of one) ends with."""
    orientation = "landscape" if aspect_ratio == "16:9" else "portrait"
    return load_prompt("image_style").format(
        aspect_ratio=aspect_ratio,
        orientation=orientation,
        text_rule=text_rule(allow_kit_text=allow_kit_text),
    )


def build_edit_prompt(
    *, instruction: str, aspect_ratio: AspectRatio, allow_kit_text: bool = False
) -> str:
    """An edit of the current image: change only what the instruction asks, keep the rest,
    with the same frame and no-text rules as every scene image."""
    return "\n\n".join(
        (
            load_prompt("image_edit").format(instruction=instruction.strip()),
            image_rules(aspect_ratio, allow_kit_text=allow_kit_text),
        )
    )


def _location_of(project: Project, scene: Scene) -> Location | None:
    if scene.location_id is None or project.series is None:
        return None
    return next((item for item in project.series.locations if item.id == scene.location_id), None)


def _setting(project: Project, scene: Scene) -> str:
    """An episode scene's location as a prompt line: its name and description."""
    location = _location_of(project, scene)
    if location is None:
        return ""
    description = location.description.strip()
    return f"{location.name.strip()}: {description}" if description else location.name.strip()


def _cast_line(character: PromptCharacter, style_prompt: str = "") -> str:
    views = ", ".join(view.value.replace("_", "-") for view in character.views)
    shown_in = f" (reference views: {views})" if views else " (no reference image)"
    line = f"- {character.name.strip()}{shown_in}: {character.visual_description.strip()}"
    look = _look_sentence(character, style_prompt)
    return f"{line.rstrip()} {look}" if look else line


def _look_sentence(character: PromptCharacter, style_prompt: str) -> str:
    """M34b: how a narration cast member is drawn. Its identity always comes from its
    references; `project_style` asks for the video's style instead of theirs."""
    name = character.name.strip()
    if character.look is CastLook.library:
        return f"Draw {name} exactly as its reference images show it, in their own style."
    if character.look is CastLook.project_style:
        style = style_prompt.strip()
        in_style = f'this video\'s style ("{style}")' if style else "this video's style"
        return (
            f"Keep {name}'s identity from its reference images (face, hair, body, clothes, "
            f"colours) but render {name} in {in_style}, matching the rest of the image; do "
            "not copy the rendering style of its reference images (3D, cartoon, painting, "
            "or photo)."
        )
    return ""


# M34b: the image check is told that a `library` look keeps its own style on purpose.
LIBRARY_LOOK_REVIEW_NOTE = (
    "(Drawn in its own library style on purpose, which may differ from the scene's style; "
    "that alone is not a style mismatch.)"
)


def cast_look(project: Project, character_id: uuid.UUID) -> CastLook | None:
    """M34b: the look of a narration project's cast member; None for an episode's cast."""
    if project.is_cartoon:
        return None
    return next(
        (link.look for link in project.library_cast_links if link.character_id == character_id),
        None,
    )


def characters_in(project: Project, scene: Scene) -> list[Character]:
    """The characters shown in a scene's image, in reference order (an episode's cast, or
    M34 a narration project's library characters)."""
    by_id = {character.id: character for character in project.scene_cast}
    return [by_id[character_id] for character_id in scene.character_ids if character_id in by_id]


def reference_views_for(
    project: Project, scene: Scene, *, max_references: int
) -> list[ReferenceView]:
    """The design views a scene sends, from the views approved right now."""
    shown = [
        ShownCharacter(character.id, approved_views(character))
        for character in characters_in(project, scene)
    ]
    if len(shown) > max_references:
        logger.warning(
            "Scene shows more characters than the image model accepts; %d of %d get a reference",
            max_references,
            len(shown),
        )
    return select_reference_views(shown, max_references)


async def load_scene_references(
    project: Project,
    scene: Scene,
    storage: LocalStorage,
    *,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
) -> SceneReferences:
    """Everything an image generation of `scene` sends, decided when it starts (§8).

    Narration: scene 1's approved image for the other scenes; M34, a scene showing library
    characters sends their approved views first and scene 1's image after them. Episode:
    the approved design views of the characters shown (see `reference_views_for`) and the
    series' style images; never an unapproved or older version.
    """
    if not project.is_cartoon:
        reference = await load_reference_for(project, scene, storage)
        first_image = project.scenes[0].current_image if project.scenes else None
        first_snapshot = (
            [{"type": "image", "id": str(first_image.id)}]
            if reference is not None and first_image is not None
            else []
        )
        views, view_snapshot = await _character_references(
            project, scene, storage, max_character_references
        )
        if not views:
            return SceneReferences(reference_image=reference, snapshot=first_snapshot)
        return SceneReferences(
            character_references=views,
            style_references=[reference] if reference is not None else [],
            snapshot=view_snapshot + first_snapshot,
            prompt_note=FIRST_SCENE_NOTE if reference is not None else "",
        )
    character_references, snapshot = await _character_references(
        project, scene, storage, max_character_references
    )
    style_references: list[GeneratedImage] = []
    location = _location_of(project, scene)
    prompt_note = ""
    if location is not None:
        # The setting goes first among the object images (it does not count against the
        # character budget).
        style_references.append(await read_image(storage, location.file_path))
        snapshot.append({"type": "location", "id": str(location.id)})
        previous = previous_scene_image(project, scene)
        if previous is not None and previous.file_path is not None:
            style_references.append(await read_image(storage, previous.file_path))
            snapshot.append({"type": "previous_scene", "id": str(previous.id)})
            prompt_note = CONTINUITY_NOTE
    if project.series is not None:
        series_styles, style_snapshot = await load_style_references(project.series, storage)
        style_references += series_styles
        snapshot += style_snapshot
    return SceneReferences(
        character_references=character_references,
        style_references=style_references,
        snapshot=snapshot,
        prompt_note=prompt_note,
    )


async def _character_references(
    project: Project, scene: Scene, storage: LocalStorage, max_character_references: int
) -> tuple[list[GeneratedImage], list[dict[str, str]]]:
    """The approved design views the scene sends (`reference_views_for`) and their snapshot
    entries (`character_design`)."""
    by_id = {character.id: character for character in project.scene_cast}
    images: list[GeneratedImage] = []
    snapshot: list[dict[str, str]] = []
    for selected in reference_views_for(project, scene, max_references=max_character_references):
        asset = by_id[selected.character_id].current_design(selected.view)
        if asset is None or asset.file_path is None:
            continue
        images.append(await read_image(storage, asset.file_path))
        snapshot.append({"type": "character_design", "id": str(asset.id)})
    return images, snapshot


def previous_scene_image(project: Project, scene: Scene) -> ImageAsset | None:
    """M32: the approved current image of the scene before `scene` when both are set in the
    same location (decided when the generation starts; never an unapproved version)."""
    if scene.location_id is None:
        return None
    previous = next((item for item in project.scenes if item.position == scene.position - 1), None)
    if previous is None or previous.location_id != scene.location_id:
        return None
    image = previous.current_image
    if image is None or image.status is not ContentStatus.approved:
        return None
    return image


def add_prompt_note(asset: ImageAsset, references: SceneReferences) -> None:
    """Append the references' prompt note to the version's prompt (once: a rerun after a
    crash finds it there)."""
    note = references.prompt_note
    if note and note not in (asset.prompt_snapshot or ""):
        asset.prompt_snapshot = f"{asset.prompt_snapshot or ''}\n\n{note}"


def character_reference_paths(project: Project, scene: Scene, max_references: int) -> list[str]:
    """The files of the approved design views of the characters a scene shows (an episode's,
    or M34 a narration project's library characters), chosen as for scene images
    (`reference_views_for`) within `max_references`; none for a model without references."""
    if max_references <= 0:
        return []
    by_id = {character.id: character for character in project.scene_cast}
    paths: list[str] = []
    for selected in reference_views_for(project, scene, max_references=max_references):
        asset = by_id[selected.character_id].current_design(selected.view)
        if (
            asset is not None
            and asset.file_path is not None
            and asset.status is ContentStatus.approved
        ):
            paths.append(asset.file_path)
    return paths


async def load_reference_image(project: Project, storage: LocalStorage) -> GeneratedImage | None:
    """Scene 1's current image, but only if it is approved right now; otherwise None."""
    first_image = project.scenes[0].current_image if project.scenes else None
    if (
        first_image is None
        or first_image.status is not ContentStatus.approved
        or first_image.file_path is None
    ):
        return None
    return await read_image(storage, first_image.file_path)


async def load_reference_for(
    project: Project, scene: Scene, storage: LocalStorage
) -> GeneratedImage | None:
    """The reference for `scene`, decided when its generation starts (§8).

    Scene 1 is the scene at position 0 right now; it never gets a reference. Episode
    scenes never get one either: their characters' design views are used instead (M34: a
    narration scene showing library characters sends both, the views first).
    """
    if project.is_cartoon or not project.scenes or project.scenes[0] is scene:
        return None
    return await load_reference_image(project, storage)


def _needs_image(scene: Scene) -> bool:
    image = scene.current_image
    return image is None or image.status in (ContentStatus.draft, ContentStatus.failed)


def _prompt_characters(
    project: Project, scene: Scene, max_character_references: int
) -> list[PromptCharacter]:
    views: dict[uuid.UUID, list[CharacterView]] = {}
    for selected in reference_views_for(project, scene, max_references=max_character_references):
        views.setdefault(selected.character_id, []).append(selected.view)
    return [
        PromptCharacter(
            character.name,
            character.visual_description,
            views.get(character.id, []),
            look=cast_look(project, character.id),
        )
        for character in characters_in(project, scene)
    ]


async def start_image_versions(
    session: AsyncSession,
    project: Project,
    scenes: list[Scene],
    *,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
    needs_ready_characters: bool = True,
) -> list[ImageAsset]:
    """Create a `generating` image version per scene; does not commit.

    Raises InvalidTransitionError unless every scene script is approved, while the video
    is rendering, while a scene's current image is still generating, or (episode, unless
    `needs_ready_characters` is off for an uploaded image) while a character it shows lacks
    an approved design view.
    """
    check_can_start_images(project, scenes, needs_ready_characters=needs_ready_characters)
    assets: list[ImageAsset] = []
    for scene in scenes:
        asset = ImageAsset(
            prompt_snapshot=scene_image_prompt(project, scene, max_character_references),
            reference_snapshot=[],
        )
        assets.append(await start_new_version(session, project, scene, asset))
    return assets


def scene_image_prompt(
    project: Project,
    scene: Scene,
    max_character_references: int,
    *,
    has_background_crowd: bool | None = None,
    allow_kit_text: bool | None = None,
) -> str:
    """The prompt a new image of the scene is queued with (job-time notes and a regenerate
    reason's correction are appended to it later). `has_background_crowd` and
    `allow_kit_text` override the scene's and the project's own (version reuse compares the
    rest with what a version was made with)."""
    settings = effective_settings(project)
    return build_image_prompt(
        style_prompt=settings.style_prompt,
        image_prompt=scene.image_prompt,
        aspect_ratio=settings.aspect_ratio,
        characters=_prompt_characters(project, scene, max_character_references),
        setting=_setting(project, scene),
        is_dialogue_on_screen=_is_speaking_on_screen(project, scene),
        subjects=scene_subjects(project, scene),
        characters_prompt=(
            "cartoon_scene_characters" if project.is_cartoon else "narration_scene_characters"
        ),
        has_background_crowd=(
            scene.has_background_crowd if has_background_crowd is None else has_background_crowd
        ),
        allow_kit_text=project.allow_kit_text if allow_kit_text is None else allow_kit_text,
    )


def _is_speaking_on_screen(project: Project, scene: Scene) -> bool:
    """M32: an episode scene with dialogue on screen; M36-0: or any lip-sync scene."""
    return (
        project.is_cartoon and bool(scene.has_dialogue_on_screen)
    ) or scene.clip_source is ClipSource.lip_sync


def check_can_start_images(
    project: Project, scenes: list[Scene], *, needs_ready_characters: bool = True
) -> None:
    """Raise InvalidTransitionError (changing nothing) unless new image versions of these
    scenes may start: not while the video renders or a current image generates, their
    scripts approved, and (episodes) every character shown ready."""
    check_scenes_can_change(project)
    for scene in scenes:
        # M33 Q6: the end frame is an edit of the current image.
        check_end_frame_not_generating(scene)
        current = scene.current_image
        if current is not None and current.status is ContentStatus.generating:
            raise InvalidTransitionError(
                "The scene's image is being generated; wait until it finishes.",
                details={"scene_id": str(scene.id), "asset_id": str(current.id)},
            )
        if scene.script_status is not ContentStatus.approved:
            raise InvalidTransitionError(
                "Approve the scene script before generating its image.",
                details={"scene_id": str(scene.id)},
            )
        for character in characters_in(project, scene) if needs_ready_characters else []:
            if project.is_cartoon and not has_approved_designs(character):
                raise InvalidTransitionError(
                    f"{character.name} is not ready: approve its main design and every "
                    "turnaround view first.",
                    details={"scene_id": str(scene.id), "character_id": str(character.id)},
                )
            # M34: a library character needs only its main design approved.
            if not project.is_cartoon and not has_approved_main(character):
                raise InvalidTransitionError(
                    f"{character.name} has no approved main design: approve it in your "
                    "library first.",
                    details={"scene_id": str(scene.id), "character_id": str(character.id)},
                )


@dataclass(frozen=True)
class QueuedImages:
    jobs: list[Job]
    # True when only scene 1 could be queued: the others wait for its approved image.
    is_awaiting_reference: bool


async def queue_images(
    session: AsyncSession,
    project: Project,
    *,
    skip_reference: bool = False,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
    estimator: CostEstimator = FREE,
) -> QueuedImages:
    """ "Generate all images": queue a job per scene lacking an image; commits.

    Two steps, so the other scenes get scene 1 as their reference (§8): while scene 1 has
    no approved image, only scene 1 is queued. Pressing the button again after approving
    it queues the rest. `skip_reference` queues every scene at once, without a reference.
    Episode scenes use their characters' design views instead, so every scene is queued at
    once. `project` must be locked.
    """
    check_stage_reached(project, ProjectStage.storyboard)
    if not project.scenes:
        raise InvalidTransitionError("The project has no scenes.")
    if project.is_cartoon:
        skip_reference = True
    first_image = project.scenes[0].current_image
    is_awaiting_reference = not skip_reference and (
        first_image is None or first_image.status is not ContentStatus.approved
    )
    candidates = project.scenes[:1] if is_awaiting_reference else project.scenes
    scenes = [scene for scene in candidates if _needs_image(scene)]
    if not scenes:
        if is_awaiting_reference:
            raise InvalidTransitionError(
                "Approve scene 1's image first; it is the reference for the other scenes.",
                details={"scene_id": str(project.scenes[0].id)},
            )
        raise InvalidTransitionError("Every scene already has an image.")

    assets = await start_image_versions(
        session, project, scenes, max_character_references=max_character_references
    )
    jobs = [_image_job(session, project, asset) for asset in assets]
    await reserve(session, project.series, jobs, estimator)
    await session.commit()
    return QueuedImages(jobs=jobs, is_awaiting_reference=is_awaiting_reference)


async def queue_image_regeneration(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    *,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
    estimator: CostEstimator = FREE,
    instruction: str | None = None,
    reason: RegenerateReason | None = None,
    source_scene_id: uuid.UUID | None = None,
) -> Job:
    """Queue a new image version for one scene; commits. `project` must be locked.

    M36: with a `source_scene_id` (and an `instruction`) the new version is an edit of an
    earlier scene's approved image ("Start from scene N's image"): 422 without an
    instruction, for this or a later scene, or another project's scene; 409 when that scene
    has no approved image.

    With an `instruction` the new version is an edit of the current image: the image model
    gets that image and is asked to change only what the instruction says (409 while the
    scene has no finished image). M33: a `reason` is kept on the job and adds a correction
    line to the prompt."""
    check_stage_reached(project, ProjectStage.storyboard)
    check_reason(reason, IMAGE_REASONS, "an image")
    edited = scene.current_image
    source = _source_image(project, scene, source_scene_id, instruction)
    if source is not None:
        edited = source
    if instruction is not None and (
        edited is None or edited.file_path is None or edited.status is ContentStatus.generating
    ):
        raise InvalidTransitionError(
            "The scene has no finished image to edit.", details={"scene_id": str(scene.id)}
        )
    job = await start_image_regeneration(
        session,
        project,
        scene,
        max_character_references=max_character_references,
        instruction=instruction,
        reason=reason,
        source=source,
    )
    await reserve(session, project.series, [job], estimator)
    await session.commit()
    return job


def _source_image(
    project: Project, scene: Scene, source_scene_id: uuid.UUID | None, instruction: str | None
) -> ImageAsset | None:
    """M36: the earlier scene's approved image a new version starts from (None: none asked)."""
    if source_scene_id is None:
        return None
    if instruction is None:
        raise InvalidInputError(
            "Say what changes from the other scene's image.",
            {"source_scene_id": str(source_scene_id)},
        )
    source_scene = next((item for item in project.scenes if item.id == source_scene_id), None)
    if source_scene is None or source_scene.position >= scene.position:
        raise InvalidInputError(
            "Start from an earlier scene of this project.",
            {"source_scene_id": str(source_scene_id)},
        )
    image = source_scene.current_image
    if image is None or image.file_path is None or image.status is not ContentStatus.approved:
        raise InvalidTransitionError(
            f"Approve scene {source_scene.position + 1}'s image first.",
            details={"source_scene_id": str(source_scene_id)},
        )
    return image


async def start_image_regeneration(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    *,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
    instruction: str | None = None,
    reason: RegenerateReason | None = None,
    source: ImageAsset | None = None,
) -> Job:
    """A new `generating` image version and its job (an edit of the current image with an
    `instruction`); neither reserves nor commits. The caller checked the edit has an
    image."""
    edited = source if source is not None else scene.current_image
    (asset,) = await start_image_versions(
        session, project, [scene], max_character_references=max_character_references
    )
    if instruction is not None and edited is not None:
        asset.prompt_snapshot = build_edit_prompt(
            instruction=instruction,
            aspect_ratio=effective_settings(project).aspect_ratio,
            allow_kit_text=project.allow_kit_text,
        )
    asset.prompt_snapshot = with_correction(asset.prompt_snapshot, image_correction(reason))
    job = _image_job(session, project, asset, edit_of=edited if instruction is not None else None)
    job.payload = {**job.payload, **reason_payload(reason)}
    if source is not None:
        job.payload = {**job.payload, "source_scene_id": str(source.scene_id)}
    return job


# The prompt snapshot of a version the user uploaded instead of generating.
UPLOADED_IMAGE_SNAPSHOT = "Uploaded by the user."


async def upload_scene_image(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    *,
    data: bytes,
    storage: LocalStorage,
    max_bytes: int,
    likeness_consent_at: datetime,
) -> ImageAsset:
    """The user's own image as the scene's new image version, waiting for review; commits.
    M52: `likeness_consent_at` is when the user confirmed that every person in it agreed.
    Like a regeneration it retires the current version (kept on disk) with the usual
    invalidations. PNG, JPEG, or WEBP detected from the content (422 otherwise), at most
    `max_bytes` (413); 409 before the Storyboard stage and whenever a regeneration is."""
    check_stage_reached(project, ProjectStage.storyboard)
    if len(data) > max_bytes:
        raise PayloadTooLargeError(
            f"An image is at most {max_bytes // (1024 * 1024)} MB.",
            {"max_bytes": max_bytes, "bytes": len(data)},
        )
    mime_type = detect_image_mime_type(data)
    if mime_type is None:
        raise InvalidInputError("Upload a PNG, JPEG, or WEBP image.", {"bytes": len(data)})
    (asset,) = await start_image_versions(session, project, [scene], needs_ready_characters=False)
    asset.prompt_snapshot = UPLOADED_IMAGE_SNAPSHOT
    asset.likeness_consent_at = likeness_consent_at
    relative_path = image_path(project.id, scene.id, asset.version, mime_type)
    # No row names this path yet: a file there is a leftover of a failed earlier upload.
    await storage.remove_orphan_file(relative_path)
    await storage_usage.reserve_upload(session, storage, project.owner_id, len(data))
    await storage.write_bytes(relative_path, data)
    asset.file_path = relative_path
    set_asset_status(project, asset, ContentStatus.pending_approval)
    await session.commit()
    return asset


def _image_job(
    session: AsyncSession, project: Project, asset: ImageAsset, *, edit_of: ImageAsset | None = None
) -> Job:
    payload: dict[str, object] = {"scene_id": str(asset.scene_id), "version": asset.version}
    if edit_of is not None:
        payload["edit_of"] = str(edit_of.id)
    else:
        settings = effective_settings(project)
        if settings.is_quality_mode and settings.image_candidates == 2:
            # M33: two candidates drawn; the better checked one becomes current.
            payload["candidates"] = 2
    return create_job(session, project, JobType.generate_image, target_id=asset.id, payload=payload)


def candidate_count(job: Job) -> int:
    """M33: images the job draws (2 with two candidates, never for an edit)."""
    return 2 if job.payload.get("candidates") == 2 and not job.payload.get("edit_of") else 1


async def save_second_candidate(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    first: ImageAsset,
    image: GeneratedImage,
    storage: LocalStorage,
    thumbnail: bytes | None = None,
) -> ImageAsset:
    """M33: the second candidate as a new version that is not current, finished and
    restorable (`draft` with its file), made from the same prompt and references."""
    second = ImageAsset(
        scene_id=scene.id,
        is_current=False,
        prompt_snapshot=first.prompt_snapshot,
        reference_snapshot=list(first.reference_snapshot),
    )
    await add_version(session, second, scene.id)
    relative_path = image_path(project.id, scene.id, second.version, image.mime_type)
    await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, image.data)
    await write_thumbnail(storage, relative_path, thumbnail)
    second.file_path = relative_path
    return second


async def load_edit_reference(
    session: AsyncSession,
    scene: Scene,
    edited_id: uuid.UUID,
    storage: LocalStorage,
    *,
    source_scene_id: uuid.UUID | None = None,
) -> SceneReferences:
    """The image an edit changes: the scene's version it was asked for, or (M36) an earlier
    scene's image it starts from (fails for good when that version or its file is gone)."""
    edited = await session.get(ImageAsset, edited_id)
    owner = source_scene_id if source_scene_id is not None else scene.id
    if edited is None or edited.scene_id != owner or edited.file_path is None:
        raise JobFailed("The image to edit no longer exists.")
    snapshot = [{"type": "image", "id": str(edited.id)}]
    if source_scene_id is not None:
        snapshot.append({"type": "source_scene", "id": str(source_scene_id)})
    return SceneReferences(
        reference_image=await read_image(storage, edited.file_path),
        snapshot=snapshot,
        is_edit=True,
    )


async def produce_image(
    project: Project,
    scene: Scene,
    asset: ImageAsset,
    *,
    image_provider: ImageProvider,
    references: SceneReferences,
) -> GeneratedImage:
    """The provider call for one image version; touches no database state."""
    with log_context(project_id=str(project.id), scene_id=str(scene.id)):
        # Episodes, and (M34) narration scenes showing library characters, send the views
        # first; an edit or a plain narration scene sends one reference image.
        if (project.is_cartoon or references.character_references) and not references.is_edit:
            return await image_provider.generate_image(
                prompt=asset.prompt_snapshot or "",
                aspect_ratio=effective_settings(project).aspect_ratio,
                scene_number=scene.position + 1,
                character_references=references.character_references,
                style_references=references.style_references,
            )
        return await image_provider.generate_image(
            prompt=asset.prompt_snapshot or "",
            aspect_ratio=effective_settings(project).aspect_ratio,
            reference_image=references.reference_image,
            scene_number=scene.position + 1,
        )


async def save_image(
    project: Project,
    scene: Scene,
    asset: ImageAsset,
    image: GeneratedImage,
    storage: LocalStorage,
    *,
    reference_snapshot: Sequence[dict[str, str]] = (),
    thumbnail: bytes | None = None,
) -> None:
    """Write the file (removing a crashed attempt's leftover), record the references sent,
    and move to `pending_approval`. M36: the thumbnail, when made, goes next to it."""
    relative_path = image_path(project.id, scene.id, asset.version, image.mime_type)
    if asset.file_path is None:
        await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, image.data)
    await write_thumbnail(storage, relative_path, thumbnail)
    asset.file_path = relative_path
    asset.reference_snapshot = list(reference_snapshot)
    set_asset_status(project, asset, ContentStatus.pending_approval)


async def generate_images(
    session: AsyncSession,
    project: Project,
    scenes: list[Scene],
    *,
    image_provider: ImageProvider,
    storage: LocalStorage,
    concurrency: int,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
) -> list[ImageAsset]:
    """Create a new image version for each scene, generating them concurrently (CLI).

    Provider calls run in parallel (at most `concurrency` at once); database writes stay
    sequential on the one session. The references are read once, before the calls, so
    scenes generated together with scene 1 get none (episode scenes get their characters'
    design views instead). Failed scenes end as `failed` with `error_message`; commits
    after marking `generating` and again at the end.
    """
    assets = await start_image_versions(
        session, project, scenes, max_character_references=max_character_references
    )
    await session.commit()

    references = [
        await load_scene_references(
            project, scene, storage, max_character_references=max_character_references
        )
        for scene in scenes
    ]
    for asset, scene_references in zip(assets, references, strict=True):
        add_prompt_note(asset, scene_references)
    semaphore = asyncio.Semaphore(concurrency)

    async def generate(
        scene: Scene, asset: ImageAsset, scene_references: SceneReferences
    ) -> GeneratedImage:
        async with semaphore:
            return await produce_image(
                project, scene, asset, image_provider=image_provider, references=scene_references
            )

    results = await asyncio.gather(
        *(
            generate(scene, asset, scene_references)
            for scene, asset, scene_references in zip(scenes, assets, references, strict=True)
        ),
        return_exceptions=True,
    )

    unexpected_error: BaseException | None = None
    for scene, asset, scene_references, result in zip(
        scenes, assets, references, results, strict=True
    ):
        try:
            if isinstance(result, BaseException):
                raise result
            await save_image(
                project,
                scene,
                asset,
                result,
                storage,
                reference_snapshot=scene_references.snapshot,
            )
        except Exception as error:
            with log_context(project_id=str(project.id), scene_id=str(scene.id)):
                logger.warning("Image generation failed: %s", error)
            mark_failed(project, asset, error)
            if not isinstance(error, AppError):
                unexpected_error = unexpected_error or error
    await session.commit()
    if unexpected_error is not None:
        raise unexpected_error
    return assets


def approve_image(project: Project, scene: Scene) -> None:
    image = scene.current_image
    if image is None:
        raise NotFoundError("The scene has no image.", {"scene_id": str(scene.id)})
    set_asset_status(project, image, ContentStatus.approved)


async def approve_scene_image(
    session: AsyncSession,
    scene_id: uuid.UUID,
    *,
    estimator: CostEstimator = FREE,
    clip_context: ClipContext | None = None,
) -> tuple[Project, Scene]:
    """Approve the current image; a lip-sync scene with several characters gets its
    regions detected (M26, best effort), and M36 a scene now ready its clip (when clips
    start early)."""
    project, scene = await get_scene(session, scene_id, for_update=True)
    approve_image(project, scene)
    await queue_detection_if_needed(session, project, scene, estimator)
    await start_ready_clips(session, project, [scene], clip_context)
    await session.commit()
    return project, scene


async def approve_pending_images(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    estimator: CostEstimator = FREE,
    clip_context: ClipContext | None = None,
) -> Project:
    """Approve every scene's current image that waits for review; 409 if none does."""
    project = await get_project(session, project_id, for_update=True)
    pending = [
        scene
        for scene in project.scenes
        if scene.current_image is not None
        and scene.current_image.status is ContentStatus.pending_approval
    ]
    if not pending:
        raise InvalidTransitionError(
            "No scene image waits for approval.", {"project_id": str(project.id)}
        )
    for scene in pending:
        approve_image(project, scene)
        await queue_detection_if_needed(session, project, scene, estimator)
    await start_ready_clips(session, project, pending, clip_context)
    await session.commit()
    return project


async def list_scene_images(session: AsyncSession, scene_id: uuid.UUID) -> list[ImageAsset]:
    """Every image version of the scene, newest first (the project response has only current)."""
    _, scene = await get_scene(session, scene_id)
    return await list_versions(session, ImageAsset, scene.id)


async def restore_scene_image(
    session: AsyncSession, scene_id: uuid.UUID, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older image version current again, back in review; commits.

    The previous current image is invalidated like on regenerate (render and project stage
    follow). 409 while the video renders, before the storyboard stage, or unless the scene
    script is approved; 404 if the version belongs to another scene.
    """
    project, scene = await get_scene(session, scene_id, for_update=True)
    image = await session.get(ImageAsset, asset_id, populate_existing=True)
    if image is None or image.scene_id != scene.id:
        raise NotFoundError(
            "Image version not found for this scene.",
            {"scene_id": str(scene_id), "asset_id": str(asset_id)},
        )
    check_stage_reached(project, ProjectStage.storyboard)
    check_scenes_can_change(project)
    if scene.script_status is not ContentStatus.approved:
        raise InvalidTransitionError(
            "Approve the scene script before restoring an image.",
            details={"scene_id": str(scene.id)},
        )
    invalidations = await restore_version(session, project, scene, image)
    await session.commit()
    return invalidations
