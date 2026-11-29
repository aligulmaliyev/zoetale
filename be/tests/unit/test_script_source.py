"""The user's own words for a script: splitting a script, reading a web page safely."""

import httpx
import pytest

from app.errors import ProviderPermanentError
from app.providers.web_page import HttpUrlFetcher, html_to_text, is_public_address
from app.services.script_source import ScriptSource, split_script


def test_paragraphs_become_scenes_word_for_word() -> None:
    text = "First  part,\nstill first.\n\nSecond part.\n\n\nThird part!"

    assert split_script(text) == ["First part, still first.", "Second part.", "Third part!"]


def test_sentences_are_grouped_into_scenes_without_splitting_one() -> None:
    sentence = "Rivers carry tiny grains of salt from the rocks down to the sea."
    scenes = split_script(" ".join([sentence] * 9))

    assert 3 <= len(scenes) <= 9
    assert all(scene.endswith(".") for scene in scenes)
    assert " ".join(scenes) == " ".join([sentence] * 9)


def test_a_long_script_still_fits_twenty_scenes() -> None:
    scenes = split_script(" ".join(f"Sentence number {n} is here." for n in range(200)))

    assert len(scenes) <= 20


def test_a_script_too_short_for_three_scenes_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        split_script("Only one sentence. And two.")


def test_the_source_travels_in_the_job_payload() -> None:
    source = ScriptSource(text="Hello.", keep_wording=True)

    assert ScriptSource.from_payload(source.payload()) == source
    assert ScriptSource.from_payload(None) == ScriptSource()


@pytest.mark.parametrize(
    ("address", "is_public"),
    [
        ("93.184.216.34", True),
        ("2606:2800:220:1:248:1893:25c8:1946", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("::1", False),
        ("fe80::1", False),
        ("::ffff:127.0.0.1", False),
        ("224.0.0.1", False),
        ("not an address", False),
    ],
)
def test_only_global_addresses_are_public(address: str, is_public: bool) -> None:
    assert is_public_address(address) is is_public


def test_page_text_keeps_paragraphs_and_drops_scripts_and_navigation() -> None:
    html = (
        "<html><head><title>T</title><style>p{}</style></head><body><nav>Menu</nav>"
        "<h1>Salty sea</h1><p>Rivers carry&nbsp;salt.</p><script>evil()</script>"
        "<p>The sea keeps it.</p><footer>Copyright</footer></body></html>"
    )

    assert html_to_text(html) == "Salty sea\n\nRivers carry salt.\n\nThe sea keeps it."


def _fetcher(handler: httpx.MockTransport, addresses: dict[str, list[str]]) -> HttpUrlFetcher:
    async def resolve(host: str, port: int) -> list[str]:
        return addresses[host]

    return HttpUrlFetcher(resolver=resolve, transport=handler)


async def test_a_public_page_is_read_from_the_checked_address() -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, headers={"content-type": "text/html; charset=utf-8"}, text="<p>Hello sea.</p>"
        )

    fetcher = _fetcher(httpx.MockTransport(handle), {"news.example": ["93.184.216.34"]})

    assert await fetcher.fetch_text("https://news.example/story?id=1") == "Hello sea."
    (request,) = requests
    assert request.url.host == "93.184.216.34"
    assert request.url.path == "/story" and request.url.query == b"id=1"
    assert request.headers["host"] == "news.example"
    assert request.extensions["sni_hostname"] == "news.example"


async def test_a_private_address_is_refused_before_any_request() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise AssertionError("No request may be sent")

    fetcher = _fetcher(
        httpx.MockTransport(handle),
        {"intranet.example": ["10.0.0.7"], "mixed": ["93.184.216.34", "127.0.0.1"]},
    )

    with pytest.raises(ProviderPermanentError, match="not a public website"):
        await fetcher.fetch_text("http://intranet.example/")
    with pytest.raises(ProviderPermanentError, match="not a public website"):
        await fetcher.fetch_text("http://mixed/")


async def test_a_redirect_to_a_private_address_is_refused() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://metadata.internal/latest"})

    fetcher = _fetcher(
        httpx.MockTransport(handle),
        {"short.example": ["93.184.216.34"], "metadata.internal": ["169.254.169.254"]},
    )

    with pytest.raises(ProviderPermanentError, match="not a public website"):
        await fetcher.fetch_text("http://short.example/x")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://files.example/a", "http:// or https://"),
        ("http://user:secret@site.example/", "user name or password"),  # trufflehog:ignore
        ("http://site.example:8080/", "standard ports"),
    ],
)
async def test_unsupported_addresses_are_refused(url: str, message: str) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise AssertionError("No request may be sent")

    fetcher = _fetcher(httpx.MockTransport(handle), {"site.example": ["93.184.216.34"]})

    with pytest.raises(ProviderPermanentError, match=message):
        await fetcher.fetch_text(url)


async def test_only_html_and_plain_text_are_read() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")

    fetcher = _fetcher(httpx.MockTransport(handle), {"docs.example": ["93.184.216.34"]})

    with pytest.raises(ProviderPermanentError, match="HTML"):
        await fetcher.fetch_text("https://docs.example/file.pdf")
