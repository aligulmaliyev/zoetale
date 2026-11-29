"""Series characters: add, edit, delete, design views (main + turnaround), readiness,
and voice previews.

Each change locks the series and its episodes in progress (`get_character`), validates
through the state machine, and commits. A character is ready for episodes when its main
design and every turnaround view are approved and its voice is valid (derived).
"""

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    REFERENCE_VIEW_ORDER,
    TURNAROUND_VIEWS,
    CharacterLikeness,
    CharacterSource,
    CharacterView,
    ContentStatus,
    JobStatus,
    JobType,
)
from app.db.models.asset import CharacterDesignAsset
from app.db.models.character import Character
from app.db.models.episode_character import EpisodeCharacter
from app.db.models.job import Job
from app.db.models.project_character import ProjectCharacter
from app.db.models.series import Series
from app.errors import AppError, InvalidInputError, InvalidTransitionError, NotFoundError
from app.logging_config import log_context
from app.media.thumbnails import write_thumbnail
from app.prompts.loader import load_prompt
from app.providers.base import (
    MAX_CHARACTERS_PER_SERIES,
    NARRATOR_SPEAKER,
    AspectRatio,
    GeneratedImage,
    ImageProvider,
    SynthesizedAudio,
    TtsProvider,
)
from app.providers.factory import is_platform_tts
from app.providers.placeholder_text import primary_language
from app.services.asset_versions import (
    list_versions,
    mark_failed,
    restore_version,
    start_new_version,
)
from app.services.design_description import queue_description_if_needed
from app.services.designed_voices import release_candidates, sync_designed_voices
from app.services.job_service import create_job
from app.services.photo_images import upright_photo
from app.services.project_loading import get_character, get_series_scope
from app.services.project_settings import parse_aspect_ratio
from app.services.spending import FREE, CostEstimator, reserve
from app.services.state_machine import (
    Invalidation,
    SeriesScope,
    apply_character_edit,
    check_character_design_can_change,
    set_asset_status,
)
from app.services.voice_service import TtsProviders, pick_character_voices
from app.storage.local import (
    LocalStorage,
    character_design_path,
    character_dir_path,
    mime_type_for_path,
    voice_preview_path,
)

logger = logging.getLogger(__name__)

UPDATABLE_FIELDS = frozenset(
    {
        "name",
        "personality",
        "visual_description",
        "voice_name",
        "voice_style",
        "style_prompt",
        # M37
        "speech_pace",
        "likeness",
    }
)
# The sample a voice preview speaks when the user gives no text, per language.
_PREVIEW_TEMPLATES = {
    "en": "Hi, I'm {name}. This is how I sound.",
    "az": "Salam, mən {name}. Səsim belədir.",
    "ru": "Привет, я {name}. Вот так звучит мой голос.",
    "tr": "Merhaba, ben {name}. Sesim böyle.",
}
# The angle each turnaround view asks for (`character_turnaround.md`).
_VIEW_DESCRIPTIONS = {
    CharacterView.three_quarter: "a three-quarter view, turned about 45 degrees to its left",
    CharacterView.side: "a side view (profile), facing left",
    CharacterView.back: "a back view, facing away from the viewer",
}


# --- Readiness ----------------------------------------------------------------------------


def approved_views(character: Character) -> list[CharacterView]:
    """The views whose current version is approved, in reference order."""
    return [
        view
        for view in REFERENCE_VIEW_ORDER
        if (asset := character.current_design(view)) is not None
        and asset.status is ContentStatus.approved
    ]


def has_approved_main(character: Character) -> bool:
    """M34: the current main design is approved (enough for a narration project)."""
    main = character.current_design(CharacterView.main)
    return main is not None and main.status is ContentStatus.approved


def has_approved_designs(character: Character) -> bool:
    """The main design and every turnaround view are approved."""
    return len(approved_views(character)) == len(REFERENCE_VIEW_ORDER)


def is_character_ready(character: Character, series: Series, tts_providers: TtsProviders) -> bool:
    """Ready for episodes: every design view approved and a valid voice of the series'
    provider."""
    return has_approved_designs(character) and tts_providers.provider(
        series.tts_provider
    ).is_valid_voice(character.voice_name)


