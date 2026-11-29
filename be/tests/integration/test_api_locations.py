"""Locations of a series and the episode scenes set in them."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.services import storyboard_service
from app.services.project_loading import get_project
from app.storage.local import LocalStorage, image_path
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_image,
    add_line,
    make_episode,
    make_series,
)
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, save

CS = ContentStatus
MISSING_ID = uuid.uuid4()


async def _upload(api: AsyncClient, series_id: uuid.UUID, name: str = "Harbor") -> dict:  # type: ignore[type-arg]
    return body_of(
        await api.post(
            f"/series/{series_id}/locations",
            files={"file": ("harbor.png", tiny_png(), "image/png")},
            data={"name": name, "description": "A small harbor at dawn."},
        ),
        201,
    )


async def test_a_location_from_an_upload_appears_on_the_series(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)

    location = await _upload(api_client, series.id)

    assert location["name"] == "Harbor"
    assert location["file_url"] == f"/locations/{location['id']}/file"
    image = await api_client.get(location["file_url"])
    assert image.status_code == 200 and image.content == tiny_png()
    body = body_of(await api_client.get(f"/series/{series.id}"))
    assert [item["id"] for item in body["locations"]] == [location["id"]]
    taken = await api_client.post(
        f"/series/{series.id}/locations",
        files={"file": ("x.png", tiny_png(), "image/png")},
        data={"name": "harbor"},
    )
    assert taken.status_code == 422
    not_an_image = await api_client.post(
        f"/series/{series.id}/locations",
        files={"file": ("x.png", b"not an image", "image/png")},
        data={"name": "Other"},
    )
    assert not_an_image.status_code == 422


async def test_a_location_from_an_approved_scene_image(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.storyboard)
    approved = add_cartoon_scene(episode, [mira])
    pending = add_cartoon_scene(episode, [mira])
    add_image(approved, CS.approved)
    add_image(pending, CS.pending_approval)
    await save(db_session, series, episode)
    image = approved.current_image
    assert image is not None
    image.file_path = image_path(episode.id, approved.id, 1, "image/png")
    await storage.write_bytes(image.file_path, tiny_png())
    await db_session.flush()

    location = body_of(
        await api_client.post(
            f"/series/{series.id}/locations/from-scene",
            json={"scene_id": str(approved.id), "name": "Meadow"},
        ),
        201,
    )
    refused = await api_client.post(
        f"/series/{series.id}/locations/from-scene",
        json={"scene_id": str(pending.id), "name": "Other"},
    )

    assert location["name"] == "Meadow"
    assert (await api_client.get(location["file_url"])).content == tiny_png()
    assert refused.status_code == 409


async def test_setting_a_scene_in_a_location_redraws_its_image_and_blocks_deletion(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.storyboard)
    scene = add_cartoon_scene(episode, [mira])
    add_line(scene, mira)
    add_image(scene, CS.approved)
    await save(db_session, series, episode)
    location = await _upload(api_client, series.id)

    body = body_of(
        await api_client.patch(f"/scenes/{scene.id}", json={"location_id": location["id"]})
    )

    assert body["scene"]["location_id"] == location["id"]
    assert body["scene"]["current_image"]["status"] == "draft"
    assert body["scene"]["script_status"] == "approved"
    in_use = await api_client.delete(f"/locations/{location['id']}")
    assert in_use.status_code == 409
    cleared = body_of(await api_client.patch(f"/scenes/{scene.id}", json={"location_id": None}))
    assert cleared["scene"]["location_id"] is None
    assert (await api_client.delete(f"/locations/{location['id']}")).status_code == 204


async def test_a_scene_takes_only_a_location_of_its_series(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series, other = make_series(), make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.storyboard)
    scene = add_cartoon_scene(episode, [mira])
    await save(db_session, series, other, episode)
    foreign = await _upload(api_client, other.id)

    response = await api_client.patch(f"/scenes/{scene.id}", json={"location_id": foreign["id"]})

    assert response.status_code == 422


async def test_an_episode_image_sends_its_location_and_names_it(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.storyboard)
    scene = add_cartoon_scene(episode, [mira])
    await save(db_session, series, episode)
    location = await _upload(api_client, series.id)
    body_of(await api_client.patch(f"/scenes/{scene.id}", json={"location_id": location["id"]}))
    loaded = await get_project(db_session, episode.id)
    loaded_scene = loaded.scenes[0]

    references = await storyboard_service.load_scene_references(loaded, loaded_scene, storage)
    (asset,) = await storyboard_service.start_image_versions(db_session, loaded, [loaded_scene])

    assert references.snapshot[-1] == {"type": "location", "id": location["id"]}
    assert len(references.style_references) == 1
    assert asset.prompt_snapshot is not None
    assert (
        "Setting (shown in the setting reference image): Harbor: A small harbor at dawn."
        in asset.prompt_snapshot
    )


async def test_renaming_a_location_and_missing_ones(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    await save(db_session, series)
    location = await _upload(api_client, series.id)

    renamed = body_of(await api_client.patch(f"/locations/{location['id']}", json={"name": "Port"}))

    assert renamed["name"] == "Port"
    assert (await api_client.get(f"/locations/{MISSING_ID}/file")).status_code == 404
    assert (await api_client.delete(f"/locations/{MISSING_ID}")).status_code == 404
