"""Speak one sentence with every prebuilt Gemini voice, to check the voice notes by ear.

Run from backend/ with the real engine (paid: one Gemini TTS call per voice, 30 in all):
  TTS_PROVIDER=gemini uv run python -m scripts.sample_all_voices "Salam! Mən bu səsi yoxlayıram."
  TTS_PROVIDER=gemini uv run python -m scripts.sample_all_voices "Salam!" --style "calm, warm"
Writes <voice>.mp3 for each voice and index.txt (voice, Google's description, and our current
gender / tone guess from VOICE_TRAITS) to <STORAGE_ROOT>/tmp/voice_samples/. Listen, then
correct VOICE_TRAITS in app/providers/gemini_voices.py and set `is_verified=True`.
With TTS_PROVIDER=placeholder (the default) the files are silent.
"""

import argparse
import asyncio
from pathlib import Path

from app.config import get_settings
from app.db.enums import TtsProviderName
from app.logging_config import configure_logging
from app.providers.factory import create_tts_provider
from app.providers.gemini_voices import PREBUILT_VOICES, VOICE_TRAITS

OUTPUT_DIR = Path("tmp") / "voice_samples"


def build_index(sentence: str, style: str | None) -> str:
    """index.txt: the sentence, then one tab-separated line per voice in name order."""
    lines = [
        f"# Sentence: {sentence}",
        f"# Style: {style or '-'}",
        "# voice\tdescription\tgender (guess)\ttone (guess)\tverified",
    ]
    for name in sorted(PREBUILT_VOICES):
        traits = VOICE_TRAITS[name]
        lines.append(
            f"{name}\t{PREBUILT_VOICES[name]}\t{traits.gender}\t{traits.tone}\t"
            f"{'yes' if traits.is_verified else 'no'}"
        )
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("sentence", help="one short sentence, in any language")
    parser.add_argument("--style", help="delivery instruction sent with every sample")
    arguments = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    provider = create_tts_provider(TtsProviderName.gemini, settings, settings.gemini_api_key)
    output_dir = settings.storage_root / OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    if settings.tts_provider == "placeholder":
        print("TTS_PROVIDER=placeholder: the samples will be silent.")

    for index, name in enumerate(sorted(PREBUILT_VOICES), start=1):
        audio = await provider.synthesize(
            text=arguments.sentence, voice=name, style=arguments.style
        )
        (output_dir / f"{name}.mp3").write_bytes(audio.audio_mp3)
        print(f"[{index}/{len(PREBUILT_VOICES)}] {name}")
    (output_dir / "index.txt").write_text(
        build_index(arguments.sentence, arguments.style), encoding="utf-8"
    )
    print(f"Done: {output_dir}")


if __name__ == "__main__":
    asyncio.run(main())