def check_character_ready(
    character: Character, series: Series, tts_providers: TtsProviders
) -> None:
    """409 unless the character is ready (cast members must be)."""
    if not is_character_ready(character, series, tts_providers):
        raise InvalidTransitionError(
            f"{character.name} is not ready: approve the main design and every turnaround "
            "view, and give it a voice of the series' TTS provider.",
            details={"character_id": str(character.id)},
        )


async def narration_casts_of(
    session: AsyncSession, character_ids: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    """M34: the narration projects (completed included) whose cast holds one of the
    characters."""
    if not character_ids:
        return []
    return list(
        await session.scalars(
            select(ProjectCharacter.project_id)
            .where(ProjectCharacter.character_id.in_(character_ids))
            .distinct()
            .order_by(ProjectCharacter.project_id)
        )
    )


# --- Add, edit, delete ----------------------------------------------------------------------


def _check_name(series: Series, name: str, *, exclude: Character | None = None) -> str:
    """The trimmed name; 422 if it is reserved or another character already has it."""
    trimmed = name.strip()
    if trimmed.casefold() == NARRATOR_SPEAKER:
        raise InvalidInputError(
            f"'{NARRATOR_SPEAKER}' is reserved for narrator lines.", {"name": trimmed}
        )
    taken = {
        character.name.casefold() for character in series.characters if character is not exclude
    }
    if trimmed.casefold() in taken:
        raise InvalidInputError("Another character already has this name.", {"name": trimmed})
    return trimmed


def _renumber(series: Series) -> None:
    for position, character in enumerate(series.characters):
        character.position = position


def check_room(series: Series, library_max_characters: int) -> None:
    """409 when the series (M29: or the library, at its own limit) is full."""
    limit = library_max_characters if series.is_library else MAX_CHARACTERS_PER_SERIES
    if len(series.characters) >= limit:
        where = "Your character library" if series.is_library else "A series"
        raise InvalidTransitionError(
            f"{where} has at most {limit} characters.",
            {"series_id": str(series.id), "limit": limit},
        )


def new_character(
    series: Series,
    *,
    name: str,
    personality: str,
    visual_description: str,
    voice_name: str,
    voice_style: str,
    style_prompt: str | None = None,
    source: CharacterSource = CharacterSource.described,
    max_characters: int = MAX_CHARACTERS_PER_SERIES,
) -> Character:
    """A new character, last in the (locked) series; does not commit. 409 in a full series
    (a library: `max_characters`); 422 for a taken name, or a style prompt outside a
    library. The voice must already be checked."""
    check_room(series, max_characters)
    if style_prompt is not None and not series.is_library:
        raise InvalidInputError(
            "Only library characters have their own style; a series character is drawn in "
            "the series' style.",
            {"series_id": str(series.id)},
        )
    character = Character(
        position=len(series.characters),
        name=_check_name(series, name),
        personality=personality,
        visual_description=visual_description,
        voice_name=voice_name,
        voice_style=voice_style,
        style_prompt=style_prompt,
        source=source,
        design_assets=[],
        current_designs=[],
        photos=[],
    )
    series.characters.append(character)
    return character


async def add_character(
    session: AsyncSession,
    series_id: uuid.UUID,
    *,
    name: str,
    personality: str,
    visual_description: str,
    voice_name: str | None,
    voice_style: str,
    tts_providers: TtsProviders,
    style_prompt: str | None = None,
    library_max_characters: int = MAX_CHARACTERS_PER_SERIES,
) -> tuple[Series, Character]:
    """Add a character (last). Nothing is invalidated: episodes use only their cast.

    `voice_name` None picks a default voice of the series' provider that nobody in the
    series uses yet. 409 at `MAX_CHARACTERS_PER_SERIES` (M29: a library at
    `library_max_characters`); 422 for a taken name or a voice that is not one of the
    series' TTS provider.
    """
    scope = await get_series_scope(session, series_id, for_update=True)
    series = scope.series
    if voice_name is None:
        voice_name = await default_voice(series, tts_providers)
    tts_providers.check_voice(series.tts_provider, voice_name)
    character = new_character(
        series,
        name=name,
        personality=personality,
        visual_description=visual_description,
        voice_name=voice_name,
        voice_style=voice_style,
        style_prompt=style_prompt,
        max_characters=library_max_characters,
    )
    await session.commit()
    return series, character


async def default_voice(series: Series, tts_providers: TtsProviders) -> str:
    """A voice of the series' provider that no character (nor the narrator) uses yet."""
    voices = await tts_providers.list_voices(series.tts_provider, series.language)
    taken = [character.voice_name for character in series.characters]
    unused = [voice for voice in voices if voice.short_name not in taken]
    (picked,) = pick_character_voices(
        ["neutral"], unused or voices, narrator_voice=series.voice_name
    )
    return picked


async def update_character(
    session: AsyncSession,
    character_id: uuid.UUID,
    changes: dict[str, Any],
    *,
    tts_providers: TtsProviders,
) -> tuple[SeriesScope, Character, list[Invalidation]]:
    """Edit a character; returns what became stale in the episodes in progress (see
    `apply_character_edit`). A new voice must be one of the series' TTS provider (422)."""
    unknown = set(changes) - UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"Not updatable: {sorted(unknown)}")
    scope, character = await get_character(session, character_id, for_update=True)
    if "style_prompt" in changes and not scope.series.is_library:
        raise InvalidInputError(
            "Only library characters have their own style; change the series' style instead.",
            {"character_id": str(character_id)},
        )
    if "name" in changes:
        changes["name"] = _check_name(scope.series, changes["name"], exclude=character)
    changed = {key: value for key, value in changes.items() if getattr(character, key) != value}
    if "voice_name" in changed:
        tts_providers.check_voice(scope.series.tts_provider, changed["voice_name"])

    invalidations = apply_character_edit(
        scope,
        character,
        is_visual_changed="visual_description" in changed,
        is_voice_changed=bool({"voice_name", "voice_style", "speech_pace"} & set(changed)),
        is_name_changed="name" in changed,
    )
    for key, value in changed.items():
        setattr(character, key, value)
    if "voice_name" in changed:
        # A voice picked by hand has no design description; a designed voice it replaced
        # is released if nobody else uses it.
        character.voice_design_prompt = None
        await sync_designed_voices(session)
    await session.commit()
    return scope, character, invalidations


