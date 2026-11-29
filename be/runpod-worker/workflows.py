"""The worker's two ComfyUI workflows in API format, and its input checks (M25). Pure
functions and the standard library only, so they can be read and run without a GPU.

Node names, inputs, and settings were checked on 2026-11-17 against their sources:
- Wan 2.2 I2V A14B: the official ComfyUI template `video_wan2_2_14B_i2v.json`
  (Comfy-Org/workflow_templates; docs.comfy.org "Wan2.2 Video Generation") with its 4-step
  Lightning LoRAs on, and the node definitions in Comfy-Org/ComfyUI (`nodes.py`,
  `comfy_extras/nodes_wan.py`, `nodes_model_advanced.py`): two `KSamplerAdvanced` passes
  (high noise steps 0-2 with leftover noise, low noise steps 2-4), 4 steps, cfg 1, `euler` /
  `simple`, `ModelSamplingSD3` shift 5 on both models, LoRA strength 1, 16 fps.
- InfiniteTalk: kijai/ComfyUI-WanVideoWrapper 1.4.8, its example
  `wanvideo_2_1_14B_I2V_InfiniteTalk_example_03.json` and node sources (`multitalk/nodes.py`,
  `nodes_sampler.py`, `nodes_model_loading.py`): Wan 2.1 I2V 14B 480p + InfiniteTalk (GGUF
  Q8 both; GGUF and non-GGUF cannot be mixed), the Lightx2v step-distill LoRA, 6 steps, cfg 1,
  shift 11, `dpm++_sde`, 81-frame windows with 9 motion frames, 25 fps. The sampler decodes
  itself (`WanVideoPassImagesFromSamples` hands the frames on). Differences from the example:
  `sdpa` attention and no torch.compile by default (M30: both are `tuning` options), core
  `ImageScale` instead of KJNodes' resize, the local `Wav2VecModelLoader` instead of a
  download at run time, and no vocal separation (the app's speech is clean TTS).
- Frame count (M26, 2026-11-17): InfiniteTalk renders whole 81-frame windows (each next one
  adds 81 - 9 = 72 frames) and the wrapper's loop (`multitalk/multitalk_loop.py`) never
  trims the result, so the first real clip, asked for 117 frames (4.68 s of audio), came
  back with 153 (6.12 s; ffprobe: 25/1 fps, 153 frames, timestamps regular). Core
  `ImageFromBatch` (ComfyUI v0.34.0 `comfy_extras/nodes_images.py`) now keeps exactly the
  first `frames` frames, so a clip lasts `frames / 25` s and frame n is audio frame n.
- Several characters (M26, 2026-11-17): the same workflow with the multi InfiniteTalk
  weights, one `LoadAudio` per voice into `MultiTalkWav2VecEmbeds`' `audio_1` ... `audio_4`
  (`multi_audio_type` `para`: the voices play together, each on the scene's timeline), and
  `ref_target_masks`: one mask per voice, then the background mask (the wrapper's
  `multitalk/multitalk.py` takes the argmax over exactly voices + 1 maps; it interpolates
  the masks to the latent token grid itself). The app draws the masks at the scene image's
  size; here they go through the same `ImageScale` centre crop as the first frame
  (nearest-exact, so they stay binary), are batched with core `ImageBatch` (deprecated but
  registered in v0.34.0) and become a MASK with `ImageToMask` (red channel; `LoadImage`
  converts a gray PNG to RGB). A silent voice (a character who does not speak) is fine:
  the node's loudness normalisation leaves silence as it is. The model was trained for two
  speakers; three or four use the wrapper's general case.
- Speed tuning (M30, `plans/milestones/M30/M30-decisions.md`, checked 2026-11-18 against the
  wrapper 1.4.8's
  `nodes_model_loading.py` and ComfyUI v0.34.0): an optional `tuning` input. Every default
  is the setting before M30, so a job without it builds exactly the same workflow. Talking
  head: `model_format` (GGUF Q8, or Kijai's fp8 e4m3fn scaled files loaded with
  `fp8_e4m3fn_scaled`; base model and InfiniteTalk always change together, the wrapper
  refuses GGUF mixed with fp8), `attention` (`sdpa` or `sageattn`: sageattention 1.0.6,
  Triton kernels), `block_swap` (0: no `WanVideoBlockSwap`, the whole model on the GPU),
  `steps` (4 or 6), and `torch_compile` (`WanVideoTorchCompileSettings` with the example's
  values). `fp8_scaled_fast` (`fp8_e4m3fn_scaled_fast`, fp8 matmul) is refused: the
  loader needs the LoRA merged for it (benchmark round 1, 2026-11-18: "fp8_fast is not
  supported with unmerged LoRAs"), and with `WanVideoLoraSelect`'s `merge_loras` on,
  ComfyUI did not start (round 2: "ComfyUI did not start" after "Connection refused").
  Wan: `torch_compile` (core `TorchCompileModel`, inductor, on both experts after their
  shift) is refused: both tries failed (round 3, 2026-11-18: "Cannot access data pointer
  of Tensor (e.g. FakeTensor, ...)", it traced into a custom kernel); `false` is accepted.
  Neither is debugged yet (docs/runpod.md §8).
- Livelier Wan motion (M35a, `plans/milestones/M35/M35a-decisions.md`): the 4-step Lightning LoRAs
  damp
  motion (the lightx2v maintainers say so; users report two workarounds). Two optional Wan
  `tuning` keys, both off by default, using only the files on the volume:
  `high_noise_lora_strength` (0.25-1.0, the strength of node 3's LoRA; 1.0 is the template)
  and `base_steps` (0 or 2): with 2, three `KSamplerAdvanced` passes over 2 + 4 steps, the
  high-noise expert without the LoRA at cfg 3.5 first (steps 0-2: its negative prompt
  applies, as ComfyUI skips the negative pass at cfg 1), then the high-noise Lightning pass
  (2-4) and the low-noise one (4-6), cfg 1, shift 5 on all three so they share one sigma
  schedule. Off, the workflow is exactly the one before M35a.
- Both save with VideoHelperSuite's `VHS_VideoCombine` (`video/h264-mp4`, yuv420p, crf 19,
  video only): its inputs are stable across ComfyUI versions, unlike core `SaveVideo`'s
  nested format input. `/history` lists the file under `outputs[node]["gifs"]`.
- Finishing (M31, `plans/milestones/M31/M31-decisions.md`, checked 2026-11-18 against
  ComfyUI-Frame-Interpolation 1.0.11 and ComfyUI v0.34.0): an optional `finish` input.
  Left out, nothing changes. `upscale` (talking head only): core `UpscaleModelLoader` +
  `ImageUpscaleWithModel` with RealESRGAN x2plus, first, so the costly model sees half the
  frames. `interpolate`: `RIFE VFI` (rife49, the node's defaults) doubles the frame rate;
  N frames become 2N - 1, so the last frame is appended once more (`ImageFromBatch` -1,
  `ImageBatch`): 2N frames at 2f fps last exactly N / f s, and the talking head's trim to
  the audio's frames (M26) comes first, so its lips stay on the audio.
- Foley (M31, a third engine, `foley`): kijai/ComfyUI-MMAudio 1.0.3 makes a clip's sound
  from its picture and a prompt. VideoHelperSuite's `VHS_LoadVideoPath` reads the clip at
  25 fps (MMAudio's sync rate: its `process_video_tensor` does not resample) with its
  shorter side at 384; the clip is cut into the fewest equal chunks of at most 8 s (the
  length MMAudio is trained on), each sampled (`MMAudioSampler`, large 44k v2, 25 steps,
  cfg 4.5), trimmed to its exact length (`TrimAudioDuration`), joined in order
  (`AudioConcat`), and saved as FLAC (core `SaveAudio`, deprecated but registered in
  v0.34.0; `/history` lists it under `outputs[node]["audio"]`).
- End frame (M33, `plans/milestones/M33/M33-decisions.md` Q6, checked 2026-11-19 against ComfyUI
  v0.34.0
  `comfy_extras/nodes_wan.py`): with an optional `last_image_url` (Wan only), core
  `WanFirstLastFrameToVideo` (the same inputs and outputs as `WanImageToVideo`, plus
  `end_image`) replaces node 12, and a second `LoadImage` (node 17) holds the last frame;
  the same models and LoRAs. Without it the workflow is exactly the one before M33.
- Normalized Attention Guidance (M37, `plans/milestones/M37/M37-decisions.md` A, checked
  2026-11-20): at
  cfg 1 neither sampler runs a negative pass, so a negative prompt does nothing. NAG
  applies one inside every cross-attention instead. Wan: KJNodes 1.5.0's `WanVideoNAG`
  (`nodes/model_optimization_nodes.py`: `model`, `conditioning`, `nag_scale` 11,
  `nag_alpha` 0.25, `nag_tau` 2.5; it patches each block's `cross_attn.forward`, and
  ComfyUI v0.34.0's `WanT2VCrossAttention.forward(x, context, transformer_options, **kw)`
  is the signature it expects) on every model a sampler uses, conditioned on a third
  `CLIPTextEncode` with the NAG text. Talking head: the wrapper 1.4.8's `WanVideoApplyNAG`
  (`original_text_embeds`, `nag_text_embeds`, same defaults) over
  `WanVideoTextEncodeCached`'s two outputs; its negative prompt (unused at cfg 1) becomes
  the NAG text. An optional `use_nag` input switches it on; without it every workflow is
  exactly the one before M37. An optional `seed` (M37) replaces the random one.
"""

