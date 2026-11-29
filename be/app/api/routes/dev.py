"""M41: a route that fails on purpose (development only: the app registers it only with
`APP_ENV=development`, so it does not exist in production). It lets the apps' error states
be seen and photographed without breaking anything."""

from fastapi import APIRouter

from app.errors import InvalidInputError, RateLimitedError, ServiceUnavailableError

router = APIRouter(prefix="/dev", tags=["dev"])

DEV_RETRY_AFTER_SECONDS = 8


class DeliberateError(RuntimeError):
    """Raised by `/dev/raise?status=500`: an unexpected error, as the server sees one."""


@router.get("/raise")
async def raise_error(status: int = 500) -> None:
    if status not in (500, 503, 429):
        raise InvalidInputError("status must be 500, 503, or 429.")
    if status == 503:
        raise ServiceUnavailableError(
            "Zoetale is busy or restarting. Try again in a moment.",
            retry_after_seconds=DEV_RETRY_AFTER_SECONDS,
        )
    if status == 429:
        raise RateLimitedError(
            "Too many requests. Try again later.", retry_after_seconds=DEV_RETRY_AFTER_SECONDS
        )
    raise DeliberateError("A deliberate error from /dev/raise (development only).")
