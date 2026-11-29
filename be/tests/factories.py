"""Build in-memory project graphs for tests. Tests may set statuses directly to arrange state."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import object_session

from app.db.base import FIRST_ADMIN_ID
from app.db.enums import (
    REFERENCE_VIEW_ORDER,
    AmbientMode,
    ApiKeyStatus,
    CharacterView,
    ContentStatus,
    MouthMotion,
    MusicMode,
    ProjectFormat,
    ProjectStage,
    TtsProviderName,
    VideoProviderName,
    VideoResolution,
)
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.character import Character
from app.db.models.dialogue_line import DialogueLine
from app.db.models.episode_character import EpisodeCharacter
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.db.models.series import Series
from app.db.models.user_api_key import UserApiKey

# Every row a factory makes belongs to the first admin (the API test clients act as it).
TEST_OWNER_ID = FIRST_ADMIN_ID


def make_project(stage: ProjectStage = ProjectStage.script) -> Project:
    return Project(
        owner_id=TEST_OWNER_ID,
        title="Test project",
        topic="Volcanoes",
        language="en-US",
        voice_name="Kore",
        tts_provider=TtsProviderName.gemini,
        aspect_ratio="16:9",
        target_duration_seconds=30,
        style_prompt="watercolor",
        narration_style="",
        video_resolution=VideoResolution.p720,
        mouth_motion=MouthMotion.closed,
        ambient_mode=AmbientMode.drop,
        stage=stage,
        series=None,
        # Initialised explicitly: an untouched collection would lazy-load after flush,
        # which async SQLAlchemy does not allow.
        scenes=[],
        cast_links=[],
        library_cast_links=[],
        render_assets=[],
        current_render=None,
        music_tracks=[],
    )


def add_scene(project: Project, script_status: ContentStatus = ContentStatus.approved) -> Scene:
    scene = Scene(
        position=len(project.scenes),
        narration="Lava flows.",
        image_prompt="A glowing lava river at night",
        script_status=script_status,
        image_assets=[],
        audio_assets=[],
        clip_assets=[],
        current_image=None,
        current_audio=None,
        current_clip=None,
        current_end_frame=None,
    )
    project.scenes.append(scene)
    return scene


def _add_to_session_of(
    owner: Scene | Project | Character | DialogueLine,
    asset: ImageAsset
    | AudioAsset
    | RenderAsset
    | CharacterDesignAsset
    | LineAudioAsset
    | VideoClipAsset,
) -> None:
    """Linked through the backref, which never loads the owner's (lazy="raise") version list.

    That does not cascade the new asset into the session, so a loaded owner adds it here.
    """
    session = object_session(owner)
    if session is not None:
        session.add(asset)


def add_image(
    scene: Scene, status: ContentStatus, *, version: int = 1, is_current: bool = True
) -> ImageAsset:
    image = ImageAsset(version=version, is_current=is_current, status=status, scene=scene)
    _add_to_session_of(scene, image)
    if is_current:
        scene.current_image = image
    return image


def add_audio(
    scene: Scene, status: ContentStatus, *, version: int = 1, is_current: bool = True
) -> AudioAsset:
    audio = AudioAsset(version=version, is_current=is_current, status=status, scene=scene)
    _add_to_session_of(scene, audio)
    if is_current:
        scene.current_audio = audio
    return audio


def add_clip(
    scene: Scene,
    status: ContentStatus,
    *,
    version: int = 1,
    is_current: bool = True,
    segment_seconds: list[int] | None = None,
    target_duration_ms: int = 3000,
) -> VideoClipAsset:
    """A clip made from the scene's current image (which gets an id now if it has none)."""
    image = scene.current_image
    reference: list[dict[str, str]] = []
    if image is not None:
        if image.id is None:
            image.id = uuid.uuid4()
        reference = [{"type": "scene_image", "id": str(image.id)}]
    clip = VideoClipAsset(
        id=uuid.uuid4(),
        version=version,
        is_current=is_current,
        status=status,
        scene=scene,
        reference_snapshot=reference,
        provider=VideoProviderName.placeholder,
        model="placeholder",
        resolution=VideoResolution.p720,
        segment_seconds=segment_seconds or [4],
        target_duration_ms=target_duration_ms,
        estimated_cost_usd=Decimal(0),
    )
    _add_to_session_of(scene, clip)
    if is_current:
        scene.current_clip = clip
    return clip


def add_render(project: Project, status: ContentStatus, *, version: int = 1) -> RenderAsset:
    render = RenderAsset(version=version, is_current=True, status=status, project=project)
    _add_to_session_of(project, render)
    project.current_render = render
    return render


def make_completed_project(scene_count: int = 2) -> Project:
    """Every scene script, image, audio and the render approved; stage completed."""
    project = make_project(ProjectStage.completed)
    for _ in range(scene_count):
        scene = add_scene(project)
        add_image(scene, ContentStatus.approved)
        add_audio(scene, ContentStatus.approved)
        add_clip(scene, ContentStatus.approved)
    add_render(project, ContentStatus.approved)
    return project


# --- Series and episodes -------------------------------------------------------------------


