"""M36: the pronunciation list: the respelling reaches TTS only, and a changed entry sends
the speech that says the word back to draft."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage
from app.media.pronunciation import apply_pronunciations, with_original_text
from app.media.subtitles import TimedWord
from app.providers.base import SynthesizedAudio
from tests.factories import add_audio, add_image, add_scene, make_project


def test_whole_words_are_respelled_ignoring_case() -> None:
    entries = [{"word": "Kama", "say": "Qama"}, {"word": "Günay", "say": "Gyu-nay"}]

    assert (
        apply_pronunciations("kama və Günay; Kamal gəldi.", entries)
        == "Qama və Gyu-nay; Kamal gəldi."
    )


def test_word_times_come_back_in_the_original_words() -> None:
    audio = SynthesizedAudio(
        audio_mp3=b"",
        subtitles_srt="",
        words=(
            TimedWord("Qama", 0, 400),
            TimedWord("gəldi.", 400, 900),
        ),
    )

    restored = with_original_text(audio, "Kama gəldi.")

    assert restored.words is not None
    assert [word.text for word in restored.words] == ["Kama", "gəldi."]
    assert "Kama gəldi." in restored.subtitles_srt


def test_a_different_word_count_falls_back_to_proportional_subtitles() -> None:
    audio = SynthesizedAudio(
        audio_mp3=b"",
        subtitles_srt="",
        words=(TimedWord("Gyu", 0, 200), TimedWord("nay", 200, 500), TimedWord("gəldi.", 500, 900)),
    )

    restored = with_original_text(audio, "Günay gəldi.")

    assert restored.words is None
    assert "Günay gəldi." in restored.subtitles_srt


async def test_a_changed_entry_sends_only_the_scenes_saying_it_to_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project = make_project(ProjectStage.voiceover)
    for narration in ("Kama came home.", "The sea was calm."):
        scene = add_scene(project)
        scene.narration = narration
        add_image(scene, ContentStatus.approved)
        add_audio(scene, ContentStatus.approved)
    db_session.add(project)
    await db_session.flush()

    response = await api_client.patch(
        f"/projects/{project.id}", json={"pronunciations": [{"word": "kama", "say": "Qama"}]}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["pronunciations"] == [{"word": "kama", "say": "Qama"}]
    statuses = [scene["current_audio"]["status"] for scene in body["scenes"]]
    assert statuses == ["draft", "approved"]
    assert {item["reason"] for item in body["invalidations"]} >= {"pronunciation_changed"}


async def test_a_word_twice_is_422(api_client: AsyncClient, db_session: AsyncSession) -> None:
    project = make_project(ProjectStage.voiceover)
    db_session.add(project)
    await db_session.flush()

    response = await api_client.patch(
        f"/projects/{project.id}",
        json={"pronunciations": [{"word": "Kama", "say": "Qama"}, {"word": "kama", "say": "K"}]},
    )

    assert response.status_code == 422
