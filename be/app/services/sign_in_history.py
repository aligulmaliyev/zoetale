"""M43: who signed in, when, how, and from which country (the proxy's `CF-IPCountry`
header). No IP address is stored. The request's country is put in a context variable by
the request id middleware, so every sign-in path (Google, development, the admin panel's
password and code) records it without passing it along."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_COUNTRY = re.compile(r"^[A-Z]{2}$")
# Cloudflare's "unknown" and "Tor" values.
_NOT_COUNTRIES = frozenset({"XX", "T1"})
_country: ContextVar[str | None] = ContextVar("request_country", default=None)


def country_from(value: str | None) -> str | None:
    """A two-letter country code, or None for anything else."""
    candidate = (value or "").strip().upper()
    if not _COUNTRY.match(candidate) or candidate in _NOT_COUNTRIES:
        return None
    return candidate


@contextmanager
def request_country(value: str | None) -> Iterator[None]:
    token = _country.set(country_from(value))
    try:
        yield
    finally:
        _country.reset(token)


def current_country() -> str | None:
    return _country.get()