import math
import secrets
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENGINES = frozenset({"wan_i2v", "talking_head", "foley"})
# The engines that make video clips (M31: `foley` makes a clip's sound).
CLIP_ENGINES = frozenset({"wan_i2v", "talking_head"})

# Model files, flat in the network volume's folders (docs/runpod.md lists their sources).
WAN_HIGH_NOISE_MODEL = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
WAN_LOW_NOISE_MODEL = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
WAN_HIGH_NOISE_LORA = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
WAN_LOW_NOISE_LORA = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"
WAN_TEXT_ENCODER = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"
TALK_BASE_MODEL = "wan2.1-i2v-14b-480p-Q8_0.gguf"
TALK_INFINITETALK_MODEL = "Wan2_1-InfiniteTalk_Single_Q8.gguf"
# M26: several characters, each moving its lips with its own voice.
TALK_INFINITETALK_MULTI_MODEL = "Wan2_1-InfiniteTalk_Multi_Q8.gguf"
TALK_LORA = "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"
TALK_TEXT_ENCODER = "umt5-xxl-enc-bf16.safetensors"
TALK_VAE = "Wan2_1_VAE_bf16.safetensors"
TALK_CLIP_VISION = "clip_vision_h.safetensors"
TALK_WAV2VEC = "wav2vec2-chinese-base_fp16.safetensors"
# M30: the same three models as fp8 e4m3fn scaled weights (Kijai/WanVideo_comfy_fp8_scaled).
TALK_BASE_MODEL_FP8 = "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors"
TALK_INFINITETALK_MODEL_FP8 = "Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors"
TALK_INFINITETALK_MULTI_MODEL_FP8 = "Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors"
# M31: finishing. The upscaler is in the volume's `upscale_models` folder; RIFE's checkpoint
# is where Frame-Interpolation's config.yaml (written by the Dockerfile) points.
VOLUME_MODELS_DIR = "/runpod-volume/models"
UPSCALE_MODEL = "RealESRGAN_x2plus.pth"
RIFE_CHECKPOINT = "rife49.pth"
RIFE_CHECKPOINT_PATH = f"{VOLUME_MODELS_DIR}/frame_interpolation/rife/{RIFE_CHECKPOINT}"
# M31: foley (the volume's `mmaudio` folder, BigVGAN in the folder the node reads).
MMAUDIO_MODEL = "mmaudio_large_44k_v2_fp16.safetensors"
MMAUDIO_VAE = "mmaudio_vae_44k_fp16.safetensors"
MMAUDIO_SYNCHFORMER = "mmaudio_synchformer_fp16.safetensors"
MMAUDIO_CLIP = "apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors"
BIGVGAN_DIR = f"{VOLUME_MODELS_DIR}/mmaudio/nvidia/bigvgan_v2_44khz_128band_512x"
BIGVGAN_FILES = (f"{BIGVGAN_DIR}/config.json", f"{BIGVGAN_DIR}/bigvgan_generator.pt")

