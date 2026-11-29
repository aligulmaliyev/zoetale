"""M42: check that every user's cached credit balances equal their ledger (read-only).

`users.credits_monthly` / `credits_lasting` are caches of `credit_entries`; this lists
any user whose cache differs from the ledger's sums, and finished jobs whose credits were
never settled. Free and read-only: it changes nothing.

    uv run python -m scripts.check_credit_balances
"""

import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy import func, select

from app.config import get_settings
from app.db.enums import CreditBucket, JobStatus
from app.db.models.billing import CreditEntry
from app.db.models.job import Job
from app.db.models.user import User
from app.db.session import build_engine, build_sessionmaker
from app.logging_config import configure_logging


async def main(argv: Sequence[str] | None = None) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = build_engine(settings.database_url)
    sessionmaker = build_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            sums: dict[tuple[object, CreditBucket], int] = {
                (user_id, bucket): int(total)
                for user_id, bucket, total in (
                    await session.execute(
                        select(
                            CreditEntry.user_id, CreditEntry.bucket, func.sum(CreditEntry.delta)
                        ).group_by(CreditEntry.user_id, CreditEntry.bucket)
                    )
                ).all()
            }
            users = (
                await session.execute(
                    select(User.id, User.email, User.credits_monthly, User.credits_lasting)
                )
            ).all()
            unsettled = await session.scalar(
                select(func.count()).where(
                    Job.status.in_((JobStatus.succeeded, JobStatus.failed)),
                    Job.credits_settled_at.is_(None),
                )
            )
        wrong = 0
        for user_id, email, monthly, lasting in users:
            expected = (
                sums.get((user_id, CreditBucket.monthly), 0),
                sums.get((user_id, CreditBucket.lasting), 0),
            )
            if (monthly, lasting) != expected:
                wrong += 1
                print(f"{email or user_id}: cached {(monthly, lasting)}, ledger {expected}")
        print(f"Users: {len(users)}; balances that differ from the ledger: {wrong}")
        print(f"Finished jobs not settled yet (the billing sweeper settles them): {unsettled or 0}")
        return 1 if wrong else 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