async def delete_character(
    session: AsyncSession, character_id: uuid.UUID, *, storage: LocalStorage
) -> None:
    """Delete a character and its files. 409 while it is in any episode's cast or (M34, a
    library character) any narration project's cast, completed ones included, or while one
    of its design views is being generated."""
    scope, character = await get_character(session, character_id, for_update=True)
    narration_ids = await narration_casts_of(session, [character.id])
    if narration_ids:
        raise InvalidTransitionError(
            "The character is in the cast of a narration project; remove it there first, "
            "or archive it instead.",
            details={
                "character_id": str(character.id),
                "project_ids": [str(project_id) for project_id in narration_ids],
            },
        )
    cast_project_ids = list(
        await session.scalars(
            select(EpisodeCharacter.project_id).where(EpisodeCharacter.character_id == character.id)
        )
    )
    if cast_project_ids:
        raise InvalidTransitionError(
            "The character is in the cast of an episode; remove it from the cast first, "
            "or archive it instead.",
            details={
                "character_id": str(character.id),
                "project_ids": [str(project_id) for project_id in cast_project_ids],
            },
        )
    generating = [
        asset for asset in character.current_designs if asset.status is ContentStatus.generating
    ]
    if generating:
        raise InvalidTransitionError(
            "A design view is being generated; wait until it finishes.",
            details={"asset_ids": [str(asset.id) for asset in generating]},
        )
    series = scope.series
    await release_candidates(session, character_id=character.id)
    series.characters.remove(character)
    _renumber(series)
    await sync_designed_voices(session)
    await session.commit()
    await storage.remove_dir(character_dir_path(series.id, character_id))


async def set_archived(
    session: AsyncSession, character_id: uuid.UUID, *, is_archived: bool
) -> None:
    """Archive or unarchive a character; commits. Nothing is invalidated: an archived
    character stays in the episodes that cast it, but cannot join a cast (new episodes
    included) until it is unarchived. Archiving an archived character changes nothing."""
    _, character = await get_character(session, character_id, for_update=True)
    if is_archived and character.archived_at is None:
        character.archived_at = datetime.now(UTC)
    elif not is_archived:
        character.archived_at = None
    await session.commit()


