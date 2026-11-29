"""The Animation stage through the REST API (M17): estimates, motion prompts (talking or
closed mouths), queueing paid clips with the cost the user saw, review, versions, the
invalidations of a new motion prompt or a longer audio, and "Spent"."""

import asyncio
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.db.enums import ContentStatus, CostKind, MouthMotion, ProjectStage
from app.db.models.generation_cost import GenerationCost
from app.db.models.project import Project
from app.providers.base import GeneratedMotionPrompt, MotionScene
from app.services.animation_service import MOTION_PROMPT_CONCURRENCY
from app.services.video_providers import VideoProviders
from app.storage.local import LocalStorage, clip_path, image_path
from app.workers.handlers import (
    JobContext,
    handle_generate_motion_prompts,
    handle_make_camera_clip,
)
from tests.factories import (
    TEST_OWNER_ID,
    add_audio,
    add_clip,
    add_image,
    add_scene,
    details_of,
    make_project,
)
from tests.fakes.providers import FakeTextProvider, FakeVideoProvider, tiny_png
from tests.integration.series_support import body_of, run_job
from tests.integration.test_spending import PRICED

CS = ContentStatus


async def _animation_project(
    db_session: AsyncSession,
    storage: LocalStorage,
    *,
    audio_ms: list[int],
    motion_prompts: list[str] | None = None,
) -> Project:
    """At the Animation stage: approved images (with files) and approved audio per scene."""
    project = make_project(ProjectStage.animation)
    for index, duration_ms in enumerate(audio_ms):
        scene = add_scene(project)
        scene.motion_prompt = motion_prompts[index] if motion_prompts else ""
        add_image(scene, CS.approved)
        add_audio(scene, CS.approved).duration_ms = duration_ms
    db_session.add(project)
    await db_session.flush()
    for scene in project.scenes:
        image = scene.current_image
        assert image is not None
        image.file_path = image_path(project.id, scene.id, 1, "image/png")
        await storage.write_bytes(image.file_path, tiny_png(64, 36))
    await db_session.flush()
    return project


# Clips are priced by the provider that makes them (M25): a fake billed like Wan, at $0.05
# per second of clip.
PRICED_ENGINE = VideoProviders.only(FakeVideoProvider(video=b""))


def _priced(api_client: AsyncClient) -> None:
    overrides = api_client._transport.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[deps.get_cost_estimator] = lambda: PRICED
    overrides[deps.get_video_providers] = lambda: PRICED_ENGINE


def _reasons(body: dict[str, Any]) -> set[tuple[str, str]]:
    return {(item["item_type"], item["reason"]) for item in body["invalidations"]}


# --- Estimates and queueing ---------------------------------------------------------------------


class TestPriced:
    @pytest.fixture(autouse=True)
    def priced(self, api_client: AsyncClient) -> None:
        _priced(api_client)

    async def test_the_price_of_the_ai_engine(self, api_client: AsyncClient) -> None:
        body = body_of(await api_client.get("/video-pricing"))

        ai = body["ai"]
        assert (ai["provider"], ai["basis"], ai["price_per_second_usd"]) == (
            "runpod_wan",
            "compute",
            0.05,
        )
        assert (ai["max_segment_seconds"], ai["is_platform"], ai["is_allowed"]) == (8, True, True)
        assert body["lip_sync"] is None

    async def test_the_estimate_shows_each_scene_plan_and_cost(
        self, api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
    ) -> None:
        project = await _animation_project(
            db_session, storage, audio_ms=[3000, 12700, 40000], motion_prompts=["a", "b", "c"]
        )

        body = body_of(await api_client.get(f"/projects/{project.id}/clips/estimate"))

        assert (body["provider"], body["resolution"]) == ("runpod_wan", "720p")
        assert body["price_per_second_usd"] == 0.05
        short, medium, too_long = body["scenes"]
        assert (short["segment_seconds"], short["cost_usd"]) == ([4], 0.2)
        assert (medium["segment_seconds"], medium["cost_usd"]) == ([8, 6], 0.7)
        assert (too_long["segment_seconds"], too_long["problem"]) == ([], "scene_too_long")
        assert body["total_usd"] == pytest.approx(0.9)

    async def test_clips_are_queued_only_for_the_cost_the_user_saw(
        self, api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
    ) -> None:
        project = await _animation_project(
            db_session, storage, audio_ms=[5000, 5000], motion_prompts=["a", "b"]
        )
        url = f"/projects/{project.id}/clips/generate"
        await db_session.commit()

        changed = await api_client.post(url, json={"expected_cost_usd": 0.3})
        # A request's session is closed (rolled back) after an error; here it is shared.
        await db_session.rollback()
        queued = await api_client.post(url, json={"expected_cost_usd": 0.6})

        assert changed.status_code == 409
        assert changed.json()["error"]["code"] == "cost_changed"
        assert details_of(changed) == {"estimate_usd": 0.6, "expected_usd": 0.3}
        assert len(body_of(queued, 202)["jobs"]) == 2
        scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
        assert [scene["current_clip"]["status"] for scene in scenes] == ["generating"] * 2
        assert [scene["current_clip"]["segment_seconds"] for scene in scenes] == [[6], [6]]

    async def test_regenerating_one_clip_is_priced_again(
        self, api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
    ) -> None:
        project = await _animation_project(
            db_session, storage, audio_ms=[5000], motion_prompts=["a"]
        )
        scene = project.scenes[0]
        add_clip(scene, CS.pending_approval, segment_seconds=[6])
        await db_session.flush()

        response = await api_client.post(
            f"/scenes/{scene.id}/clip/regenerate", json={"expected_cost_usd": 0.3}
        )

        assert body_of(response, 202)["estimated_cost_usd"] == 0.3


