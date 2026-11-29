"""M29: photos of people are stored only with the user's consent, and never with their
metadata. M52: the consent is that every person in them agreed to the use of their likeness,
asked on every upload and stored with its time on each photo."""

import struct
import zlib
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import JobType
from app.db.models.character import Character
from app.db.models.character_photo import CharacterPhoto
from app.db.models.job import Job
from app.storage.local import LocalStorage
from tests.factories import add_character, make_series
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, save

GPS_MARKER = b"GPSMARKER"


def _png_with_text() -> bytes:
    """A PNG with a text chunk naming a place, before IEND."""
    png = tiny_png()
    body = b"tEXt" + b"Location\x00" + GPS_MARKER
    chunk = struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body))
    iend = png.index(b"IEND") - 4
    return png[:iend] + chunk + png[iend:]


def _stored_files(storage: LocalStorage) -> list[Path]:
    return [path for path in storage.root.rglob("*") if path.is_file()]


async def _counts(db_session: AsyncSession) -> tuple[int, int, int]:
    characters = await db_session.scalar(select(func.count(Character.id)))
    photos = await db_session.scalar(select(func.count(CharacterPhoto.id)))
    jobs = await db_session.scalar(select(func.count(Job.id)))
    return characters or 0, photos or 0, jobs or 0


async def test_photos_without_the_consent_are_refused_and_nothing_is_stored(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    character = add_character(series, "Ada")
    await save(db_session, series)
    before = await _counts(db_session)
    files = {"files": ("me.png", _png_with_text(), "image/png")}

    # Refused, the consent false, left out, or replaced by M29's older field.
    for consent in ({"likeness_consent": "false"}, {}, {"rights_confirmed": "true"}):
        created = await api_client.post(
            f"/series/{series.id}/characters/from-photos",
            data={"name": "Pictured", **consent},
            files=files,
        )
        added = await api_client.post(
            f"/characters/{character.id}/photos", data=consent, files=files
        )

        for refused in (created, added):
            assert refused.status_code == 422, refused.text
            details = refused.json()["error"]["details"]
            assert details["reason"] == "likeness_consent_required"
            assert "permission of every person" in refused.json()["error"]["message"]
    assert await _counts(db_session) == before
    assert _stored_files(storage) == []


async def test_each_photo_records_when_the_consent_was_given(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)
    files = {"files": ("me.png", tiny_png(), "image/png")}

    created = body_of(
        await api_client.post(
            f"/series/{series.id}/characters/from-photos",
            data={"name": "Pictured", "likeness_consent": "true"},
            files=files,
        ),
        201,
    )
    character_id = created["character"]["id"]
    body_of(
        await api_client.post(
            f"/characters/{character_id}/photos", data={"likeness_consent": "true"}, files=files
        ),
        201,
    )

    photos = list(
        await db_session.scalars(
            select(CharacterPhoto)
            .where(CharacterPhoto.character_id == character_id)
            .order_by(CharacterPhoto.position)
            .execution_options(populate_existing=True)
        )
    )
    assert len(photos) == 2
    assert all(photo.likeness_consent_at is not None for photo in photos)
    assert photos[0].likeness_consent_at <= photos[1].likeness_consent_at  # type: ignore[operator]


async def test_a_photo_is_stored_without_its_metadata_and_described(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    await save(db_session, series)

    body = body_of(
        await api_client.post(
            f"/series/{series.id}/characters/from-photos",
            data={"name": "Pictured", "likeness_consent": "true"},
            files={"files": ("me.png", _png_with_text(), "image/png")},
        ),
        201,
    )

    (photo,) = body["character"]["photos"]
    served = await api_client.get(photo["file_url"])
    assert served.status_code == 200 and served.content == tiny_png()
    assert all(GPS_MARKER not in path.read_bytes() for path in _stored_files(storage))
    assert body["character"]["source"] == "photo"
    assert [job["job_type"] for job in body["jobs"]] == [JobType.describe_character_photos]