def check_can_join_cast(character: Character, series: Series, tts_providers: TtsProviders) -> None:
    """409 unless the character is ready and not archived."""
    if character.archived_at is not None:
        raise InvalidTransitionError(
            f"{character.name} is archived; unarchive it to add it to a cast.",
            details={"character_id": str(character.id)},
        )
    check_character_ready(character, series, tts_providers)


# --- Design views ---------------------------------------------------------------------------


def build_main_design_prompt(
    *,
    style_prompt: str,
    name: str,
    visual_description: str,
    aspect_ratio: AspectRatio,
    reference_note: str = "",
) -> str:
    """Character + style + main-design rules (front view, full body, neutral pose); M29:
    `reference_note` says what the character references show (photos, a library design)."""
    orientation = "landscape" if aspect_ratio == "16:9" else "portrait"
    rules = load_prompt("character_image").format(
        aspect_ratio=aspect_ratio, orientation=orientation
    )
    if reference_note:
        rules = f"{reference_note}\n\n{rules}"
    return _join_prompt(name, visual_description, style_prompt, rules)


def design_style(series: Series, character: Character) -> str:
    """M29: a library character is drawn in its own style; everyone else in the series'."""
    if series.is_library:
        return character.style_prompt or ""
    return series.style_prompt


# M37: how a main design drawn from photos looks (`characters.likeness`; null = realistic 3D).
LIKENESS_LINES = {
    CharacterLikeness.stylised: (
        "Likeness: stylised. Simplify the shapes in the style, but keep the face recognisable."
    ),
    CharacterLikeness.realistic_3d: (
        "Likeness: realistic 3D. True-to-life proportions, normal-sized eyes, realistic skin "
        "with soft stylisation; never cartoon-sized eyes or a big head."
    ),
    CharacterLikeness.photoreal: (
        "Likeness: photoreal. A true-to-life person with real proportions, eyes, and skin, "
        "as in a photograph, on the plain background."
    ),
}


def likeness_line(character: Character) -> str:
    return LIKENESS_LINES[character.likeness or CharacterLikeness.realistic_3d]


def main_reference_note(character: Character) -> str:
    """What the main design's character references are (M29): the user's photos, or the
    library views a copy was made from; empty when it has none."""
    if character.photos:
        return f"{load_prompt('character_photo_reference')}\n{likeness_line(character)}"
    if character.library_snapshot:
        return load_prompt("character_library_reference")
    return ""


def build_turnaround_prompt(
    *,
    style_prompt: str,
    name: str,
    visual_description: str,
    aspect_ratio: AspectRatio,
    view: CharacterView,
) -> str:
    """Character + style + the turnaround rules for one angle."""
    orientation = "landscape" if aspect_ratio == "16:9" else "portrait"
    rules = load_prompt("character_turnaround").format(
        view_description=_VIEW_DESCRIPTIONS[view],
        aspect_ratio=aspect_ratio,
        orientation=orientation,
    )
    return _join_prompt(name, visual_description, style_prompt, rules)


def _join_prompt(name: str, visual_description: str, style_prompt: str, rules: str) -> str:
    parts = [
        f"Character: {name.strip()}. {visual_description.strip()}",
        f"Style: {style_prompt.strip()}" if style_prompt.strip() else "",
        rules,
    ]
    return "\n\n".join(part for part in parts if part)


def _needs_design(character: Character, view: CharacterView) -> bool:
    asset = character.current_design(view)
    return asset is None or asset.status in (ContentStatus.draft, ContentStatus.failed)


def _check_main_approved(character: Character) -> None:
    main = character.current_design(CharacterView.main)
    if main is None or main.status is not ContentStatus.approved:
        raise InvalidTransitionError(
            "Approve the main design first; the turnaround is made from it.",
            details={"character_id": str(character.id)},
        )


