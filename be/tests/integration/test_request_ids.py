"""M41 A: every response carries `X-Request-ID`, every error body `details.request_id`, and
an unexpected error never shows its text; 503 and 429 carry `Retry-After`."""

from httpx import ASGITransport, AsyncClient

from app.api.request_id import request_id_from


async def test_every_response_has_a_request_id(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    assert len(response.headers["X-Request-ID"]) == 12


async def test_a_valid_incoming_id_is_kept_and_an_odd_one_replaced(
    api_client: AsyncClient,
) -> None:
    kept = await api_client.get("/health", headers={"X-Request-ID": "trace-1234_abc"})
    replaced = await api_client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})

    assert kept.headers["X-Request-ID"] == "trace-1234_abc"
    assert replaced.headers["X-Request-ID"] != "bad id\nwith newline"
    assert request_id_from([(b"x-request-id", b"short")]) != "short"


async def test_an_error_body_names_the_request(api_client: AsyncClient) -> None:
    response = await api_client.get(
        "/projects/00000000-0000-4000-8000-000000000000", headers={"X-Request-ID": "abcdef123456"}
    )

    assert response.status_code == 404
    assert response.json()["error"]["details"]["request_id"] == "abcdef123456"
    assert response.headers["X-Request-ID"] == "abcdef123456"


async def test_an_unexpected_error_hides_its_text(api_client: AsyncClient) -> None:
    app = api_client._transport.app  # type: ignore[attr-defined]
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        response = await client.get("/dev/raise", params={"status": 500})

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["message"] == "Something went wrong on our side."
    assert "deliberate" not in response.text
    assert error["details"]["request_id"] == response.headers["X-Request-ID"]


async def test_unavailable_and_rate_limited_say_when_to_retry(api_client: AsyncClient) -> None:
    unavailable = await api_client.get("/dev/raise", params={"status": 503})
    limited = await api_client.get("/dev/raise", params={"status": 429})

    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "unavailable"
    assert unavailable.headers["Retry-After"] == "8"
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "8"
