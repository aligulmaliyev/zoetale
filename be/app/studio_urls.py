"""M46: where the studio lives. The site's root (`/`) is the public landing; everything after
sign-in is under `STUDIO_PATH`. Every URL the backend builds into the studio (the Google
callback, checkout pages) goes through `studio_url`, so the prefix is written once."""

STUDIO_PATH = "/app"


def studio_url(base_url: str, path: str = "") -> str:
    """`base_url` (PUBLIC_BASE_URL) + `/app` + `path` (empty, or starting with `/`)."""
    if path and not path.startswith("/"):
        raise ValueError("A studio path starts with '/'.")
    return f"{base_url.rstrip('/')}{STUDIO_PATH}{path}"


def safe_next_path(next_path: str | None) -> str | None:
    """A `next` the sign-in may follow: a path on this site (one leading `/`, no `//`, no
    backslash, no control characters, at most 512 characters), or None."""
    if not next_path or len(next_path) > 512 or not next_path.startswith("/"):
        return None
    if next_path.startswith("//") or "\\" in next_path:
        return None
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in next_path):
        return None
    return next_path


def after_sign_in_url(base_url: str, next_path: str | None) -> str:
    """Where a successful sign-in goes: a safe `next`, or the studio's home."""
    safe = safe_next_path(next_path)
    return f"{base_url.rstrip('/')}{safe}" if safe else studio_url(base_url)
