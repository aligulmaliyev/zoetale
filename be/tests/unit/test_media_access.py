"""M49: stored media is read through the storage (`media_input`), not fetched or resolved
by hand. A `fetch_to_tmp` call outside `FETCH_TO_TMP_ALLOWED`, or `.resolve(` on storage
outside `RESOLVE_ALLOWED`, fails here (and every allowed use has its reason)."""

import re
from pathlib import Path

from app.storage.media_access import FETCH_TO_TMP_ALLOWED, RESOLVE_ALLOWED

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_FETCH = re.compile(r"\.fetch_to_tmp\(")
_RESOLVE = re.compile(r"\bstorage\.resolve\(")


def _sources() -> dict[str, str]:
    return {
        str(path.relative_to(BACKEND_ROOT)): path.read_text(encoding="utf-8")
        for folder in ("app", "scripts")
        for path in (BACKEND_ROOT / folder).rglob("*.py")
    }


def test_fetch_to_tmp_only_where_allowed() -> None:
    callers = {name for name, text in _sources().items() if _FETCH.search(text)}
    callers -= {"app/storage/local.py", "app/storage/r2.py"}
    assert callers == set(FETCH_TO_TMP_ALLOWED)
    assert all(reason.strip() for reason in FETCH_TO_TMP_ALLOWED.values())


def test_stored_paths_are_never_resolved_by_hand() -> None:
    callers = {name for name, text in _sources().items() if _RESOLVE.search(text)}
    assert callers <= RESOLVE_ALLOWED
