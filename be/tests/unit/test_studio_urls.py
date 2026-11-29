import pytest

from app.providers.billing import checkout_page_url
from app.studio_urls import after_sign_in_url, safe_next_path, studio_url


def test_studio_urls_live_under_app() -> None:
    assert studio_url("https://example.com") == "https://example.com/app"
    assert studio_url("https://example.com/", "/billing") == "https://example.com/app/billing"
    with pytest.raises(ValueError):
        studio_url("https://example.com", "billing")


@pytest.mark.parametrize(
    ("next_path", "expected"),
    [
        ("/app/series/1/episodes", "/app/series/1/episodes"),
        ("/pricing?lang=az", "/pricing?lang=az"),
        (None, None),
        ("", None),
        ("app", None),
        ("//evil.example", None),
        ("/\\evil.example", None),
        ("https://evil.example/app", None),
        ("/app\r\nSet-Cookie: x=1", None),
        ("/" + "a" * 512, None),
    ],
)
def test_safe_next_path(next_path: str | None, expected: str | None) -> None:
    assert safe_next_path(next_path) == expected


def test_after_sign_in_defaults_to_the_studio() -> None:
    assert after_sign_in_url("https://example.com", None) == "https://example.com/app"
    assert after_sign_in_url("https://example.com", "//evil") == "https://example.com/app"
    assert (
        after_sign_in_url("https://example.com", "/app/projects/p")
        == "https://example.com/app/projects/p"
    )


def test_checkout_pages_are_in_the_studio() -> None:
    assert (
        checkout_page_url("https://example.com", "abc")
        == "https://example.com/app/billing/checkout/abc"
    )