async def start_design_version(
    session: AsyncSession, scope: SeriesScope, character: Character, view: CharacterView
) -> CharacterDesignAsset:
    """Create a `generating` version of one view; does not commit.

    409 for a turnaround view unless the main design is approved, and while a new version
    would make something stale as it finishes (see `check_character_design_can_change`).
    """
    series = scope.series
    aspect_ratio = parse_aspect_ratio(series.aspect_ratio)
    if view is CharacterView.main:
        prompt = build_main_design_prompt(
            style_prompt=design_style(series, character),
            name=character.name,
            visual_description=character.visual_description,
            aspect_ratio=aspect_ratio,
            reference_note=main_reference_note(character),
        )
    else:
        _check_main_approved(character)
        prompt = build_turnaround_prompt(
            style_prompt=design_style(series, character),
            name=character.name,
            visual_description=character.visual_description,
            aspect_ratio=aspect_ratio,
            view=view,
        )
    check_character_design_can_change(scope, character, view)
    asset = CharacterDesignAsset(view=view, prompt_snapshot=prompt, reference_snapshot=[])
    return await start_new_version(session, scope, character, asset)


async def start_photo_design_version(
    session: AsyncSession, scope: SeriesScope, character: Character, *, photo_id: uuid.UUID
) -> CharacterDesignAsset:
    """M29: a `generating` main version made from one of the user's photos as it is (by an
    `import_character_photo` job); does not commit. The caller checks it may change."""
    asset = CharacterDesignAsset(
        view=CharacterView.main,
        prompt_snapshot=f"The user's photo {photo_id}, as it is.",
        reference_snapshot=[],
    )
    return await start_new_version(session, scope, character, asset)


async def queue_design(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    view: CharacterView,
    *,
    estimator: CostEstimator = FREE,
) -> Job:
    """Queue a new version of one view (also the first one); commits. `scope` must be
    locked. 409 past the series' spending limit."""
    asset = await start_design_version(session, scope, character, view)
    job = design_job(session, scope.series, asset)
    await reserve(session, scope.series, [job], estimator)
    await session.commit()
    return job


async def queue_turnaround(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    *,
    estimator: CostEstimator = FREE,
) -> list[Job]:
    """Queue every turnaround view lacking one (none, draft, or failed); commits.

    409 unless the main design is approved, or if there is nothing to queue.
    """
    _check_main_approved(character)
    views = [view for view in TURNAROUND_VIEWS if _needs_design(character, view)]
    if not views:
        raise InvalidTransitionError(
            "Every turnaround view already exists.", {"character_id": str(character.id)}
        )
    jobs = [
        design_job(
            session, scope.series, await start_design_version(session, scope, character, view)
        )
        for view in views
    ]
    await reserve(session, scope.series, jobs, estimator)
    await session.commit()
    return jobs


def design_job(session: AsyncSession, series: Series, asset: CharacterDesignAsset) -> Job:
    return create_job(
        session,
        series,
        JobType.generate_character_design,
        target_id=asset.id,
        payload={
            "character_id": str(asset.character_id),
            "view": asset.view.value,
            "version": asset.version,
        },
    )


async def load_design_references(
    session: AsyncSession,
    series: Series,
    character: Character,
    asset: CharacterDesignAsset,
    storage: LocalStorage,
) -> tuple[list[GeneratedImage], list[GeneratedImage], list[dict[str, str]]]:
    """The references of one design version, read when its generation starts: the approved
    main design (turnaround views only), M29: for a main design the user's photos (made
    upright) or else the library views a copy was made from, and the series' style images.
    Returns character references, style references, and the snapshot of what was sent.

    A turnaround view whose main design is no longer approved raises (never an
    unapproved or older version is sent).
    """
    character_references: list[GeneratedImage] = []
    snapshot: list[dict[str, str]] = []
    if asset.view is CharacterView.main:
        if character.photos:
            for photo in character.photos:
                character_references.append(await upright_photo(photo, storage))
                snapshot.append({"type": "character_photo", "id": str(photo.id)})
        else:
            for entry in character.library_snapshot or []:
                library_design = await session.get(CharacterDesignAsset, uuid.UUID(entry["id"]))
                if library_design is None or library_design.file_path is None:
                    continue
                character_references.append(await read_image(storage, library_design.file_path))
                snapshot.append({"type": "library_design", "id": entry["id"]})
    else:
        main = character.current_design(CharacterView.main)
        if main is None or main.status is not ContentStatus.approved or main.file_path is None:
            raise InvalidTransitionError(
                "The main design is no longer approved; regenerate this view after approving "
                "a main design.",
                details={"character_id": str(character.id)},
            )
        character_references.append(await read_image(storage, main.file_path))
        snapshot.append({"type": "character_design", "id": str(main.id)})
    style_references, style_snapshot = await load_style_references(series, storage)
    return character_references, style_references, snapshot + style_snapshot


