"""The captions of a short (pure): the render's subtitle cues that fall in the chosen
ranges, clipped to them and moved to the short's own timeline."""

from app.media.subtitles import SubtitleCue


def cues_for_ranges(cues: list[SubtitleCue], ranges_ms: list[tuple[int, int]]) -> list[SubtitleCue]:
    result: list[SubtitleCue] = []
    offset = 0
    for start, end in ranges_ms:
        for cue in cues:
            if cue.end_ms <= start or cue.start_ms >= end:
                continue
            result.append(
                SubtitleCue(
                    start_ms=max(cue.start_ms, start) - start + offset,
                    end_ms=min(cue.end_ms, end) - start + offset,
                    text=cue.text,
                )
            )
        offset += end - start
    return result
