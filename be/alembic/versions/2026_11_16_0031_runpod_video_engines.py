"""RunPod video engines: a video engine per series / narration project, lip-sync clips

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-16 12:00:00.000000

`series.video_engine` and `projects.video_engine` (narration only, part of the
narration-only CHECK) pick the AI clip engine: `veo` (every existing row, so nothing
changes) or `runpod_wan`. A scene's `clip_source` may be `lip_sync` (the RunPod
talking-head endpoint), and clip versions may name the two RunPod providers.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0031"
down_revision: str | Sequence[str] | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ENGINES = "'veo', 'runpod_wan'"
_OLD_PROVIDERS = "'gemini', 'placeholder', 'camera', 'upload'"
_NEW_PROVIDERS = f"{_OLD_PROVIDERS}, 'runpod_wan', 'runpod_talking_head'"
_OLD_CLIP_SOURCES = "'ai', 'camera'"
_NEW_CLIP_SOURCES = "'ai', 'lip_sync', 'camera'"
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
    "target_duration_seconds",
)
_NEW_NARRATION_ONLY = (*_OLD_NARRATION_ONLY[:-1], "video_engine", "target_duration_seconds")


def _settings_by_format(columns: Sequence[str]) -> str:
    return (
        "(format = 'narration' AND "
        + " AND ".join(f"{name} IS NOT NULL" for name in columns)
        + " AND is_subtitles_enabled IS NULL) OR (format = 'cartoon' AND "
        + " AND ".join(f"{name} IS NULL" for name in columns if name != "target_duration_seconds")
        + ")"
    )


def _replace_check(table: str, name: str, expression: str) -> None:
    constraint = op.f(f"ck_{table}_{name}")
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, expression)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "series", sa.Column("video_engine", sa.Text(), server_default="veo", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_series_video_engine_valid"), "series", f"video_engine IN ({_ENGINES})"
    )

    op.add_column("projects", sa.Column("video_engine", sa.Text(), nullable=True))
    op.execute("UPDATE projects SET video_engine = 'veo' WHERE format = 'narration'")
    op.create_check_constraint(
        op.f("ck_projects_video_engine_valid"), "projects", f"video_engine IN ({_ENGINES})"
    )
    _replace_check("projects", "settings_by_format", _settings_by_format(_NEW_NARRATION_ONLY))

    _replace_check("scenes", "clip_source_valid", f"clip_source IN ({_NEW_CLIP_SOURCES})")
    _replace_check("video_clip_assets", "provider_valid", f"provider IN ({_NEW_PROVIDERS})")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "DELETE FROM video_clip_assets WHERE provider IN ('runpod_wan', 'runpod_talking_head')"
    )
    _replace_check("video_clip_assets", "provider_valid", f"provider IN ({_OLD_PROVIDERS})")
    op.execute("UPDATE scenes SET clip_source = 'ai' WHERE clip_source = 'lip_sync'")
    _replace_check("scenes", "clip_source_valid", f"clip_source IN ({_OLD_CLIP_SOURCES})")

    _replace_check("projects", "settings_by_format", _settings_by_format(_OLD_NARRATION_ONLY))
    op.drop_constraint(op.f("ck_projects_video_engine_valid"), "projects", type_="check")
    op.drop_column("projects", "video_engine")
    op.drop_constraint(op.f("ck_series_video_engine_valid"), "series", type_="check")
    op.drop_column("series", "video_engine")
