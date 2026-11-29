"""M43: promo codes (`plans/milestones/M43/M43-decisions.md` A6).

A coupon lowers the first payment of a checkout. With the fake provider the discount is
computed here and stored on the checkout session; with Paddle the coupon names a Paddle
discount, which Paddle.js applies in its overlay. `uses` grows by one when a checkout with
the coupon completes (in the webhook's transaction).
"""

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import BillingInterval, BillingProviderName
from app.db.models.billing import Coupon, CreditPack, Plan, PlanPrice
from app.errors import CouponInvalidError

CODE_PATTERN = re.compile(r"^[A-Z0-9-]{3,32}$")
INVALID_MESSAGE = "This code is not valid for this purchase."


def normalize_code(code: str) -> str:
    return code.strip().upper()


def discounted(amount_usd: Decimal, coupon: Coupon) -> Decimal:
    """Pure: the amount after the coupon, never below $0, in cents."""
    if coupon.percent_off is not None:
        off = (amount_usd * coupon.percent_off / 100).quantize(Decimal("0.01"))
    else:
        off = coupon.amount_off_usd or Decimal(0)
    return max(Decimal(0), amount_usd - off).quantize(Decimal("0.01"))


def problem(
    coupon: Coupon | None,
    *,
    plan_code: str | None,
    is_pack: bool,
    provider: BillingProviderName,
    now: datetime,
    interval: BillingInterval | None = None,
) -> str | None:
    """Pure: why the coupon cannot be used for this item now, or None."""
    if coupon is None:
        return "unknown"
    if not coupon.is_active:
        return "inactive"
    if coupon.expires_at is not None and coupon.expires_at <= now:
        return "expired"
    if coupon.max_uses is not None and coupon.uses >= coupon.max_uses:
        return "used_up"
    if is_pack and not coupon.applies_to_packs:
        return "not_for_item"
    if not is_pack and coupon.plan_codes and plan_code not in coupon.plan_codes:
        return "not_for_item"
    # M52: a coupon for monthly prices only (its Paddle discount names only those).
    if (
        not is_pack
        and coupon.intervals
        and (interval is None or interval.value not in coupon.intervals)
    ):
        return "not_for_item"
    if provider is BillingProviderName.paddle and not coupon.provider_discount_ids.get("paddle"):
        return "not_set_up"
    return None


async def usable_coupon(
    session: AsyncSession,
    code: str,
    item: PlanPrice | CreditPack,
    *,
    plan: Plan | None,
    provider: BillingProviderName,
) -> Coupon:
    """The coupon for `code`, or 422 `coupon_invalid` with the reason."""
    coupon = await session.scalar(select(Coupon).where(Coupon.code == normalize_code(code)))
    reason = problem(
        coupon,
        plan_code=plan.code if plan is not None else None,
        is_pack=isinstance(item, CreditPack),
        provider=provider,
        now=datetime.now(UTC),
        interval=item.interval if isinstance(item, PlanPrice) else None,
    )
    if reason is not None or coupon is None:
        raise CouponInvalidError(INVALID_MESSAGE, {"reason": reason or "unknown"})
    return coupon


async def count_use(session: AsyncSession, coupon_id: uuid.UUID) -> None:
    await session.execute(update(Coupon).where(Coupon.id == coupon_id).values(uses=Coupon.uses + 1))
