"""M36: Wan and talking-head estimates by segment length, and the clip queue's ETA."""

import uuid
from decimal import Decimal

from app.config import DEFAULT_RUNPOD_GPU_SECONDS_BY_LENGTH, GpuLengthFactor, Settings
from app.db.enums import VideoProviderName
from app.services.clip_eta import ClipEta, simulate
from app.services.video_pricing import VideoPricing

WAN = VideoProviderName.runpod_wan
TALK = VideoProviderName.runpod_talking_head


def _pricing() -> VideoPricing:
    return VideoPricing(
        gpu_price_usd_per_second=Decimal("0.00037"),
        gpu_seconds_per_output_second={WAN.value: 10.0},
        gpu_seconds_by_length=dict(DEFAULT_RUNPOD_GPU_SECONDS_BY_LENGTH),
    )


def test_the_fitted_line_wins_over_the_flat_factor() -> None:
    pricing = _pricing()
    # 5 s: 38 + 2.5 x 5 = 50.5 GPU s per output s, 252.5 GPU s, $0.0934.
    assert pricing.estimated_gpu_ms(WAN, 5000) == 252_500
    assert pricing.estimate(WAN, output_ms=5000) == Decimal("0.0934")
    # The talking head at 4.76 s: (22 + 8 x 4.76) x 4.76 GPU s.
    assert pricing.estimate(TALK, output_ms=4760) == Decimal("0.1058")


def test_each_segment_is_estimated_by_its_own_length() -> None:
    pricing = _pricing()
    one = pricing.estimated_gpu_ms(WAN, 7000)
    assert pricing.estimated_gpu_ms(WAN, 14_000, segments=2) == one * 2
    # One 14 s segment would be dearer per second than two of 7 s.
    assert pricing.estimated_gpu_ms(WAN, 14_000) > one * 2


def test_an_engine_left_out_keeps_its_flat_factor() -> None:
    pricing = VideoPricing(
        gpu_price_usd_per_second=Decimal("0.005"),
        gpu_seconds_per_output_second={WAN.value: 10.0},
    )
    assert pricing.estimate(WAN, output_ms=8000) == Decimal("0.4000")
    assert pricing.per_output_second(WAN) == Decimal("0.05")


def test_the_setting_defaults_name_both_engines() -> None:
    settings = Settings(_env_file=None)
    assert settings.runpod_estimate_gpu_seconds_by_length == {
        WAN.value: GpuLengthFactor(base=38.0, per_second=2.5),
        TALK.value: GpuLengthFactor(base=22.0, per_second=8.0),
    }


def _clip(state: str, remaining: int, provider: VideoProviderName = WAN) -> ClipEta:
    return ClipEta(
        scene_id=uuid.uuid4(),
        clip_id=uuid.uuid4(),
        job_id=uuid.uuid4(),
        provider=provider,
        state=state,  # type: ignore[arg-type]
        elapsed_seconds=0,
        remaining_seconds=remaining,
    )


def test_eta_simulates_our_slots_in_queue_order() -> None:
    clips = [
        _clip("running", 100),
        _clip("in_queue", 200),
        _clip("waiting_for_slot", 150),
        _clip("waiting_for_slot", 150),
    ]
    # Two slots: the first waiting clip follows the running one (100 + 150), the second
    # the one in RunPod's queue (200 + 150).
    assert simulate(clips, {WAN: 2}) == 350
    # Enough slots: everything at once.
    assert simulate(clips, {WAN: 5}) == 200
    assert simulate([], {WAN: 2}) is None


def test_eta_counts_each_engine_apart() -> None:
    clips = [_clip("running", 100), _clip("waiting_for_slot", 60, TALK)]
    assert simulate(clips, {WAN: 1, TALK: 1}) == 100
