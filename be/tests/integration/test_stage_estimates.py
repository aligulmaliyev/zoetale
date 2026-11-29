"""M36: the price on a button is what the job it queues reserves."""

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.services.project_loading import get_project
from app.services.stage_estimates import project_estimates
from app.services.storyboard_service import queue_image_regeneration
from app.services.voiceover_service import queue_audio_regeneration
from tests.factories import add_audio, add_image, add_scene, make_project
from tests.fakes.providers import FakeVideoProvider, fake_tts_providers
from tests.integration.test_spending import PRICED, _context


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


async def test_the_shown_prices_are_what_the_jobs_reserve(db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    scene.image_prompt = "A spring in a pine forest at dawn, mist over the water."
    scene.narration = "The spring has flowed here for a thousand years."
    add_image(scene, ContentStatus.pending_approval).file_path = "x.png"
    add_audio(scene, ContentStatus.pending_approval)
    db_session.add(project)
    await db_session.flush()
    locked = await get_project(db_session, project.id, for_update=True)
    shown = project_estimates(locked, _context(FakeVideoProvider(video=b""))).scenes[0]

    image_job = await queue_image_regeneration(
        db_session, locked, locked.scenes[0], estimator=PRICED
    )
    locked = await get_project(db_session, project.id, for_update=True)
    audio_job = await queue_audio_regeneration(
        db_session,
        locked,
        locked.scenes[0],
        tts_providers=fake_tts_providers(),
        estimator=PRICED,
    )

    assert shown.image_usd > 0 and shown.speech_usd > 0
    assert image_job.estimated_cost_usd is not None
    assert audio_job.estimated_cost_usd is not None
    assert _cents(shown.image_usd) == _cents(image_job.estimated_cost_usd)
    assert _cents(shown.speech_usd) == _cents(audio_job.estimated_cost_usd)
