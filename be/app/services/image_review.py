"""The check of a generated scene image (M32, `plans/milestones/M32/M32-decisions.md` 5).

Every scene image the image job makes (new, regenerated, or edited; not uploads) gets a
`review_scene_image` job (`IMAGE_REVIEW_ENABLED`), queued in the same transaction: one
multimodal text call that says what a viewer would notice (characters missing or extra,
a speaker's face hidden, text in the picture, the wrong style) and, for an episode scene
with several characters, where each one is (M26's boxes, saved with M26's rules). It
replaces the separate box detection for new images; "Detect again" stays.

Best effort, like the M26 detection it replaces: reserved like other text work and
skipped past the series budget or without a usable text engine; a failed check never
touches the image (the job has no target model). Approval never depends on it.

M33 (`plans/milestones/M33/M33-decisions.md` 8-10): more codes (anatomy, physics, identity,
composition),
each issue `minor` or `major`, and up to two approved identity references. With quality
mode on, a version with a major issue gets **one** automatic edit; with two candidates the
better checked one becomes current first. Never twice: the fixed version records the
edit's job in the same transaction, and an automatic edit's check never fixes again.
"""

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CastLook, CharacterView, ClipSource, ContentStatus, ImageKind, JobType
from app.db.models.asset import ImageAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.errors import BudgetExceededError, InvalidTransitionError
from app.providers.base import (
    MAX_REVIEW_REFERENCES,
    CastMember,
    ImageReview,
    ImageReviewScene,
    ReviewReference,
    TextProvider,
)
from app.services.asset_versions import restore_version
from app.services.character_regions import needs_regions, save_found_regions, scene_speakers
from app.services.character_service import read_image
from app.services.job_service import create_job
from app.services.project_loading import get_project, get_scene
from app.services.project_settings import effective_settings
from app.services.spending import (
    CostEstimator,
    check_budget,
    image_review_estimate,
    reserve,
    scene_image_estimate,
)
from app.services.state_machine import check_scenes_can_change
from app.services.storyboard_service import (
    DEFAULT_MAX_CHARACTER_REFERENCES,
    LIBRARY_LOOK_REVIEW_NOTE,
    build_edit_prompt,
    cast_look,
    characters_in,
    check_can_start_images,
    scene_subjects,
    start_image_regeneration,
)
from app.storage.local import LocalStorage

logger = logging.getLogger(__name__)


async def queue_review(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    *,
    estimator: CostEstimator,
    is_auto_fix: bool = False,
    candidates: list[str] | None = None,
) -> Job | None:
    """Called by the image job when a version is saved (the caller commits): queue its
    check. Skipped (logged) past the series' spending limit; never fails the image.
    `is_auto_fix`: the version is an automatic fix (its check never fixes again);
    `candidates`: the two candidate versions (M33), compared when both are checked."""
    try:
        await check_budget(
            session, project.series, image_review_estimate(estimator), owner_id=project.owner_id
        )
    except BudgetExceededError as error:
        logger.info("Image %s not checked: %s", image.id, error.message)
        return None
    job = create_job(
        session,
        project,
        JobType.review_scene_image,
        target_id=image.id,
        payload={
            "scene_id": str(scene.id),
            "character_ids": [str(character_id) for character_id in scene.character_ids],
            # What the image had when queued: boxes edited meanwhile are never overwritten.
            "previous": image.character_regions,
            "is_auto_fix": is_auto_fix,
            **({"candidates": candidates} if candidates else {}),
        },
    )
    await reserve(session, project.series, [job], estimator)
    return job


def _speakers_on_screen(scene: Scene, shown: list[uuid.UUID]) -> set[uuid.UUID]:
    """The shown characters whose faces must be visible: they speak in a scene planned
    as dialogue on screen, or lip-synced."""
    if not (scene.has_dialogue_on_screen or scene.clip_source is ClipSource.lip_sync):
        return set()
    return scene_speakers(scene) & set(shown)