# Wan 2.2 Lightning (the template's 4-step settings).
WAN_STEPS = 4
WAN_SPLIT_STEP = 2
WAN_SHIFT = 5.0
# M35a, Wan `tuning`: the high-noise Lightning LoRA's strength (its default 1.0), and the
# steps the high-noise expert runs first without the LoRA, at the official non-Lightning
# template's cfg (0: none, the template as it is).
WAN_LORA_STRENGTH_RANGE = (0.25, 1.0)
WAN_BASE_STEP_CHOICES = (0, 2)
WAN_BASE_CFG = 3.5
WAN_MAX_FRAMES = 129  # 8 s at 16 fps, 4n + 1
# InfiniteTalk (the example's settings).
TALK_FPS = 25
TALK_STEPS = 6
TALK_SHIFT = 11.0
TALK_WINDOW_FRAMES = 81
TALK_MOTION_FRAMES = 9
TALK_MAX_SECONDS = 30.0
TALK_MAX_SPEAKERS = 4  # audio_1 ... audio_4
TALK_BLOCK_SWAP = 20
TALK_MAX_BLOCK_SWAP = 40  # the 14B model's transformer blocks
# M31: finishing doubles the frame rate; the upscale keeps at most this many frames in RAM
# (float32: 300 frames at 1664x960 are 5.7 GB, twice that after interpolation).
FINISH_MAX_UPSCALE_FRAMES = 300
# M31: foley. MMAudio reads frames at its sync rate and is trained on 8 s.
FOLEY_FPS = 25
FOLEY_CHUNK_FRAMES = 8 * FOLEY_FPS
FOLEY_MAX_MS = 32_000
FOLEY_STEPS = 25
FOLEY_CFG = 4.5
FOLEY_MAX_LOAD_SIDE_PX = 1024
# The app sends no negative prompt for lip-sync clips; the same things are avoided, and
# (M36-0) stray hands. At the sampler's cfg 1 WanVideoWrapper 1.4.8 skips the negative pass
# (`nodes_sampler.py`), so this matters only if the cfg is ever raised; the app's
# `LIP_SYNC_INSTRUCTION` carries the same rule in the positive prompt.
TALK_NEGATIVE_PROMPT = (
    "text, captions, subtitles, speech bubbles, watermark, logo, extra hands, extra arms, "
    "extra fingers, hand entering frame, gesturing hands, extra limbs, extra person, "
    "deformed hands, morphing face"
)
# The output: H.264 MP4, video only (the app keeps its own audio).
VIDEO_FORMAT = {
    "format": "video/h264-mp4",
    "pix_fmt": "yuv420p",
    "crf": 19,
    "save_metadata": False,
    "trim_to_audio": False,
}
_IMAGE_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"))
_MAX_SIDE_PX = 1920
_SEED_LIMIT = 2**32
# M37: Normalized Attention Guidance (module docstring). The node defaults, their ranges,
# and the text used when a job switches NAG on without its own.
NAG_DEFAULT_SCALE = 11.0
NAG_DEFAULT_TAU = 2.5
NAG_DEFAULT_ALPHA = 0.25
NAG_RANGES = {"nag_scale": (0.0, 100.0), "nag_tau": (0.0, 10.0), "nag_alpha": (0.0, 1.0)}
NAG_MAX_PROMPT_CHARS = 500
WAN_NAG_PROMPT = (
    "extra person, another person entering, stranger, people walking in, extra hands, "
    "extra arms, disembodied hand, objects appearing, text, watermark"
)


class WorkflowError(Exception):
    """A job this worker cannot do; its message goes back to the app."""


@dataclass(frozen=True)
class TalkModels:
    """The files and quantization of one talking-head `model_format` (M30)."""

    base: str
    single: str
    multi: str
    quantization: str


TALK_MODEL_FORMATS = {
    "gguf_q8": TalkModels(
        TALK_BASE_MODEL, TALK_INFINITETALK_MODEL, TALK_INFINITETALK_MULTI_MODEL, "disabled"
    ),
    "fp8_scaled": TalkModels(
        TALK_BASE_MODEL_FP8,
        TALK_INFINITETALK_MODEL_FP8,
        TALK_INFINITETALK_MULTI_MODEL_FP8,
        "fp8_e4m3fn_scaled",
    ),
}
# fp8 matmul: refused until it works (see the module docstring).
TALK_FP8_FAST_REFUSED = (
    "`tuning.model_format` fp8_scaled_fast does not work on this worker (M30 benchmark "
    "round 2: ComfyUI did not start with it); use fp8_scaled."
)
# torch.compile of Wan's experts: refused until it works (see the module docstring).
WAN_COMPILE_REFUSED = (
    "`tuning.torch_compile` does not work for wan_i2v on this worker (M30 benchmark "
    "round 3: it failed tracing into a custom kernel); leave it out."
)
TALK_ATTENTION_MODES = ("sdpa", "sageattn")
TALK_STEP_CHOICES = (4, 6)
# The keys each engine's `tuning` may have (M30).
TUNING_KEYS = {
    "talking_head": frozenset(
        {"model_format", "attention", "block_swap", "steps", "torch_compile"}
    ),
    "wan_i2v": frozenset({"torch_compile", "high_noise_lora_strength", "base_steps"}),
}
# The keys each engine's `finish` may have (M31).
FINISH_KEYS = {
    "talking_head": frozenset({"interpolate", "upscale"}),
    "wan_i2v": frozenset({"interpolate"}),
}


@dataclass(frozen=True)
class Tuning:
    """M30: the speed settings of a job. The defaults are the settings before M30."""

    model_format: str = "gguf_q8"
    attention: str = "sdpa"
    block_swap: int = TALK_BLOCK_SWAP
    steps: int = TALK_STEPS
    torch_compile: bool = False
    # M35a, Wan only.
    high_noise_lora_strength: float = 1.0
    base_steps: int = 0

    @property
    def talk_models(self) -> TalkModels:
        return TALK_MODEL_FORMATS[self.model_format]


@dataclass(frozen=True)
class Finish:
    """M31: what is done to the frames after generation. Both off: as before M31."""

    interpolate: bool = False
    upscale: bool = False


@dataclass(frozen=True)
class Nag:
    """M37: Normalized Attention Guidance of a job; off unless the job asks for it."""

    use: bool = False
    prompt: str = ""
    scale: float = NAG_DEFAULT_SCALE
    tau: float = NAG_DEFAULT_TAU
    alpha: float = NAG_DEFAULT_ALPHA


@dataclass(frozen=True)
class SpeakerUrls:
    """One voice of a lip-sync clip with several characters and its mask (M26)."""

    audio_url: str
    mask_url: str


@dataclass(frozen=True)
class WorkerInput:
    image_url: str
    prompt: str
    width: int
    height: int
    output_put_url: str
    output_content_type: str
    negative_prompt: str = ""
    num_frames: int = 0
    fps: int = 0
    audio_url: str | None = None
    # M26: 2-4 voices with their masks, and the background mask (instead of `audio_url`).
    speakers: tuple[SpeakerUrls, ...] = ()
    background_mask_url: str | None = None
    tuning: Tuning = Tuning()
    finish: Finish = Finish()
    # M33, Wan only: the frame the clip should end on (`WanFirstLastFrameToVideo`).
    last_image_url: str | None = None
    # M37: negative guidance at cfg 1, and the sampler's seed (random when None).
    nag: Nag = Nag()
    seed: int | None = None

    def image_suffix(self, data: bytes) -> str:
        """The image's extension from its content (PNG, JPEG, or WEBP)."""
        for signature, suffix in _IMAGE_SIGNATURES:
            if data.startswith(signature):
                return suffix
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ".webp"
        raise WorkflowError("The first frame is not a PNG, JPEG, or WEBP image.")


