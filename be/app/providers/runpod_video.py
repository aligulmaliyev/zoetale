"""Platform video engines on our own RunPod Serverless endpoints (M25).

Two endpoints run our worker image (`runpod-worker/`, docs/runpod.md):
- `wan_i2v`: Wan 2.2 I2V 14B, image-to-video of an exact number of frames;
- `talking_head`: InfiniteTalk, the image's face speaking the driving audio; the clip lasts
  as long as the audio. M26: with several characters in the picture, one voice per
  character, each with the mask of its part of the frame, and a background mask
  (InfiniteTalk multi); only the character whose voice speaks moves its lips.

Inputs (first frame, driving audio or voices and masks) are uploaded to object storage and
handed to the worker as presigned GET URLs; the worker uploads the MP4 to a presigned PUT URL
(sending exactly the signed Content-Type) and answers `{"ok": true, "frames": n, "seconds": s}` or
`{"ok": false, "error": "..."}`. RunPod bills compute time: `poll` reports
`delayTime + executionTime` (`ComputeUsage`), also for a job that failed after running.

The operation name the app stores is `runpod:{endpoint_id}:{job_id}:{token}`: the token
names the job's objects, so a clip can still be found after RunPod forgot the job (its
result is kept 30 minutes).

M31: `RUNPOD_FINISH` adds the worker's `finish` (frame interpolation; the talking head's 2x
upscale for clips of at most `FINISH_MAX_UPSCALE_MS`). The clip keeps its length; only its
frame rate and size change. `poll_job` and `cancel_job` are shared with the foley engine
(`runpod_foley.py`).
"""

import logging
import math
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.config import GpuLengthFactor, Settings
from app.db.enums import VideoProviderName, VideoResolution
from app.errors import ProviderError, ProviderPermanentError
from app.providers.base import (
    MAX_LIP_SYNC_SPEAKERS,
    NAG_GPU_FACTOR,
    AspectRatio,
    ComputeUsage,
    GeneratedVideo,
    ObjectStorage,
    VideoCapabilities,
    VideoPollResult,
    VideoRequest,
)
from app.providers.object_storage import RUNPOD_PREFIX
from app.providers.runpod_client import RunPodClient, RunPodJobStatus, RunPodPolicy

logger = logging.getLogger(__name__)

OUTPUT_CONTENT_TYPE = "video/mp4"
# Wan 2.2 makes 16 fps; its frame counts are 4n + 1 (the VAE compresses time by 4). It is
# trained on 81 frames (5 s); up to 8 s per segment, longer scenes get more segments. The
# first real clips decide whether 8 s keeps its quality (docs/runpod.md).
WAN_FPS = 16
WAN_MAX_SECONDS = 8
# InfiniteTalk makes 25 fps (its 1000-frame default is 40 s); one segment of the audio's
# length, at most this long.
TALKING_HEAD_FPS = 25
TALKING_HEAD_MAX_SECONDS = 30
# Frame sizes: Wan 720p, InfiniteTalk 480p (multiples of 16). A 1080p project gets 720p
# clips from these engines; the render scales every clip to the render size.
WAN_SIZES: dict[AspectRatio, tuple[int, int]] = {"16:9": (1280, 720), "9:16": (720, 1280)}
TALKING_HEAD_SIZES: dict[AspectRatio, tuple[int, int]] = {"16:9": (832, 480), "9:16": (480, 832)}
# `policy.executionTimeout`: the estimated GPU time times this margin, plus time for a cold
# worker to load the models, capped by VIDEO_OPERATION_TIMEOUT_SECONDS.
EXECUTION_TIMEOUT_MARGIN = 3.0
EXECUTION_TIMEOUT_LOAD_SECONDS = 240
EXECUTION_TIMEOUT_MIN_SECONDS = 60
# M30: a worker with torch.compile on compiles before its first step.
EXECUTION_TIMEOUT_COMPILE_SECONDS = 300
# M31: finishing (RIFE, the 2x upscale) runs after generation.
EXECUTION_TIMEOUT_FINISH_SECONDS = 120
# M31: the worker upscales at most 300 frames (memory); at 25 fps, with one frame to spare.
FINISH_MAX_UPSCALE_FRAMES = 300
FINISH_MAX_UPSCALE_MS = (FINISH_MAX_UPSCALE_FRAMES - 1) * 1000 // TALKING_HEAD_FPS
# RunPod's limits on `policy` (Execution policies, 2026-11-16).
POLICY_TTL_MIN_SECONDS = 10
_IMAGE_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_AUDIO_EXTENSIONS = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3"}
EXPIRED_RESULT_MESSAGE = (
    "RunPod no longer knows this generation (its result expired) and no finished video was "
    "found. It may have run and been charged: check the RunPod billing. It is never "
    "started again; regenerate the clip if needed."
)


