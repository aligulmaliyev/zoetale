"""Manual try-out: one video clip from an image and a prompt.

Engines (--engine; M27: Veo removed):
- `runpod_wan` (default), `runpod_talking_head` (M25): our RunPod endpoints, PAID with
  RUNPOD_API_KEY (billed by GPU time; the estimate uses
  RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND). The talking head needs --audio: the
  speech, turned into 16 kHz mono WAV and padded like a narration scene, exactly as the app
  does. The clip lasts as long as that audio.
  M26, several characters: instead of --audio, one --speaker AUDIO:YMIN,XMIN,YMAX,XMAX per
  character (2-4, in order; the box in 0-1000 of the image, as the app stores it). Their
  lines play one after another with the app's dialogue gaps, each voice only during its
  own line; the masks are drawn from the boxes exactly as the app draws them.

The script prints the exact request and its estimated cost, then asks before starting (skip
the question with --yes; print only with --dry-run). A dry run uploads nothing and calls
nothing: object storage URLs are signed locally when OBJECT_STORAGE_* is set (placeholders
otherwise), so it works before RunPod and R2 are set up. A real RunPod run signs new URLs for
a new object token; everything else in the body is what was printed.

Run from be/:
  uv run python -m scripts.try_video image.png "She smiles and looks up." \
      --engine runpod_wan --duration-ms 5000 --dry-run
  uv run python -m scripts.try_video face.png "He nods slowly." \
      --engine runpod_talking_head --audio speech.mp3 --dry-run
  uv run python -m scripts.try_video two.png "Two friends talk on a bench." \
      --engine runpod_talking_head --speaker ada.mp3:150,40,950,460 \
      --speaker bea.mp3:150,540,950,960 --dry-run
Writes the clip to <STORAGE_ROOT>/tmp/ (and, with --speaker, the voices and masks it made
next to it, to look at before paying).

M30, speed tuning: --tuning '{"model_format": "fp8_scaled", "attention": "sageattn"}' replaces
the engine's RUNPOD_TUNING for this run ('{}': the worker's defaults; the keys are in
docs/runpod.md section 8; M35a, Wan: '{"base_steps": 2}'). After a run the script prints
RunPod's delay and execution times, GPU seconds per output second, the cost, and a row for
plans/milestones/M30/M30-benchmarks.md.

M37, negative guidance and seeds: --nag on|off (default: the engine's RUNPOD_WAN_NAG /
RUNPOD_TALKING_HEAD_NAG) sends the app's NAG text and settings, or none; --seed N samples
with that seed (default: the worker picks one), so the same image, prompt, and seed can be
compared with NAG on and off. The A/B plan is in docs/runpod.md section 10.
"""

import argparse
import asyncio
import dataclasses
import json
import math
import mimetypes
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import RunPodTuning, Settings, get_settings
from app.db.enums import VideoProviderName, VideoResolution
from app.logging_config import configure_logging
from app.media.dialogue import dialogue_segments
from app.media.driving_audio import (
    DRIVING_MIME_TYPE,
    build_driving_audio_arguments,
    dialogue_spans,
    narration_spans,
)
from app.media.ffmpeg import CLIP_PADDING_MS, run_ffmpeg
from app.media.probe import probe_dimensions, probe_duration_ms
from app.media.speaker_masks import (
    MASK_MIME_TYPE,
    Box,
    build_mask_arguments,
    expanded_box,
)
from app.providers.base import (
    MAX_LIP_SYNC_SPEAKERS,
    NAG_GPU_FACTOR,
    REGION_SCALE,
    ComputeUsage,
    GeneratedAudio,
    GeneratedImage,
    ObjectStorage,
    SpeakerInput,
    VideoProvider,
    VideoRequest,
)
from app.providers.factory import create_object_storage, create_runpod_video_provider
from app.providers.runpod_client import RUNPOD_API_BASE_URL, run_body
from app.providers.runpod_video import (
    OUTPUT_CONTENT_TYPE,
    SpeakerUrls,
    build_job_input,
    execution_policy,
    finish_for,
    object_keys,
    runpod_capabilities,
    runpod_endpoint,
)
from app.services.animation_service import WAN_NEGATIVE_PROMPT
from app.services.clip_generation import SEED_LIMIT, nag_of, new_generation
from app.services.video_pricing import VideoPricing