def _text(job_input: dict[str, Any], key: str, *, required: bool = True) -> str:
    value = job_input.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise WorkflowError(f"`{key}` must be a non-empty string.")
    return value


def _url(job_input: dict[str, Any], key: str) -> str:
    value = _text(job_input, key)
    if not value.startswith("https://"):
        raise WorkflowError(f"`{key}` must be an https URL.")
    return value


def _int(job_input: dict[str, Any], key: str, low: int, high: int) -> int:
    value = job_input.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise WorkflowError(f"`{key}` must be a whole number from {low} to {high}.")
    return value


def _speakers(job_input: dict[str, Any]) -> tuple[SpeakerUrls, ...]:
    raw = job_input.get("speakers")
    if not isinstance(raw, list) or not 2 <= len(raw) <= TALK_MAX_SPEAKERS:
        raise WorkflowError(f"`speakers` must list 2 to {TALK_MAX_SPEAKERS} voices.")
    speakers = []
    for item in raw:
        if not isinstance(item, dict):
            raise WorkflowError("Each speaker has an `audio_url` and a `mask_url`.")
        speakers.append(
            SpeakerUrls(audio_url=_url(item, "audio_url"), mask_url=_url(item, "mask_url"))
        )
    return tuple(speakers)


def _choice(raw: dict[str, Any], key: str, choices: Sequence[Any], default: Any) -> Any:
    value = raw.get(key, default)
    if isinstance(value, bool) or value not in choices:
        raise WorkflowError(f"`tuning.{key}` must be one of {', '.join(map(str, choices))}.")
    return value


def _strength(raw: dict[str, Any], default: float) -> float:
    """M35a: the high-noise LoRA strength, a number in `WAN_LORA_STRENGTH_RANGE`."""
    value = raw.get("high_noise_lora_strength", default)
    low, high = WAN_LORA_STRENGTH_RANGE
    if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
        raise WorkflowError(f"`tuning.high_noise_lora_strength` must be from {low} to {high}.")
    return float(value)


def _tuning(engine: str, job_input: dict[str, Any]) -> Tuning:
    """M30: the job's speed settings; what it leaves out keeps the default."""
    raw = job_input.get("tuning", {})
    if not isinstance(raw, dict):
        raise WorkflowError("`tuning` must be an object.")
    unknown = sorted(set(raw) - TUNING_KEYS[engine])
    if unknown:
        raise WorkflowError(f"Unknown `tuning` for {engine}: {', '.join(unknown)}.")
    default = Tuning()
    torch_compile = raw.get("torch_compile", default.torch_compile)
    if not isinstance(torch_compile, bool):
        raise WorkflowError("`tuning.torch_compile` must be true or false.")
    if engine != "talking_head":
        if torch_compile:
            raise WorkflowError(WAN_COMPILE_REFUSED)
        return Tuning(
            high_noise_lora_strength=_strength(raw, default.high_noise_lora_strength),
            base_steps=_choice(raw, "base_steps", WAN_BASE_STEP_CHOICES, default.base_steps),
        )
    if raw.get("model_format") == "fp8_scaled_fast":
        raise WorkflowError(TALK_FP8_FAST_REFUSED)
    return Tuning(
        model_format=_choice(raw, "model_format", tuple(TALK_MODEL_FORMATS), default.model_format),
        attention=_choice(raw, "attention", TALK_ATTENTION_MODES, default.attention),
        block_swap=(
            _int(raw, "block_swap", 0, TALK_MAX_BLOCK_SWAP)
            if "block_swap" in raw
            else default.block_swap
        ),
        steps=_choice(raw, "steps", TALK_STEP_CHOICES, default.steps),
        torch_compile=torch_compile,
    )


def _finish(engine: str, job_input: dict[str, Any]) -> Finish:
    """M31: what to do after generation; what it leaves out stays off."""
    raw = job_input.get("finish", {})
    if not isinstance(raw, dict):
        raise WorkflowError("`finish` must be an object.")
    unknown = sorted(set(raw) - FINISH_KEYS[engine])
    if unknown:
        raise WorkflowError(f"Unknown `finish` for {engine}: {', '.join(unknown)}.")
    for key, value in raw.items():
        if not isinstance(value, bool):
            raise WorkflowError(f"`finish.{key}` must be true or false.")
    return Finish(interpolate=raw.get("interpolate", False), upscale=raw.get("upscale", False))


def _nag(engine: str, job_input: dict[str, Any]) -> Nag:
    """M37: `use_nag` switches it on; the text and the three numbers are optional."""
    use = job_input.get("use_nag", False)
    if not isinstance(use, bool):
        raise WorkflowError("`use_nag` must be true or false.")
    numbers: dict[str, float] = {}
    for key, (low, high) in NAG_RANGES.items():
        value = job_input.get(key)
        if value is None:
            continue
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not low <= value <= high
        ):
            raise WorkflowError(f"`{key}` must be from {low} to {high}.")
        numbers[key] = float(value)
    prompt = job_input.get("nag_prompt", "")
    if not isinstance(prompt, str) or len(prompt) > NAG_MAX_PROMPT_CHARS:
        raise WorkflowError(
            f"`nag_prompt` must be text of at most {NAG_MAX_PROMPT_CHARS} characters."
        )
    if not use:
        return Nag()
    default_prompt = TALK_NEGATIVE_PROMPT if engine == "talking_head" else WAN_NAG_PROMPT
    return Nag(
        use=True,
        prompt=prompt.strip() or default_prompt,
        scale=numbers.get("nag_scale", NAG_DEFAULT_SCALE),
        tau=numbers.get("nag_tau", NAG_DEFAULT_TAU),
        alpha=numbers.get("nag_alpha", NAG_DEFAULT_ALPHA),
    )


def _seed(job_input: dict[str, Any]) -> int | None:
    """M37: the sampler's seed when the job sends one."""
    return _int(job_input, "seed", 0, _SEED_LIMIT - 1) if "seed" in job_input else None


