"""M37: what a clip version asks its engine to sample with (`plans/milestones/M37/M37-decisions.md`
A, C12).
Pure.

- **Seed.** Every new clip version made by an engine gets a random seed when it is queued;
  segment k samples with `seed + k`. "Continue" keeps the clip's seed; a regenerate or a
  repair is a new version, so it gets a new one.
- **NAG** (Normalized Attention Guidance). At cfg 1 neither RunPod workflow runs a
  negative pass, so a negative prompt does nothing. NAG applies one inside the
  cross-attention instead. It is on for every RunPod engine its setting allows
  (`RUNPOD_WAN_NAG`, `RUNPOD_TALKING_HEAD_NAG`). The text is fixed here, and the clip
  records it, so a version always says what it was made with.
- **Cost.** NAG is estimated at `NAG_GPU_FACTOR` times the GPU time until it is measured.
"""

import secrets
from typing import Any

from app.config import Settings
from app.db.enums import VideoProviderName
from app.providers.base import VideoNag

# M37: what the Wan sampler steers away from (the strangers and stray hands of 2026-11-19).
WAN_NAG_PROMPT = (
    "extra person, another person entering, stranger, people walking in, extra hands, "
    "extra arms, disembodied hand, objects appearing, text, watermark"
)
# The talking head's own negative prompt since M36-0 (the worker's `TALK_NEGATIVE_PROMPT`).
TALKING_HEAD_NAG_PROMPT = (
    "text, captions, subtitles, speech bubbles, watermark, logo, extra hands, extra arms, "
    "extra fingers, hand entering frame, gesturing hands, extra limbs, extra person, "
    "deformed hands, morphing face"
)
NAG_PROMPTS = {
    VideoProviderName.runpod_wan: WAN_NAG_PROMPT,
    VideoProviderName.runpod_talking_head: TALKING_HEAD_NAG_PROMPT,
}
SEED_LIMIT = 2**32
# Providers that sample (a seed means something); camera moves and uploads do not.
SAMPLING_PROVIDERS = frozenset(
    {
        VideoProviderName.runpod_wan,
        VideoProviderName.runpod_talking_head,
        VideoProviderName.placeholder,
    }
)


def nag_engines(settings: Settings) -> frozenset[VideoProviderName]:
    """The RunPod engines whose clips use NAG on this server."""
    engines: set[VideoProviderName] = set()
    if settings.runpod_wan_nag:
        engines.add(VideoProviderName.runpod_wan)
    if settings.runpod_talking_head_nag:
        engines.add(VideoProviderName.runpod_talking_head)
    return frozenset(engines)


def new_generation(
    provider: VideoProviderName,
    engines_with_nag: frozenset[VideoProviderName],
    *,
    seed: int | None = None,
) -> dict[str, Any] | None:
    """A new clip version's `generation` (None for a provider that does not sample)."""
    if provider not in SAMPLING_PROVIDERS:
        return None
    nag: dict[str, Any] | None = None
    if provider in engines_with_nag and provider in NAG_PROMPTS:
        default = VideoNag(prompt=NAG_PROMPTS[provider])
        nag = {
            "prompt": default.prompt,
            "scale": default.scale,
            "tau": default.tau,
            "alpha": default.alpha,
        }
    return {
        "seed": seed if seed is not None else secrets.randbelow(SEED_LIMIT),
        "nag": nag,
    }


def segment_seed(generation: dict[str, Any] | None, index: int) -> int | None:
    """Segment `index`'s seed (None: the engine picks one, as before M37)."""
    seed = (generation or {}).get("seed")
    if not isinstance(seed, int):
        return None
    return (seed + index) % SEED_LIMIT


def nag_of(generation: dict[str, Any] | None) -> VideoNag | None:
    """The NAG a clip version records (None: off)."""
    raw = (generation or {}).get("nag")
    if not isinstance(raw, dict) or not isinstance(raw.get("prompt"), str):
        return None
    return VideoNag(
        prompt=raw["prompt"],
        scale=float(raw.get("scale", 11.0)),
        tau=float(raw.get("tau", 2.5)),
        alpha=float(raw.get("alpha", 0.25)),
    )