async def test_a_clip_needs_a_motion_prompt_and_approved_audio(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[5000])
    scene = project.scenes[0]
    url = f"/scenes/{scene.id}/clip/regenerate"

    missing_prompt = await api_client.post(url, json={"expected_cost_usd": 0})
    scene.motion_prompt = "The lava flows."
    audio = scene.current_audio
    assert audio is not None
    audio.status = CS.pending_approval
    await db_session.flush()
    unapproved_audio = await api_client.post(url, json={"expected_cost_usd": 0})

    assert missing_prompt.status_code == 409
    assert missing_prompt.json()["error"]["details"]["reason"] == "motion_prompt_missing"
    assert unapproved_audio.status_code == 409
    assert unapproved_audio.json()["error"]["details"]["reason"] == "audio_not_approved"


async def test_clips_need_the_animation_stage(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[5000], motion_prompts=["a"])
    project.stage = ProjectStage.voiceover
    await db_session.flush()

    response = await api_client.post(
        f"/projects/{project.id}/clips/generate", json={"expected_cost_usd": 0}
    )

    assert response.status_code == 409


# --- Motion prompts ---------------------------------------------------------------------------


@pytest.mark.parametrize("mouth_motion", [MouthMotion.talking, MouthMotion.closed])
async def test_motion_prompts_are_written_with_the_mouth_setting(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    mouth_motion: MouthMotion,
) -> None:
    project = await _animation_project(
        db_session, storage, audio_ms=[3000, 5000], motion_prompts=["", "Kept."]
    )
    project.mouth_motion = mouth_motion
    await db_session.flush()

    job = body_of(await api_client.post(f"/projects/{project.id}/motion-prompts/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_motion_prompts, job_context)
    await db_session.commit()

    scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
    assert scenes[0]["motion_prompt"] == f"Scene 1 moves; mouths {mouth_motion.value}."
    assert scenes[1]["motion_prompt"] == "Kept."
    text_provider = job_context.text_provider
    assert isinstance(text_provider, FakeTextProvider)
    (call,) = text_provider.calls
    assert call["mouth_motion"] == mouth_motion.value
    assert call["clip_seconds"] == 4
    assert call["image_mime_type"] == "image/png"


async def test_motion_prompts_are_written_a_few_at_once(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000] * 5)
    text_provider = job_context.text_provider
    assert isinstance(text_provider, FakeTextProvider)
    write = text_provider.write_motion_prompt
    running, most = 0, 0

    async def overlapping(*, scene: MotionScene) -> GeneratedMotionPrompt:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return await write(scene=scene)

    monkeypatch.setattr(text_provider, "write_motion_prompt", overlapping)

    job = body_of(await api_client.post(f"/projects/{project.id}/motion-prompts/generate"), 202)
    await run_job(db_session, job["id"], handle_generate_motion_prompts, job_context)
    await db_session.commit()

    assert most == MOTION_PROMPT_CONCURRENCY
    scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
    assert [scene["motion_prompt"] for scene in scenes] == [
        f"Scene {number} moves; mouths closed." for number in range(1, 6)
    ]


async def test_a_motion_prompt_edited_while_writing_is_kept(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000, 3000])

    job = body_of(await api_client.post(f"/projects/{project.id}/motion-prompts/generate"), 202)
    body_of(
        await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"motion_prompt": "Mine."})
    )
    await run_job(db_session, job["id"], handle_generate_motion_prompts, job_context)
    await db_session.commit()

    scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
    assert scenes[0]["motion_prompt"] == "Mine."
    assert scenes[1]["motion_prompt"] == "Scene 2 moves; mouths closed."