async def load_style_references(
    series: Series, storage: LocalStorage
) -> tuple[list[GeneratedImage], list[dict[str, str]]]:
    """The series' style reference images, in order, and their snapshot entries."""
    images = [await read_image(storage, image.file_path) for image in series.style_images]
    snapshot = [{"type": "style_image", "id": str(image.id)} for image in series.style_images]
    return images, snapshot


async def read_image(storage: LocalStorage, relative_path: str) -> GeneratedImage:
    data = await storage.read_bytes(relative_path)
    return GeneratedImage(data=data, mime_type=mime_type_for_path(relative_path))


async def produce_design(
    series: Series,
    asset: CharacterDesignAsset,
    *,
    image_provider: ImageProvider,
    character_references: Sequence[GeneratedImage],
    style_references: Sequence[GeneratedImage],
) -> GeneratedImage:
    """The provider call for one design version; touches no database state."""
    with log_context(series_id=str(series.id)):
        return await image_provider.generate_image(
            prompt=asset.prompt_snapshot or "",
            aspect_ratio=parse_aspect_ratio(series.aspect_ratio),
            character_references=character_references,
            style_references=style_references,
        )


async def save_design(
    scope: SeriesScope,
    character: Character,
    asset: CharacterDesignAsset,
    image: GeneratedImage,
    reference_snapshot: list[dict[str, str]],
    storage: LocalStorage,
    thumbnail: bytes | None = None,
) -> None:
    """Write the file (removing a crashed attempt's leftover) and move to `pending_approval`
    (M36: with its thumbnail next to it, when made)."""
    relative_path = character_design_path(
        scope.series.id, character.id, asset.view.value, asset.version, image.mime_type
    )
    if asset.file_path is None:
        await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, image.data)
    await write_thumbnail(storage, relative_path, thumbnail)
    asset.file_path = relative_path
    asset.reference_snapshot = reference_snapshot
    set_asset_status(scope, asset, ContentStatus.pending_approval)


async def generate_designs(
    session: AsyncSession,
    scope: SeriesScope,
    character: Character,
    views: Sequence[CharacterView],
    *,
    image_provider: ImageProvider,
    storage: LocalStorage,
) -> list[CharacterDesignAsset]:
    """A new version of each view, one at a time (CLI). Pass `main` alone first and
    approve it before the turnaround views. Failed ones end as `failed` with
    `error_message`; commits after each step."""
    assets: list[CharacterDesignAsset] = []
    for view in views:
        asset = await start_design_version(session, scope, character, view)
        await session.commit()
        assets.append(asset)
        try:
            character_references, style_references, snapshot = await load_design_references(
                session, scope.series, character, asset, storage
            )
            image = await produce_design(
                scope.series,
                asset,
                image_provider=image_provider,
                character_references=character_references,
                style_references=style_references,
            )
            await save_design(scope, character, asset, image, snapshot, storage)
        except Exception as error:
            logger.warning("Character design generation failed: %s", error)
            mark_failed(scope, asset, error)
            await session.commit()
            if not isinstance(error, AppError):
                raise
            continue
        await session.commit()
    return assets


def approve_design_view(scope: SeriesScope, character: Character, view: CharacterView) -> None:
    asset = character.current_design(view)
    if asset is None:
        raise NotFoundError(
            f"The character has no {view.value} design.", {"character_id": str(character.id)}
        )
    set_asset_status(scope, asset, ContentStatus.approved)


async def approve_design(
    session: AsyncSession,
    character_id: uuid.UUID,
    view: CharacterView,
    *,
    estimator: CostEstimator = FREE,
) -> tuple[SeriesScope, Character]:
    """M34b: an approved main design of a character without a look description queues its
    description (best effort, `design_description`)."""
    scope, character = await get_character(session, character_id, for_update=True)
    approve_design_view(scope, character, view)
    if view is CharacterView.main:
        await queue_description_if_needed(session, scope.series, character, estimator)
    await session.commit()
    return scope, character


