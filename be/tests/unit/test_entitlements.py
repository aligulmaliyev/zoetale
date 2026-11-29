"""M42 A: entitlements resolve in one order: the user's own override, then their plan,
then the Free plan, then the server's defaults; an admin without a plan gets the top
plan without the end card. The render is capped at the plan's resolution."""

import pytest

from app.db.enums import EntitlementKey, UserRole, VideoResolution
from app.db.models.billing import Plan, PlanEntitlement
from app.db.models.user import User
from app.services.entitlements import (
    DefaultLimits,
    EntitlementValueError,
    parse_entitlement,
    resolve,
)
from app.services.render_service import render_resolution

DEFAULTS = DefaultLimits(job_concurrency=2, video_concurrency=2, storage_quota_bytes=10)


def _plan(code: str, **values: object) -> Plan:
    return Plan(
        code=code,
        name={"en": code},
        entitlements=[
            PlanEntitlement(key=EntitlementKey(key), value=value) for key, value in values.items()
        ],
    )


FREE = _plan(
    "free",
    job_concurrency=1,
    storage_quota_bytes=2,
    one_time_credits=250,
    max_render_resolution="720p",
    end_card=True,
)
STARTER = _plan("starter", job_concurrency=2, monthly_credits=1200, max_render_resolution="1080p")


def _user(**changes: object) -> User:
    user = User(email="ada@example.com", role=UserRole.user)
    for name, value in changes.items():
        setattr(user, name, value)
    return user


def test_without_a_plan_the_free_plan_applies() -> None:
    resolved = resolve(_user(), DEFAULTS, plan=None, free=FREE)

    assert resolved.plan_code == "free"
    assert (resolved.job_concurrency, resolved.storage_quota_bytes) == (1, 2)
    assert (resolved.one_time_credits, resolved.max_render_resolution) == (250, "720p")
    assert resolved.end_card is True
    # Free names no video slots: the server's default.
    assert resolved.video_concurrency == 2


def test_the_plan_wins_over_free_and_free_fills_what_the_plan_leaves_out() -> None:
    resolved = resolve(_user(), DEFAULTS, plan=STARTER, free=FREE)

    assert resolved.plan_code == "starter"
    assert (resolved.job_concurrency, resolved.monthly_credits) == (2, 1200)
    assert resolved.max_render_resolution == "1080p"
    assert resolved.storage_quota_bytes == 2  # from Free
    assert resolved.end_card is True  # from Free: Starter does not switch it off here


def test_an_admins_override_wins_over_every_plan() -> None:
    user = _user(job_concurrency=7, video_concurrency=5, storage_quota_bytes=99)

    resolved = resolve(user, DEFAULTS, plan=STARTER, free=FREE)

    assert (resolved.job_concurrency, resolved.video_concurrency) == (7, 5)
    assert resolved.storage_quota_bytes == 99


def test_without_any_catalog_the_server_defaults_apply() -> None:
    resolved = resolve(_user(), DEFAULTS, plan=None, free=None)

    assert resolved.plan_code is None
    assert (resolved.job_concurrency, resolved.storage_quota_bytes) == (2, 10)
    assert resolved.max_render_resolution == "1080p" and resolved.end_card is False


def test_an_admin_on_the_top_plan_gets_no_end_card() -> None:
    pro = _plan("pro", end_card=True, priority=1)

    resolved = resolve(
        _user(role=UserRole.admin), DEFAULTS, plan=pro, free=FREE, is_admin_plan=True
    )

    assert resolved.plan_code == "pro" and resolved.priority == 1 and resolved.end_card is False


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (EntitlementKey.job_concurrency, -1),
        (EntitlementKey.job_concurrency, True),
        (EntitlementKey.job_concurrency, "2"),
        (EntitlementKey.max_render_resolution, "4k"),
        (EntitlementKey.end_card, "yes"),
    ],
)
def test_a_wrong_value_is_refused(key: EntitlementKey, value: object) -> None:
    with pytest.raises(EntitlementValueError):
        parse_entitlement(key, value)


def test_the_render_is_capped_at_the_plans_resolution() -> None:
    assert render_resolution(VideoResolution.p1080, "720p") is VideoResolution.p720
    assert render_resolution(VideoResolution.p1080, "1080p") is VideoResolution.p1080
    assert render_resolution(VideoResolution.p720, "1080p") is VideoResolution.p720
    # Renders queued before M42 carry no cap.
    assert render_resolution(VideoResolution.p1080, None) is VideoResolution.p1080
