"""M49 (G): the isolation suite's attacks again, with every file in a (fake) R2 bucket, where
a media route answers a short-lived presigned redirect instead of the bytes.

The owner's reads succeed (a file route with a 302 into the owner's own objects), and
another user's ids are 404 everywhere, before any URL is signed: no answer to them carries
a signature or names an object."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
import pytest

from app.storage.r2 import R2MediaStorage
from tests.fakes.s3_http import RunningBucket, fake_s3_server, r2_media_storage
from tests.integration.test_isolation import (
    MIN_ATTACKS,
    REDIRECT_READS,
    Setup,
    _calls,
    _send,
    setup,  # noqa: F401 - the fixture, built on this module's `storage`
)


@pytest.fixture
def bucket() -> Iterator[RunningBucket]:
    with fake_s3_server() as running:
        yield running


@pytest.fixture
async def storage(bucket: RunningBucket, tmp_path: Path) -> AsyncIterator[R2MediaStorage]:
    async with httpx.AsyncClient() as client:
        yield r2_media_storage(bucket, tmp_path / "storage", http_client=client)


async def test_the_owner_is_redirected_to_their_own_files(
    setup: Setup,  # noqa: F811 - the imported fixture
    bucket: RunningBucket,
) -> None:
    redirects = 0
    for call in _calls(setup.a):
        if call.method != "GET":
            continue
        response = await _send(setup.alice, call)
        if call.route in REDIRECT_READS:
            # M52: the payment provider's invoice, not one of our files.
            assert response.status_code == 303, (call.url, response.status_code)
            continue
        assert response.status_code in (200, 206, 302), (call.url, response.status_code)
        if response.status_code != 302:
            continue
        redirects += 1
        location = response.headers["location"]
        assert "X-Amz-Signature=" in location
        assert response.headers["cache-control"].startswith("private, max-age=")
        key = unquote(urlsplit(location).path).removeprefix(f"/{bucket.bucket.name}/")
        assert key in bucket.bucket.objects, (call.url, key)
        # Never one of the other user's objects.
        assert str(setup.b.owner_id) not in key
    assert redirects >= 18  # every media route of every asset type (18 when written)


async def test_another_users_ids_are_not_found_and_never_signed(
    setup: Setup,  # noqa: F811 - the imported fixture
) -> None:
    calls = _calls(setup.a)
    assert len(calls) >= MIN_ATTACKS
    failures = []
    for call in calls:
        response = await _send(setup.bob, call)
        if (
            response.status_code != 404
            or "X-Amz-" in response.text
            or "location" in response.headers
        ):
            failures.append((call.method, call.url, response.status_code))
    assert failures == []
