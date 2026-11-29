"""Accounts: every root row has an owner; existing data goes to the first admin

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-01 13:00:00.000000

The first admin is created with a fixed id and no Google identity (the first sign-in with
INITIAL_ADMIN_EMAIL claims it), so the migration gives the same result everywhere. When there
is existing data, INITIAL_ADMIN_EMAIL must be set (read only to refuse): otherwise that data
would belong to an admin nobody can claim, so the migration stops before changing anything
(`missing_admin_problem`, pure, tested). Series, projects, jobs, generation costs, designed
voices, and voice replacements get `owner_id`; every existing row belongs to the first admin,
so no row is ever left without an owner. Children
(characters, scenes, assets, compilations, music tracks, ...) belong to their root.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.config import get_settings

# revision identifiers, used by Alembic.
revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FIRST_ADMIN_ID = "00000000-0000-4000-8000-000000000001"
_OWNED_TABLES = (
    "series",
    "projects",
    "jobs",
    "generation_costs",
    "designed_voices",
    "voice_replacements",
)


def missing_admin_problem(*, has_existing_rows: bool, initial_admin_email: str) -> str | None:
    """Why the migration must not run, or None: existing rows need an admin who can claim
    them."""
    if not has_existing_rows or initial_admin_email.strip():
        return None
    return (
        "Migration 0017 stopped: the database has existing data and INITIAL_ADMIN_EMAIL is "
        "empty. Set INITIAL_ADMIN_EMAIL to the Google email of the person who should own it "
        "(the first sign-in with that email claims it), then run the migration again. "
        "Nothing was changed."
    )


def _initial_admin_email() -> str:
    """Tests pass it through the Alembic config; otherwise INITIAL_ADMIN_EMAIL."""
    configured = op.get_context().config
    if configured is not None and "initial_admin_email" in configured.attributes:
        return str(configured.attributes["initial_admin_email"])
    return get_settings().initial_admin_email


def _has_existing_rows() -> bool:
    connection = op.get_bind()
    return any(
        connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar()  # noqa: S608
        for table in _OWNED_TABLES
    )


def upgrade() -> None:
    """Upgrade schema."""
    problem = missing_admin_problem(
        has_existing_rows=_has_existing_rows(), initial_admin_email=_initial_admin_email()
    )
    if problem is not None:
        raise RuntimeError(problem)
    op.execute(
        sa.text(
            "INSERT INTO users (id, display_name, role, status) "
            "VALUES (CAST(:id AS uuid), 'Admin', 'admin', 'active') ON CONFLICT (id) DO NOTHING"
        ).bindparams(id=FIRST_ADMIN_ID)
    )
    for table in _OWNED_TABLES:
        op.add_column(
            table,
            sa.Column(
                "owner_id",
                sa.Uuid(),
                server_default=sa.text(f"'{FIRST_ADMIN_ID}'::uuid"),
                nullable=False,
            ),
        )
        op.create_foreign_key(
            op.f(f"fk_{table}_owner_id_users"),
            table,
            "users",
            ["owner_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_index(op.f(f"ix_{table}_owner_id"), table, ["owner_id"])


def downgrade() -> None:
    """Downgrade schema."""
    for table in _OWNED_TABLES:
        op.drop_index(op.f(f"ix_{table}_owner_id"), table_name=table)
        op.drop_constraint(op.f(f"fk_{table}_owner_id_users"), table, type_="foreignkey")
        op.drop_column(table, "owner_id")
    op.execute(
        sa.text("DELETE FROM users WHERE id = CAST(:id AS uuid) AND google_sub IS NULL").bindparams(
            id=FIRST_ADMIN_ID
        )
    )
