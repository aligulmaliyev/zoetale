"""Cost of video clips (CLAUDE.md §8 "Cost"). Pure functions.

M27 (Veo removed): an AI or lip-sync clip is either free (the placeholder, a camera move, an
upload) or billed by compute time (M25, RunPod platform engines): the GPU's price per second
times the time the worker ran. Estimated as output seconds times the engine's GPU seconds per
output second (calibrated by hand) times the GPU price; recorded from RunPod's
`delayTime + executionTime` (idle time is billed by RunPod but not reported, so the ledger can
stay below the invoice).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.config import GpuLengthFactor, Settings
from app.db.enums import AmbienceProviderName, VideoProviderName
from app.providers.base import NAG_GPU_FACTOR
from app.providers.elevenlabs_sfx import sfx_cost_usd
from app.services.clip_generation import nag_engines

_CENTS = Decimal("0.0001")
# M36: the segment length a "price per second" label assumes (scenes aim at 4-5 s of speech).
TYPICAL_SEGMENT_SECONDS = 5.0
# The provider column of a RunPod cost row (the model says which endpoint).
RUNPOD_LEDGER_PROVIDER = "runpod"


@dataclass(frozen=True)
class VideoPricing:
    """Every way the server's video engines are priced."""

    gpu_price_usd_per_second: Decimal = Decimal(0)
    # Compute-billed providers (by `VideoProviderName` value; M31 also the foley engine's
    # `AmbienceProviderName` value): GPU seconds per output second.
    gpu_seconds_per_output_second: Mapping[str, float] = field(default_factory=dict)
    # M31b: ElevenLabs Sound Effects, billed per second of sound requested.
    sfx_price_usd_per_second: Decimal = Decimal(0)
    # M36: video engines whose factor depends on the segment's length (wins over the flat
    # factor above).
    gpu_seconds_by_length: Mapping[str, GpuLengthFactor] = field(default_factory=dict)
    # M37: engines whose clips use NAG, estimated at `nag_factor` x their GPU time.
    nag_engines: frozenset[VideoProviderName] = frozenset()
    nag_factor: float = 1.0

    @classmethod
    def from_settings(cls, settings: Settings) -> "VideoPricing":
        return cls(
            gpu_price_usd_per_second=Decimal(str(settings.runpod_gpu_price_usd_per_second)),
            gpu_seconds_per_output_second=dict(
                settings.runpod_estimate_gpu_seconds_per_output_second
            ),
            sfx_price_usd_per_second=Decimal(str(settings.elevenlabs_sfx_price_usd_per_second)),
            gpu_seconds_by_length=dict(settings.runpod_estimate_gpu_seconds_by_length),
            nag_engines=nag_engines(settings),
            nag_factor=NAG_GPU_FACTOR,
        )

    def is_compute_billed(self, provider: VideoProviderName) -> bool:
        return (
            provider.value in self.gpu_seconds_by_length
            or provider.value in self.gpu_seconds_per_output_second
        )

    def gpu_factor(self, provider: VideoProviderName, segment_seconds: float) -> float:
        """GPU seconds per output second of a segment this long (M36: by length when the
        engine has a fitted line, the flat factor otherwise; 0 for a free provider). M37:
        times `nag_factor` for an engine with NAG on."""
        nag = self.nag_factor if provider in self.nag_engines else 1.0
        by_length = self.gpu_seconds_by_length.get(provider.value)
        if by_length is not None:
            return by_length.factor(segment_seconds) * nag
        return self.gpu_seconds_per_output_second.get(provider.value, 0.0) * nag

    def estimated_gpu_ms(
        self, provider: VideoProviderName, output_ms: int, *, segments: int = 1
    ) -> int:
        """`output_ms` of video in `segments` equal segments (each estimated by its own
        length)."""
        count = max(1, segments)
        return math.ceil(output_ms * self.gpu_factor(provider, output_ms / count / 1000))

    def compute_cost(self, gpu_ms: int) -> Decimal:
        """What `gpu_ms` of worker time cost, to 0.0001 USD."""
        return (self.gpu_price_usd_per_second * gpu_ms / 1000).quantize(
            _CENTS, rounding=ROUND_HALF_UP
        )

    def estimate(
        self, provider: VideoProviderName, *, output_ms: int, segments: int = 1
    ) -> Decimal:
        """What generating `output_ms` of video in `segments` equal segments with `provider`
        should cost (0 for a free provider)."""
        if output_ms <= 0 or not self.is_compute_billed(provider):
            return Decimal(0)
        return self.compute_cost(self.estimated_gpu_ms(provider, output_ms, segments=segments))

    def per_output_second(
        self,
        provider: VideoProviderName | AmbienceProviderName,
        *,
        segment_seconds: float = TYPICAL_SEGMENT_SECONDS,
    ) -> Decimal:
        """The estimated price of one second of clip (0 for a free provider); M36: of a
        typical 5 s segment for an engine estimated by length."""
        if provider is AmbienceProviderName.elevenlabs_sfx:
            return self.sfx_price_usd_per_second
        if isinstance(provider, VideoProviderName) and self.is_compute_billed(provider):
            factor = self.gpu_factor(provider, segment_seconds)
        else:
            factor = self.gpu_seconds_per_output_second.get(provider.value, 0.0)
        return self.gpu_price_usd_per_second * Decimal(str(factor))

    def is_ambience_compute_billed(self, provider: AmbienceProviderName) -> bool:
        return provider.value in self.gpu_seconds_per_output_second

    def estimated_ambience_gpu_ms(self, provider: AmbienceProviderName, output_ms: int) -> int:
        factor = self.gpu_seconds_per_output_second.get(provider.value, 0.0)
        return math.ceil(output_ms * factor)

    def ambience_estimate(self, provider: AmbienceProviderName, *, output_ms: int) -> Decimal:
        """What a clip's sound of `output_ms` should cost (M31; 0 for the placeholder; M31b
        ElevenLabs: the seconds requested, at most one generation, times its price)."""
        if provider is AmbienceProviderName.elevenlabs_sfx:
            if output_ms <= 0:
                return Decimal(0)
            return sfx_cost_usd(output_ms, self.sfx_price_usd_per_second)
        if output_ms <= 0 or not self.is_ambience_compute_billed(provider):
            return Decimal(0)
        return self.compute_cost(self.estimated_ambience_gpu_ms(provider, output_ms))


def ledger_provider(provider: VideoProviderName) -> str:
    """The `provider` of a cost row: `runpod` for the RunPod engines (M25)."""
    if provider in (VideoProviderName.runpod_wan, VideoProviderName.runpod_talking_head):
        return RUNPOD_LEDGER_PROVIDER
    return provider.value