def wan_capabilities(model: str) -> VideoCapabilities:
    return VideoCapabilities(
        model=model,
        segment_seconds=(WAN_MAX_SECONDS,),
        fps=WAN_FPS,
        exact_length=True,
        max_seconds=WAN_MAX_SECONDS,
    )


def talking_head_capabilities(model: str) -> VideoCapabilities:
    return VideoCapabilities(
        model=model,
        segment_seconds=(TALKING_HEAD_MAX_SECONDS,),
        fps=TALKING_HEAD_FPS,
        exact_length=True,
        supports_audio_driven=True,
        max_seconds=TALKING_HEAD_MAX_SECONDS,
    )


def wan_frame_count(duration_ms: int) -> int:
    """Frames for at least `duration_ms` at 16 fps, rounded up to 4n + 1 (pure)."""
    frames = max(1, math.ceil(duration_ms * WAN_FPS / 1000))
    return 4 * math.ceil((frames - 1) / 4) + 1


def execution_policy(
    *,
    output_seconds: float,
    gpu_seconds_per_output_second: float,
    max_seconds: float,
    compiles: bool = False,
    finishes: bool = False,
) -> RunPodPolicy:
    """The job may run for its estimate with a margin, and live (queue + run) as long as
    the app waits for any video operation. `compiles` (M30): torch.compile is on, so a new
    worker compiles first. `finishes` (M31): finishing runs after generation."""
    limit = max(POLICY_TTL_MIN_SECONDS, math.floor(max_seconds))
    wanted = (
        math.ceil(output_seconds * gpu_seconds_per_output_second * EXECUTION_TIMEOUT_MARGIN)
        + EXECUTION_TIMEOUT_LOAD_SECONDS
        + (EXECUTION_TIMEOUT_COMPILE_SECONDS if compiles else 0)
        + (EXECUTION_TIMEOUT_FINISH_SECONDS if finishes else 0)
    )
    return RunPodPolicy(
        execution_timeout_seconds=min(limit, max(EXECUTION_TIMEOUT_MIN_SECONDS, wanted)),
        ttl_seconds=limit,
    )


@dataclass(frozen=True)
class RunPodOperation:
    endpoint_id: str
    job_id: str
    token: str

    @property
    def name(self) -> str:
        return f"runpod:{self.endpoint_id}:{self.job_id}:{self.token}"

    @property
    def output_key(self) -> str:
        return f"{RUNPOD_PREFIX}{self.token}/clip.mp4"

    @classmethod
    def parse(cls, name: str) -> "RunPodOperation":
        parts = name.split(":")
        if len(parts) != 4 or parts[0] != "runpod" or not all(parts[1:]):
            raise ProviderPermanentError(f"Not a RunPod operation: {name}", {"provider": "runpod"})
        return cls(endpoint_id=parts[1], job_id=parts[2], token=parts[3])


def _speaker_audio_key(token: str, number: int, extension: str) -> str:
    return f"{RUNPOD_PREFIX}{token}/speaker-{number}.{extension}"


def _speaker_mask_key(token: str, number: int) -> str:
    return f"{RUNPOD_PREFIX}{token}/mask-{number}.png"


def _background_mask_key(token: str) -> str:
    return f"{RUNPOD_PREFIX}{token}/mask-background.png"


def input_keys(token: str) -> list[str]:
    """Every input object a job may have (deleted with the job's output)."""
    audio_extensions = sorted(set(_AUDIO_EXTENSIONS.values()))
    return (
        [
            f"{RUNPOD_PREFIX}{token}/first-frame.{extension}"
            for extension in sorted(set(_IMAGE_EXTENSIONS.values()))
        ]
        + [f"{RUNPOD_PREFIX}{token}/audio.{extension}" for extension in audio_extensions]
        + [
            key
            for number in range(MAX_LIP_SYNC_SPEAKERS)
            for key in (
                *(_speaker_audio_key(token, number, extension) for extension in audio_extensions),
                _speaker_mask_key(token, number),
            )
        ]
        + [_background_mask_key(token)]
        + [
            f"{RUNPOD_PREFIX}{token}/last-frame.{extension}"
            for extension in sorted(set(_IMAGE_EXTENSIONS.values()))
        ]
    )


