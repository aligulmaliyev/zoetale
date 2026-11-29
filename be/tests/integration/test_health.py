import pytest
from httpx import AsyncClient

from app.media import ffmpeg


async def test_health_reports_ok_and_ffmpeg_status(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    is_available = ffmpeg.is_ffmpeg_available()
    assert response.json() == {
        "status": "ok",
        "version": "dev",
        "is_ffmpeg_available": is_available,
        "can_burn_subtitles": is_available and ffmpeg.has_ffmpeg_filter("subtitles"),
    }


async def test_health_reports_missing_ffmpeg(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.media.ffmpeg.shutil.which", lambda _binary: None)

    body = (await api_client.get("/health")).json()

    assert body["is_ffmpeg_available"] is False
    assert body["can_burn_subtitles"] is False


@pytest.mark.parametrize("has_filter", [True, False])
async def test_health_reports_whether_subtitles_can_be_burned_in(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, has_filter: bool
) -> None:
    monkeypatch.setattr("app.media.ffmpeg.shutil.which", lambda binary: f"/usr/bin/{binary}")
    checked: list[str] = []

    def fake_has_filter(name: str) -> bool:
        checked.append(name)
        return has_filter

    monkeypatch.setattr("app.api.routes.health.has_ffmpeg_filter", fake_has_filter)

    body = (await api_client.get("/health")).json()

    assert body["can_burn_subtitles"] is has_filter
    assert checked == ["subtitles"]


async def test_health_names_the_release(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M48: the version baked into the image (`APP_VERSION`)."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "app_version", "1.0")

    assert (await api_client.get("/health")).json()["version"] == "1.0"