POLL_INTERVAL_SECONDS = 10.0
MAX_WAIT_SECONDS = 900.0
FFMPEG_TIMEOUT_SECONDS = 120.0
ENGINES = ("runpod_wan", "runpod_talking_head")
ENDPOINT_SETTINGS = {
    VideoProviderName.runpod_wan: "RUNPOD_ENDPOINT_WAN_I2V",
    VideoProviderName.runpod_talking_head: "RUNPOD_ENDPOINT_TALKING_HEAD",
}


def _with_tuning(settings: Settings, name: VideoProviderName, text: str) -> Settings:
    """The settings with `--tuning` instead of this engine's RUNPOD_TUNING, checked like it."""
    try:
        values = json.loads(text)
        tuning = RunPodTuning.model_validate(
            {**settings.runpod_tuning.model_dump(exclude_none=True), name.value: values}
        )
    except (json.JSONDecodeError, ValidationError) as error:
        raise SystemExit(f"--tuning: {error}") from error
    return settings.model_copy(update={"runpod_tuning": tuning})


def _benchmark(
    settings: Settings, name: VideoProviderName, usage: ComputeUsage, output_ms: int
) -> str:
    """What the run used, and its row for plans/milestones/M30/M30-benchmarks.md (GPU and quality:
    fill in)."""
    gpu_seconds = usage.billed_ms / 1000
    per_output_second = gpu_seconds / (output_ms / 1000)
    cost = gpu_seconds * settings.runpod_gpu_price_usd_per_second
    tuning = json.dumps(settings.runpod_tuning.for_engine(name) or {}, separators=(",", ":"))
    estimated = " (estimated: RunPod no longer reported the times)" if usage.is_estimated else ""
    return "\n".join(
        [
            f"delayTime: {usage.delay_ms / 1000:.1f} s, executionTime: "
            f"{usage.execution_ms / 1000:.1f} s{estimated}",
            f"GPU s per output s: {per_output_second:.1f} "
            f"({gpu_seconds:.1f} GPU s for {output_ms / 1000:.2f} s of clip)",
            f"Cost: ${cost:.4f} at ${settings.runpod_gpu_price_usd_per_second}/s",
            "Row for plans/milestones/M30/M30-benchmarks.md:",
            f"| {datetime.now(UTC):%Y-%m-%d} | {name.value} | GPU? | `{tuning}` | "
            f"{output_ms / 1000:.2f} | {usage.delay_ms / 1000:.1f} | "
            f"{usage.execution_ms / 1000:.1f} | {per_output_second:.1f} | {cost:.4f} | |",
        ]
    )


def _load_image(path: Path) -> GeneratedImage:
    mime_type, _ = mimetypes.guess_type(path.name)
    if mime_type is None or not mime_type.startswith("image/"):
        raise SystemExit(f"Cannot tell the image type of {path}")
    return GeneratedImage(data=path.read_bytes(), mime_type=mime_type)