async def _identity_references(
    project: Project, scene: Scene, characters: list[Any], storage: LocalStorage
) -> list[ReviewReference]:
    """M33: at most two approved images the checked one must match: narration, scene 1's
    image when this other scene shows a recurring subject; episodes (and M34 a narration
    scene showing library characters), the approved main design of the first two
    characters shown."""
    references: list[ReviewReference] = []
    if project.is_cartoon or characters:
        for character in characters[:MAX_REVIEW_REFERENCES]:
            main = character.current_design(CharacterView.main)
            if main is not None and main.status is ContentStatus.approved and main.file_path:
                references.append(
                    ReviewReference(
                        label=f"{character.name}, main design",
                        image=await read_image(storage, main.file_path),
                    )
                )
        return references
    first = project.scenes[0] if project.scenes else None
    if first is None or first is scene or not scene.subject_ids:
        return references
    image = first.current_image
    if image is not None and image.status is ContentStatus.approved and image.file_path:
        names = ", ".join(name for name, _ in scene_subjects(project, first))
        label = f"scene 1, showing {names}" if names else "scene 1"
        references.append(
            ReviewReference(label=label, image=await read_image(storage, image.file_path))
        )
    return references


def review_score(review: dict[str, Any] | None) -> int:
    """M33: how bad a checked version is (a major issue counts 3, a minor 1)."""
    issues = (review or {}).get("issues", [])
    return sum(3 if issue.get("severity") == "major" else 1 for issue in issues)


def scene_story(scene: Scene) -> str:
    """M36: what is said in the scene: its narration, or its lines (speaker-less text)."""
    if scene.narration.strip():
        return scene.narration.strip()
    return " ".join(line.text.strip() for line in scene.lines if line.text.strip())


def _is_checked(image: ImageAsset) -> bool:
    return image.review is not None and "job_id" in image.review


async def review_image(
    session: AsyncSession,
    job: Job,
    *,
    text_provider: TextProvider,
    storage: LocalStorage,
    estimator: CostEstimator | None = None,
    max_character_references: int = DEFAULT_MAX_CHARACTER_REFERENCES,
) -> None:
    """Check the image version (read first, no lock held during the call), then store the
    issues on it and, for an episode scene with several characters, the boxes (M26's
    rules: never over an edit, not while the lip-sync clip generates)."""
    if job.project_id is None or job.target_id is None:
        raise ValueError(f"Job {job.id} has no project or image.")
    project = await get_project(session, job.project_id)
    image = await session.get(ImageAsset, job.target_id)
    if image is None or image.file_path is None:
        return
    scene = next((scene for scene in project.scenes if scene.id == image.scene_id), None)
    if scene is None:
        return
    cast = {character.id: character for character in project.scene_cast}
    character_ids = [uuid.UUID(value) for value in job.payload.get("character_ids", [])]
    characters = [cast[character_id] for character_id in character_ids if character_id in cast]
    speakers = _speakers_on_screen(scene, character_ids)
    scene_image = await read_image(storage, image.file_path)
    # M33 Q6: an end frame is checked against the end state it shows; it brings no boxes
    # and is never fixed automatically.
    is_end_frame = image.kind is ImageKind.end_frame
    description = scene.end_state if is_end_frame else scene.image_prompt
    settings = effective_settings(project)
    subjects = scene_subjects(project, scene)
    references = await _identity_references(project, scene, characters, storage)
    await session.commit()

    review = await text_provider.review_scene_image(
        scene=ImageReviewScene(
            image=scene_image,
            scene_description=description,
            style_prompt=settings.style_prompt,
            characters=[
                CastMember(
                    name=character.name,
                    personality=character.personality,
                    visual_description=(
                        f"{character.visual_description.strip()} {LIBRARY_LOOK_REVIEW_NOTE}"
                        if cast_look(project, character.id) is CastLook.library
                        else character.visual_description
                    ),
                )
                for character in characters
            ],
            speakers=[character.name for character in characters if character.id in speakers],
            subjects=subjects,
            references=references,
            story="" if is_end_frame else scene_story(scene),
            has_background_crowd=scene.has_background_crowd,
            allow_kit_text=project.allow_kit_text,
        )
    )

    project, scene = await get_scene(session, image.scene_id, for_update=True)
    image = await session.get(ImageAsset, job.target_id, populate_existing=True)
    if image is None:
        return
    image.review = _stored_review(job, image, review)
    result: dict[str, Any] = {"issue_count": len(review.issues)}
    if characters and needs_regions(project, scene) and not is_end_frame:
        reason = save_found_regions(job, project, scene, image, characters, review.detected())
        result["are_regions_saved"] = reason is None
        if reason is not None:
            result["regions_reason"] = reason
    if estimator is not None and not is_end_frame:
        result |= await _after_check(
            session,
            job,
            project,
            scene,
            image,
            estimator=estimator,
            max_character_references=max_character_references,
        )
    job.result = result


