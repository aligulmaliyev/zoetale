"""Load a project graph (scenes, their assets and lines, cast, renders) or a series graph
(characters and their design views, style images, episodes in progress) for reading or
for a change.

A change loads with `for_update=True`: the row is locked until the transaction ends, so
requests and job handlers that change the same project or series run one after another.
Lock order: a series row before any of its episode rows (`get_series_scope`,
`get_episode_with_series`), so series-level and episode-level changes never deadlock.
`populate_existing` refreshes objects already in the session, so a reload after waiting
for the lock (or after a long provider call) sees the latest committed state.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ProjectStage
from app.db.models.character import Character
from app.db.models.dialogue_line import DialogueLine
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.scene import Scene
from app.db.models.series import Series
from app.errors import InvalidTransitionError, NotFoundError
from app.services.ownership import only_visible
from app.services.state_machine import SeriesScope


async def get_project(
    session: AsyncSession, project_id: uuid.UUID, *, for_update: bool = False
) -> Project:
    """The project (404 for another user's, like a missing one)."""
    statement = only_visible(
        select(Project).where(Project.id == project_id).execution_options(populate_existing=True),
        Project.owner_id,
    )
    if for_update:
        statement = statement.with_for_update(of=Project)
    project = (await session.execute(statement)).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found.", {"project_id": str(project_id)})
    return project


async def get_scene(
    session: AsyncSession, scene_id: uuid.UUID, *, for_update: bool = False
) -> tuple[Project, Scene]:
    """The scene and its project; `for_update` locks the project row."""
    project_id = await session.scalar(
        only_visible(
            select(Scene.project_id).join(Project).where(Scene.id == scene_id), Project.owner_id
        )
    )
    if project_id is None:
        raise NotFoundError("Scene not found.", {"scene_id": str(scene_id)})
    project = await get_project(session, project_id, for_update=for_update)
    scene = next((scene for scene in project.scenes if scene.id == scene_id), None)
    if scene is None:
        raise NotFoundError("Scene not found.", {"scene_id": str(scene_id)})
    return project, scene


async def get_series(
    session: AsyncSession, series_id: uuid.UUID, *, for_update: bool = False
) -> Series:
    """The series (404 for another user's, like a missing one)."""
    statement = only_visible(
        select(Series).where(Series.id == series_id).execution_options(populate_existing=True),
        Series.owner_id,
    )
    if for_update:
        statement = statement.with_for_update(of=Series)
    series = (await session.execute(statement)).scalar_one_or_none()
    if series is None:
        raise NotFoundError("Series not found.", {"series_id": str(series_id)})
    return series


async def get_series_scope(
    session: AsyncSession, series_id: uuid.UUID, *, for_update: bool = False
) -> SeriesScope:
    """The series and its episodes in progress (not `completed`); with `for_update`, the
    series row and then those episode rows (in id order) are locked. M34: a library also
    brings the narration projects in progress that cast one of its characters (locked
    after the library, in id order; a narration request never locks the library)."""
    series = await get_series(session, series_id, for_update=for_update)
    statement = (
        select(Project)
        .where(Project.series_id == series.id, Project.stage != ProjectStage.completed)
        .order_by(Project.id)
        .execution_options(populate_existing=True)
    )
    if for_update:
        statement = statement.with_for_update(of=Project)
    episodes = list((await session.scalars(statement)).all())
    narration_projects: list[Project] = []
    if series.is_library:
        casting = (
            select(ProjectCharacter.project_id)
            .join(Character, Character.id == ProjectCharacter.character_id)
            .where(Character.series_id == series.id)
        )
        narration = (
            select(Project)
            .where(
                Project.series_id.is_(None),
                Project.stage != ProjectStage.completed,
                Project.id.in_(casting),
            )
            .order_by(Project.id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            narration = narration.with_for_update(of=Project)
        narration_projects = list((await session.scalars(narration)).all())
    return SeriesScope(series=series, episodes=episodes, narration_projects=narration_projects)


async def get_character(
    session: AsyncSession, character_id: uuid.UUID, *, for_update: bool = False
) -> tuple[SeriesScope, Character]:
    """The character and its series scope; `for_update` locks the series and its episodes
    in progress."""
    series_id = await session.scalar(
        only_visible(
            select(Character.series_id).join(Series).where(Character.id == character_id),
            Series.owner_id,
        )
    )
    if series_id is None:
        raise NotFoundError("Character not found.", {"character_id": str(character_id)})
    scope = await get_series_scope(session, series_id, for_update=for_update)
    character = next((item for item in scope.series.characters if item.id == character_id), None)
    if character is None:
        raise NotFoundError("Character not found.", {"character_id": str(character_id)})
    return scope, character


async def get_episode_with_series(
    session: AsyncSession, project_id: uuid.UUID
) -> tuple[Series, Project]:
    """An episode and its series, both locked (series first, see the lock order)."""
    found = (
        await session.execute(
            only_visible(
                select(Project.series_id).where(Project.id == project_id), Project.owner_id
            )
        )
    ).one_or_none()
    if found is None:
        raise NotFoundError("Project not found.", {"project_id": str(project_id)})
    series_id = found[0]
    if series_id is None:
        project = await get_project(session, project_id)
        raise InvalidTransitionError(
            "Only episodes of a series have a cast.", {"project_id": str(project.id)}
        )
    series = await get_series(session, series_id, for_update=True)
    return series, await get_project(session, project_id, for_update=True)


async def get_line(
    session: AsyncSession, line_id: uuid.UUID, *, for_update: bool = False
) -> tuple[Project, Scene, DialogueLine]:
    """The dialogue line, its scene, and its project; `for_update` locks the project row."""
    scene_id = await session.scalar(
        only_visible(
            select(DialogueLine.scene_id)
            .join(Scene, Scene.id == DialogueLine.scene_id)
            .join(Project, Project.id == Scene.project_id)
            .where(DialogueLine.id == line_id),
            Project.owner_id,
        )
    )
    if scene_id is None:
        raise NotFoundError("Line not found.", {"line_id": str(line_id)})
    project, scene = await get_scene(session, scene_id, for_update=for_update)
    line = next((item for item in scene.lines if item.id == line_id), None)
    if line is None:
        raise NotFoundError("Line not found.", {"line_id": str(line_id)})
    return project, scene, line
