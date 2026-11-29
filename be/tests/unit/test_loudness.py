"""Two-pass loudness normalization: reading pass 1's report and building pass 2."""

import pytest

from app.media.loudness import (
    LoudnessMeasurement,
    LoudnessTargets,
    measure_filter,
    normalize_filter,
    parse_loudnorm_report,
)

REPORT = """[Parsed_loudnorm_0 @ 0x600]
{
	"input_i" : "-27.61",
	"input_tp" : "-14.20",
	"input_lra" : "3.40",
	"input_thresh" : "-37.95",
	"output_i" : "-16.02",
	"output_tp" : "-2.49",
	"output_lra" : "2.90",
	"output_thresh" : "-26.38",
	"normalization_type" : "dynamic",
	"target_offset" : "0.02"
}
[out#0/null @ 0x601] video:0KiB audio:1500KiB
"""


def test_targets_default_to_minus_16_lufs_and_minus_1_5_dbtp() -> None:
    assert measure_filter(LoudnessTargets()) == ("loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json")


def test_pass_one_report_is_read_from_stderr() -> None:
    assert parse_loudnorm_report(REPORT) == LoudnessMeasurement(
        integrated_lufs=-27.61,
        true_peak_dbtp=-14.2,
        loudness_range_lu=3.4,
        threshold_lufs=-37.95,
        target_offset_lu=0.02,
    )


def test_silence_has_nothing_to_normalize() -> None:
    silent = REPORT.replace('"-27.61"', '"-inf"').replace('"-14.20"', '"-inf"')
    assert parse_loudnorm_report(silent) is None
    assert normalize_filter(LoudnessTargets(), None) == (
        "aresample=48000,aformat=channel_layouts=stereo"
    )


@pytest.mark.parametrize("stderr", ["", "no report here", "{ broken", '{"input_i": "-20"}'])
def test_a_missing_or_broken_report_is_an_error(stderr: str) -> None:
    with pytest.raises(ValueError):
        parse_loudnorm_report(stderr)


def test_pass_two_applies_one_linear_gain_from_the_measurement() -> None:
    measured = parse_loudnorm_report(REPORT)
    targets = LoudnessTargets(integrated_lufs=-14, true_peak_dbtp=-1, loudness_range_lu=7)

    assert normalize_filter(targets, measured) == (
        "loudnorm=I=-14:TP=-1:LRA=7:measured_I=-27.61:measured_TP=-14.20"
        ":measured_LRA=3.40:measured_thresh=-37.95:offset=0.02"
        ":linear=true:print_format=none,aresample=48000,aformat=channel_layouts=stereo"
    )
