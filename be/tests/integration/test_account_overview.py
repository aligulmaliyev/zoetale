"""The account-wide views (`/account/jobs`, `/account/spending`, `/account/overview`,
`/account/events`): with two signed-in users, each sees only their own jobs, costs,
counts, and events, and the numbers follow the rules of `services/account_overview.py`."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import (
    ContentStatus,
    CostKind,
    JobStatus,
    JobType,
    ProjectStage,
    VoiceReplacementReason,
)
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.series import Series
from app.db.models.voice_replacement import VoiceReplacement
from app.services.export_service import episode_numbers, series_episodes
from app.services.project_loading import get_project
from app.services.review_service import review_count
from tests.accounts import account_client, account_settings, sign_in
from tests.factories import (
    add_audio,
    add_character,
    add_clip,
    add_image,
    add_render,
    add_scene,
    make_completed_episode,
    make_completed_project,
    make_episode,
    make_project,
    make_series,
)

CS = ContentStatus


@dataclass
class World:
    """One user's rows, and what the views should show of them."""

    owner_id: uuid.UUID
    active: dict[str, uuid.UUID] = field(default_factory=dict)
    finished: dict[uuid.UUID, datetime] = field(default_factory=dict)
    replacements: dict[uuid.UUID, datetime] = field(default_factory=dict)
    in_progress: list[Project] = field(default_factory=list)
    series: Series | None = None
    episode: Project | None = None
    episode_scene_id: uuid.UUID | None = None

    @property
    def all_ids(self) -> set[str]:
        return {str(item) for item in [*self.active.values(), *self.finished, *self.replacements]}


@dataclass
class Users:
    ada: AsyncClient
    max: AsyncClient
    a: World
    b: World
    now: datetime


def _job(
    world: World,
    job_type: JobType,
    status: JobStatus,
    *,
    created: datetime,
    project: Project | None = None,
    series: Series | None = None,
    target_id: uuid.UUID | None = None,
    started: datetime | None = None,
    finished: datetime | None = None,
    run_after: datetime | None = None,
    estimated: Decimal | None = None,
    wait_count: int = 0,
    error: str | None = None,
    progress: int | None = None,
) -> Job:
    job = Job(
        id=uuid.uuid4(),
        owner_id=world.owner_id,
        job_type=job_type,
        status=status,
        project_id=project.id if project is not None else None,
        series_id=series.id if series is not None else None,
        target_id=target_id,
        payload={},
        created_at=created,
        started_at=started,
        finished_at=finished,
        run_after=run_after or created,
        estimated_cost_usd=estimated,
        wait_count=wait_count,
        error_message=error,
        progress_percent=progress,
    )
    if finished is not None:
        world.finished[job.id] = finished
    return job


def _cost(
    world: World, kind: CostKind, cost: str | None, at: datetime, job: Job | None = None
) -> GenerationCost:
    return GenerationCost(
        owner_id=world.owner_id,
        job_id=job.id if job is not None else None,
        kind=kind,
        provider="test",
        model="test",
        units={},
        cost_usd=Decimal(cost) if cost is not None else None,
        created_at=at,
    )


