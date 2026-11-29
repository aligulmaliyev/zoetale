"""M33: a narration project's recurring subjects: editing them and what that invalidates.

A subject is `{"id", "name", "description"}` on `projects.recurring_subjects`; a scene lists
the ones its image shows in `scenes.subject_ids`. The image prompt builder adds each shown
subject's description word for word (`storyboard_service.scene_subjects`).
"""

import uuid
from collections.abc import Mapping, Sequence

from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import InvalidInputError
from app.providers.base import MAX_RECURRING_SUBJECTS
from app.services.state_machine import Invalidation, apply_subject_change


def _check_narration(project: Project) -> None:
    if project.is_cartoon:
        raise InvalidInputError(
            "Episodes have no recurring subjects: their cast keeps characters the same.",
            {"project_id": str(project.id)},
        )


def replace_subjects(project: Project, sent: Sequence[Mapping[str, object]]) -> list[Invalidation]:
    """Replace the whole list; an entry with an `id` keeps it (422 for an id the project
    does not have). A subject whose name or description changed, or that is gone, sends
    the image of every scene showing it to draft (409 while one of them is generating);
    a deleted subject leaves the scenes' lists. Does not commit."""
    _check_narration(project)
    current = {subject["id"]: subject for subject in project.recurring_subjects}
    subjects: list[dict[str, str]] = []
    names: set[str] = set()
    for entry in sent:
        raw_id = entry.get("id")
        subject_id = str(raw_id) if raw_id is not None else str(uuid.uuid4())
        if raw_id is not None and subject_id not in current:
            raise InvalidInputError("Unknown recurring subject.", {"id": subject_id})
        if any(subject["id"] == subject_id for subject in subjects):
            raise InvalidInputError("A recurring subject is listed twice.", {"id": subject_id})
        name = str(entry.get("name", "")).strip()
        description = str(entry.get("description", "")).strip()
        if not name or not description:
            raise InvalidInputError("Give every recurring subject a name and a description.")
        if name.casefold() in names:
            raise InvalidInputError("Give every recurring subject its own name.", {"name": name})
        names.add(name.casefold())
        subjects.append({"id": subject_id, "name": name, "description": description})
    if len(subjects) > MAX_RECURRING_SUBJECTS:
        raise InvalidInputError(
            f"A project has at most {MAX_RECURRING_SUBJECTS} recurring subjects.",
            {"count": len(subjects)},
        )
    kept = {subject["id"]: subject for subject in subjects}
    changed = {
        subject_id
        for subject_id, old in current.items()
        if subject_id not in kept
        or (kept[subject_id]["name"], kept[subject_id]["description"])
        != (old["name"], old["description"])
    }
    affected = [scene for scene in project.scenes if changed & set(scene.subject_ids)]
    invalidations = apply_subject_change(project, affected)
    removed = set(current) - set(kept)
    for scene in project.scenes:
        if removed & set(scene.subject_ids):
            scene.subject_ids = [item for item in scene.subject_ids if item not in removed]
    project.recurring_subjects = subjects
    return invalidations


def set_scene_subjects(
    project: Project, scene: Scene, subject_ids: Sequence[uuid.UUID]
) -> list[Invalidation]:
    """The subjects a scene's image shows (422 for an id the project does not have); a
    change sends its image to draft (409 while it is generating). Stored in the project's
    order. Does not commit."""
    _check_narration(project)
    known = [subject["id"] for subject in project.recurring_subjects]
    wanted = {str(subject_id) for subject_id in subject_ids}
    unknown = sorted(wanted - set(known))
    if unknown:
        raise InvalidInputError("Unknown recurring subject.", {"ids": unknown})
    if wanted == set(scene.subject_ids):
        return []
    invalidations = apply_subject_change(project, [scene])
    scene.subject_ids = [subject_id for subject_id in known if subject_id in wanted]
    return invalidations
