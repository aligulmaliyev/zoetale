import pytest

from app.services.media_service import DOWNLOAD_NAME_MAX_CHARS, download_file_name


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("My trip", "My-trip-v3.mp4"),
        ("Bakı gecələri", "Bakı-gecələri-v3.mp4"),
        ("  lots   of\tspace  ", "lots-of-space-v3.mp4"),
    ],
)
def test_name_is_made_from_the_title(title: str, expected: str) -> None:
    assert download_file_name(title, 3) == expected


def test_hostile_title_cannot_break_the_header_or_the_path() -> None:
    title = "evil\"\r\nSet-Cookie: a=b\\..\\..//x\x00\x07\x1b[31m‮'`;"

    name = download_file_name(title, 2)

    assert name == "evil-Set-Cookie-a=b-..-..-x-[31m-v2.mp4"
    for forbidden in ('"', "'", "\\", "/", "\r", "\n", "\x00", "\x1b", "‮", ";"):
        assert forbidden not in name


def test_long_titles_are_cut_before_the_suffix() -> None:
    name = download_file_name("a" * 500, 12)

    assert name == "a" * DOWNLOAD_NAME_MAX_CHARS + "-v12.mp4"


@pytest.mark.parametrize("title", ["", "   ", '"\r\n"', "\\/..", "\x00\x01"])
def test_falls_back_when_nothing_usable_remains(title: str) -> None:
    assert download_file_name(title, 4) == "video-v4.mp4"