@dataclass(frozen=True)
class SpeakerKeys:
    audio: str
    mask: str


@dataclass(frozen=True)
class ObjectKeys:
    """Where one job's inputs and output live in the bucket."""

    first_frame: str
    audio: str | None
    output: str
    # M26: one voice and mask per character, and the background mask.
    speakers: tuple[SpeakerKeys, ...] = ()
    background_mask: str | None = None
    # M33 Q6: the frame a Wan clip ends on.
    last_frame: str | None = None


def object_keys(token: str, request: VideoRequest) -> ObjectKeys:
    """The job's object keys (pure); raises for a file type the worker does not take."""
    frame_extension = _extension(request.first_frame.mime_type, _IMAGE_EXTENSIONS)
    audio = request.driving_audio
    speakers = tuple(
        SpeakerKeys(
            audio=_speaker_audio_key(
                token, number, _extension(speaker.audio.mime_type, _AUDIO_EXTENSIONS)
            ),
            mask=_speaker_mask_key(token, number),
        )
        for number, speaker in enumerate(request.speakers)
    )
    for speaker in request.speakers:
        _check_mask(speaker.mask.mime_type)
    if request.background_mask is not None:
        _check_mask(request.background_mask.mime_type)
    return ObjectKeys(
        first_frame=f"{RUNPOD_PREFIX}{token}/first-frame.{frame_extension}",
        audio=(
            f"{RUNPOD_PREFIX}{token}/audio.{_extension(audio.mime_type, _AUDIO_EXTENSIONS)}"
            if audio is not None
            else None
        ),
        output=RunPodOperation("-", "-", token).output_key,
        speakers=speakers,
        background_mask=(
            _background_mask_key(token) if request.background_mask is not None else None
        ),
        last_frame=(
            f"{RUNPOD_PREFIX}{token}/last-frame."
            f"{_extension(request.last_frame.mime_type, _IMAGE_EXTENSIONS)}"
            if request.last_frame is not None
            else None
        ),
    )


def _check_mask(mime_type: str) -> None:
    if mime_type != "image/png":
        raise ProviderPermanentError(
            f"Speaker masks are PNG, not {mime_type}.",
            {"provider": "runpod", "nothing_started": True},
        )


@dataclass(frozen=True)
class SpeakerUrls:
    """Where the worker downloads one voice and its mask (M26)."""

    audio_url: str
    mask_url: str


