"""A script from the user's own words: their script kept word for word, or text and web
pages the writer bases it on."""

from dataclasses import replace

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ProjectStage
from app.workers.handlers import JobContext, handle_generate_script
from tests.factories import make_episode, make_project, make_series
from tests.fakes.providers import FakeTextProvider
from tests.integration.series_support import body_of, run_job, save

SCRIPT = "Our new shoes are light.\n\nThey last for years.\n\nOrder yours today."


class FakeUrlFetcher:
    def __init__(self, text: str) -> None:
        self.text = text
        self.urls: list[str] = []

    async def fetch_text(self, url: str) -> str:
        self.urls.append(url)
        return self.text


async def test_my_script_keeps_its_words_and_gets_image_prompts(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    project = make_project(ProjectStage.script)
    db_session.add(project)
    await db_session.flush()

    job = body_of(
        await api_client.post(
            f"/projects/{project.id}/script/generate",
            json={"source_text": SCRIPT, "keep_wording": True},
        ),
        202,
    )
    await run_job(db_session, job["id"], handle_generate_script, job_context)

    scenes = body_of(await api_client.get(f"/projects/{project.id}"))["scenes"]
    assert [scene["narration"] for scene in scenes] == SCRIPT.split("\n\n")
    assert scenes[0]["image_prompt"] == "A picture for: Our new shoes are light."


async def test_a_script_is_based_on_pasted_text_or_a_web_page(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    text_provider = FakeTextProvider()
    fetcher = FakeUrlFetcher("Shoes made from recycled plastic.")
    context = replace(job_context, text_provider=text_provider, url_fetcher=fetcher)
    project = make_project(ProjectStage.script)
    db_session.add(project)
    await db_session.flush()

    job = body_of(
        await api_client.post(
            f"/projects/{project.id}/script/generate",
            json={"source_url": "https://shop.example/shoes"},
        ),
        202,
    )
    await run_job(db_session, job["id"], handle_generate_script, context)

    assert fetcher.urls == ["https://shop.example/shoes"]
    assert text_provider.calls[-1]["source_text"] == "Shoes made from recycled plastic."


async def test_wrong_sources_are_refused(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.script)
    series = make_series()
    episode = make_episode(series, [])
    db_session.add(project)
    await save(db_session, series)
    url = f"/projects/{project.id}/script/generate"

    both = {"source_text": "x", "source_url": "https://a.example"}
    assert (await api_client.post(url, json=both)).status_code == 422
    assert (await api_client.post(url, json={"keep_wording": True})).status_code == 422
    assert (
        await api_client.post(url, json={"source_url": "file:///etc/passwd"})
    ).status_code == 422
    too_short = {"source_text": "One. Two.", "keep_wording": True}
    assert (await api_client.post(url, json=too_short)).status_code == 422
    episode_script = await api_client.post(
        f"/projects/{episode.id}/script/generate",
        json={"source_text": SCRIPT, "keep_wording": True},
    )
    assert episode_script.status_code == 422
