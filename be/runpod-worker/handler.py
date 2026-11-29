"""RunPod Serverless handler of the studio's video worker (M25, docs/runpod.md).

One image serves every endpoint; `WORKER_ENGINE` (set on the endpoint's template) picks the
workflow:
- `wan_i2v`: Wan 2.2 I2V A14B, an exact number of frames from the first frame;
- `talking_head`: InfiniteTalk, the image's face speaking the audio; the clip lasts as long
  as the audio. M26: with several characters, each voice moves only the lips inside its
  mask (the multi InfiniteTalk weights).
- `foley` (M31): MMAudio, a finished clip's sound (no speech) as FLAC.

Input (`job["input"]`, built by `app/providers/runpod_video.py`):
- both: `image_url` (presigned GET), `prompt`, `width`, `height`, `output_put_url`
  (presigned PUT), `output_content_type` (the PUT must send exactly this Content-Type: it is
  part of the signature);
- `wan_i2v`: `negative_prompt`, `num_frames` (4n + 1), `fps`; optional (M33)
  `last_image_url` (presigned GET): the frame the clip ends on;
- `talking_head`: `audio_url` (presigned GET of 16 kHz mono WAV), or (M26) `speakers`
  (2-4 `{"audio_url", "mask_url"}`: a WAV each, as long as the scene, and a grayscale PNG
  mask, white where that character is) and `background_mask_url`.
- both, optional (M30): `tuning`, the speed settings (`workflows.py`); left out, every
  setting keeps its value from before M30.
- both, optional (M31): `finish` (`interpolate`; talking head also `upscale`); left out,
  the frames are saved as generated.
- `foley` (M31): `video_url` (presigned GET of the clip), `prompt` (may be empty),
  `negative_prompt`, `duration_ms`, `load_width` / `load_height` (the size the frames are
  read at), `output_put_url`, `output_content_type`.

Output: `{"ok": true, "frames": n, "seconds": s}` (the frames made; M37 also `nag`, whether
negative guidance ran, and the sampler's `seed`; foley:
`{"ok": true, "chunks": n, "seconds": s}`) or
`{"ok": false, "error": "..."}`. The runpod SDK (runpod-python `rp_job.py`, checked
2026-11-17) moves an `error` key out of the output into the job's error, so a failed job
reaches the app as `FAILED` with that reason and `{"ok": false}` as output; the app treats
both shapes as a failed clip and records its GPU time. Errors never quote a presigned URL
(its signature).

ComfyUI is started by the base image's start script before this handler runs; the handler
waits for it, runs one workflow per job, and deletes the job's files afterwards. Nothing here
touches money: RunPod bills the worker's time, and the app's `policy.executionTimeout` stops a
job that runs too long.
"""

import dataclasses
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import runpod  # type: ignore[import-not-found]
from workflows import (
    ENGINES,
    FOLEY_FPS,
    Nag,
    WorkflowError,
    build_foley_workflow,
    build_workflow,
    check_foley_input,
    check_input,
    foley_required_files,
    foley_required_models,
    output_files,
    required_files,
    required_models,
    workflow_seed,
)

COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
COMFY_DIR = Path(os.environ.get("COMFY_DIR", "/comfyui"))
ENGINE = os.environ.get("WORKER_ENGINE", "")
# How long to wait for ComfyUI to come up after a cold start (it loads its custom nodes).
COMFY_START_TIMEOUT_SECONDS = float(os.environ.get("COMFY_START_TIMEOUT_SECONDS", "300"))
# The handler's own limit on one workflow; RunPod's executionTimeout is the hard limit.
WORKFLOW_TIMEOUT_SECONDS = float(os.environ.get("WORKFLOW_TIMEOUT_SECONDS", "1500"))
HTTP_TIMEOUT_SECONDS = 120.0
POLL_SECONDS = 1.0
# Largest inputs the worker downloads (the app sends a JPEG/PNG frame and a short WAV; M31
# foley: a finished clip of at most 32 s).
MAX_DOWNLOAD_BYTES = {
    "image": 30 * 1024 * 1024,
    "audio": 60 * 1024 * 1024,
    "video": 300 * 1024 * 1024,
}
_URL = re.compile(r"https?://[^\s'\"]+")


def _without_signatures(text: str) -> str:
    """Error text with every URL cut to its scheme, host, and path."""
    return _URL.sub(lambda match: match.group(0).split("?", 1)[0], text)


def _download(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, method="GET")  # noqa: S310 (https, checked)
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
        data: bytes = response.read(limit + 1)
    if len(data) > limit:
        raise WorkflowError(f"An input is larger than {limit} bytes.")
    if not data:
        raise WorkflowError("An input is empty.")
    return data