async def test_one_scene_gets_a_new_motion_prompt_and_the_others_keep_their_clips(
    api_client: AsyncClient,
    db_session: AsyncSession,
    storage: LocalStorage,
    job_context: JobContext,
) -> None:
    project = await _animation_project(
        db_session, storage, audio_ms=[3000, 3000], motion_prompts=["Old one.", "Old two."]
    )
    add_clip(project.scenes[1], CS.approved)
    await db_session.flush()

    job = body_of(
        await api_client.post(
            f"/projects/{project.id}/motion-prompts/generate",
            json={"scene_ids": [str(project.scenes[0].id)]},
        ),
        202,
    )
    await run_job(db_session, job["id"], handle_generate_motion_prompts, job_context)
    await db_session.commit()

    scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
    assert scenes[0]["motion_prompt"] == "Scene 1 moves; mouths closed."
    assert scenes[1]["motion_prompt"] == "Old two."
    assert scenes[1]["current_clip"]["status"] == "approved"


async def test_a_scene_of_another_project_is_422(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["a"])
    other = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["b"])

    response = await api_client.post(
        f"/projects/{project.id}/motion-prompts/generate",
        json={"scene_ids": [str(other.scenes[0].id)]},
    )

    assert response.status_code == 422


async def test_nothing_to_write_is_409(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["a"])
    url = f"/projects/{project.id}/motion-prompts/generate"

    assert (await api_client.post(url)).status_code == 409
    assert (await api_client.post(url, json={"include_existing": True})).status_code == 202


async def test_a_new_motion_prompt_makes_the_clip_draft(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["a"])
    project.stage = ProjectStage.render
    add_clip(project.scenes[0], CS.approved)
    await db_session.flush()

    body = body_of(
        await api_client.patch(f"/scenes/{project.scenes[0].id}", json={"motion_prompt": "b"})
    )

    assert body["scene"]["current_clip"]["status"] == "draft"
    assert ("clip", "motion_prompt_edited") in _reasons(body)
    assert body_of(await api_client.get(f"/projects/{project.id}"))["stage"] == "animation"


# --- Review, versions, audio fit --------------------------------------------------------------


async def test_approving_every_clip_opens_the_render(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["a"])
    scene = project.scenes[0]
    add_clip(scene, CS.pending_approval)
    await db_session.flush()

    blocked = await api_client.post(f"/projects/{project.id}/advance")
    approved = body_of(await api_client.post(f"/scenes/{scene.id}/clip/approve"))
    advanced = body_of(await api_client.post(f"/projects/{project.id}/advance"))

    assert blocked.status_code == 409
    assert approved["current_clip"]["status"] == "approved"
    assert advanced["stage"] == "render"


