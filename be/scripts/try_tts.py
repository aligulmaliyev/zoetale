"""Manual try-out: synthesize speech with a Gemini voice, or list the voices.

Run from backend/:
  uv run python -m scripts.try_tts "Salam, dünya!" --voice Kore
  uv run python -m scripts.try_tts "Salam, dünya!" --voice Kore \\
      --style "calm documentary narrator, medium pace"
  uv run python -m scripts.try_tts --list-voices az-AZ
The engine follows TTS_PROVIDER (placeholder: silent audio; gemini: real speech, needs
GEMINI_API_KEY and billing). Writes the MP3 and SRT to <STORAGE_ROOT>/tmp/.
"""

import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.db.enums import TtsProviderName
from app.logging_config import configure_logging
from app.providers.factory import create_tts_provider


def _output_path(storage_root: Path, suffix: str) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    output_dir = storage_root / "tmp"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"try_tts_{timestamp}{suffix}"


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("text", nargs="?")
    parser.add_argument("--voice", help="a Gemini voice ID, see --list-voices")
    parser.add_argument("--style", help="delivery instruction")
    parser.add_argument("--list-voices", metavar="LANGUAGE")
    arguments = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    provider = create_tts_provider(TtsProviderName.gemini, settings, settings.gemini_api_key)

    if arguments.list_voices:
        for voice in await provider.list_voices(language=arguments.list_voices):
            print(f"{voice.short_name}\t{voice.gender or '-'}\t{voice.friendly_name}")
        return
    if not arguments.text or not arguments.voice:
        parser.error("text and --voice are required unless --list-voices is given")
    if not provider.is_valid_voice(arguments.voice):
        parser.error(f"'{arguments.voice}' is not a Gemini voice; see --list-voices")

    audio = await provider.synthesize(
        text=arguments.text, voice=arguments.voice, style=arguments.style
    )
    audio_path = _output_path(settings.storage_root, ".mp3")
    audio_path.write_bytes(audio.audio_mp3)
    audio_path.with_suffix(".srt").write_text(audio.subtitles_srt, encoding="utf-8")
    print(f"{settings.tts_provider}: {len(audio.audio_mp3)} bytes -> {audio_path} (+ .srt)")


if __name__ == "__main__":
    asyncio.run(main())
