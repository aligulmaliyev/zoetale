"""Remove Veo (M27): no video engine or model tier to choose; closed mouths by default

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-18 09:00:00.000000

AI clips are made by one engine, the server's `VIDEO_PROVIDER` (Wan 2.2 on RunPod), so
`series.video_engine` and `projects.video_engine` go. `video_model_tier` was Veo's: it goes
from series, narration projects, and clip versions (a clip's `model` still names what made
it). Old Veo clips, their operations, and their costs stay as they are (`provider = gemini`
stays allowed).

Wan never moves lips in sync, so a series' mouths are closed by default: every series still
`talking` that has never made a clip (no clip version in any of its episodes) becomes
`closed`; a series that made one keeps its choice. Scenes get `ambience_prompt`, the
place's sounds written with the motion prompt (for a generated ambience, M31).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0033"
down_revision: str | Sequence[str] | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIERS = "'lite', 'fast', 'standard'"
_ENGINES = "'veo', 'runpod_wan'"
_OLD_NARRATION_ONLY = (
    "language",
    "voice_name",
    "tts_provider",
    "narration_style",
    "aspect_ratio",
    "style_prompt",
    "video_model_tier",
    "video_resolution",
    "mouth_motion",
    "ambient_mode",
    "video_engine",
    "target_duration_seconds",
)
_NEW_NARRATION_ONLY = tuple(
    name for name in _OLD_NARRATION_ONLY if name not in ("video_model_tier", "video_engine")
)


def _settings_by_format(columns: Sequence[str]) -> str:
    return (
        "(format = 'narration' AND "
        + " AND ".join(f"{name} IS NOT NULL" for name in columns)
        + " AND is_subtitles_enabled IS NULL) OR (format = 'cartoon' AND "
        + " AND ".join(f"{name} IS NULL" for name in columns if name != "target_duration_seconds")
        + ")"
    )


def upgrade() -> None:
    """Upgrade schema."""
    # Dropping a column drops every constraint that names it, the narration-only CHECK
    # included: replace that one explicitly.
    op.drop_constraint(op.f("ck_projects_settings_by_format"), "projects", type_="check")
    for table in ("series", "projects"):
        op.drop_constraint(op.f(f"ck_{table}_video_engine_valid"), table, type_="check")
        op.drop_constraint(op.f(f"ck_{table}_video_model_tier_valid"), table, type_="check")
        op.drop_column(table, "video_engine")
        op.drop_column(table, "video_model_tier")
    op.drop_constraint(op.f("ck_video_clip_assets_tier_valid"), "video_clip_assets", type_="check")
    op.drop_column("video_clip_assets", "tier")
    op.create_check_constraint(
        op.f("ck_projects_settings_by_format"),
        "projects",
        _settings_by_format(_NEW_NARRATION_ONLY),
    )

    # Only series that never made a clip: none of their episodes has a clip version.
    op.execute(
        """
        UPDATE series SET mouth_motion = 'closed'
        WHERE mouth_motion = 'talking' AND NOT EXISTS (
            SELECT 1
            FROM projects
            JOIN scenes ON scenes.project_id = projects.id
            JOIN video_clip_assets ON video_clip_assets.scene_id = scenes.id
            WHERE projects.series_id = series.id
        )
        """
    )
    op.alter_column("series", "mouth_motion", server_default="closed")

    op.add_column(
        "scenes", sa.Column("ambience_prompt", sa.Text(), server_default="", nullable=False)
    )


def downgrade() -> None:
    """Downgrade schema. The engine comes back as `runpod_wan` (the only one left); the
    tier as `lite`, or what a clip's Veo model says. Mouths changed to `closed` stay."""
    op.drop_column("scenes", "ambience_prompt")
    op.alter_column("series", "mouth_motion", server_default="talking")

    op.drop_constraint(op.f("ck_projects_settings_by_format"), "projects", type_="check")
    op.add_column(
        "series", sa.Column("video_model_tier", sa.Text(), server_default="lite", nullable=False)
    )
    op.add_column(
        "series", sa.Column("video_engine", sa.Text(), server_default="veo", nullable=False)
    )
    op.execute("UPDATE series SET video_engine = 'runpod_wan'")
    op.add_column("projects", sa.Column("video_model_tier", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("video_engine", sa.Text(), nullable=True))
    op.execute(
        "UPDATE projects SET video_model_tier = 'lite', video_engine = 'runpod_wan' "
        "WHERE format = 'narration'"
    )
    for table in ("series", "projects"):
        op.create_check_constraint(
            op.f(f"ck_{table}_video_model_tier_valid"), table, f"video_model_tier IN ({_TIERS})"
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_video_engine_valid"), table, f"video_engine IN ({_ENGINES})"
        )
    op.create_check_constraint(
        op.f("ck_projects_settings_by_format"),
        "projects",
        _settings_by_format(_OLD_NARRATION_ONLY),
    )

    op.add_column("video_clip_assets", sa.Column("tier", sa.Text(), nullable=True))
    op.execute(
        "UPDATE video_clip_assets SET tier = CASE "
        "WHEN model LIKE 'veo-3.1-fast%' THEN 'fast' "
        "WHEN model LIKE 'veo-3.1-generate%' THEN 'standard' "
        "ELSE 'lite' END"
    )
    op.alter_column("video_clip_assets", "tier", nullable=False)
    op.create_check_constraint(
        op.f("ck_video_clip_assets_tier_valid"), "video_clip_assets", f"tier IN ({_TIERS})"
    )
