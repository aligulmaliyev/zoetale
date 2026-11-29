"""M52 B1: create the catalog's products and prices in Paddle and record their price ids.

Every plan with a price (drafts too; archived plans left out) is one Paddle product with one
recurring price per active interval; every credit pack (on sale or not) is one product with
one one-time price. `custom_data` holds our ids and codes. Nothing is duplicated: a price is
found by the id already recorded on our row, then by our id in its `custom_data`, then by
its product (our plan or pack, by id or code), interval, amount, and currency.

Dry run by default: it reads Paddle and changes nothing anywhere. `--apply` creates what is
missing in Paddle and writes each `pri_…` id into `provider_price_ids["paddle"]` of our row
(`plan_prices`, `credit_packs`). It prints names, amounts, and ids only, never the key. With
`PADDLE_ENVIRONMENT=production` it also needs `--live`.

    uv run python -m scripts.paddle_sync_catalog                  # dry run
    uv run python -m scripts.paddle_sync_catalog --apply
    uv run python -m scripts.paddle_sync_catalog --live           # live: dry run
    uv run python -m scripts.paddle_sync_catalog --live --apply   # live: write
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.enums import BillingInterval
from app.db.models.billing import CreditPack, Plan, PlanPrice
from app.db.session import build_engine, build_sessionmaker
from app.logging_config import configure_logging
from app.providers.paddle_billing import PaddleBillingProvider, PaddleError

PROVIDER_KEY = "paddle"
DEFAULT_TAX_CATEGORY = "saas"

type ItemKind = Literal["plan", "pack"]


@dataclass(frozen=True)
class CatalogItem:
    """One price of our catalog: a plan's monthly or yearly price, or a pack."""

    kind: ItemKind
    row_id: uuid.UUID
    owner_id: uuid.UUID
    owner_code: str
    owner_name: str
    description: str | None
    interval: BillingInterval | None
    amount_cents: int
    currency: str
    recorded_id: str | None

    @property
    def label(self) -> str:
        cycle = self.interval.value if self.interval is not None else "one-time"
        return f"{cycle} {format_amount(self.amount_cents, self.currency)}"


@dataclass
class PriceStep:
    item: CatalogItem
    # recorded: our row has it; found: Paddle has it, our row does not; create; mismatch.
    action: Literal["recorded", "found", "create", "mismatch"]
    price_id: str | None = None
    reason: str = ""


@dataclass
class ProductStep:
    kind: ItemKind
    owner_id: uuid.UUID
    owner_code: str
    owner_name: str
    description: str | None
    product_id: str | None
    prices: list[PriceStep] = field(default_factory=list)


def format_amount(cents: int, currency: str) -> str:
    value = Decimal(cents) / 100
    return f"${value:,.2f}" if currency == "USD" else f"{value:,.2f} {currency}"


def cents(amount: Decimal) -> int:
    return int((amount * 100).quantize(Decimal(1)))


def _custom(entity: dict[str, Any]) -> dict[str, Any]:
    return dict(entity.get("custom_data") or {})


def _price_cycle(price: dict[str, Any]) -> str | None:
    cycle = price.get("billing_cycle") or None
    if cycle is None:
        return None
    if int(cycle.get("frequency") or 0) != 1:
        return f"{cycle.get('frequency')}x{cycle.get('interval')}"
    return str(cycle.get("interval"))


def _price_matches(price: dict[str, Any], item: CatalogItem) -> bool:
    unit = price.get("unit_price") or {}
    return (
        str(unit.get("amount")) == str(item.amount_cents)
        and str(unit.get("currency_code")) == item.currency
        and _price_cycle(price) == (item.interval.value if item.interval is not None else None)
    )


def _find_product(products: Sequence[dict[str, Any]], item: CatalogItem) -> dict[str, Any] | None:
    ours = [p for p in products if _custom(p).get("zoetale_kind") == item.kind]
    for product in ours:
        if _custom(product).get("zoetale_id") == str(item.owner_id):
            return product
    for product in ours:
        if _custom(product).get("zoetale_code") == item.owner_code:
            return product
    return None


