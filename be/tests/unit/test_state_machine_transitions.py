from collections.abc import Sequence
from enum import StrEnum
from itertools import product

import pytest

from app.db.enums import ContentStatus, JobStatus
from app.errors import InvalidTransitionError
from app.services.state_machine import check_content_transition, check_job_transition

CS = ContentStatus
ALLOWED_CONTENT_TRANSITIONS = {
    (CS.draft, CS.generating),
    (CS.generating, CS.pending_approval),
    (CS.generating, CS.failed),
    (CS.failed, CS.generating),
    (CS.pending_approval, CS.approved),
    (CS.pending_approval, CS.generating),
    (CS.pending_approval, CS.draft),
    (CS.approved, CS.draft),
    (CS.approved, CS.generating),
}
SCRIPT_ONLY_TRANSITION = (CS.approved, CS.pending_approval)
RESTORE_ONLY_TRANSITION = (CS.draft, CS.pending_approval)
ALL_CONTENT_PAIRS = list(product(ContentStatus, ContentStatus))

ALLOWED_JOB_TRANSITIONS = {
    (JobStatus.queued, JobStatus.running),
    # M36: a queued job is cancelled.
    (JobStatus.queued, JobStatus.failed),
    (JobStatus.running, JobStatus.succeeded),
    (JobStatus.running, JobStatus.failed),
    (JobStatus.running, JobStatus.queued),
}
ALL_JOB_PAIRS = list(product(JobStatus, JobStatus))


def _ids(pairs: Sequence[tuple[StrEnum, StrEnum]]) -> list[str]:
    return [f"{current}->{target}" for current, target in pairs]


def test_every_content_pair_is_covered() -> None:
    assert len(ALL_CONTENT_PAIRS) == 25
    assert len(ALLOWED_CONTENT_TRANSITIONS) == 9


@pytest.mark.parametrize(("current", "target"), ALL_CONTENT_PAIRS, ids=_ids(ALL_CONTENT_PAIRS))
def test_asset_content_transition(current: ContentStatus, target: ContentStatus) -> None:
    if (current, target) in ALLOWED_CONTENT_TRANSITIONS:
        check_content_transition(current, target)
    else:
        with pytest.raises(InvalidTransitionError) as error:
            check_content_transition(current, target)
        assert error.value.details == {"from": current.value, "to": target.value}


@pytest.mark.parametrize(("current", "target"), ALL_CONTENT_PAIRS, ids=_ids(ALL_CONTENT_PAIRS))
def test_scene_script_transition(current: ContentStatus, target: ContentStatus) -> None:
    allowed = ALLOWED_CONTENT_TRANSITIONS | {SCRIPT_ONLY_TRANSITION}
    if (current, target) in allowed:
        check_content_transition(current, target, is_scene_script=True)
    else:
        with pytest.raises(InvalidTransitionError):
            check_content_transition(current, target, is_scene_script=True)


def test_approved_to_pending_approval_is_script_only() -> None:
    with pytest.raises(InvalidTransitionError):
        check_content_transition(CS.approved, CS.pending_approval)
    check_content_transition(CS.approved, CS.pending_approval, is_scene_script=True)


@pytest.mark.parametrize(("current", "target"), ALL_CONTENT_PAIRS, ids=_ids(ALL_CONTENT_PAIRS))
def test_restore_transition(current: ContentStatus, target: ContentStatus) -> None:
    allowed = ALLOWED_CONTENT_TRANSITIONS | {RESTORE_ONLY_TRANSITION}
    if (current, target) in allowed:
        check_content_transition(current, target, is_restore=True)
    else:
        with pytest.raises(InvalidTransitionError):
            check_content_transition(current, target, is_restore=True)


def test_draft_to_pending_approval_is_restore_only() -> None:
    with pytest.raises(InvalidTransitionError):
        check_content_transition(CS.draft, CS.pending_approval)
    with pytest.raises(InvalidTransitionError):
        check_content_transition(CS.draft, CS.pending_approval, is_scene_script=True)
    check_content_transition(CS.draft, CS.pending_approval, is_restore=True)


@pytest.mark.parametrize(("current", "target"), ALL_JOB_PAIRS, ids=_ids(ALL_JOB_PAIRS))
def test_job_transition(current: JobStatus, target: JobStatus) -> None:
    if (current, target) in ALLOWED_JOB_TRANSITIONS:
        check_job_transition(current, target)
    else:
        with pytest.raises(InvalidTransitionError):
            check_job_transition(current, target)