async def test_an_older_clip_can_be_restored_for_review(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(db_session, storage, audio_ms=[3000], motion_prompts=["a"])
    scene = project.scenes[0]
    old = add_clip(scene, CS.draft, is_current=False)
    old.file_path = clip_path(project.id, scene.id, 1)
    add_clip(scene, CS.approved, version=2)
    await db_session.flush()

    versions = body_of(await api_client.get(f"/scenes/{scene.id}/clips"))["clips"]
    body = body_of(await api_client.post(f"/scenes/{scene.id}/clips/{old.id}/restore"))

    assert [version["version"] for version in versions] == [2, 1]
    assert body["scene"]["current_clip"]["version"] == 1
    assert body["scene"]["current_clip"]["status"] == "pending_approval"
    newer = body_of(await api_client.get(f"/scenes/{scene.id}/clips"))["clips"][0]
    assert (newer["version"], newer["status"]) == (2, "draft")


async def test_a_longer_audio_makes_a_clip_it_no_longer_fits_draft(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = await _animation_project(
        db_session, storage, audio_ms=[3000, 3000], motion_prompts=["a", "b"]
    )
    project.stage = ProjectStage.voiceover
    for scene, duration_ms in zip(project.scenes, (4500, 9000), strict=True):
        add_clip(scene, CS.approved, segment_seconds=[6], target_duration_ms=6000)
        audio = scene.current_audio
        assert audio is not None
        audio.status = CS.pending_approval
        audio.duration_ms = duration_ms
    await db_session.flush()

    fits = body_of(await api_client.post(f"/scenes/{project.scenes[0].id}/audio/approve"))
    too_short = body_of(await api_client.post(f"/scenes/{project.scenes[1].id}/audio/approve"))

    assert fits["current_clip"]["status"] == "approved"
    assert too_short["current_clip"]["status"] == "draft"


# --- Spent ---------------------------------------------------------------------------------------


async def test_spent_is_reported_per_project(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project()
    db_session.add(project)
    await db_session.flush()
    db_session.add(
        GenerationCost(
            owner_id=TEST_OWNER_ID,
            project_id=project.id,
            kind=CostKind.video,
            provider="runpod",
            model="wan-test",
            cost_usd=Decimal("0.40"),
        )
    )
    await db_session.flush()

    body = body_of(await api_client.get(f"/projects/{project.id}/spending"))

    assert body == {
        "spent_usd": 0.4,
        "reserved_usd": None,
        "limit_usd": None,
        "remaining_usd": None,
        "unknown_price_kinds": [],
    }


# --- Budget mode: camera clips ---------------------------------------------------------------


class TestCameraClips:
    @pytest.fixture(autouse=True)
    def priced(self, api_client: AsyncClient) -> None:
        _priced(api_client)

    async def test_a_camera_scene_costs_nothing_and_needs_no_motion_prompt(
        self, api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
    ) -> None:
        project = await _animation_project(
            db_session, storage, audio_ms=[5200, 5200], motion_prompts=["Leaves move.", ""]
        )
        camera_scene = project.scenes[1]
        changed = body_of(
            await api_client.patch(f"/scenes/{camera_scene.id}", json={"clip_source": "camera"})
        )
        assert changed["scene"]["clip_source"] == "camera"
        assert changed["invalidations"] == []

        estimate = body_of(await api_client.get(f"/projects/{project.id}/clips/estimate"))
        costs = {item["scene_id"]: item["cost_usd"] for item in estimate["scenes"]}
        assert costs[str(camera_scene.id)] == 0
        assert estimate["total_usd"] == costs[str(project.scenes[0].id)] > 0

        queued = body_of(
            await api_client.post(
                f"/projects/{project.id}/clips/generate",
                json={"expected_cost_usd": estimate["total_usd"]},
            ),
            202,
        )
        assert sorted(job["job_type"] for job in queued["jobs"]) == [
            "generate_clip",
            "make_camera_clip",
        ]

    async def test_a_camera_clip_is_drawn_from_the_still_and_covers_the_scene(
        self,
        api_client: AsyncClient,
        db_session: AsyncSession,
        storage: LocalStorage,
        job_context: JobContext,
    ) -> None:
        project = await _animation_project(db_session, storage, audio_ms=[2600])
        scene = project.scenes[0]
        body_of(await api_client.patch(f"/scenes/{scene.id}", json={"clip_source": "camera"}))
        (job,) = body_of(
            await api_client.post(
                f"/projects/{project.id}/clips/generate", json={"expected_cost_usd": 0}
            ),
            202,
        )["jobs"]

        await run_job(db_session, job["id"], handle_make_camera_clip, job_context)

        clip = body_of(await api_client.get(f"/scenes/{scene.id}/clips"))["clips"][0]
        assert clip["status"] == "pending_approval"
        assert clip["provider"] == "camera"
        assert clip["segment_seconds"] == [3]
        # 2.6 s of audio + 0.3 s padding, in whole frames at 30 fps.
        assert 2850 <= clip["duration_ms"] <= 2950
        assert storage.resolve(clip_path(project.id, scene.id, 1)).is_file()
        approved = body_of(await api_client.post(f"/scenes/{scene.id}/clip/approve"))
        assert approved["current_clip"]["status"] == "approved"