def plan_sync(
    items: Sequence[CatalogItem], products: Sequence[dict[str, Any]]
) -> list[ProductStep]:
    """Pure: what to do for every catalog item, given Paddle's active products (each with
    its `prices`)."""
    all_prices = {
        str(price["id"]): price for product in products for price in product.get("prices") or []
    }
    steps: dict[tuple[ItemKind, uuid.UUID], ProductStep] = {}
    for item in items:
        product = _find_product(products, item)
        step = steps.setdefault(
            (item.kind, item.owner_id),
            ProductStep(
                kind=item.kind,
                owner_id=item.owner_id,
                owner_code=item.owner_code,
                owner_name=item.owner_name,
                description=item.description,
                product_id=str(product["id"]) if product is not None else None,
            ),
        )
        if item.recorded_id is not None:
            recorded = all_prices.get(item.recorded_id)
            if recorded is None:
                reason = "the recorded id is not an active product's price in this Paddle account"
                step.prices.append(PriceStep(item, "mismatch", item.recorded_id, reason))
            elif recorded.get("status") != "active":
                step.prices.append(PriceStep(item, "mismatch", item.recorded_id, "archived"))
            elif not _price_matches(recorded, item):
                reason = "Paddle's amount, currency, or interval differs"
                step.prices.append(PriceStep(item, "mismatch", item.recorded_id, reason))
            else:
                step.prices.append(PriceStep(item, "recorded", item.recorded_id))
            continue
        active = [
            price
            for price in (product.get("prices") or [] if product is not None else [])
            if price.get("status") == "active"
        ]
        by_id = [p for p in active if _custom(p).get("zoetale_id") == str(item.row_id)]
        by_terms = [p for p in active if _price_matches(p, item)]
        found = (by_id or by_terms or [None])[0]
        if found is not None and not _price_matches(found, item):
            reason = "Paddle's price with our id has another amount, currency, or interval"
            step.prices.append(PriceStep(item, "mismatch", str(found["id"]), reason))
        elif found is not None:
            step.prices.append(PriceStep(item, "found", str(found["id"])))
        else:
            step.prices.append(PriceStep(item, "create"))
    return list(steps.values())


async def load_catalog(session: AsyncSession) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    plans = await session.scalars(
        select(Plan).where(Plan.archived_at.is_(None)).order_by(Plan.sort)
    )
    for plan in plans:
        for price in plan.prices:
            if not price.is_active or price.amount_usd <= 0:
                continue
            items.append(
                CatalogItem(
                    kind="plan",
                    row_id=price.id,
                    owner_id=plan.id,
                    owner_code=plan.code,
                    owner_name=plan.name.get("en") or plan.code,
                    description=(plan.description or {}).get("en") or None,
                    interval=price.interval,
                    amount_cents=cents(price.amount_usd),
                    currency=price.currency,
                    recorded_id=price.provider_price_ids.get(PROVIDER_KEY) or None,
                )
            )
    for pack in await session.scalars(select(CreditPack).order_by(CreditPack.sort)):
        if pack.amount_usd <= 0:
            continue
        items.append(
            CatalogItem(
                kind="pack",
                row_id=pack.id,
                owner_id=pack.id,
                owner_code=pack.code,
                owner_name=pack.name.get("en") or pack.code,
                description=None,
                interval=None,
                amount_cents=cents(pack.amount_usd),
                currency="USD",
                recorded_id=pack.provider_price_ids.get(PROVIDER_KEY) or None,
            )
        )
    return items


async def list_all(
    paddle: PaddleBillingProvider, path: str, params: dict[str, str]
) -> list[dict[str, Any]]:
    """Every page of a Paddle list (`meta.pagination.next` until `has_more` is false)."""
    answer = await paddle.request("GET", path, params=params)
    entities: list[dict[str, Any]] = []
    while True:
        entities.extend(answer.get("data") or [])
        pagination = (answer.get("meta") or {}).get("pagination") or {}
        if not pagination.get("has_more") or not pagination.get("next"):
            return entities
        answer = await paddle.request("GET", str(pagination["next"]))


def product_body(step: ProductStep, tax_category: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": f"Zoetale {step.owner_name}",
        "tax_category": tax_category,
        "custom_data": {
            "zoetale_kind": step.kind,
            "zoetale_code": step.owner_code,
            "zoetale_id": str(step.owner_id),
        },
    }
    if step.description:
        body["description"] = step.description
    return body


def price_body(product_id: str, item: CatalogItem) -> dict[str, Any]:
    cycle = item.interval.value if item.interval is not None else "one-time"
    body: dict[str, Any] = {
        "product_id": product_id,
        "description": f"Zoetale {item.kind} {item.owner_code} {cycle} ({item.row_id})",
        "name": {"month": "Monthly", "year": "Yearly"}.get(cycle, "One-time purchase"),
        "unit_price": {"amount": str(item.amount_cents), "currency_code": item.currency},
        "quantity": {"minimum": 1, "maximum": 1},
        "custom_data": {
            "zoetale_kind": "plan_price" if item.kind == "plan" else "pack",
            "zoetale_code": item.owner_code,
            "zoetale_id": str(item.row_id),
        },
    }
    if item.interval is not None:
        body["billing_cycle"] = {"interval": item.interval.value, "frequency": 1}
    return body


