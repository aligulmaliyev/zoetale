import base64
from typing import Any

import pytest

from app.errors import ProviderPermanentError
from app.providers.base import GeneratedImage
from app.providers.gemini_image import GeminiImageProvider, build_image_input
from tests.fakes.gemini_http import (
    GeminiHttpStub,
    error_response,
    image_interaction,
    text_interaction,
)

_IMAGE_BYTES = b"\xff\xd8\xff-fake-jpeg"
_IMAGE_BASE64 = base64.b64encode(_IMAGE_BYTES).decode("ascii")


def _sent_input_parts(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The SDK wraps our input parts in a single `user_input` step."""
    [step] = body["input"]
    assert step["type"] == "user_input"
    parts: list[dict[str, Any]] = step["content"]
    return parts


def _provider(stub: GeminiHttpStub) -> GeminiImageProvider:
    return GeminiImageProvider(
        client=stub.client(),
        model="image-model",
        image_size="1K",
        timeout_seconds=5,
        max_attempts=3,
        retry_base_delay_seconds=0,
    )


async def test_returns_decoded_image_bytes_and_mime_type() -> None:
    stub = GeminiHttpStub(image_interaction(_IMAGE_BASE64))

    image = await _provider(stub).generate_image(prompt="a fox", aspect_ratio="9:16")

    assert image.data == _IMAGE_BYTES
    assert image.mime_type == "image/jpeg"


async def test_request_sets_aspect_ratio_size_and_no_storage() -> None:
    stub = GeminiHttpStub(image_interaction(_IMAGE_BASE64))

    await _provider(stub).generate_image(prompt="a fox", aspect_ratio="16:9")

    body = stub.request_bodies[0]
    assert body["model"] == "image-model"
    assert body["store"] is False
    assert body["response_format"] == {
        "type": "image",
        "aspect_ratio": "16:9",
        "image_size": "1K",
    }
    assert _sent_input_parts(body) == [{"type": "text", "text": "a fox"}]


async def test_reference_image_is_sent_as_base64_input() -> None:
    stub = GeminiHttpStub(image_interaction(_IMAGE_BASE64))

    await _provider(stub).generate_image(
        prompt="the same fox, running",
        aspect_ratio="16:9",
        reference_image=GeneratedImage(data=b"jpeg-bytes", mime_type="image/jpeg"),
    )

    reference = _sent_input_parts(stub.request_bodies[0])[1]
    assert reference["type"] == "image"
    assert reference["mime_type"] == "image/jpeg"
    assert base64.b64decode(reference["data"]) == b"jpeg-bytes"


async def test_text_only_answer_is_a_permanent_error() -> None:
    stub = GeminiHttpStub(text_interaction("I can't draw that."))

    with pytest.raises(ProviderPermanentError, match="no image"):
        await _provider(stub).generate_image(prompt="a fox", aspect_ratio="16:9")

    assert len(stub.request_bodies) == 1


async def test_server_error_is_retried() -> None:
    stub = GeminiHttpStub(error_response(500), image_interaction(_IMAGE_BASE64))

    image = await _provider(stub).generate_image(prompt="a fox", aspect_ratio="16:9")

    assert image.data == _IMAGE_BYTES
    assert len(stub.request_bodies) == 2


def test_image_input_without_reference_is_text_only() -> None:
    assert build_image_input("a fox", None) == [{"type": "text", "text": "a fox"}]
