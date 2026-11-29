"""The index of scripts/sample_all_voices.py (the script itself calls Gemini TTS; not run)."""

from app.providers.gemini_voices import PREBUILT_VOICES
from scripts.sample_all_voices import build_index


def test_the_index_lists_every_voice_with_its_current_guess() -> None:
    index = build_index("Salam!", None).splitlines()

    assert index[:3] == [
        "# Sentence: Salam!",
        "# Style: -",
        "# voice\tdescription\tgender (guess)\ttone (guess)\tverified",
    ]
    assert len(index) == 3 + len(PREBUILT_VOICES)
    assert index[3] == "Achernar\tSoft\tfemale\tsoft, gentle, light\tno"
    assert [line.split("\t")[0] for line in index[3:]] == sorted(PREBUILT_VOICES)
