"""A clip's sound (foley) on the platform's own RunPod endpoint (M31, `WORKER_ENGINE=foley`).

The worker (`runpod-worker/`, MMAudio) reads the finished clip, presigned in object storage,
and uploads the sound as FLAC to a presigned PUT URL. Like the clip engines it is billed by
compute time, started once (`/run` retried only on 429), polled, and cancelled when given
up; the operation name has the same shape (`runpod:{endpoint_id}:{job_id}:{token}`).
"""

import logging
import uuid
from typing import Any

from app.db.enums import AmbienceProviderName
from app.errors import ProviderError, ProviderPermanentError
from app.providers.base import (
    AmbienceRequest,
    ComputeUsage,
    GeneratedAmbience,
    ObjectStorage,
    VideoPollResult,
)
from app.providers.object_storage import RUNPOD_PREFIX
from app.providers.runpod_client import RunPodClient
from app.providers.runpod_video import (
    RunPodOperation,
    cancel_job,
    delete_objects,
    execution_policy,
    poll_job,
)

logger = logging.getLogger(__name__)

OUTPUT_CONTENT_TYPE = "audio/flac"
# What a clip's sound never is: the voices and music are mixed in by the render.
FOLEY_NEGATIVE_PROMPT = "speech, voices, talking, singing, music"
# The worker reads the clip's frames with the shorter side at this size (MMAudio's CLIP
# sees 384 px), keeping the aspect ratio, in multiples of 8.
FOLEY_LOAD_SHORT_SIDE_PX = 384
FOLEY_LOAD_MAX_SIDE_PX = 1024
# The worker's limits (`runpod-worker/workflows.py`).
FOLEY_MAX_DURATION_MS = 32_000
_VIDEO_EXTENSIONS = {"video/mp4": "mp4"}
EXPIRED_SOUND_MESSAGE = (
    "RunPod no longer knows this sound generation (its result expired) and no finished sound "
    "was found. It may have run and been charged: check the RunPod billing. It is never "
    "started again; generate the sound again if needed."
)


def foley_load_size(width_px: int, height_px: int) -> tuple[int, int]:
    """The size the worker reads frames at (pure): shorter side 384, multiples of 8."""
    if width_px <= 0 or height_px <= 0:
        raise ValueError("A clip has a size.")
    short, long = sorted((width_px, height_px))
    scaled = min(
        FOLEY_LOAD_MAX_SIDE_PX, max(8, round(long * FOLEY_LOAD_SHORT_SIDE_PX / short / 8) * 8)
    )
    return (
        (scaled, FOLEY_LOAD_SHORT_SIDE_PX)
        if width_px >= height_px
        else (
            FOLEY_LOAD_SHORT_SIDE_PX,
            scaled,
        )
    )


def _input_key(token: str) -> str:
    return f"{RUNPOD_PREFIX}{token}/source-clip.mp4"


def _output_key(token: str) -> str:
    return f"{RUNPOD_PREFIX}{token}/ambience.flac"


def build_foley_input(
    request: AmbienceRequest, *, video_url: str, output_put_url: str
) -> dict[str, Any]:
    """The worker's `input` (pure)."""
    width, height = foley_load_size(request.width_px, request.height_px)
    return {
        "video_url": video_url,
        "prompt": request.prompt,
        "negative_prompt": request.negative_prompt,
        "duration_ms": request.duration_ms,
        "load_width": width,
        "load_height": height,
        "output_put_url": output_put_url,
        "output_content_type": OUTPUT_CONTENT_TYPE,
    }


class RunPodFoleyProvider:
    """Our foley endpoint behind the `AmbienceProvider` protocol."""

    def __init__(
        self,
        *,
        client: RunPodClient,
        storage: ObjectStorage,
        endpoint_id: str,
        model: str,
        gpu_seconds_per_output_second: float,
        operation_timeout_seconds: float,
    ) -> None:
        self._client = client
        self._storage = storage
        self._endpoint_id = endpoint_id
        self._model = model
        self._gpu_factor = gpu_seconds_per_output_second
        self._operation_timeout_seconds = operation_timeout_seconds

    @property
    def name(self) -> AmbienceProviderName:
        return AmbienceProviderName.runpod_foley

    @property
    def model(self) -> str:
        return self._model

    async def start(self, request: AmbienceRequest) -> str:
        """Upload the clip (free; a failure there starts nothing), then queue the paid job
        once (`/run` is retried only on 429)."""
        if not 0 < request.duration_ms <= FOLEY_MAX_DURATION_MS:
            raise ProviderPermanentError(
                f"A clip's sound is made for clips of at most {FOLEY_MAX_DURATION_MS // 1000} s.",
                {"provider": "runpod", "nothing_started": True},
            )
        if request.video.mime_type not in _VIDEO_EXTENSIONS:
            raise ProviderPermanentError(
                f"The foley worker does not take {request.video.mime_type} files.",
                {"provider": "runpod", "nothing_started": True},
            )
        token = uuid.uuid4().hex
        try:
            await self._storage.put(_input_key(token), request.video.data, request.video.mime_type)
            job_input = build_foley_input(
                request,
                video_url=self._storage.presign_get(_input_key(token)),
                output_put_url=self._storage.presign_put(_output_key(token), OUTPUT_CONTENT_TYPE),
            )
        except ProviderError as error:
            raise type(error)(
                f"The clip could not be uploaded: {error.message}",
                {**error.details, "nothing_started": True},
            ) from error
        policy = execution_policy(
            output_seconds=request.duration_ms / 1000,
            gpu_seconds_per_output_second=self._gpu_factor,
            max_seconds=self._operation_timeout_seconds,
        )
        job_id = await self._client.run(self._endpoint_id, job_input, policy)
        operation = RunPodOperation(self._endpoint_id, job_id, token)
        logger.info(
            "RunPod foley job queued: duration_ms=%d timeout_s=%d operation=%s",
            request.duration_ms,
            policy.execution_timeout_seconds,
            operation.name,
        )
        return operation.name

    async def poll(self, operation_name: str) -> VideoPollResult:
        operation = RunPodOperation.parse(operation_name)
        return await poll_job(
            self._client,
            self._storage,
            operation,
            output_key=_output_key(operation.token),
            delete_objects=lambda: self._delete_objects(operation),
            missing_output="the worker returned no sound",
            expired_message=EXPIRED_SOUND_MESSAGE,
        )

    async def download(self, operation_name: str) -> GeneratedAmbience:
        operation = RunPodOperation.parse(operation_name)
        data = await self._storage.get(_output_key(operation.token))
        if not data:
            raise ProviderPermanentError(
                "The finished sound is missing from object storage.",
                {"provider": "runpod", "operation": operation_name},
            )
        await self._delete_objects(operation)
        return GeneratedAmbience(data=data, mime_type=OUTPUT_CONTENT_TYPE)

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        return await cancel_job(
            self._client,
            operation_name,
            delete_objects=lambda operation: self._delete_objects(operation),
        )

    async def _delete_objects(self, operation: RunPodOperation) -> None:
        await delete_objects(
            self._storage, (_output_key(operation.token), _input_key(operation.token))
        )