def build_job_input(
    name: VideoProviderName,
    request: VideoRequest,
    output_ms: int,
    *,
    image_url: str,
    audio_url: str | None,
    output_put_url: str,
    speakers: tuple[SpeakerUrls, ...] = (),
    background_mask_url: str | None = None,
    tuning: Mapping[str, object] | None = None,
    finish: Mapping[str, object] | None = None,
    last_image_url: str | None = None,
) -> dict[str, Any]:
    """The worker's `input` (pure): `start` sends exactly this, and `scripts/try_video.py`
    prints it. A lip-sync clip has either one driving audio (`audio_url`: the whole frame
    follows it) or, with several characters in the picture (M26), 2-4 `speakers`, each a
    voice and its mask, plus the background mask. `tuning` (M30, `RUNPOD_TUNING`): the
    worker's speed settings; none sent means the worker's defaults. `finish` (M31,
    `RUNPOD_FINISH`): see `finish_for`. `last_image_url` (M33, Wan only): the frame the
    clip ends on; without it the input is exactly as before. M37: `use_nag` and the NAG
    settings, and `seed`, only when the request has them."""
    common: dict[str, Any] = {
        "image_url": image_url,
        "prompt": request.prompt,
        "output_put_url": output_put_url,
        "output_content_type": OUTPUT_CONTENT_TYPE,
    }
    if tuning:
        common["tuning"] = dict(tuning)
    # M37: only sent when set, so the input is exactly as before without them.
    if request.nag is not None:
        common["use_nag"] = True
        common["nag_prompt"] = request.nag.prompt
        common["nag_scale"] = request.nag.scale
        common["nag_tau"] = request.nag.tau
        common["nag_alpha"] = request.nag.alpha
    if request.seed is not None:
        common["seed"] = request.seed
    finished = finish_for(name, finish, output_ms)
    if finished:
        common["finish"] = finished
    if name is VideoProviderName.runpod_talking_head:
        width, height = TALKING_HEAD_SIZES[request.aspect_ratio]
        if speakers:
            if not 2 <= len(speakers) <= MAX_LIP_SYNC_SPEAKERS or background_mask_url is None:
                raise ProviderPermanentError(
                    f"A lip-sync clip with several characters has 2 to "
                    f"{MAX_LIP_SYNC_SPEAKERS} voices and a background mask.",
                    {"provider": "runpod", "nothing_started": True},
                )
            return {
                **common,
                "speakers": [
                    {"audio_url": speaker.audio_url, "mask_url": speaker.mask_url}
                    for speaker in speakers
                ],
                "background_mask_url": background_mask_url,
                "width": width,
                "height": height,
            }
        if audio_url is None:
            raise ProviderPermanentError(
                "A lip-sync clip needs its driving audio.",
                {"provider": "runpod", "nothing_started": True},
            )
        return {**common, "audio_url": audio_url, "width": width, "height": height}
    width, height = WAN_SIZES[request.aspect_ratio]
    return {
        **common,
        "negative_prompt": request.negative_prompt,
        "num_frames": wan_frame_count(output_ms),
        "fps": WAN_FPS,
        "width": width,
        "height": height,
        **({"last_image_url": last_image_url} if last_image_url is not None else {}),
    }


def finish_for(
    name: VideoProviderName, finish: Mapping[str, object] | None, output_ms: int
) -> dict[str, object] | None:
    """The worker's `finish` for one job (pure): the configured options, without the
    upscale for a talking-head clip longer than `FINISH_MAX_UPSCALE_MS` (the worker would
    refuse it; the interpolation still runs). None: nothing to send."""
    if not finish:
        return None
    options = dict(finish)
    if (
        name is VideoProviderName.runpod_talking_head
        and options.get("upscale")
        and output_ms > FINISH_MAX_UPSCALE_MS
    ):
        del options["upscale"]
        logger.info("Clip of %d ms: too long to upscale; finished without it", output_ms)
    return options or None


def _extension(mime_type: str, table: dict[str, str]) -> str:
    extension = table.get(mime_type)
    if extension is None:
        raise ProviderPermanentError(
            f"RunPod workers do not take {mime_type} files.",
            {"provider": "runpod", "nothing_started": True},
        )
    return extension


