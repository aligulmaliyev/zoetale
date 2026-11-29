"""Manual try-out: generate a script with the provider chosen by TEXT_PROVIDER.

Run from backend/:  uv run python -m scripts.try_text "history of tea" --language az-AZ
Writes the script JSON to <STORAGE_ROOT>/tmp/.
"""

import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.logging_config import configure_logging
from app.providers.factory import create_text_provider


def _output_path(storage_root: Path, suffix: str) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    output_dir = storage_root / "tmp"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"try_text_{timestamp}{suffix}"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic")
    parser.add_argument("--language", default="en-US")
    parser.add_argument("--scene-count", type=int, default=4)
    parser.add_argument("--duration-seconds", type=int, default=30)
    arguments = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    provider = create_text_provider(settings, settings.gemini_api_key)
    script = await provider.generate_script(
        topic=arguments.topic,
        language=arguments.language,
        scene_count=arguments.scene_count,
        target_duration_seconds=arguments.duration_seconds,
    )

    output_path = _output_path(settings.storage_root, ".json")
    output_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
    print(f"{script.title} ({len(script.scenes)} scenes) -> {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
