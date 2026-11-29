"""M42: retire every user's own Gemini key now that the platform pays (CLAUDE.md §5).

Each key's designed voices move to the platform's key (`GEMINI_API_KEY`): a voice the
platform's Google project can use is rebound; the others are released or replaced by a
default voice and shown as a voice replacement (reason `platform_key`). The keys retire,
and the voice sweep destroys them once their voices are deleted on Google.

Free: one `voices.get` per designed voice (no generation). A dry run by default.

    uv run python -m scripts.retire_user_keys            # how many keys and voices
    uv run python -m scripts.retire_user_keys --apply    # retire them
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy import func, select

from app.config import get_settings
from app.db.enums import ApiKeyStatus, DesignedVoiceStatus
from app.db.models.designed_voice import DesignedVoice
from app.db.models.user_api_key import UserApiKey
from app.db.session import build_engine, build_sessionmaker
from app.logging_config import configure_logging
from app.providers.factory import create_voice_designer, server_key
from app.services.api_key_service import retire_for_platform
from app.services.voice_service import TtsProviders


async def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="Retire the keys.")
    arguments = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = build_engine(settings.database_url)
    sessionmaker = build_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            rows = (
                await session.execute(
                    select(UserApiKey.user_id, UserApiKey.id).where(
                        UserApiKey.status == ApiKeyStatus.active
                    )
                )
            ).all()
            keys = list(rows)
            voices = await session.scalar(
                select(func.count()).where(
                    DesignedVoice.api_key_id.in_([key_id for _, key_id in keys]),
                    DesignedVoice.status != DesignedVoiceStatus.deleted,
                )
            )
        print(f"Active user keys: {len(keys)}; their designed voices: {voices or 0}")
        if not arguments.apply or not keys:
            return 0
        platform_key = server_key(settings)
        if not platform_key.get_secret_value():
            print("GEMINI_API_KEY is not set: the voices cannot be looked up.", file=sys.stderr)
            return 1
        designer = create_voice_designer(settings, platform_key)
        tts_providers = TtsProviders.from_settings(settings, platform_key)
        replaced = 0
        for user_id, _ in keys:
            async with sessionmaker() as session:
                replaced += await retire_for_platform(
                    session, user_id, platform_designer=designer, tts_providers=tts_providers
                )
        print(f"Retired {len(keys)} key(s); {replaced} voice(s) replaced.")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
