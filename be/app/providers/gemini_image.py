import base64
import binascii
import logging
import time
from collections.abc import Sequence
from typing import Any

from google import genai
from pydantic import SecretStr

from app.config import GeminiImageSize, Settings
from app.db.enums import CostKind
from app.errors import ProviderPermanentError
from app.providers.base import AspectRatio, GeneratedImage
from app.providers.gemini_client import (
    InteractionOutput,
    create_gemini_client,
    create_interaction,
)
from app.providers.retry import DEFAULT_BASE_DELAY_SECONDS, call_with_retry

logger = logging.getLogger(__name__)


def build_image_input(
    prompt: str,
    reference_image: GeneratedImage | None,
    character_references: Sequence[GeneratedImage] = (),
    style_references: Sequence[GeneratedImage] = (),
) -> list[dict[str, Any]]:
    """Interactions `input`: the text prompt, then the reference image, the character
    references, and the style references (in order) when given."""
    parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    references = [reference_image] if reference_image is not None else []
    for image in [*references, *character_references, *style_references]:
        parts.append(
            {
                "type": "image",
                "data": base64.b64encode(image.data).decode("ascii"),
                "mime_type": image.mime_type,
            }
        )
    return parts


class GeminiImageProvider:
    def __init__(
        self,
        *,
        client: genai.Client,
        model: str,
        image_size: GeminiImageSize,
        timeout_seconds: float,
        max_attempts: int,
        retry_base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        if not model:
            raise ProviderPermanentError("GEMINI_IMAGE_MODEL is not set.", {"provider": "gemini"})
        self._client = client
        self._model = model
        self._image_size = image_size
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_base_delay_seconds = retry_base_delay_seconds

    @classmethod
    def from_settings(cls, settings: Settings, api_key: SecretStr) -> "GeminiImageProvider":
        return cls(
            client=create_gemini_client(api_key),
            model=settings.gemini_image_model,
            image_size=settings.gemini_image_size,
            timeout_seconds=settings.gemini_image_timeout_seconds,
            max_attempts=settings.provider_max_attempts,
        )

    async def generate_image(
        self,
        *,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None = None,
        scene_number: int | None = None,
        character_references: Sequence[GeneratedImage] = (),
        style_references: Sequence[GeneratedImage] = (),
    ) -> GeneratedImage:
        logger.debug("Gemini image prompt: %s", prompt)
        return await call_with_retry(
            lambda: self._request_image(
                prompt, aspect_ratio, reference_image, character_references, style_references
            ),
            operation_name="gemini_image.generate_image",
            max_attempts=self._max_attempts,
            base_delay_seconds=self._retry_base_delay_seconds,
        )

    async def _request_image(
        self,
        prompt: str,
        aspect_ratio: AspectRatio,
        reference_image: GeneratedImage | None,
        character_references: Sequence[GeneratedImage],
        style_references: Sequence[GeneratedImage],
    ) -> GeneratedImage:
        started = time.monotonic()
        output = await create_interaction(
            self._client,
            usage_kind=CostKind.image,
            timeout_seconds=self._timeout_seconds,
            model=self._model,
            input=build_image_input(
                prompt, reference_image, character_references, style_references
            ),
            response_format={
                "type": "image",
                "aspect_ratio": aspect_ratio,
                "image_size": self._image_size,
            },
        )
        image = _decode_output_image(output)
        logger.info(
            "Gemini image call finished: model=%s prompt_chars=%d has_reference=%s "
            "character_references=%d style_references=%d bytes=%d elapsed_ms=%d",
            self._model,
            len(prompt),
            reference_image is not None,
            len(character_references),
            len(style_references),
            len(image.data),
            (time.monotonic() - started) * 1000,
        )
        return image


def _decode_output_image(output: InteractionOutput) -> GeneratedImage:
    if not output.image_base64:
        # Usually a safety block: the model answered with text only.
        raise ProviderPermanentError(
            "Gemini returned no image.", {"provider": "gemini", "status": output.status}
        )
    try:
        data = base64.b64decode(output.image_base64, validate=True)
    except binascii.Error as error:
        raise ProviderPermanentError(
            "Gemini returned invalid image data.", {"provider": "gemini"}
        ) from error
    return GeneratedImage(data=data, mime_type=output.image_mime_type or "image/jpeg")