def check_input(engine: str, job_input: dict[str, Any]) -> WorkerInput:
    """The job's input, checked against what `app/providers/runpod_video.py` sends."""
    if engine not in CLIP_ENGINES:
        raise WorkflowError(f"Unknown clip engine {engine!r}.")
    width = _int(job_input, "width", 16, _MAX_SIDE_PX)
    height = _int(job_input, "height", 16, _MAX_SIDE_PX)
    if width % 16 or height % 16:
        raise WorkflowError("`width` and `height` must be multiples of 16.")
    image_url = _url(job_input, "image_url")
    prompt = _text(job_input, "prompt")
    output_put_url = _url(job_input, "output_put_url")
    output_content_type = _text(job_input, "output_content_type")
    tuning = _tuning(engine, job_input)
    finish = _finish(engine, job_input)
    nag = _nag(engine, job_input)
    seed = _seed(job_input)
    if engine == "talking_head":
        if "last_image_url" in job_input:
            raise WorkflowError("`last_image_url` is for Wan clips only.")
        speakers: tuple[SpeakerUrls, ...] = ()
        background_mask_url: str | None = None
        audio_url: str | None = None
        if "speakers" in job_input:
            if "audio_url" in job_input:
                raise WorkflowError("Send either `audio_url` or `speakers`, not both.")
            speakers = _speakers(job_input)
            background_mask_url = _url(job_input, "background_mask_url")
        else:
            audio_url = _url(job_input, "audio_url")
        return WorkerInput(
            image_url=image_url,
            prompt=prompt,
            width=width,
            height=height,
            output_put_url=output_put_url,
            output_content_type=output_content_type,
            audio_url=audio_url,
            speakers=speakers,
            background_mask_url=background_mask_url,
            tuning=tuning,
            finish=finish,
            nag=nag,
            seed=seed,
        )
    num_frames = _int(job_input, "num_frames", 5, WAN_MAX_FRAMES)
    if (num_frames - 1) % 4:
        raise WorkflowError("`num_frames` must be 4n + 1.")
    return WorkerInput(
        image_url=image_url,
        prompt=prompt,
        width=width,
        height=height,
        output_put_url=output_put_url,
        output_content_type=output_content_type,
        negative_prompt=_text(job_input, "negative_prompt", required=False),
        num_frames=num_frames,
        fps=_int(job_input, "fps", 1, 60),
        tuning=tuning,
        finish=finish,
        last_image_url=(
            _url(job_input, "last_image_url") if "last_image_url" in job_input else None
        ),
        nag=nag,
        seed=seed,
    )


def required_models(engine: str, job: WorkerInput) -> list[tuple[str, str, str]]:
    """The model files (loader node, its input, file name) to find on the volume before
    anything runs: the multi weights (M26), another `model_format`'s files (M30), and the
    upscaler (M31). The GGUF base and single files have been on every volume since M25."""
    upscaler = [("UpscaleModelLoader", "model_name", UPSCALE_MODEL)] if job.finish.upscale else []
    if engine != "talking_head":
        return upscaler
    models = job.tuning.talk_models
    infinitetalk = (
        "MultiTalkModelLoader",
        "model",
        models.multi if job.speakers else models.single,
    )
    if job.tuning.model_format == "gguf_q8":
        return ([infinitetalk] if job.speakers else []) + upscaler
    return [("WanVideoModelLoader", "model", models.base), infinitetalk, *upscaler]


def required_files(job: WorkerInput) -> list[str]:
    """M31: files read by path, not through a loader's list: RIFE's checkpoint (its node
    would download a missing one at run time)."""
    return [RIFE_CHECKPOINT_PATH] if job.finish.interpolate else []


def wav_seconds(path: Path) -> float:
    """The length of a WAV file (the app sends 16 kHz mono 16-bit PCM)."""
    try:
        with wave.open(str(path), "rb") as audio:
            frames, rate = audio.getnframes(), audio.getframerate()
    except (wave.Error, EOFError) as error:
        raise WorkflowError("The driving audio is not a WAV file.") from error
    if rate <= 0 or frames <= 0:
        raise WorkflowError("The driving audio is empty.")
    return frames / rate


def _video_combine(images: list[Any], fps: int, prefix: str) -> dict[str, Any]:
    return {
        "class_type": "VHS_VideoCombine",
        "inputs": {
            "images": images,
            "frame_rate": fps,
            "loop_count": 0,
            "filename_prefix": prefix,
            "pingpong": False,
            "save_output": True,
            **VIDEO_FORMAT,
        },
    }


def finish_nodes(
    workflow: dict[str, Any], images: list[Any], finish: Finish
) -> tuple[list[Any], int]:
    """M31: add the finishing nodes (50-54) after `images`; the finished images and the
    frame rate's factor. Upscale first (half the frames for the costly model), then RIFE
    x2 and the last frame once more, so the clip keeps its exact length."""
    if finish.upscale:
        workflow["50"] = {
            "class_type": "UpscaleModelLoader",
            "inputs": {"model_name": UPSCALE_MODEL},
        }
        workflow["51"] = {
            "class_type": "ImageUpscaleWithModel",
            "inputs": {"upscale_model": ["50", 0], "image": images},
        }
        images = ["51", 0]
    if not finish.interpolate:
        return images, 1
    workflow["52"] = {
        "class_type": "RIFE VFI",
        "inputs": {
            "ckpt_name": RIFE_CHECKPOINT,
            "frames": images,
            "clear_cache_after_n_frames": 10,
            "multiplier": 2,
            "fast_mode": True,
            "ensemble": True,
            "scale_factor": 1.0,
            "dtype": "float32",
            "torch_compile": False,
            "batch_size": 1,
        },
    }
    workflow["53"] = {
        "class_type": "ImageFromBatch",
        "inputs": {"image": ["52", 0], "batch_index": -1, "length": 1},
    }
    workflow["54"] = {
        "class_type": "ImageBatch",
        "inputs": {"image1": ["52", 0], "image2": ["53", 0]},
    }
    return ["54", 0], 2