async def list_designs(
    session: AsyncSession, character_id: uuid.UUID, view: CharacterView
) -> list[CharacterDesignAsset]:
    """Every version of one view, newest first."""
    _, character = await get_character(session, character_id)
    return await list_versions(session, CharacterDesignAsset, character.id, view=view)


async def restore_design(
    session: AsyncSession, character_id: uuid.UUID, view: CharacterView, asset_id: uuid.UUID
) -> list[Invalidation]:
    """Make an older version of a view current again, back in review; commits.

    The previous current version is invalidated like on regenerate (a main design takes
    its turnaround with it; the images of the character's scenes follow). A turnaround
    view needs an approved main design.
    """
    scope, character = await get_character(session, character_id, for_update=True)
    asset = await session.get(CharacterDesignAsset, asset_id, populate_existing=True)
    if asset is None or asset.character_id != character.id or asset.view is not view:
        raise NotFoundError(
            "Design version not found for this character and view.",
            {"character_id": str(character_id), "view": view.value, "asset_id": str(asset_id)},
        )
    if view is not CharacterView.main:
        _check_main_approved(character)
    check_character_design_can_change(scope, character, view)
    invalidations = await restore_version(session, scope, character, asset)
    await session.commit()
    return invalidations


# --- Voice previews ---------------------------------------------------------------------


def default_preview_text(series: Series, character: Character) -> str:
    template = _PREVIEW_TEMPLATES.get(primary_language(series.language), _PREVIEW_TEMPLATES["en"])
    return template.format(name=character.name)


async def queue_voice_preview(
    session: AsyncSession,
    series: Series,
    character: Character,
    *,
    text: str | None,
    tts_providers: TtsProviders,
    estimator: CostEstimator = FREE,
) -> Job:
    """Queue a sample of the character's voice (not a versioned asset); commits.

    The voice and style are taken now, so the sample matches what the user picked. 409
    when the series' TTS provider is not available.
    """
    tts_providers.check_available(series.tts_provider)
    job = create_job(
        session,
        series,
        JobType.preview_voice,
        target_id=character.id,
        payload={
            "text": text or default_preview_text(series, character),
            "voice": character.voice_name,
            "style": character.voice_style,
            "tts_provider": series.tts_provider.value,
        },
        # M28: an ElevenLabs sample is paid by the platform (role checked, no key).
        platform_engine=is_platform_tts(series.tts_provider),
    )
    await reserve(session, series, [job], estimator)
    await session.commit()
    return job


async def produce_voice_preview(job: Job, *, tts_provider: TtsProvider) -> SynthesizedAudio:
    """The TTS call of a preview job, from its payload; touches no database state."""
    style = str(job.payload.get("style") or "")
    return await tts_provider.synthesize(
        text=str(job.payload["text"]), voice=str(job.payload["voice"]), style=style or None
    )


async def save_voice_preview(
    series: Series, character: Character, job: Job, audio: SynthesizedAudio, storage: LocalStorage
) -> None:
    """Write the sample; a crashed attempt's leftover (the job never succeeded) is removed."""
    relative_path = voice_preview_path(series.id, character.id, job.id)
    await storage.remove_orphan_file(relative_path)
    await storage.write_bytes(relative_path, audio.audio_mp3)


async def get_voice_preview_path(
    session: AsyncSession, storage: LocalStorage, character_id: uuid.UUID, job_id: uuid.UUID
) -> str:
    """The stored sample of a finished preview job of this character (404 otherwise)."""
    scope, character = await get_character(session, character_id)
    job = await session.get(Job, job_id)
    if (
        job is None
        or job.job_type is not JobType.preview_voice
        or job.target_id != character.id
        or job.status is not JobStatus.succeeded
    ):
        raise NotFoundError(
            "No finished voice preview with this id for the character.",
            {"character_id": str(character_id), "job_id": str(job_id)},
        )
    relative_path = voice_preview_path(scope.series.id, character.id, job.id)
    if not await storage.exists(relative_path):
        raise NotFoundError("The voice preview file is missing.", {"job_id": str(job_id)})
    return relative_path
