"""M40: set an admin's password for the admin panel (bootstrap and recovery; there is no
e-mail service). Only for an existing, active admin. The password is read twice without
echo; nothing secret is printed. Every admin session of that admin ends and any lockout is
cleared; `--reset-totp` also turns the authenticator code off (it is set up again on the
Security page).

    uv run python -m scripts.set_admin_password --email admin@example.com
    uv run python -m scripts.set_admin_password --email admin@example.com --reset-totp
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.enums import UserRole, UserStatus
from app.db.models.user import User
from app.db.session import build_engine, build_sessionmaker
from app.logging_config import configure_logging
from app.security.passwords import password_problem
from app.services import admin_auth_service
from app.services.auth_service import normalize_email


class SetPasswordError(Exception):
    """Why the password was not set (printed as it is: it never holds a secret)."""


async def apply(
    session: AsyncSession, *, email: str, password: str, reset_totp: bool = False
) -> User:
    """Set the password of the active admin with `email`; commits."""
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or user.role is not UserRole.admin or user.status is not UserStatus.active:
        raise SetPasswordError(f"No active admin has the email {normalize_email(email)}.")
    problem = password_problem(password)
    if problem is not None:
        raise SetPasswordError(problem)
    admin_auth_service.set_password(user, password)
    if reset_totp:
        admin_auth_service.clear_totp(user)
    await admin_auth_service.end_admin_sessions(session, user)
    await session.commit()
    return user


def read_password(prompt: Callable[[str], str] = getpass.getpass) -> str:
    first = prompt("New password: ")
    if first != prompt("The same password again: "):
        raise SetPasswordError("The two passwords differ.")
    return first


async def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True, help="The admin's email.")
    parser.add_argument(
        "--reset-totp", action="store_true", help="Also turn the authenticator code off."
    )
    arguments = parser.parse_args(argv)
    configure_logging("WARNING")
    settings = get_settings()
    engine = build_engine(settings.database_url)
    try:
        password = read_password()
        async with build_sessionmaker(engine)() as session:
            user = await apply(
                session, email=arguments.email, password=password, reset_totp=arguments.reset_totp
            )
    except SetPasswordError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    done = "Password set" + (" and authenticator code turned off" if arguments.reset_totp else "")
    print(f"{done} for {user.email}. Their admin sessions ended.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