def make_series() -> Series:
    return Series(
        owner_id=TEST_OWNER_ID,
        id=uuid.uuid4(),
        title="Test series",
        world_description="A small seaside town.",
        tone="warm, funny",
        target_audience="children 4-7",
        language="en-US",
        aspect_ratio="16:9",
        style_prompt="watercolor",
        tts_provider=TtsProviderName.gemini,
        voice_name="Kore",
        narration_style="",
        target_episode_duration_seconds=30,
        is_subtitles_enabled=False,
        characters=[],
        style_images=[],
        music_tracks=[],
        locations=[],
    )


def add_character(
    series: Series,
    name: str,
    voice_name: str = "Puck",
    *,
    design_status: ContentStatus | None = ContentStatus.approved,
) -> Character:
    """A series character; with `design_status`, its main design and every turnaround
    view exist with that status (approved: the character is ready)."""
    character = Character(
        id=uuid.uuid4(),
        series_id=series.id,
        position=len(series.characters),
        name=name,
        personality="",
        visual_description=f"{name}, drawn simply.",
        voice_name=voice_name,
        voice_style="",
        design_assets=[],
        current_designs=[],
        photos=[],
    )
    series.characters.append(character)
    if design_status is not None:
        for view in REFERENCE_VIEW_ORDER:
            add_design(character, view, design_status)
    return character


def add_design(
    character: Character,
    view: CharacterView,
    status: ContentStatus,
    *,
    version: int = 1,
    is_current: bool = True,
) -> CharacterDesignAsset:
    design = CharacterDesignAsset(
        id=uuid.uuid4(),
        view=view,
        version=version,
        is_current=is_current,
        status=status,
        reference_snapshot=[],
        character=character,
    )
    _add_to_session_of(character, design)
    if is_current:
        character.current_designs = [
            other for other in character.current_designs if other.view is not view
        ] + [design]
    return design


def make_episode(
    series: Series, cast: list[Character], stage: ProjectStage = ProjectStage.script
) -> Project:
    project = Project(
        id=uuid.uuid4(),
        owner_id=series.owner_id,
        title="Test episode",
        topic="A day at the beach",
        format=ProjectFormat.cartoon,
        series=series,
        series_id=series.id,
        music_mode=MusicMode.series,
        stage=stage,
        scenes=[],
        cast_links=[
            EpisodeCharacter(character_id=character.id, position=position)
            for position, character in enumerate(cast)
        ],
        library_cast_links=[],
        render_assets=[],
        current_render=None,
        music_tracks=[],
    )
    return project


def add_cartoon_scene(
    project: Project,
    characters: list[Character],
    script_status: ContentStatus = ContentStatus.approved,
) -> Scene:
    """An episode scene showing `characters`, with no lines yet (see add_line)."""
    scene = Scene(
        position=len(project.scenes),
        narration="",
        image_prompt="Two friends in a park",
        script_status=script_status,
        image_assets=[],
        audio_assets=[],
        clip_assets=[],
        current_image=None,
        current_audio=None,
        current_clip=None,
        current_end_frame=None,
        lines=[],
        character_links=[
            SceneCharacter(character_id=character.id, position=position)
            for position, character in enumerate(characters)
        ],
    )
    project.scenes.append(scene)
    return scene


def add_line(scene: Scene, character: Character | None, text: str = "Hello.") -> DialogueLine:
    """A line spoken by `character` (None: the narrator)."""
    line = DialogueLine(
        position=len(scene.lines),
        character_id=character.id if character is not None else None,
        text=text,
        style="",
        audio_assets=[],
        current_audio=None,
    )
    scene.lines.append(line)
    return line


def add_line_audio(
    line: DialogueLine, status: ContentStatus, *, version: int = 1, is_current: bool = True
) -> LineAudioAsset:
    audio = LineAudioAsset(version=version, is_current=is_current, status=status, line=line)
    _add_to_session_of(line, audio)
    if is_current:
        line.current_audio = audio
    return audio


def make_completed_episode() -> tuple[Series, Project, Character, Character]:
    """A series with two ready characters and a completed episode casting both: two scenes
    showing both; scene 1 has a narrator line, then one line each; every script, image,
    line audio and the render approved."""
    series = make_series()
    ada = add_character(series, "Ada", "Kore")
    max_ = add_character(series, "Max", "Puck")
    project = make_episode(series, [ada, max_], ProjectStage.completed)
    for index in range(2):
        scene = add_cartoon_scene(project, [ada, max_])
        add_image(scene, ContentStatus.approved)
        speakers = [None, ada, max_] if index == 0 else [ada, max_]
        for speaker in speakers:
            add_line_audio(add_line(scene, speaker), ContentStatus.approved)
        add_clip(scene, ContentStatus.approved)
    add_render(project, ContentStatus.approved)
    return series, project, ada, max_


def make_api_key(
    user_id: uuid.UUID = TEST_OWNER_ID,
    last4: str = "1234",
    status: ApiKeyStatus = ApiKeyStatus.active,
) -> UserApiKey:
    """A stored key row (its ciphertext is a stand-in: tests that decrypt save a key
    through the API instead)."""
    return UserApiKey(
        id=uuid.uuid4(),
        user_id=user_id,
        ciphertext=b"ciphertext",
        nonce=b"n" * 12,
        wrapped_data_key=b"w" * 60,
        master_key_id="k1",
        last4=last4,
        status=status,
        validated_at=datetime.now(UTC),
    )


def details_of(response: Any) -> dict[str, Any]:
    """An error response's `details` without the request id every error carries (M41)."""
    details: dict[str, Any] = dict(response.json()["error"]["details"])
    details.pop("request_id", None)
    return details
