"""Release 1.9: what the image check is told about a scene's background crowd and kit text."""

from app.providers.base import GeneratedImage, ImageReviewScene
from app.providers.gemini_text import (
    BACKGROUND_CROWD_REVIEW_NOTE,
    KIT_TEXT_REVIEW_NOTE,
    build_image_review_request,
)

IMAGE = GeneratedImage(data=b"image", mime_type="image/png")


def _text(scene: ImageReviewScene) -> str:
    return str(build_image_review_request(scene)[0]["text"])


def test_the_check_is_told_when_a_crowd_and_kit_text_are_allowed() -> None:
    text = _text(
        ImageReviewScene(
            image=IMAGE,
            scene_description="A stadium",
            style_prompt="",
            has_background_crowd=True,
            allow_kit_text=True,
        )
    )
    assert BACKGROUND_CROWD_REVIEW_NOTE in text
    assert KIT_TEXT_REVIEW_NOTE in text


def test_without_them_the_check_is_unchanged() -> None:
    text = _text(ImageReviewScene(image=IMAGE, scene_description="A room", style_prompt=""))
    assert BACKGROUND_CROWD_REVIEW_NOTE not in text
    assert KIT_TEXT_REVIEW_NOTE not in text