def _upload(url: str, path: Path, content_type: str) -> None:
    """PUT the clip with exactly the signed Content-Type."""
    data = path.read_bytes()
    request = urllib.request.Request(  # noqa: S310 (https, checked)
        url,
        data=data,
        method="PUT",
        headers={"Content-Type": content_type, "Content-Length": str(len(data))},
    )
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
        if response.status not in (200, 201, 204):
            raise WorkflowError(f"The upload answered HTTP {response.status}.")


def _comfy(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 (the local ComfyUI)
        f"{COMFY_URL}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
            return json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:1000]
        raise WorkflowError(f"ComfyUI {path} answered HTTP {error.code}: {detail}") from error


def _wait_for_comfy() -> None:
    deadline = time.monotonic() + COMFY_START_TIMEOUT_SECONDS
    while True:
        try:
            _comfy("GET", "/system_stats")
            return
        except (OSError, WorkflowError):
            if time.monotonic() > deadline:
                raise WorkflowError("ComfyUI did not start.") from None
            time.sleep(POLL_SECONDS)


def _require_model(node_class: str, input_name: str, name: str) -> None:
    """Fail clearly when a model file the workflow needs is not on the volume (ComfyUI
    would answer a long validation error instead)."""
    info = _comfy("GET", f"/object_info/{node_class}")
    required = ((info or {}).get(node_class) or {}).get("input", {}).get("required", {})
    choices = (required.get(input_name) or [[]])[0]
    if name not in choices:
        raise WorkflowError(
            f"The model file {name} is not on the network volume (docs/runpod.md lists it)."
        )


# M37: the node each clip engine's NAG needs (KJNodes for Wan, the wrapper for lip-sync).
NAG_NODES = {"wan_i2v": "WanVideoNAG", "talking_head": "WanVideoApplyNAG"}


def _has_node(node_class: str) -> bool:
    """Whether ComfyUI registered a node (its custom node package imported)."""
    try:
        info = _comfy("GET", f"/object_info/{node_class}")
    except WorkflowError:
        return False
    return isinstance(info, dict) and node_class in info


def _require_file(path: str) -> None:
    """M31: a model file a node reads by path; without it the node would download one at
    run time, unpinned."""
    if not Path(path).is_file():
        raise WorkflowError(
            f"The model file {path} is not on the network volume (docs/runpod.md lists it)."
        )


def _run_workflow(workflow: dict[str, Any]) -> dict[str, Any]:
    """Queue the workflow and wait for its history entry; its outputs."""
    queued = _comfy("POST", "/prompt", {"prompt": workflow, "client_id": uuid.uuid4().hex})
    prompt_id = queued.get("prompt_id") if isinstance(queued, dict) else None
    if not prompt_id:
        raise WorkflowError(f"ComfyUI did not queue the workflow: {queued}")
    deadline = time.monotonic() + WORKFLOW_TIMEOUT_SECONDS
    while True:
        history = _comfy("GET", f"/history/{prompt_id}")
        entry = history.get(prompt_id) if isinstance(history, dict) else None
        status = (entry or {}).get("status") or {}
        if status.get("status_str") == "error":
            messages = [
                message[1]
                for message in status.get("messages", [])
                if message and message[0] == "execution_error"
            ]
            reason = messages[0].get("exception_message", "") if messages else ""
            raise WorkflowError(f"The workflow failed: {str(reason).strip()[:400]}")
        if entry is not None and status.get("completed"):
            outputs: dict[str, Any] = entry.get("outputs", {})
            _comfy("POST", "/history", {"delete": [prompt_id]})
            return outputs
        if time.monotonic() > deadline:
            _comfy("POST", "/interrupt", {})
            raise WorkflowError("The workflow took too long and was stopped.")
        time.sleep(POLL_SECONDS)


def _frame_count(path: Path, planned: int) -> int:
    """The frames in the MP4 (PyAV, which ComfyUI installs), or the planned count."""
    try:
        import av  # type: ignore[import-not-found]

        with av.open(str(path)) as container:
            frames = int(container.streams.video[0].frames)
    except Exception:  # the count is informational; the app measures the clip itself
        return planned
    return frames or planned


def _foley(job: dict[str, Any], token: str, written: list[Path]) -> dict[str, Any]:
    """M31: the clip's sound, saved as FLAC and uploaded."""
    job_input = check_foley_input(job.get("input") or {})
    _wait_for_comfy()
    for node_class, input_name, model in foley_required_models():
        _require_model(node_class, input_name, model)
    for path in foley_required_files():
        _require_file(path)
    video_path = COMFY_DIR / "input" / f"studio-{token}-clip.mp4"
    written.append(video_path)
    video_path.write_bytes(_download(job_input.video_url, MAX_DOWNLOAD_BYTES["video"]))
    workflow, chunks = build_foley_workflow(
        job_input, video_path=str(video_path), output_prefix=f"studio/{token}/ambience"
    )
    outputs = _run_workflow(workflow)
    files = [COMFY_DIR / "output" / name for name in output_files(outputs)]
    sounds = [path for path in files if path.suffix == ".flac" and path.is_file()]
    if not sounds:
        raise WorkflowError("The workflow wrote no sound.")
    _upload(job_input.output_put_url, sounds[0], job_input.output_content_type)
    return {"ok": True, "chunks": len(chunks), "seconds": round(sum(chunks) / FOLEY_FPS, 3)}


