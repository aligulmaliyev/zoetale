"""The image check's issue codes (what the model may answer) and the API's (what a stored
review is read back as) are one list: a code the check stores but the API does not know
would fail every response that carries it (M36: `missing_prop`)."""

from typing import get_args

from app.providers.base import ImageIssueCode as CheckedCode
from app.schemas.asset import ImageIssueCode as ReadCode


def test_every_checked_code_can_be_read_back() -> None:
    assert set(get_args(CheckedCode)) == set(get_args(ReadCode))