def _stored_review(job: Job, image: ImageAsset, review: ImageReview) -> dict[str, Any]:
    """The check's issues, keeping what the version already records (M33: a fix queued
    from it, whether it is a fix or a candidate)."""
    stored = dict(image.review or {})
    stored["issues"] = [
        # M36: a missing prop is never more than a small flaw; M37: nor an open edge.
        {**issue.model_dump(), "severity": "minor"}
        if issue.code in MINOR_ONLY_CODES
        else issue.model_dump()
        for issue in review.issues
    ]
    stored["job_id"] = str(job.id)
    if job.payload.get("is_auto_fix"):
        stored["is_auto_fix"] = True
    return stored


async def _after_check(
    session: AsyncSession,
    job: Job,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    *,
    estimator: CostEstimator,
    max_character_references: int,
) -> dict[str, Any]:
    """M33: with two candidates, choose once both are checked; then, in quality mode, the
    automatic fix of the chosen (or only) version. Runs under the scene's lock; the
    runner commits it with the check."""
    result: dict[str, Any] = {}
    chosen: ImageAsset | None = image
    pair = [uuid.UUID(value) for value in job.payload.get("candidates", [])]
    if len(pair) == 2:
        chosen = await _choose_candidate(session, project, scene, pair)
        result["candidate_chosen"] = str(chosen.id) if chosen is not None else None
    if chosen is None or job.payload.get("is_auto_fix"):
        return result
    if not effective_settings(project).is_quality_mode:
        return result
    fix = await _queue_auto_fix(
        session,
        project,
        scene,
        chosen,
        estimator=estimator,
        max_character_references=max_character_references,
    )
    if fix is not None:
        result["auto_fix"] = fix
    return result


async def _choose_candidate(
    session: AsyncSession, project: Project, scene: Scene, pair: list[uuid.UUID]
) -> ImageAsset | None:
    """Once both candidates are checked (and not chosen before), the one with the lower
    score stays or becomes current (the first wins a tie), through the restore path, if
    the user has not acted meanwhile. Returns the chosen version, or None while one is
    unchecked or after an earlier choice."""
    first = await session.get(ImageAsset, pair[0], populate_existing=True)
    second = await session.get(ImageAsset, pair[1], populate_existing=True)
    if first is None or second is None or not (_is_checked(first) and _is_checked(second)):
        return None
    if "candidate" in (first.review or {}):
        return None
    first_score, second_score = review_score(first.review), review_score(second.review)
    winner = second if second_score < first_score else first
    if winner is second:
        is_untouched = (
            first.is_current
            and first.status is ContentStatus.pending_approval
            and not second.is_current
            and second.status is ContentStatus.draft
        )
        try:
            if not is_untouched:
                raise InvalidTransitionError("The user acted on the candidates.")
            check_scenes_can_change(project)
            await restore_version(session, project, scene, second)
        except InvalidTransitionError as error:
            logger.info("Candidate %s kept as it is: %s", first.id, error.message)
            winner = first
    for version, score in ((first, first_score), (second, second_score)):
        version.review = {
            **(version.review or {}),
            "candidate": {"score": score, "is_chosen": version is winner},
        }
    return winner