def handler(job: dict[str, Any]) -> dict[str, Any]:
    token = uuid.uuid4().hex
    inputs_dir = COMFY_DIR / "input"
    # Everything the workflow saves lands in this job's own folder (VHS also writes a
    # first-frame PNG next to the MP4), deleted afterwards.
    outputs_dir = COMFY_DIR / "output" / "studio" / token
    written: list[Path] = []
    try:
        if ENGINE not in ENGINES:
            raise WorkflowError(f"WORKER_ENGINE must be one of {sorted(ENGINES)}.")
        if ENGINE == "foley":
            return _foley(job, token, written)
        job_input = check_input(ENGINE, job.get("input") or {})
        _wait_for_comfy()
        for node_class, input_name, model in required_models(ENGINE, job_input):
            _require_model(node_class, input_name, model)
        for path in required_files(job_input):
            _require_file(path)
        # M37: a clip is never lost to NAG: without its node the clip is made as before
        # M37, and the output says so (`nag: false`).
        if job_input.nag.use and not _has_node(NAG_NODES[ENGINE]):
            job_input = dataclasses.replace(job_input, nag=Nag())
        image = _download(job_input.image_url, MAX_DOWNLOAD_BYTES["image"])
        image_name = f"studio-{token}-first-frame{job_input.image_suffix(image)}"
        (inputs_dir / image_name).write_bytes(image)
        written.append(inputs_dir / image_name)
        last_image_name: str | None = None
        if job_input.last_image_url:
            last = _download(job_input.last_image_url, MAX_DOWNLOAD_BYTES["image"])
            last_image_name = f"studio-{token}-last-frame{job_input.image_suffix(last)}"
            (inputs_dir / last_image_name).write_bytes(last)
            written.append(inputs_dir / last_image_name)
        audio_urls: list[str] = (
            [job_input.audio_url]
            if job_input.audio_url
            else [speaker.audio_url for speaker in job_input.speakers]
        )
        audio_paths: list[Path] = []
        for number, url in enumerate(audio_urls):
            path = inputs_dir / f"studio-{token}-audio-{number}.wav"
            written.append(path)
            path.write_bytes(_download(url, MAX_DOWNLOAD_BYTES["audio"]))
            audio_paths.append(path)
        mask_names: list[str] = []
        if job_input.speakers:
            mask_urls = [speaker.mask_url for speaker in job_input.speakers]
            if job_input.background_mask_url is None:
                raise WorkflowError("Several voices need a background mask.")
            for number, url in enumerate([*mask_urls, job_input.background_mask_url]):
                data = _download(url, MAX_DOWNLOAD_BYTES["image"])
                if job_input.image_suffix(data) != ".png":
                    raise WorkflowError("Speaker masks must be PNG images.")
                name = f"studio-{token}-mask-{number}.png"
                written.append(inputs_dir / name)
                (inputs_dir / name).write_bytes(data)
                mask_names.append(name)
        workflow, frames, fps = build_workflow(
            ENGINE,
            job_input,
            image_name=image_name,
            audio_paths=audio_paths,
            mask_names=mask_names,
            output_prefix=f"studio/{token}/clip",
            last_image_name=last_image_name,
        )
        outputs = _run_workflow(workflow)
        files = [COMFY_DIR / "output" / name for name in output_files(outputs)]
        videos = [path for path in files if path.suffix == ".mp4" and path.is_file()]
        if not videos:
            raise WorkflowError("The workflow wrote no MP4.")
        _upload(job_input.output_put_url, videos[0], job_input.output_content_type)
        made = _frame_count(videos[0], frames)
        return {
            "ok": True,
            "frames": made,
            "seconds": round(made / fps, 3),
            "nag": job_input.nag.use,
            "seed": workflow_seed(workflow),
        }
    except Exception as error:  # every failure is answered, never raised to RunPod
        return {"ok": False, "error": _without_signatures(f"{error}")[:500]}
    finally:
        for path in written:
            path.unlink(missing_ok=True)
        shutil.rmtree(outputs_dir, ignore_errors=True)


if __name__ == "__main__":
    runpod.serverless.start({"handler": handler})