async def _driving_audio(path: Path) -> GeneratedAudio:
    """The speech as the app sends it: 16 kHz mono WAV, padded by the render's scene padding
    (as a narration scene)."""
    speech_ms = await probe_duration_ms(path)
    total_ms = speech_ms + CLIP_PADDING_MS
    with tempfile.TemporaryDirectory() as directory:
        output_path = Path(directory) / "driving.wav"
        await run_ffmpeg(
            build_driving_audio_arguments(
                inputs=[(path, span) for span in narration_spans(speech_ms)],
                total_ms=total_ms,
                output_path=output_path,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        return GeneratedAudio(data=output_path.read_bytes(), mime_type=DRIVING_MIME_TYPE)


def _speaker_argument(value: str) -> tuple[Path, Box]:
    """`speech.mp3:ymin,xmin,ymax,xmax` (0-1000) -> the file and the box."""
    path, _, raw_box = value.rpartition(":")
    try:
        ymin, xmin, ymax, xmax = (int(part) for part in raw_box.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("Give AUDIO:YMIN,XMIN,YMAX,XMAX") from None
    box = (ymin, xmin, ymax, xmax)
    if not path or any(not 0 <= value <= REGION_SCALE for value in box):
        raise argparse.ArgumentTypeError(f"A box is four numbers from 0 to {REGION_SCALE}.")
    if ymax <= ymin or xmax <= xmin:
        raise argparse.ArgumentTypeError("A box needs ymin < ymax and xmin < xmax.")
    return Path(path), box


async def _speaker_inputs(
    settings: Settings, image: Path, speakers: list[tuple[Path, Box]], keep_dir: Path
) -> tuple[tuple[SpeakerInput, ...], GeneratedImage, int]:
    """The voices, masks, and length the app would send for these characters (M26): the
    lines one after another with the app's gaps, each voice only during its own line."""
    durations = [await probe_duration_ms(path) for path, _ in speakers]
    ids = [uuid.uuid4() for _ in speakers]
    gaps = {
        "same_speaker_gap_ms": settings.dialogue_line_gap_ms,
        "speaker_change_gap_ms": settings.dialogue_speaker_change_gap_ms,
    }
    last = dialogue_segments(ids, durations, **gaps)[-1]
    total_ms = last.offset_ms + last.duration_ms + CLIP_PADDING_MS
    width, height = await probe_dimensions(image)
    boxes = [expanded_box(box) for _, box in speakers]
    await asyncio.to_thread(keep_dir.mkdir, parents=True, exist_ok=True)
    inputs: list[SpeakerInput] = []
    for number, speaker_id in enumerate(ids):
        audio_path = keep_dir / f"speaker-{number}.wav"
        await run_ffmpeg(
            build_driving_audio_arguments(
                inputs=[
                    (speakers[span.index][0], span)
                    for span in dialogue_spans(ids, durations, speaker_id=speaker_id, **gaps)
                ],
                total_ms=total_ms,
                output_path=audio_path,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        mask_path = keep_dir / f"mask-{number}.png"
        await run_ffmpeg(
            build_mask_arguments(
                width=width,
                height=height,
                boxes=[boxes[number]],
                is_background=False,
                output_path=mask_path,
            ),
            timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
        )
        inputs.append(
            SpeakerInput(
                audio=GeneratedAudio(data=audio_path.read_bytes(), mime_type=DRIVING_MIME_TYPE),
                mask=GeneratedImage(data=mask_path.read_bytes(), mime_type=MASK_MIME_TYPE),
            )
        )
    background_path = keep_dir / "mask-background.png"
    await run_ffmpeg(
        build_mask_arguments(
            width=width, height=height, boxes=boxes, is_background=True, output_path=background_path
        ),
        timeout_seconds=FFMPEG_TIMEOUT_SECONDS,
    )
    background = GeneratedImage(data=background_path.read_bytes(), mime_type=MASK_MIME_TYPE)
    return tuple(inputs), background, total_ms


def _output_path(storage_root: Path) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    output_dir = storage_root / "tmp"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"try_video_{timestamp}.mp4"


def _describe_runpod(
    settings: Settings,
    name: VideoProviderName,
    request: VideoRequest,
    output_ms: int,
    signer: ObjectStorage | None,
) -> str:
    """The `/run` request `start` sends, built by the same pure functions, with the uploads
    it would make first. Nothing is uploaded or called."""
    keys = object_keys(uuid.uuid4().hex, request)
    tuning = settings.runpod_tuning.for_engine(name)

    def get_url(key: str) -> str:
        return signer.presign_get(key) if signer else f"<presigned GET of {key}>"

    audio = request.driving_audio
    job_input = build_job_input(
        name,
        request,
        output_ms,
        image_url=get_url(keys.first_frame),
        audio_url=get_url(keys.audio) if keys.audio else None,
        output_put_url=(
            signer.presign_put(keys.output, OUTPUT_CONTENT_TYPE)
            if signer
            else f"<presigned PUT of {keys.output}, Content-Type {OUTPUT_CONTENT_TYPE}>"
        ),
        speakers=tuple(
            SpeakerUrls(audio_url=get_url(speaker.audio), mask_url=get_url(speaker.mask))
            for speaker in keys.speakers
        ),
        background_mask_url=get_url(keys.background_mask) if keys.background_mask else None,
        tuning=tuning,
    )
    policy = execution_policy(
        output_seconds=output_ms / 1000,
        # As the provider computes it (M36: by length when fitted; M37: NAG's extra time).
        gpu_seconds_per_output_second=(
            by_length.factor(output_ms / 1000)
            if (by_length := settings.runpod_estimate_gpu_seconds_by_length.get(name.value))
            else settings.runpod_estimate_gpu_seconds_per_output_second.get(name.value, 0.0)
        )
        * (NAG_GPU_FACTOR if request.nag is not None else 1.0),
        max_seconds=settings.video_operation_timeout_seconds,
        compiles=bool(tuning and tuning.get("torch_compile")),
        finishes=finish_for(name, settings.runpod_finish.for_engine(name), output_ms) is not None,
    )
    endpoint = runpod_endpoint(settings, name) or f"<{ENDPOINT_SETTINGS[name]}>"
    uploads: list[dict[str, Any]] = [
        {
            "key": keys.first_frame,
            "content_type": request.first_frame.mime_type,
            "bytes": len(request.first_frame.data),
        }
    ]
    if keys.audio and audio is not None:
        uploads.append(
            {"key": keys.audio, "content_type": audio.mime_type, "bytes": len(audio.data)}
        )
    for speaker, speaker_keys in zip(request.speakers, keys.speakers, strict=True):
        for key, item in ((speaker_keys.audio, speaker.audio), (speaker_keys.mask, speaker.mask)):
            uploads.append({"key": key, "content_type": item.mime_type, "bytes": len(item.data)})
    if keys.background_mask and request.background_mask is not None:
        mask = request.background_mask
        uploads.append(
            {"key": keys.background_mask, "content_type": mask.mime_type, "bytes": len(mask.data)}
        )
    description = {
        "uploads_first": uploads,
        "request": {
            "method": "POST",
            "url": f"{RUNPOD_API_BASE_URL}/{endpoint}/run",
            "headers": {"Authorization": "Bearer <RUNPOD_API_KEY>"},
            "json": run_body(job_input, policy),
        },
    }
    return json.dumps(description, indent=2, ensure_ascii=False)


async def _wait(provider: VideoProvider, operation_name: str) -> ComputeUsage | None:
    started = time.monotonic()
    while True:
        result = await provider.poll(operation_name)
        if result.state == "done":
            if result.usage is not None:
                print(f"Billed time: {result.usage}")
            return result.usage
        if result.state == "failed":
            raise SystemExit(f"Failed: {result.error} (billed time: {result.usage})")
        if time.monotonic() - started > MAX_WAIT_SECONDS:
            # Our wait ends: the paid job is cancelled, never started again.
            print(f"Cancelled; billed time: {await provider.cancel(operation_name)}")
            raise SystemExit(f"Still running after {MAX_WAIT_SECONDS:.0f} s: {operation_name}")
        print(f"Running... {time.monotonic() - started:.0f} s")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("image", type=Path, help="the first frame (PNG or JPEG)")
    parser.add_argument("prompt")
    parser.add_argument("--engine", choices=ENGINES, default="runpod_wan")
    parser.add_argument(
        "--resolution", choices=[item.value for item in VideoResolution], default="720p"
    )
    parser.add_argument(
        "--duration-ms", type=int, default=5000, help="runpod_wan: the exact clip length"
    )
    parser.add_argument("--audio", type=Path, help="runpod_talking_head: the speech")
    parser.add_argument(
        "--speaker",
        type=_speaker_argument,
        action="append",
        default=[],
        metavar="AUDIO:YMIN,XMIN,YMAX,XMAX",
        help="runpod_talking_head with several characters (2-4, in order): one line of "
        "speech each and the character's box (0-1000) on the image",
    )
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default="16:9")
    parser.add_argument("--negative", default=WAN_NEGATIVE_PROMPT, help="what to avoid")
    parser.add_argument(
        "--tuning",
        metavar="JSON",
        help="M30: the worker's speed settings for this run, instead of RUNPOD_TUNING",
    )
    parser.add_argument(
        "--nag",
        choices=["on", "off"],
        help="M37: negative guidance for this run (default: the engine's RUNPOD_*_NAG)",
    )
    parser.add_argument("--seed", type=int, help="M37: the sampler's seed (default: random)")
    parser.add_argument("--dry-run", action="store_true", help="print the request and stop")
    parser.add_argument("--yes", action="store_true", help="start without asking")
    arguments = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    resolution = VideoResolution(arguments.resolution)
    if arguments.seed is not None and not 0 <= arguments.seed < SEED_LIMIT:
        raise SystemExit(f"--seed must be from 0 to {SEED_LIMIT - 1}.")
    pricing = VideoPricing.from_settings(settings)
    first_frame = _load_image(arguments.image)

    provider: VideoProvider | None
    name = VideoProviderName(arguments.engine)
    if arguments.tuning is not None:
        settings = _with_tuning(settings, name, arguments.tuning)
    capabilities = runpod_capabilities(settings, name)
    # M37: NAG as the app would send it, unless --nag says otherwise (priced to match).
    engines_with_nag = pricing.nag_engines
    if arguments.nag is not None:
        engines_with_nag = (
            engines_with_nag | {name} if arguments.nag == "on" else engines_with_nag - {name}
        )
    pricing = dataclasses.replace(pricing, nag_engines=frozenset(engines_with_nag))
    nag = nag_of(new_generation(name, frozenset(engines_with_nag)))
    driving_audio: GeneratedAudio | None = None
    speakers: tuple[SpeakerInput, ...] = ()
    background_mask: GeneratedImage | None = None
    if name is VideoProviderName.runpod_talking_head and arguments.speaker:
        if arguments.audio is not None:
            raise SystemExit("Give --audio (one face) or --speaker (several), not both.")
        if not 2 <= len(arguments.speaker) <= MAX_LIP_SYNC_SPEAKERS:
            raise SystemExit(f"Give 2 to {MAX_LIP_SYNC_SPEAKERS} --speaker options.")
        keep_dir = _output_path(settings.storage_root).with_suffix("")
        speakers, background_mask, output_ms = await _speaker_inputs(
            settings, arguments.image, arguments.speaker, keep_dir
        )
        print(f"Voices and masks: {keep_dir}")
    elif name is VideoProviderName.runpod_talking_head:
        if arguments.audio is None:
            raise SystemExit("runpod_talking_head needs --audio or --speaker options.")
        driving_audio = await _driving_audio(arguments.audio)
        output_ms = await _wav_duration_ms(driving_audio)
    else:
        output_ms = arguments.duration_ms
    max_ms = (capabilities.max_seconds or 0) * 1000
    if not 0 < output_ms <= max_ms:
        raise SystemExit(f"{capabilities.model} makes clips of at most {max_ms} ms.")
    request = VideoRequest(
        first_frame=first_frame,
        prompt=arguments.prompt,
        negative_prompt=arguments.negative,
        duration_seconds=math.ceil(output_ms / 1000),
        aspect_ratio=arguments.aspect_ratio,
        resolution=resolution,
        exact_duration_ms=output_ms,
        driving_audio=driving_audio,
        speakers=speakers,
        background_mask=background_mask,
        seed=arguments.seed,
        nag=nag,
    )
    storage = create_object_storage(settings)
    description = _describe_runpod(settings, name, request, output_ms, storage)
    gpu_ms = pricing.estimated_gpu_ms(name, output_ms)
    basis = (
        f"about {gpu_ms / 1000:.0f} GPU s x ${pricing.gpu_price_usd_per_second}/s; "
        "billed by the real GPU time"
    )
    provider = (
        None if arguments.dry_run else create_runpod_video_provider(settings, name, storage=storage)
    )
    cost = pricing.estimate(name, output_ms=output_ms)
    print(f"Engine: {arguments.engine} ({name.value}, {capabilities.model})")
    print(
        f"NAG: {'on' if nag else 'off'}; seed: "
        f"{arguments.seed if arguments.seed is not None else 'random (the worker picks)'}"
    )
    print(description)
    print(f"Estimated cost: ${cost:.4f} ({basis})")
    if arguments.dry_run or provider is None:
        return
    reason = getattr(provider, "reason", None)
    if reason:
        raise SystemExit(f"Not available: {reason}")
    if (cost > 0 or pricing.is_compute_billed(name)) and not arguments.yes:
        answer = await asyncio.to_thread(
            input, "Start this paid generation? Type 'yes' to continue: "
        )
        if answer.strip().lower() != "yes":
            print("Not started.")
            return

    operation_name = await provider.start(request)
    print(f"Started: {operation_name}")
    usage = await _wait(provider, operation_name)
    video = await provider.download(operation_name)
    output_path = _output_path(settings.storage_root)
    output_path.write_bytes(video.data)
    print(f"{video.mime_type}, {len(video.data)} bytes -> {output_path}")
    if usage is not None:
        print(_benchmark(settings, name, usage, output_ms))


async def _wav_duration_ms(audio: GeneratedAudio) -> int:
    with tempfile.NamedTemporaryFile(suffix=".wav") as file:
        file.write(audio.data)
        file.flush()
        return await probe_duration_ms(Path(file.name))


if __name__ == "__main__":
    asyncio.run(main())