def wan_workflow(
    job: WorkerInput,
    *,
    image_name: str,
    prefix: str,
    seed: int,
    last_image_name: str | None = None,
) -> dict[str, Any]:
    """Wan 2.2 I2V A14B with the 4-step Lightning LoRAs: exactly `num_frames` frames. M33:
    with `last_image_name`, the clip also ends on that frame. M35a: `tuning`'s
    `high_noise_lora_strength` and `base_steps` (module docstring)."""
    base = job.tuning.base_steps
    total = base + WAN_STEPS
    # M37: each model a sampler uses, through its `WanVideoNAG` when NAG is on.
    nag_nodes = {"5": "21", "6": "22", "18": "23"} if job.nag.use else {}

    def sampler(
        model: str, latent: list[Any], start: int, end: int, cfg: float = 1.0
    ) -> dict[str, Any]:
        return {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": [nag_nodes.get(model, model), 0],
                "add_noise": "enable" if start == 0 else "disable",
                "noise_seed": seed,
                "steps": total,
                "cfg": cfg,
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["12", 0],
                "negative": ["12", 1],
                "latent_image": latent,
                "start_at_step": start,
                "end_at_step": end,
                "return_with_leftover_noise": "enable" if end < total else "disable",
            },
        }

    workflow: dict[str, Any] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": WAN_HIGH_NOISE_MODEL, "weight_dtype": "default"},
        },
        "2": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": WAN_LOW_NOISE_MODEL, "weight_dtype": "default"},
        },
        "3": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["1", 0],
                "lora_name": WAN_HIGH_NOISE_LORA,
                "strength_model": job.tuning.high_noise_lora_strength,
            },
        },
        "4": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["2", 0], "lora_name": WAN_LOW_NOISE_LORA, "strength_model": 1.0},
        },
        "5": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": WAN_SHIFT}},
        "6": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["4", 0], "shift": WAN_SHIFT}},
        "7": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": WAN_TEXT_ENCODER, "type": "wan", "device": "default"},
        },
        "8": {"class_type": "CLIPTextEncode", "inputs": {"text": job.prompt, "clip": ["7", 0]}},
        "9": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": job.negative_prompt, "clip": ["7", 0]},
        },
        "10": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "11": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "12": {
            "class_type": "WanImageToVideo",
            "inputs": {
                "positive": ["8", 0],
                "negative": ["9", 0],
                "vae": ["10", 0],
                "width": job.width,
                "height": job.height,
                "length": job.num_frames,
                "batch_size": 1,
                "start_image": ["11", 0],
            },
        },
        "13": sampler("5", ["12", 2], base, base + WAN_SPLIT_STEP),
        "14": sampler("6", ["13", 0], base + WAN_SPLIT_STEP, total),
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["10", 0]}},
    }
    if base:
        # M35a: the high-noise expert without the LoRA first (shift 5 like the others).
        workflow["18"] = {
            "class_type": "ModelSamplingSD3",
            "inputs": {"model": ["1", 0], "shift": WAN_SHIFT},
        }
        workflow["19"] = sampler("18", ["12", 2], 0, base, WAN_BASE_CFG)
        workflow["13"] = sampler("5", ["19", 0], base, base + WAN_SPLIT_STEP)
    if last_image_name is not None:
        workflow["17"] = {"class_type": "LoadImage", "inputs": {"image": last_image_name}}
        workflow["12"] = {
            "class_type": "WanFirstLastFrameToVideo",
            "inputs": {**workflow["12"]["inputs"], "end_image": ["17", 0]},
        }
    if job.nag.use:
        workflow["20"] = {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": job.nag.prompt, "clip": ["7", 0]},
        }
        for model, node in nag_nodes.items():
            if model in workflow:
                workflow[node] = {
                    "class_type": "WanVideoNAG",
                    "inputs": {
                        "model": [model, 0],
                        "conditioning": ["20", 0],
                        "nag_scale": job.nag.scale,
                        "nag_alpha": job.nag.alpha,
                        "nag_tau": job.nag.tau,
                    },
                }
    images, factor = finish_nodes(workflow, ["15", 0], job.finish)
    workflow["16"] = _video_combine(images, job.fps * factor, prefix)
    return workflow


def _speaker_nodes(
    job: WorkerInput, audio_names: Sequence[str], mask_names: Sequence[str]
) -> dict[str, Any]:
    """M26: the 2nd-4th voices (nodes 20-22) and the masks, voices first and the
    background last: loaded (30-34), batched (40-43), scaled like the first frame (45),
    and turned into one MASK (46)."""
    nodes: dict[str, Any] = {}
    for number, name in enumerate(audio_names[1:]):
        nodes[str(20 + number)] = {"class_type": "LoadAudio", "inputs": {"audio": name}}
    for number, name in enumerate(mask_names):
        nodes[str(30 + number)] = {"class_type": "LoadImage", "inputs": {"image": name}}
    batch: list[Any] = ["30", 0]
    for number in range(1, len(mask_names)):
        node = str(39 + number)
        nodes[node] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": batch, "image2": [str(30 + number), 0]},
        }
        batch = [node, 0]
    nodes["45"] = {
        "class_type": "ImageScale",
        "inputs": {
            "image": batch,
            "upscale_method": "nearest-exact",
            "width": job.width,
            "height": job.height,
            "crop": "center",
        },
    }
    nodes["46"] = {"class_type": "ImageToMask", "inputs": {"image": ["45", 0], "channel": "red"}}
    return nodes


