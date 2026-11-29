"""M36: how long a project's clips still take (`GET /projects/{id}/clips/eta`).

Each active `generate_clip` job is in one of three states: waiting for one of our slots
(`VIDEO_CONCURRENCY`, the per-engine limit), in RunPod's queue, or running. Its time left
is the estimated GPU time of its segments still to make, less what RunPod reports the
current one has run. The project's ETA simulates our slots: running clips hold theirs,
waiting ones take the first slot to free up, in queue order. Other projects' clips share
the slots too; the ETA leaves them out (it is an estimate, shown as such).
"""

import heapq
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobType, VideoOperationStatus, VideoProviderName
from app.db.models.asset import VideoClipAsset
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.video_operation import VideoOperation
from app.services.animation_service import ClipContext, segment_output_ms
from app.services.job_service import ACTIVE_JOB_STATUSES

type ClipState = Literal["waiting_for_slot", "in_queue", "running"]

RUNPOD_IN_QUEUE = "IN_QUEUE"


@dataclass(frozen=True)
class ClipEta:
    scene_id: uuid.UUID
    clip_id: uuid.UUID
    job_id: uuid.UUID
    provider: VideoProviderName
    state: ClipState
    elapsed_seconds: int
    remaining_seconds: int


@dataclass(frozen=True)
class ProjectEta:
    clips: list[ClipEta]
    # When the last one should be done (seconds from now); None: nothing active.
    eta_seconds: int | None


def simulate(clips: list[ClipEta], slots: dict[VideoProviderName, int]) -> int | None:
    """Seconds until every clip is done: running and queued-on-RunPod clips hold a slot
    each; waiting clips take the first slot of their engine to free up, in order (pure)."""
    if not clips:
        return None
    free_at: dict[VideoProviderName, list[float]] = {}
    for clip in clips:
        if clip.state != "waiting_for_slot":
            heapq.heappush(free_at.setdefault(clip.provider, []), float(clip.remaining_seconds))
    end = max((max(times) for times in free_at.values() if times), default=0.0)
    for clip in clips:
        if clip.state != "waiting_for_slot":
            continue
        times = free_at.setdefault(clip.provider, [])
        limit = max(1, slots.get(clip.provider, 1))
        start = heapq.heappop(times) if len(times) >= limit else 0.0
        done = start + clip.remaining_seconds
        heapq.heappush(times, done)
        end = max(end, done)
    return round(end)


async def project_eta(session: AsyncSession, project: Project, context: ClipContext) -> ProjectEta:
    """Every active clip job of the project, in queue order, with the project's ETA."""
    jobs = list(
        await session.scalars(
            select(Job)
            .where(
                Job.project_id == project.id,
                Job.job_type == JobType.generate_clip,
                Job.status.in_(ACTIVE_JOB_STATUSES),
            )
            .order_by(Job.created_at, Job.run_after)
        )
    )
    targets = [job.target_id for job in jobs if job.target_id is not None]
    clips = {
        clip.id: clip
        for clip in await session.scalars(
            select(VideoClipAsset).where(VideoClipAsset.id.in_(targets))
        )
    }
    operations: dict[uuid.UUID, list[VideoOperation]] = {}
    for operation in await session.scalars(
        select(VideoOperation)
        .where(VideoOperation.clip_asset_id.in_(targets))
        .order_by(VideoOperation.segment_index)
    ):
        operations.setdefault(operation.clip_asset_id, []).append(operation)

    now = datetime.now(UTC)
    pricing = context.estimator.video_pricing
    found: list[ClipEta] = []
    for job in jobs:
        clip = clips.get(job.target_id) if job.target_id is not None else None
        provider = context.video_providers.by_name(clip.provider) if clip is not None else None
        if clip is None or provider is None:
            continue
        segments = segment_output_ms(clip, provider)
        done = {
            op.segment_index
            for op in operations.get(clip.id, [])
            if op.status is VideoOperationStatus.succeeded
        }
        current = next(
            (
                op
                for op in operations.get(clip.id, [])
                if op.segment_index not in done and op.status is not VideoOperationStatus.failed
            ),
            None,
        )
        left_ms = 0
        for index, output_ms in enumerate(segments):
            if index in done:
                continue
            gpu_ms = pricing.estimated_gpu_ms(clip.provider, output_ms)
            if current is not None and index == current.segment_index:
                gpu_ms = max(gpu_ms - (current.execution_ms or 0), 0)
            left_ms += gpu_ms
        state: ClipState
        if current is None or current.status is VideoOperationStatus.starting:
            state = "waiting_for_slot" if current is None else "in_queue"
        elif current.provider_status == RUNPOD_IN_QUEUE:
            state = "in_queue"
        else:
            state = "running"
        since = (current.started_at if current is not None else None) or job.created_at
        found.append(
            ClipEta(
                scene_id=clip.scene_id,
                clip_id=clip.id,
                job_id=job.id,
                provider=clip.provider,
                state=state,
                elapsed_seconds=max(0, round((now - since).total_seconds())),
                remaining_seconds=round(left_ms / 1000),
            )
        )
    animation = context.animation
    slots = {
        clip.provider: min(
            animation.concurrency,
            animation.engine_concurrency.get(clip.provider, animation.concurrency),
        )
        for clip in found
    }
    return ProjectEta(clips=found, eta_seconds=simulate(found, slots))