def _month_start(now: datetime, back: int) -> datetime:
    index = now.year * 12 + now.month - 1 - back
    return datetime(index // 12, index % 12 + 1, 1, tzinfo=UTC)


async def _seed_ada(db_session: AsyncSession, world: World, now: datetime) -> None:
    """Every rule once: work in progress and completed, every kind of job, costs over
    several months, a voice replacement, and a character library."""
    # A narration project in progress: a script and an image wait for review, an audio and
    # the render were made and then invalidated, an image failed.
    project = make_project(ProjectStage.storyboard)
    project.owner_id = world.owner_id
    first = add_scene(project, CS.pending_approval)
    add_image(first, CS.pending_approval)
    first_audio = add_audio(first, CS.draft)
    first_audio.file_path = "first-audio.mp3"
    second = add_scene(project)
    failed_image = add_image(second, CS.failed)
    add_audio(second, CS.draft)  # never made: not stale
    clip = add_clip(second, CS.generating, segment_seconds=[4, 4], target_duration_ms=8000)
    render = add_render(project, CS.draft)
    render.file_path = "render.mp4"
    # A completed project: nothing in it counts.
    completed = make_completed_project()
    completed.owner_id = world.owner_id
    done_scene = completed.scenes[0]
    assert done_scene.current_image is not None and done_scene.current_audio is not None
    done_scene.current_image.status = CS.draft
    done_scene.current_image.file_path = "done.png"
    done_scene.current_audio.status = CS.pending_approval
    old_clips = [
        add_clip(done_scene, CS.approved, version=version, is_current=False, segment_seconds=[4])
        for version in (2, 3, 4)
    ]
    # A series with a first episode and an episode in progress (the series' second).
    series, episode, _, _ = make_completed_episode()
    series.owner_id = world.owner_id
    episode.owner_id = world.owner_id
    episode.stage = ProjectStage.render
    episode.created_at = now - timedelta(days=1)
    first_episode = make_episode(series, [])
    first_episode.owner_id = world.owner_id
    first_episode.created_at = now - timedelta(days=2)
    line_audio = episode.scenes[0].lines[0].current_audio
    episode_clip = episode.scenes[1].current_clip
    assert line_audio is not None and episode_clip is not None
    line_audio.status = CS.pending_approval
    episode_clip.status = CS.draft
    episode_clip.file_path = "episode-clip.mp4"
    library = make_series()
    library.owner_id = world.owner_id
    library.is_library = True
    add_character(library, "Luna")
    db_session.add_all([project, completed, series, first_episode, library])
    await db_session.flush()
    world.in_progress = [project, episode, first_episode]
    world.series, world.episode = series, episode
    world.episode_scene_id = episode.scenes[0].id

    episode_image = episode.scenes[0].current_image
    assert episode_image is not None
    past, future = now - timedelta(hours=1), now + timedelta(hours=1)
    image_job = _job(
        world,
        JobType.generate_image,
        JobStatus.queued,
        created=now - timedelta(seconds=30),
        project=episode,
        target_id=episode_image.id,
        run_after=past,
        estimated=Decimal("0.05"),
    )
    jobs = [
        # Polling its generation: queued for later, timed from its creation.
        _job(
            world,
            JobType.generate_clip,
            JobStatus.queued,
            created=now - timedelta(seconds=60),
            project=project,
            target_id=clip.id,
            started=now - timedelta(seconds=5),
            run_after=future,
            wait_count=2,
        ),
        image_job,
        _job(
            world,
            JobType.render_video,
            JobStatus.running,
            created=now - timedelta(seconds=20),
            project=project,
            target_id=render.id,
            started=now - timedelta(seconds=10),
            progress=40,
        ),
        _job(
            world,
            JobType.generate_audio,
            JobStatus.queued,
            created=now - timedelta(seconds=15),
            project=project,
            target_id=first_audio.id,
            run_after=past,
        ),
        # A retry's backoff: queued for later.
        _job(
            world,
            JobType.generate_character_design,
            JobStatus.queued,
            created=now - timedelta(seconds=5),
            series=series,
            run_after=future,
        ),
    ]
    world.active = {
        name: job.id
        for name, job in zip(("clip", "image", "render", "audio", "design"), jobs, strict=True)
    }
    for index, seconds in enumerate((30, 40, 50)):
        started = now - timedelta(hours=2, minutes=index)
        jobs.append(
            _job(
                world,
                JobType.render_video,
                JobStatus.succeeded,
                created=started,
                project=completed,
                started=started,
                finished=started + timedelta(seconds=seconds),
            )
        )
    # 40, 48, 56 s for 4 planned seconds: 12 s per output second (the median).
    for old_clip, seconds in zip(old_clips, (40, 48, 56), strict=True):
        created = now - timedelta(hours=3, minutes=old_clip.version)
        finished = created + timedelta(seconds=seconds)
        jobs.append(
            _job(
                world,
                JobType.generate_clip,
                JobStatus.succeeded,
                created=created,
                project=completed,
                target_id=old_clip.id,
                # The last poll only: not what the clip took.
                started=finished - timedelta(seconds=1),
                finished=finished,
            )
        )
    for index, seconds in enumerate((5, 6)):
        started = now - timedelta(hours=4, minutes=index)
        jobs.append(
            _job(
                world,
                JobType.generate_image,
                JobStatus.succeeded,
                created=started,
                project=completed,
                started=started,
                finished=started + timedelta(seconds=seconds),
            )
        )
    day = timedelta(days=1)
    jobs += [
        _job(
            world,
            JobType.generate_script,
            JobStatus.failed,
            created=now - day,
            project=project,
            started=now - day,
            finished=now - day,
            error="Gemini HTTP 429",
        ),
        # Counted once with its failed image.
        _job(
            world,
            JobType.generate_image,
            JobStatus.failed,
            created=now - 2 * day,
            project=project,
            target_id=failed_image.id,
            started=now - 2 * day,
            finished=now - 2 * day,
            error="Refused.",
        ),
        # Too long ago for the overview.
        _job(
            world,
            JobType.generate_audio,
            JobStatus.failed,
            created=now - 10 * day,
            project=project,
            started=now - 10 * day,
            finished=now - 10 * day,
            error="Old.",
        ),
    ]
    replacement = VoiceReplacement(
        id=uuid.uuid4(),
        owner_id=world.owner_id,
        series_id=series.id,
        character_name=None,
        previous_voice="Kore",
        new_voice="Puck",
        reason=VoiceReplacementReason.tts_provider_changed,
        created_at=now - timedelta(minutes=30),
    )
    world.replacements[replacement.id] = now - timedelta(minutes=30)
    db_session.add_all(
        [
            *jobs,
            replacement,
            _cost(world, CostKind.image, "0.04", now),
            # Recorded by the queued image job: its reservation is what is left.
            _cost(world, CostKind.image, "0.02", now, image_job),
            _cost(world, CostKind.video, "0.50", now),
            _cost(world, CostKind.voice_design, None, now),
            _cost(world, CostKind.tts, "0.01", _month_start(now, 1) + timedelta(days=1)),
            _cost(world, CostKind.text, "1.00", _month_start(now, 8) + timedelta(days=1)),
        ]
    )
    await db_session.flush()


async def _seed_max(db_session: AsyncSession, world: World, now: datetime) -> None:
    """A little of everything, with numbers of its own."""
    project = make_project(ProjectStage.script)
    project.owner_id = world.owner_id
    project.title = "Max's project"
    add_scene(project, CS.pending_approval)
    db_session.add(project)
    await db_session.flush()
    world.in_progress = [project]
    running = _job(
        world,
        JobType.generate_script,
        JobStatus.running,
        created=now - timedelta(seconds=40),
        project=project,
        started=now - timedelta(seconds=40),
        estimated=Decimal("0.90"),
    )
    world.active = {"script": running.id}
    finished = _job(
        world,
        JobType.render_video,
        JobStatus.succeeded,
        created=now - timedelta(hours=1),
        project=project,
        started=now - timedelta(hours=1),
        finished=now - timedelta(minutes=59),
    )
    replacement = VoiceReplacement(
        id=uuid.uuid4(),
        owner_id=world.owner_id,
        project_id=project.id,
        previous_voice="Kore",
        new_voice="Charon",
        reason=VoiceReplacementReason.api_key_changed,
        created_at=now - timedelta(minutes=10),
    )
    world.replacements[replacement.id] = now - timedelta(minutes=10)
    db_session.add_all([running, finished, replacement, _cost(world, CostKind.video, "7.00", now)])
    await db_session.flush()


@pytest.fixture
async def users(db_session: AsyncSession) -> AsyncIterator[Users]:
    settings = account_settings()
    now = datetime.now(UTC)
    async with (
        account_client(db_session, settings) as ada,
        account_client(db_session, settings) as max_,
    ):
        a = World(owner_id=uuid.UUID(str((await sign_in(ada, "ada@example.com"))["id"])))
        b = World(owner_id=uuid.UUID(str((await sign_in(max_, "max@example.com"))["id"])))
        await _seed_ada(db_session, a, now)
        await _seed_max(db_session, b, now)
        yield Users(ada=ada, max=max_, a=a, b=b, now=now)


async def _get(client: AsyncClient, url: str) -> Any:
    response = await client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def _ids(items: list[dict[str, Any]]) -> set[str]:
    return {item["id"] for item in items}


# --- Jobs ------------------------------------------------------------------------------------


async def test_active_jobs_are_ones_own_with_positions_reservations_and_estimates(
    users: Users, db_session: AsyncSession
) -> None:
    a, b = users.a, users.b
    jobs = (await _get(users.ada, "/account/jobs?status=active"))["jobs"]
    by_id = {job["id"]: job for job in jobs}

    # Oldest first, the runner's claim order; nobody else's.
    assert [job["id"] for job in jobs] == [
        str(a.active[name]) for name in ("clip", "image", "render", "audio", "design")
    ]
    assert not _ids(jobs) & b.all_ids
    clip, image, render, audio, design = (
        by_id[str(a.active[name])] for name in ("clip", "image", "render", "audio", "design")
    )
    # Positions only for queued jobs that can start now.
    assert [job["queue_position"] for job in (clip, image, render, audio, design)] == [
        None,
        1,
        None,
        2,
        None,
    ]
    # The image job's estimate less what it already recorded; free work holds nothing.
    assert image["estimated_cost_usd"] == pytest.approx(0.03)
    assert [job["estimated_cost_usd"] for job in (clip, render, audio, design)] == [None] * 4
    # Render: median 40 s, 10 s under way. Clip: 12 s per planned second x 8 s, 60 s
    # since it was queued. Two image runs and no audio runs are too few.
    assert render["eta_seconds"] in (29, 30)
    assert clip["eta_seconds"] in (35, 36)
    assert [image["eta_seconds"], audio["eta_seconds"], design["eta_seconds"]] == [None] * 3
    assert render["progress_percent"] == 40 and clip["wait_count"] == 2
    # What they belong to: the episode with its number and scene, the series' own work.
    assert a.episode is not None and a.series is not None
    numbers = episode_numbers(await series_episodes(db_session, a.series.id))
    assert image["project_id"] == str(a.episode.id) and image["project_title"] == "Test episode"
    assert image["episode_number"] == numbers[a.episode.id] == 2
    assert image["series_id"] == str(a.series.id) and image["series_title"] == "Test series"
    assert image["scene_id"] == str(a.episode_scene_id)
    assert render["episode_number"] is None and render["series_id"] is None
    assert design["series_id"] == str(a.series.id) and design["project_id"] is None
    assert design["is_library"] is False

    others = (await _get(users.max, "/account/jobs"))["jobs"]
    assert [job["id"] for job in others] == [str(b.active["script"])]
    assert others[0]["estimated_cost_usd"] == pytest.approx(0.90)
    assert others[0]["project_title"] == "Max's project"


async def test_recent_jobs_are_ones_own_finished_ones_newest_first(users: Users) -> None:
    a, b = users.a, users.b
    jobs = (await _get(users.ada, "/account/jobs?status=recent"))["jobs"]

    expected = sorted(a.finished, key=lambda job_id: a.finished[job_id], reverse=True)
    assert [job["id"] for job in jobs] == [str(job_id) for job_id in expected]
    assert {job["status"] for job in jobs} == {"succeeded", "failed"}
    assert all(job["queue_position"] is None and job["eta_seconds"] is None for job in jobs)
    assert all(job["estimated_cost_usd"] is None for job in jobs)
    failed = next(job for job in jobs if job["job_type"] == "generate_script")
    assert failed["error_message"] == "Gemini HTTP 429"

    others = (await _get(users.max, "/account/jobs?status=recent"))["jobs"]
    assert _ids(others) == {str(job_id) for job_id in b.finished}
    assert (await users.ada.get("/account/jobs?status=everything")).status_code == 422


# --- Spending --------------------------------------------------------------------------------


async def test_spending_is_ones_own_by_month_and_kind(users: Users) -> None:
    body = await _get(users.ada, "/account/spending")
    months = body["months"]

    assert [month["month"] for month in months] == [
        f"{_month_start(users.now, back):%Y-%m}" for back in range(5, -1, -1)
    ]
    current, previous = months[-1], months[-2]
    by_kind = {item["kind"]: item["spent_usd"] for item in current["by_kind"]}
    assert [item["kind"] for item in current["by_kind"]] == [kind.value for kind in CostKind]
    # Max's $7 of video is not in it; Voice Design's unknown price is named, not $0.
    assert body["current_month_usd"] == pytest.approx(0.56) == current["spent_usd"]
    assert by_kind["image"] == pytest.approx(0.06) and by_kind["video"] == pytest.approx(0.5)
    assert by_kind["voice_design"] == 0
    assert current["unknown_price_kinds"] == ["voice_design"]
    assert body["unknown_price_kinds"] == ["voice_design"]
    assert previous["spent_usd"] == pytest.approx(0.01) and previous["unknown_price_kinds"] == []
    assert sum(month["spent_usd"] for month in months[:-2]) == 0

    # Eight months back is outside six, inside twelve.
    year = await _get(users.ada, "/account/spending?months=12")
    assert len(year["months"]) == 12
    assert sum(month["spent_usd"] for month in year["months"]) == pytest.approx(1.57)

    others = await _get(users.max, "/account/spending")
    assert others["current_month_usd"] == pytest.approx(7.0)
    assert others["unknown_price_kinds"] == []
    for months_query in (0, 25):
        response = await users.ada.get(f"/account/spending?months={months_query}")
        assert response.status_code == 422


# --- Overview --------------------------------------------------------------------------------


async def test_overview_counts_only_ones_own_work_in_progress(
    users: Users, db_session: AsyncSession
) -> None:
    body = await _get(users.ada, "/account/overview")
    loaded = [await get_project(db_session, project.id) for project in users.a.in_progress]

    # Review: a script and an image of the project, a line audio of the episode (the
    # completed project's waiting audio is left out), as `review_count` counts them.
    assert body["review"] == 3 == sum(review_count(project) for project in loaded)
    # Stale: an audio and the render of the project, a clip of the episode.
    assert body["stale"] == 3
    # Failed: the image (its job not again), and the script job of yesterday.
    assert body["failed"] == 2
    assert body["running"] == 5
    # The same counts per project (the first episode has none, so it is left out).
    project, episode, _ = users.a.in_progress
    assert sorted(body["projects"], key=lambda item: item["review"]) == [
        {"project_id": str(episode.id), "review": 1, "stale": 1, "failed": 0},
        {"project_id": str(project.id), "review": 2, "stale": 2, "failed": 2},
    ]

    others = await _get(users.max, "/account/overview")
    assert others == {
        "review": 1,
        "stale": 0,
        "failed": 0,
        "running": 1,
        "projects": [
            {"project_id": str(users.b.in_progress[0].id), "review": 1, "stale": 0, "failed": 0}
        ],
    }


# --- Events ----------------------------------------------------------------------------------


async def test_events_are_ones_own_finished_jobs_and_voice_replacements(users: Users) -> None:
    a, b = users.a, users.b
    events = (await _get(users.ada, "/account/events"))["events"]

    happened = {**a.finished, **a.replacements}
    expected = sorted(happened, key=lambda item_id: happened[item_id], reverse=True)
    assert [event["id"] for event in events] == [str(item_id) for item_id in expected]
    assert not _ids(events) & b.all_ids
    replaced = next(event for event in events if event["kind"] == "voice_replaced")
    assert replaced["reason"] == "tts_provider_changed" and replaced["job_type"] is None
    assert replaced["series_title"] == "Test series" and replaced["character_name"] is None
    failed = next(event for event in events if event["job_type"] == "generate_script")
    assert failed["kind"] == "job_failed" and failed["error_message"] == "Gemini HTTP 429"
    assert failed["project_title"] == "Test project"

    newest = (await _get(users.ada, "/account/events?limit=2"))["events"]
    assert [event["id"] for event in newest] == [str(item_id) for item_id in expected[:2]]
    others = (await _get(users.max, "/account/events"))["events"]
    assert _ids(others) == {str(item_id) for item_id in [*b.finished, *b.replacements]}
    assert others[0]["kind"] == "voice_replaced"
    assert others[0]["project_title"] == "Max's project"
    for limit in (0, 101):
        assert (await users.ada.get(f"/account/events?limit={limit}")).status_code == 422