async def _queue_auto_fix(
    session: AsyncSession,
    project: Project,
    scene: Scene,
    image: ImageAsset,
    *,
    estimator: CostEstimator,
    max_character_references: int,
) -> dict[str, Any] | None:
    """One edit of a version whose check found a major issue, still current and waiting
    for review, never fixed before; reserved like any image. Skipped (and recorded on
    the version) past the budget or when the scenes cannot change. Returns what happened,
    or None when no fix is due."""
    review = image.review or {}
    majors = [issue for issue in review.get("issues", []) if issue.get("severity") == "major"]
    # M36: a cast member drawn in the project's style that came out in another style is
    # fixed even when the check called it minor.
    restyle = restyle_names(project, scene)
    is_restyle = bool(restyle) and any(
        issue.get("code") == "style_mismatch" for issue in review.get("issues", [])
    )
    # M37: an open edge (minor) is reframed too: it is where a stranger walks into the clip.
    is_reframe = any(issue.get("code") == "open_edge" for issue in review.get("issues", []))
    if (
        not (majors or is_restyle or is_reframe)
        or "auto_fix_job_id" in review
        or "auto_fix_skipped" in review
        or review.get("is_auto_fix")
        or not image.is_current
        or image.status is not ContentStatus.pending_approval
    ):
        return None
    settings = effective_settings(project)
    instruction = auto_fix_instruction(
        [issue for issue in majors if not (is_restyle and issue.get("code") == "style_mismatch")],
        restyle=restyle_instruction(restyle, settings.style_prompt) if is_restyle else "",
        reframe=is_reframe,
    )
    edit_prompt = build_edit_prompt(
        instruction=instruction,
        aspect_ratio=settings.aspect_ratio,
        allow_kit_text=project.allow_kit_text,
    )
    try:
        # Everything that could refuse is checked before anything is created.
        check_can_start_images(project, [scene])
        await check_budget(
            session,
            project.series,
            scene_image_estimate(
                estimator, prompt_chars=len(edit_prompt), is_episode=project.is_cartoon
            ),
            owner_id=project.owner_id,
        )
    except (InvalidTransitionError, BudgetExceededError) as error:
        skipped = "budget" if isinstance(error, BudgetExceededError) else "blocked"
        logger.info("Image %s not fixed automatically: %s", image.id, error.message)
        image.review = {**review, "auto_fix_skipped": skipped}
        return {"skipped": skipped}
    fix = await start_image_regeneration(
        session,
        project,
        scene,
        max_character_references=max_character_references,
        instruction=instruction,
    )
    fix.payload = {**fix.payload, "is_auto_fix": True, "fixed_from": str(image.id)}
    await reserve(session, project.series, [fix], estimator)
    image.review = {**review, "auto_fix_job_id": str(fix.id)}
    return {"job_id": str(fix.id)}


def auto_fix_instruction(
    majors: list[dict[str, Any]], *, restyle: str = "", reframe: bool = False
) -> str:
    """The edit instruction of an automatic fix: the major issues, nothing else (M36: the
    restyle of cast members first; M37: the reframe of an open edge)."""
    problems = " ".join(str(issue.get("detail", "")).strip() for issue in majors)
    parts = [
        restyle,
        REFRAME_INSTRUCTION if reframe else "",
        f"Fix only these problems: {problems}" if problems else "",
    ]
    return " ".join(part for part in parts if part)[:500]


# M37: the fix of an `open_edge` image.
REFRAME_INSTRUCTION = (
    "Reframe tighter: fill the empty area at the edge with wall or furniture, close any "
    "open door; keep the character, pose, and style."
)
# Issues the check may never call major.
MINOR_ONLY_CODES = frozenset({"missing_prop", "open_edge"})


def restyle_names(project: Project, scene: Scene) -> list[str]:
    """M36: the narration cast members the scene shows that are drawn in the project's
    style (`project_style`); a style mismatch of the image is theirs to fix."""
    return [
        character.name
        for character in characters_in(project, scene)
        if cast_look(project, character.id) is CastLook.project_style
    ]


def restyle_instruction(names: list[str], style_prompt: str) -> str:
    """M36: "Draw {name} in this video's style" as an edit instruction (at most 500
    characters, the style cut first)."""
    who = " and ".join(names)
    head = f"Redraw {who} in this style: "
    tail = "; keep everything else."
    return head + style_prompt.strip()[: max(0, 500 - len(head) - len(tail))] + tail