class RunPodVideoProvider:
    """One of our RunPod endpoints behind the `VideoProvider` protocol."""

    def __init__(
        self,
        name: VideoProviderName,
        *,
        client: RunPodClient,
        storage: ObjectStorage,
        endpoint_id: str,
        capabilities: VideoCapabilities,
        # M36: a fitted line by segment length, or a flat factor.
        gpu_seconds_per_output_second: float | GpuLengthFactor,
        operation_timeout_seconds: float,
        tuning: Mapping[str, object] | None = None,
        finish: Mapping[str, object] | None = None,
    ) -> None:
        if name not in (VideoProviderName.runpod_wan, VideoProviderName.runpod_talking_head):
            raise ValueError(f"{name} is not a RunPod engine.")
        self._name = name
        self._client = client
        self._storage = storage
        self._endpoint_id = endpoint_id
        self._capabilities = capabilities
        self._gpu_factor = gpu_seconds_per_output_second
        self._operation_timeout_seconds = operation_timeout_seconds
        self._tuning = dict(tuning) if tuning else None
        self._finish = dict(finish) if finish else None

    @property
    def name(self) -> VideoProviderName:
        return self._name

    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities:
        return self._capabilities

    async def start(self, request: VideoRequest) -> str:
        """Upload the inputs (free; a failure there starts nothing), then queue the paid job
        once (`/run` is retried only on 429)."""
        token = uuid.uuid4().hex
        output_ms = request.exact_duration_ms or request.duration_seconds * 1000
        try:
            job_input = await self._prepare(token, request, output_ms)
        except ProviderError as error:
            raise type(error)(
                f"The inputs could not be uploaded: {error.message}",
                {**error.details, "nothing_started": True, "upload_failed": True},
            ) from error
        policy = self._policy(output_ms, has_nag=request.nag is not None)
        job_id = await self._client.run(self._endpoint_id, job_input, policy)
        operation = RunPodOperation(self._endpoint_id, job_id, token)
        logger.info(
            "RunPod job queued: engine=%s output_ms=%d timeout_s=%d tuning=%s finish=%s "
            "operation=%s",
            self._name,
            output_ms,
            policy.execution_timeout_seconds,
            self._tuning or "default",
            job_input.get("finish") or "none",
            operation.name,
        )
        return operation.name

    def _policy(self, output_ms: int, *, has_nag: bool = False) -> RunPodPolicy:
        factor = (
            self._gpu_factor.factor(output_ms / 1000)
            if isinstance(self._gpu_factor, GpuLengthFactor)
            else self._gpu_factor
        )
        return execution_policy(
            output_seconds=output_ms / 1000,
            # M37: NAG costs more GPU time (`NAG_GPU_FACTOR`, an estimate).
            gpu_seconds_per_output_second=factor * (NAG_GPU_FACTOR if has_nag else 1.0),
            max_seconds=self._operation_timeout_seconds,
            compiles=bool(self._tuning and self._tuning.get("torch_compile")),
            finishes=finish_for(self._name, self._finish, output_ms) is not None,
        )

    async def _prepare(self, token: str, request: VideoRequest, output_ms: int) -> dict[str, Any]:
        keys = object_keys(token, request)
        await self._storage.put(
            keys.first_frame, request.first_frame.data, request.first_frame.mime_type
        )
        audio_url: str | None = None
        if keys.audio is not None and request.driving_audio is not None:
            audio = request.driving_audio
            await self._storage.put(keys.audio, audio.data, audio.mime_type)
            audio_url = self._storage.presign_get(keys.audio)
        speakers: list[SpeakerUrls] = []
        for speaker, speaker_keys in zip(request.speakers, keys.speakers, strict=True):
            await self._storage.put(speaker_keys.audio, speaker.audio.data, speaker.audio.mime_type)
            await self._storage.put(speaker_keys.mask, speaker.mask.data, speaker.mask.mime_type)
            speakers.append(
                SpeakerUrls(
                    audio_url=self._storage.presign_get(speaker_keys.audio),
                    mask_url=self._storage.presign_get(speaker_keys.mask),
                )
            )
        background_mask_url: str | None = None
        if keys.background_mask is not None and request.background_mask is not None:
            mask = request.background_mask
            await self._storage.put(keys.background_mask, mask.data, mask.mime_type)
            background_mask_url = self._storage.presign_get(keys.background_mask)
        last_image_url: str | None = None
        if (
            keys.last_frame is not None
            and request.last_frame is not None
            and self._name is VideoProviderName.runpod_wan
        ):
            frame = request.last_frame
            await self._storage.put(keys.last_frame, frame.data, frame.mime_type)
            last_image_url = self._storage.presign_get(keys.last_frame)
        return build_job_input(
            self._name,
            request,
            output_ms,
            image_url=self._storage.presign_get(keys.first_frame),
            audio_url=audio_url,
            output_put_url=self._storage.presign_put(keys.output, OUTPUT_CONTENT_TYPE),
            speakers=tuple(speakers),
            background_mask_url=background_mask_url,
            tuning=self._tuning,
            finish=self._finish,
            last_image_url=last_image_url,
        )

    async def poll(self, operation_name: str) -> VideoPollResult:
        operation = RunPodOperation.parse(operation_name)
        return await poll_job(
            self._client,
            self._storage,
            operation,
            output_key=operation.output_key,
            delete_objects=lambda: self._delete_objects(operation),
            missing_output="the worker returned no video",
            expired_message=EXPIRED_RESULT_MESSAGE,
        )

    async def download(self, operation_name: str) -> GeneratedVideo:
        operation = RunPodOperation.parse(operation_name)
        data = await self._storage.get(operation.output_key)
        if not data:
            raise ProviderPermanentError(
                "The finished RunPod video is missing from object storage.",
                {"provider": "runpod", "operation": operation_name},
            )
        await self._delete_objects(operation)
        return GeneratedVideo(data=data, mime_type=OUTPUT_CONTENT_TYPE)

    async def cancel(self, operation_name: str) -> ComputeUsage | None:
        return await cancel_job(
            self._client,
            operation_name,
            delete_objects=lambda operation: self._delete_objects(operation),
        )

    async def _delete_objects(self, operation: RunPodOperation) -> None:
        await delete_objects(self._storage, (operation.output_key, *input_keys(operation.token)))


