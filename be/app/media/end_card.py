"""The Zoetale end card (M45): the brand's logo sting, appended to the videos of plans
whose `end_card` entitlement is on.

The card is the first `END_CARD_MS` of the shipped sting (`assets/zoetale-end-card.mp4`, the
dark 1080p sting from `plans/brand/motion/`): the lid swings open and the wordmark slides
out, then holds. It is fitted into the video's frame on the sting's own ground colour, at the
render's frame rate, with silent stereo PCM, so the concat demuxer joins it like a scene.
"""

from pathlib import Path

from app.media.ffmpeg import (
    AUDIO_SAMPLE_RATE_HZ,
    END_FADE_MS,
    H264_ARGUMENTS,
    RENDER_FPS,
    frames_to_seconds,
    run_ffmpeg,
)
from app.media.inputs import MediaInput

END_CARD_SOURCE = Path(__file__).resolve().parent / "assets" / "zoetale-end-card.mp4"
END_CARD_MS = 1600
# The mix fades out over the last moments before the card.
END_CARD_FADE_MS = END_FADE_MS
# The sting's ground, so a frame of another shape is padded invisibly.
END_CARD_GROUND = "0x0E1011"
END_CARD_FILE_NAME = "end-card.mkv"
END_CARD_TIMEOUT_SECONDS = 60.0


def end_card_frame_count(*, fps: int = RENDER_FPS) -> int:
    return END_CARD_MS * fps // 1000


def build_end_card_arguments(
    *,
    output_path: Path,
    width_px: int,
    height_px: int,
    source_path: MediaInput = END_CARD_SOURCE,
    fps: int = RENDER_FPS,
) -> list[str]:
    """The end card as an intermediate clip (H.264 + PCM in Matroska) at `width_px` by
    `height_px`: the sting's first `END_CARD_MS`, fitted and padded on its ground, silent."""
    frame_count = end_card_frame_count(fps=fps)
    seconds = frames_to_seconds(frame_count, fps=fps)
    video_filter = (
        f"[0:v]trim=end={seconds},setpts=PTS-STARTPTS,"
        f"scale={width_px}:{height_px}:force_original_aspect_ratio=decrease,"
        f"pad={width_px}:{height_px}:(ow-iw)/2:(oh-ih)/2:color={END_CARD_GROUND},"
        f"setsar=1,fps={fps},format=yuv420p[v]"
    )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r={AUDIO_SAMPLE_RATE_HZ}:cl=stereo",
        "-filter_complex",
        video_filter,
        "-map",
        "[v]",
        "-map",
        "1:a",
        "-frames:v",
        str(frame_count),
        "-t",
        seconds,
        *H264_ARGUMENTS,
        "-r",
        str(fps),
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


async def make_end_card(*, output_path: Path, width_px: int, height_px: int) -> Path:
    await run_ffmpeg(
        build_end_card_arguments(output_path=output_path, width_px=width_px, height_px=height_px),
        timeout_seconds=END_CARD_TIMEOUT_SECONDS,
    )
    return output_path