def talking_head_workflow(
    job: WorkerInput,
    *,
    image_name: str,
    audio_names: Sequence[str],
    mask_names: Sequence[str] = (),
    frames: int,
    prefix: str,
    seed: int,
) -> dict[str, Any]:
    """InfiniteTalk, 25 fps. One voice: the face in the image speaks it. Several (M26):
    each voice moves only the lips inside its mask (`mask_names`: one per voice, then the
    background)."""
    is_multi = bool(mask_names)
    if is_multi and not (
        2 <= len(audio_names) <= TALK_MAX_SPEAKERS and len(mask_names) == len(audio_names) + 1
    ):
        raise WorkflowError("Several voices need one mask each and a background mask.")
    if not is_multi and len(audio_names) != 1:
        raise WorkflowError("One voice without masks, or several voices with masks.")
    embeds_extra: dict[str, Any] = {
        f"audio_{number + 2}": [str(20 + number), 0] for number in range(len(audio_names) - 1)
    }
    if is_multi:
        embeds_extra["ref_target_masks"] = ["46", 0]
    tuning = job.tuning
    models = tuning.talk_models
    # M30: no block swap node at 0 (the whole model on the GPU); torch.compile (node 19).
    loader_extra: dict[str, Any] = {}
    if tuning.block_swap:
        loader_extra["block_swap_args"] = ["1", 0]
    if tuning.torch_compile:
        loader_extra["compile_args"] = ["19", 0]
    workflow: dict[str, Any] = {
        "1": {
            "class_type": "WanVideoBlockSwap",
            "inputs": {
                "blocks_to_swap": tuning.block_swap,
                "offload_img_emb": False,
                "offload_txt_emb": False,
                "use_non_blocking": True,
                "vace_blocks_to_swap": 0,
                "prefetch_blocks": 1,
                "block_swap_debug": False,
            },
        },
        "2": {
            "class_type": "WanVideoLoraSelect",
            "inputs": {
                "lora": TALK_LORA,
                "strength": 1.0,
                "low_mem_load": False,
                "merge_loras": False,
            },
        },
        "3": {
            "class_type": "MultiTalkModelLoader",
            "inputs": {"model": models.multi if is_multi else models.single},
        },
        "4": {
            "class_type": "WanVideoModelLoader",
            "inputs": {
                "model": models.base,
                "base_precision": "fp16_fast",
                "quantization": models.quantization,
                "load_device": "offload_device",
                "attention_mode": tuning.attention,
                **loader_extra,
                "lora": ["2", 0],
                "multitalk_model": ["3", 0],
            },
        },
        "5": {
            "class_type": "WanVideoVAELoader",
            "inputs": {"model_name": TALK_VAE, "precision": "bf16"},
        },
        "6": {
            "class_type": "WanVideoTextEncodeCached",
            "inputs": {
                "model_name": TALK_TEXT_ENCODER,
                "precision": "bf16",
                "positive_prompt": job.prompt,
                "negative_prompt": TALK_NEGATIVE_PROMPT,
                "quantization": "disabled",
                "use_disk_cache": False,
                "device": "gpu",
            },
        },
        "7": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": TALK_CLIP_VISION}},
        "8": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "9": {
            "class_type": "ImageScale",
            "inputs": {
                "image": ["8", 0],
                "upscale_method": "lanczos",
                "width": job.width,
                "height": job.height,
                "crop": "center",
            },
        },
        "10": {
            "class_type": "WanVideoClipVisionEncode",
            "inputs": {
                "clip_vision": ["7", 0],
                "image_1": ["9", 0],
                "strength_1": 1.0,
                "strength_2": 1.0,
                "crop": "center",
                "combine_embeds": "average",
                "force_offload": True,
                "tiles": 0,
                "ratio": 0.5,
            },
        },
        "11": {"class_type": "LoadAudio", "inputs": {"audio": audio_names[0]}},
        "12": {
            "class_type": "Wav2VecModelLoader",
            "inputs": {
                "model": TALK_WAV2VEC,
                "base_precision": "fp16",
                "load_device": "main_device",
            },
        },
        "13": {
            "class_type": "MultiTalkWav2VecEmbeds",
            "inputs": {
                "wav2vec_model": ["12", 0],
                "audio_1": ["11", 0],
                "normalize_loudness": True,
                "num_frames": frames,
                "fps": float(TALK_FPS),
                "audio_scale": 1.0,
                "audio_cfg_scale": 1.0,
                "multi_audio_type": "para",
                **embeds_extra,
            },
        },
        "14": {
            "class_type": "WanVideoImageToVideoMultiTalk",
            "inputs": {
                "vae": ["5", 0],
                "width": job.width,
                "height": job.height,
                "frame_window_size": TALK_WINDOW_FRAMES,
                "motion_frame": TALK_MOTION_FRAMES,
                "force_offload": False,
                "colormatch": "disabled",
                "start_image": ["9", 0],
                "tiled_vae": False,
                "clip_embeds": ["10", 0],
                "mode": "infinitetalk",
                "output_path": "",
            },
        },
        "15": {
            "class_type": "WanVideoSampler",
            "inputs": {
                "model": ["4", 0],
                "image_embeds": ["14", 0],
                "steps": tuning.steps,
                "cfg": 1.0,
                "shift": TALK_SHIFT,
                "seed": seed,
                "force_offload": True,
                "scheduler": "dpm++_sde",
                "riflex_freq_index": 0,
                "text_embeds": ["6", 0],
                "denoise_strength": 1.0,
                "batched_cfg": False,
                "rope_function": "comfy",
                "multitalk_embeds": ["13", 0],
                "start_step": 0,
                "end_step": -1,
                "add_noise_to_samples": True,
            },
        },
        "16": {"class_type": "WanVideoPassImagesFromSamples", "inputs": {"samples": ["15", 0]}},
        # Whole windows come back (81 + 72k frames): keep exactly the audio's frames.
        "17": {
            "class_type": "ImageFromBatch",
            "inputs": {"image": ["16", 0], "batch_index": 0, "length": frames},
        },
    }
    if job.nag.use:
        # M37: the encoder's negative output (unused at cfg 1) carries the NAG text.
        workflow["6"]["inputs"]["negative_prompt"] = job.nag.prompt
        workflow["60"] = {
            "class_type": "WanVideoApplyNAG",
            "inputs": {
                "original_text_embeds": ["6", 0],
                "nag_text_embeds": ["6", 1],
                "nag_scale": job.nag.scale,
                "nag_tau": job.nag.tau,
                "nag_alpha": job.nag.alpha,
            },
        }
        workflow["15"]["inputs"]["text_embeds"] = ["60", 0]
    images, factor = finish_nodes(workflow, ["17", 0], job.finish)
    workflow["18"] = _video_combine(images, TALK_FPS * factor, prefix)
    if not tuning.block_swap:
        del workflow["1"]
    if tuning.torch_compile:
        # Kijai's InfiniteTalk example's settings.
        workflow["19"] = {
            "class_type": "WanVideoTorchCompileSettings",
            "inputs": {
                "backend": "inductor",
                "fullgraph": False,
                "mode": "default",
                "dynamic": False,
                "dynamo_cache_size_limit": 64,
                "compile_transformer_blocks_only": True,
                "dynamo_recompile_limit": 128,
            },
        }
    if is_multi:
        workflow.update(_speaker_nodes(job, audio_names, mask_names))
    return workflow


def build_workflow(
    engine: str,
    job: WorkerInput,
    *,
    image_name: str,
    audio_paths: Sequence[Path] = (),
    mask_names: Sequence[str] = (),
    output_prefix: str,
    last_image_name: str | None = None,
) -> tuple[dict[str, Any], int, int]:
    """The workflow, the frames it saves, and their frame rate (M31: twice both when
    interpolated). An upscale of more than `FINISH_MAX_UPSCALE_FRAMES` is refused here,
    before anything is generated."""
    seed = job.seed if job.seed is not None else secrets.randbelow(_SEED_LIMIT)
    factor = 2 if job.finish.interpolate else 1
    if engine == "talking_head":
        if not audio_paths:
            raise WorkflowError("A lip-sync clip needs its driving audio.")
        # Every voice lasts the scene; the longest decides, should one be a sample short.
        seconds = max(wav_seconds(path) for path in audio_paths)
        if seconds > TALK_MAX_SECONDS:
            raise WorkflowError(f"The driving audio is longer than {TALK_MAX_SECONDS:.0f} s.")
        frames = max(1, math.ceil(seconds * TALK_FPS))
        _check_upscale(job, frames)
        workflow = talking_head_workflow(
            job,
            image_name=image_name,
            audio_names=[path.name for path in audio_paths],
            mask_names=mask_names,
            frames=frames,
            prefix=output_prefix,
            seed=seed,
        )
        return workflow, frames * factor, TALK_FPS * factor
    _check_upscale(job, job.num_frames)
    workflow = wan_workflow(
        job,
        image_name=image_name,
        prefix=output_prefix,
        seed=seed,
        last_image_name=last_image_name,
    )
    return workflow, job.num_frames * factor, job.fps * factor


def workflow_seed(workflow: dict[str, Any]) -> int | None:
    """M37: the seed a clip workflow samples with (reported back to the app)."""
    for node in workflow.values():
        inputs = node.get("inputs", {})
        if node.get("class_type") == "KSamplerAdvanced" and "noise_seed" in inputs:
            return int(inputs["noise_seed"])
        if node.get("class_type") == "WanVideoSampler" and "seed" in inputs:
            return int(inputs["seed"])
    return None