async def record(session: AsyncSession, item: CatalogItem, price_id: str) -> None:
    row: PlanPrice | CreditPack | None = (
        await session.get(PlanPrice, item.row_id)
        if item.kind == "plan"
        else await session.get(CreditPack, item.row_id)
    )
    if row is None:
        return
    row.provider_price_ids = {**row.provider_price_ids, PROVIDER_KEY: price_id}


def _say(step: PriceStep, *, apply: bool) -> str:
    label = f"  {step.item.label}"
    if step.action == "recorded":
        return f"{label}: {step.price_id} (recorded)"
    if step.action == "found":
        verb = "recorded now" if apply else "would be recorded"
        return f"{label}: {step.price_id} (in Paddle, {verb})"
    if step.action == "create":
        return f"{label}: {step.price_id} (created)" if step.price_id else f"{label}: would create"
    return f"{label}: {step.price_id} MISMATCH, left as it is ({step.reason})"


async def run(
    session: AsyncSession, paddle: PaddleBillingProvider, *, apply: bool, tax_category: str
) -> int:
    items = await load_catalog(session)
    products = await list_all(
        paddle, "/products", {"status": "active", "include": "prices", "per_page": "200"}
    )
    steps = plan_sync(items, products)
    created = recorded = mismatched = 0
    for step in steps:
        name = f"{'Plan' if step.kind == 'plan' else 'Pack'} {step.owner_code} ({step.owner_name})"
        if step.product_id is None and apply:
            answer = await paddle.request("POST", "/products", product_body(step, tax_category))
            step.product_id = str(answer["data"]["id"])
            created += 1
            print(f"{name}: product {step.product_id} (created)")
        elif step.product_id is None:
            print(f"{name}: product would be created")
        else:
            print(f"{name}: product {step.product_id}")
        for price in step.prices:
            if price.action == "create" and apply and step.product_id is not None:
                answer = await paddle.request(
                    "POST", "/prices", price_body(step.product_id, price.item)
                )
                price.price_id = str(answer["data"]["id"])
                created += 1
            if price.action in ("found", "create") and apply and price.price_id is not None:
                await record(session, price.item, price.price_id)
                recorded += 1
            mismatched += price.action == "mismatch"
            print(_say(price, apply=apply))
    if apply:
        await session.commit()
        print(f"Created in Paddle: {created}; ids written: {recorded}; mismatched: {mismatched}.")
    else:
        to_create = sum(s.product_id is None for s in steps) + sum(
            p.action == "create" for s in steps for p in s.prices
        )
        to_record = sum(p.action in ("found", "create") for s in steps for p in s.prices)
        print(
            f"Dry run, nothing changed: {to_create} to create in Paddle, {to_record} ids to "
            f"write, {mismatched} mismatched. Run again with --apply to write."
        )
    return 1 if mismatched else 0


async def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="create in Paddle and write ids")
    parser.add_argument("--live", action="store_true", help="confirm PADDLE_ENVIRONMENT=production")
    parser.add_argument(
        "--tax-category",
        default=DEFAULT_TAX_CATEGORY,
        help=f"Paddle tax category of new products (default {DEFAULT_TAX_CATEGORY})",
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    api_key = settings.paddle_api_key.get_secret_value()
    if not api_key:
        print("PADDLE_API_KEY is not set.", file=sys.stderr)
        return 2
    if settings.paddle_environment == "production" and not args.live:
        print("PADDLE_ENVIRONMENT is production: add --live to confirm.", file=sys.stderr)
        return 2
    if settings.paddle_environment != "production" and args.live:
        print("--live given, but PADDLE_ENVIRONMENT is not production.", file=sys.stderr)
        return 2
    paddle = PaddleBillingProvider(
        api_key=api_key,
        webhook_secret="",
        client_token="",
        environment=settings.paddle_environment,
        timeout_seconds=settings.paddle_timeout_seconds,
    )
    where = "LIVE" if settings.paddle_environment == "production" else "sandbox"
    print(f"Paddle {where}; {'writing' if args.apply else 'dry run'}.")
    engine = build_engine(settings.database_url)
    try:
        async with build_sessionmaker(engine)() as session:
            return await run(session, paddle, apply=args.apply, tax_category=args.tax_category)
    except PaddleError as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