async def delete_objects(storage: ObjectStorage, keys: tuple[str, ...]) -> None:
    """Best effort: the bucket's lifecycle rule deletes whatever is left after a day."""
    for key in keys:
        try:
            await storage.delete(key)
        except ProviderError as error:
            logger.warning("Could not delete object %s: %s", key, error.message)


async def poll_job(
    client: RunPodClient,
    storage: ObjectStorage,
    operation: RunPodOperation,
    *,
    output_key: str,
    delete_objects: Callable[[], Awaitable[None]],
    missing_output: str,
    expired_message: str,
) -> VideoPollResult:
    """One RunPod job's state, shared by the clip and foley engines: pending, done (`ok`
    from the worker), or failed with the reason and what the job used. RunPod forgets a
    job 30 minutes after it completed: an output in object storage means it finished (its
    cost is the estimate, marked as such)."""
    status = await client.status(operation.endpoint_id, operation.job_id)
    if status is None:
        if await storage.exists(output_key):
            logger.warning("RunPod job %s expired; its output was found", operation.name)
            return VideoPollResult(
                "done", usage=ComputeUsage(delay_ms=0, execution_ms=0, is_estimated=True)
            )
        await delete_objects()
        return VideoPollResult("failed", expired_message)
    if status.is_pending:
        return VideoPollResult(
            "pending", provider_status=status.status, execution_ms=status.execution_ms
        )
    usage = _usage(status)
    if status.status == "COMPLETED":
        output = status.output if isinstance(status.output, dict) else {}
        if output.get("ok") is True:
            return VideoPollResult("done", usage=usage)
        reason = str(output.get("error") or missing_output)[:500]
        await delete_objects()
        return VideoPollResult("failed", f"The RunPod worker failed: {reason}", usage=usage)
    await delete_objects()
    reason = status.error or status.status.lower().replace("_", " ")
    message = f"The RunPod job ended {status.status}: {reason}"
    return VideoPollResult("failed", message, usage=usage)


async def cancel_job(
    client: RunPodClient,
    operation_name: str,
    *,
    delete_objects: Callable[[RunPodOperation], Awaitable[None]],
) -> ComputeUsage | None:
    """Cancel a RunPod job we gave up on and report what it used; best effort, never
    raises."""
    try:
        operation = RunPodOperation.parse(operation_name)
        await client.cancel(operation.endpoint_id, operation.job_id)
        status = await client.status(operation.endpoint_id, operation.job_id)
        await delete_objects(operation)
    except ProviderError as error:
        logger.warning("RunPod cancel of %s failed: %s", operation_name, error.message)
        return None
    if status is None:
        return None
    # Known, even when zero (cancelled in the queue): None means "unknown".
    return ComputeUsage(delay_ms=status.delay_ms, execution_ms=status.execution_ms)


def _usage(status: RunPodJobStatus) -> ComputeUsage | None:
    if status.delay_ms == 0 and status.execution_ms == 0:
        return None
    return ComputeUsage(delay_ms=status.delay_ms, execution_ms=status.execution_ms)


def runpod_model(settings: Settings, name: VideoProviderName) -> str:
    match name:
        case VideoProviderName.runpod_wan:
            return settings.runpod_model_wan_i2v
        case VideoProviderName.runpod_talking_head:
            return settings.runpod_model_talking_head
        case _:
            raise ValueError(f"{name} is not a RunPod engine.")


def runpod_capabilities(settings: Settings, name: VideoProviderName) -> VideoCapabilities:
    model = runpod_model(settings, name)
    if name is VideoProviderName.runpod_talking_head:
        return talking_head_capabilities(model)
    return wan_capabilities(model)


def runpod_endpoint(settings: Settings, name: VideoProviderName) -> str:
    if name is VideoProviderName.runpod_talking_head:
        return settings.runpod_endpoint_talking_head
    return settings.runpod_endpoint_wan_i2v