def _check_upscale(job: WorkerInput, frames: int) -> None:
    if job.finish.upscale and frames > FINISH_MAX_UPSCALE_FRAMES:
        raise WorkflowError(
            f"The upscale takes at most {FINISH_MAX_UPSCALE_FRAMES} frames; this clip has {frames}."
        )


def output_files(outputs: dict[str, Any]) -> list[str]:
    """The files the workflow saved, relative to ComfyUI's output folder."""
    names: list[str] = []
    for node_output in outputs.values():
        items = (
            node_output.get("gifs", [])
            + node_output.get("images", [])
            + node_output.get("audio", [])
        )
        for item in items:
            if item.get("type") != "output" or not item.get("filename"):
                continue
            subfolder = str(item.get("subfolder") or "")
            name = str(item["filename"])
            if ".." in Path(subfolder).parts or "/" in name or name.startswith("."):
                continue
            names.append(f"{subfolder}/{name}" if subfolder else name)
    return names


# --- Foley (M31) ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FoleyInput:
    """A clip's sound: its video, what the place sounds like, and where the FLAC goes."""

    video_url: str
    prompt: str
    negative_prompt: str
    duration_ms: int
    load_width: int
    load_height: int
    output_put_url: str
    output_content_type: str


def check_foley_input(job_input: dict[str, Any]) -> FoleyInput:
    """The foley job's input, checked against what `app/providers/runpod_foley.py` sends.
    The prompt may be empty: MMAudio then works from the picture alone."""
    return FoleyInput(
        video_url=_url(job_input, "video_url"),
        prompt=_text(job_input, "prompt", required=False),
        negative_prompt=_text(job_input, "negative_prompt", required=False),
        duration_ms=_int(job_input, "duration_ms", 100, FOLEY_MAX_MS),
        load_width=_int(job_input, "load_width", 16, FOLEY_MAX_LOAD_SIDE_PX),
        load_height=_int(job_input, "load_height", 16, FOLEY_MAX_LOAD_SIDE_PX),
        output_put_url=_url(job_input, "output_put_url"),
        output_content_type=_text(job_input, "output_content_type"),
    )


def foley_chunks(duration_ms: int) -> list[int]:
    """The frames (at 25 fps) of each chunk: the fewest equal chunks of at most 8 s, the
    first ones a frame longer when they do not divide evenly (pure). Whole frames of the
    clip, rounded down, so no chunk asks for a frame past its end."""
    frames = max(1, duration_ms * FOLEY_FPS // 1000)
    count = math.ceil(frames / FOLEY_CHUNK_FRAMES)
    base, extra = divmod(frames, count)
    return [base + (1 if index < extra else 0) for index in range(count)]


def foley_required_models() -> list[tuple[str, str, str]]:
    """The MMAudio files (loader node, its input, file name) to find before anything runs."""
    return [
        ("MMAudioModelLoader", "mmaudio_model", MMAUDIO_MODEL),
        ("MMAudioFeatureUtilsLoader", "vae_model", MMAUDIO_VAE),
        ("MMAudioFeatureUtilsLoader", "synchformer_model", MMAUDIO_SYNCHFORMER),
        ("MMAudioFeatureUtilsLoader", "clip_model", MMAUDIO_CLIP),
    ]


def foley_required_files() -> list[str]:
    """BigVGAN, read by path: the node would download a missing one at run time."""
    return list(BIGVGAN_FILES)


def foley_workflow(
    job: FoleyInput, *, video_path: str, prefix: str, seed: int
) -> tuple[dict[str, Any], list[int]]:
    """MMAudio over the clip, chunk by chunk (nodes 10 + 10k ...), joined and saved as FLAC;
    the workflow and each chunk's frames."""
    chunks = foley_chunks(job.duration_ms)
    workflow: dict[str, Any] = {
        "1": {
            "class_type": "VHS_LoadVideoPath",
            "inputs": {
                "video": video_path,
                "force_rate": FOLEY_FPS,
                "custom_width": job.load_width,
                "custom_height": job.load_height,
                "frame_load_cap": 0,
                "skip_first_frames": 0,
                "select_every_nth": 1,
            },
        },
        "2": {
            "class_type": "MMAudioModelLoader",
            "inputs": {"mmaudio_model": MMAUDIO_MODEL, "base_precision": "fp16"},
        },
        "3": {
            "class_type": "MMAudioFeatureUtilsLoader",
            "inputs": {
                "vae_model": MMAUDIO_VAE,
                "synchformer_model": MMAUDIO_SYNCHFORMER,
                "clip_model": MMAUDIO_CLIP,
                "mode": "44k",
                "precision": "fp16",
            },
        },
    }
    joined: list[Any] | None = None
    start = 0
    for number, frames in enumerate(chunks):
        node = 10 + 10 * number
        seconds = frames / FOLEY_FPS
        workflow[str(node)] = {
            "class_type": "ImageFromBatch",
            "inputs": {"image": ["1", 0], "batch_index": start, "length": frames},
        }
        workflow[str(node + 1)] = {
            "class_type": "MMAudioSampler",
            "inputs": {
                "mmaudio_model": ["2", 0],
                "feature_utils": ["3", 0],
                "duration": seconds,
                "steps": FOLEY_STEPS,
                "cfg": FOLEY_CFG,
                "seed": (seed + number) % _SEED_LIMIT,
                "prompt": job.prompt,
                "negative_prompt": job.negative_prompt,
                "mask_away_clip": False,
                # The models stay loaded for the next chunk (and the next job).
                "force_offload": False,
                "images": [str(node), 0],
            },
        }
        workflow[str(node + 2)] = {
            "class_type": "TrimAudioDuration",
            "inputs": {"audio": [str(node + 1), 0], "start_index": 0.0, "duration": seconds},
        }
        chunk_audio: list[Any] = [str(node + 2), 0]
        if joined is None:
            joined = chunk_audio
        else:
            workflow[str(node + 3)] = {
                "class_type": "AudioConcat",
                "inputs": {"audio1": joined, "audio2": chunk_audio, "direction": "after"},
            }
            joined = [str(node + 3), 0]
        start += frames
    workflow["99"] = {
        "class_type": "SaveAudio",
        "inputs": {"audio": joined, "filename_prefix": prefix},
    }
    return workflow, chunks


def build_foley_workflow(
    job: FoleyInput, *, video_path: str, output_prefix: str
) -> tuple[dict[str, Any], list[int]]:
    return foley_workflow(
        job, video_path=video_path, prefix=output_prefix, seed=secrets.randbelow(_SEED_LIMIT)
    )
