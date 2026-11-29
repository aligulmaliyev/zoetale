"""M36: the price of every paid button and what each stage still costs ("To finish").

The same estimate functions as the reservations (`spending`), so the price shown is the
price reserved. A free engine (a placeholder) gives 0, and the interface then shows none.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.db.enums import ContentStatus
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.services.animation_service import ClipContext, estimate_project
from app.services.end_frame_service import end_frame_cost
from app.services.project_settings import effective_settings
from app.services.spending import CostEstimator, scene_image_estimate
from app.services.state_machine import uses_end_frame

# The image prompt is sent with the style, the frame, and the no-text rules.
_IMAGE_PROMPT_EXTRA_CHARS = 400
# A design view's prompt: the style, the look, and the view's rules.
_DESIGN_PROMPT_CHARS = 1200
_DESIGN_REFERENCE_IMAGES = 4
_NEEDS_WORK = (None, ContentStatus.draft, ContentStatus.failed)


@dataclass(frozen=True)
class SceneEstimates:
    scene_id: uuid.UUID
    image_usd: Decimal
    end_frame_usd: Decimal | None
    speech_usd: Decimal
    # Episodes: each line's speech.
    line_usd: dict[uuid.UUID, Decimal]


@dataclass(frozen=True)
class ProjectEstimates:
    scenes: list[SceneEstimates]
    storyboard_usd: Decimal
    voiceover_usd: Decimal
    animation_usd: Decimal

    @property
    def total_usd(self) -> Decimal:
        return self.storyboard_usd + self.voiceover_usd + self.animation_usd


def _status(asset: object) -> ContentStatus | None:
    return getattr(asset, "status", None)


def scene_estimates(project: Project, scene: Scene, estimator: CostEstimator) -> SceneEstimates:
    settings = effective_settings(project)
    candidates = settings.image_candidates if settings.is_quality_mode else 1
    image = scene_image_estimate(
        estimator,
        prompt_chars=len(settings.style_prompt)
        + len(scene.image_prompt)
        + _IMAGE_PROMPT_EXTRA_CHARS,
        is_episode=project.is_cartoon,
        candidates=candidates,
    )
    line_usd = {
        line.id: estimator.tts(text_chars=len(line.text), provider=settings.tts_provider)
        for line in scene.lines
    }
    speech = (
        sum(line_usd.values(), Decimal(0))
        if project.is_cartoon
        else estimator.tts(text_chars=len(scene.narration), provider=settings.tts_provider)
    )
    return SceneEstimates(
        scene_id=scene.id,
        image_usd=image,
        end_frame_usd=(
            end_frame_cost(project, scene, estimator) if uses_end_frame(scene) else None
        ),
        speech_usd=speech,
        line_usd=line_usd if project.is_cartoon else {},
    )


def _missing_speech(project: Project, scene: Scene, estimates: SceneEstimates) -> Decimal:
    if project.is_cartoon:
        return sum(
            (
                estimates.line_usd[line.id]
                for line in scene.lines
                if _status(line.current_audio) in _NEEDS_WORK
            ),
            Decimal(0),
        )
    return estimates.speech_usd if _status(scene.current_audio) in _NEEDS_WORK else Decimal(0)


def project_estimates(project: Project, context: ClipContext) -> ProjectEstimates:
    estimator = context.estimator
    scenes = [scene_estimates(project, scene, estimator) for scene in project.scenes]
    storyboard = Decimal(0)
    voiceover = Decimal(0)
    for scene, estimates in zip(project.scenes, scenes, strict=True):
        if _status(scene.current_image) in _NEEDS_WORK:
            storyboard += estimates.image_usd
        voiceover += _missing_speech(project, scene, estimates)
    animation = sum(
        (item.cost_usd for item in estimate_project(project, context, scope="missing")),
        Decimal(0),
    )
    return ProjectEstimates(
        scenes=scenes,
        storyboard_usd=storyboard,
        voiceover_usd=voiceover,
        animation_usd=animation,
    )


def design_view_usd(estimator: CostEstimator) -> Decimal:
    """One character design view (main or turnaround)."""
    return estimator.image(
        prompt_chars=_DESIGN_PROMPT_CHARS, reference_images=_DESIGN_REFERENCE_IMAGES
    )
