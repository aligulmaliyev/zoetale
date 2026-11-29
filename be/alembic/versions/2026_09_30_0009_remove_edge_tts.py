"""Remove edge-tts: move edge voices to Gemini voices, record every replacement

Revision ID: 0009
Revises: 0008
Create Date: 2026-09-30 12:00:00.000000

Every narration project and series that used edge-tts gets the Gemini narrator voice
`Kore`; the characters of those series get Gemini prebuilt voices nobody in the series
uses. Each replacement is recorded in `voice_replacements` (reason `edge_tts_removed`).
Projects and episodes in progress get the §5 invalidations (the speech made with an edge
voice and the render go back to draft, the stage moves back); completed ones keep every
asset, status, and stage.

This is the migration exception of CLAUDE.md §5 "State machine rules": it writes status
columns directly, because the new code cannot load an `edge` row. The voice IDs are
written here, never read from settings, so the result is the same everywhere. The
planning functions are pure and tested (`tests/unit/test_edge_tts_migration.py`).
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NARRATOR_VOICE = "Kore"
# The Gemini prebuilt voices on 2026-09-30, in the order characters get them.
PREBUILT_VOICE_ORDER: tuple[str, ...] = (
    "Achernar",
    "Achird",
    "Algenib",
    "Algieba",
    "Alnilam",
    "Aoede",
    "Autonoe",
    "Callirrhoe",
    "Charon",
    "Despina",
    "Enceladus",
    "Erinome",
    "Fenrir",
    "Gacrux",
    "Iapetus",
    "Kore",
    "Laomedeia",
    "Leda",
    "Orus",
    "Puck",
    "Pulcherrima",
    "Rasalgethi",
    "Sadachbia",
    "Sadaltager",
    "Schedar",
    "Sulafat",
    "Umbriel",
    "Vindemiatrix",
    "Zephyr",
    "Zubenelgenubi",
)
_CUSTOM_VOICE_ID = re.compile(r"(voice|voicekey)_[A-Za-z0-9_-]+")
_STAGES_AFTER_VOICEOVER = frozenset({"render"})


@dataclass(frozen=True)
class CharacterVoice:
    character_id: uuid.UUID
    voice_name: str


def is_gemini_voice(voice: str) -> bool:
    return voice in PREBUILT_VOICE_ORDER or _CUSTOM_VOICE_ID.fullmatch(voice) is not None


def plan_character_voices(characters: Sequence[CharacterVoice]) -> dict[uuid.UUID, str]:
    """A new voice for every character (in series order) whose voice is not a Gemini
    voice: the first prebuilt voice nobody in the series uses, the narrator included.
    Voices repeat only if the series ever had more characters than voices."""
    used = {NARRATOR_VOICE} | {c.voice_name for c in characters if is_gemini_voice(c.voice_name)}
    planned: dict[uuid.UUID, str] = {}
    for character in characters:
        if is_gemini_voice(character.voice_name):
            continue
        unused = [voice for voice in PREBUILT_VOICE_ORDER if voice not in used]
        choice = unused[0] if unused else PREBUILT_VOICE_ORDER[0]
        used.add(choice)
        planned[character.character_id] = choice
    return planned


def stage_after_speech_invalidation(stage: str, *, is_speech_invalidated: bool) -> str:
    """The earliest incomplete stage once speech went back to draft: a project past the
    voiceover moves back to it; earlier stages and completed projects stay."""
    if is_speech_invalidated and stage in _STAGES_AFTER_VOICEOVER:
        return "voiceover"
    return stage


def _replace_tts_provider_checks(allowed_values: str) -> None:
    for table in ("projects", "series"):
        name = op.f(f"ck_{table}_tts_provider_valid")
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"tts_provider IN ({allowed_values})")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "voice_replacements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("character_id", sa.Uuid(), nullable=True),
        sa.Column("character_name", sa.Text(), nullable=True),
        sa.Column("previous_voice", sa.Text(), nullable=False),
        sa.Column("new_voice", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "reason IN ('edge_tts_removed')",
            name=op.f("ck_voice_replacements_reason_valid"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(series_id, project_id) = 1",
            name=op.f("ck_voice_replacements_one_owner"),
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_voice_replacements_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_voice_replacements_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_voice_replacements_character_id_characters"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voice_replacements")),
    )
    op.create_index(op.f("ix_voice_replacements_series_id"), "voice_replacements", ["series_id"])
    op.create_index(op.f("ix_voice_replacements_project_id"), "voice_replacements", ["project_id"])

    connection = op.get_bind()
    _migrate_narration_projects(connection)
    _migrate_series(connection)
    _replace_tts_provider_checks("'gemini'")


def _record(
    connection: sa.Connection,
    *,
    series_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    character_id: uuid.UUID | None = None,
    character_name: str | None = None,
    previous_voice: str,
    new_voice: str,
) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO voice_replacements (id, series_id, project_id, character_id, "
            "character_name, previous_voice, new_voice, reason) VALUES (:id, :series_id, "
            ":project_id, :character_id, :character_name, :previous_voice, :new_voice, "
            "'edge_tts_removed')"
        ),
        {
            "id": uuid.uuid4(),
            "series_id": series_id,
            "project_id": project_id,
            "character_id": character_id,
            "character_name": character_name,
            "previous_voice": previous_voice,
            "new_voice": new_voice,
        },
    )


def _invalidate_in_progress(
    connection: sa.Connection, project_id: uuid.UUID, stage: str, speech_update: str
) -> None:
    """`speech_update` sends the project's reviewed current speech back to draft; then the
    render goes back to draft and the stage moves back."""
    invalidated = connection.execute(sa.text(speech_update), {"project_id": project_id}).rowcount
    connection.execute(
        sa.text(
            "UPDATE render_assets SET status = 'draft', updated_at = now() "
            "WHERE project_id = :project_id AND is_current "
            "AND status IN ('approved', 'pending_approval')"
        ),
        {"project_id": project_id},
    )
    new_stage = stage_after_speech_invalidation(stage, is_speech_invalidated=invalidated > 0)
    if new_stage != stage:
        connection.execute(
            sa.text("UPDATE projects SET stage = :stage, updated_at = now() WHERE id = :id"),
            {"stage": new_stage, "id": project_id},
        )


_SCENE_AUDIO_TO_DRAFT = (
    "UPDATE audio_assets SET status = 'draft', updated_at = now() "
    "WHERE is_current AND status IN ('approved', 'pending_approval') "
    "AND scene_id IN (SELECT id FROM scenes WHERE project_id = :project_id)"
)
_LINE_AUDIO_TO_DRAFT = (
    "UPDATE line_audio_assets SET status = 'draft', updated_at = now() "
    "WHERE is_current AND status IN ('approved', 'pending_approval') "
    "AND line_id IN (SELECT dialogue_lines.id FROM dialogue_lines "
    "JOIN scenes ON scenes.id = dialogue_lines.scene_id WHERE scenes.project_id = :project_id)"
)


def _migrate_narration_projects(connection: sa.Connection) -> None:
    projects = connection.execute(
        sa.text(
            "SELECT id, voice_name, stage FROM projects "
            "WHERE format = 'narration' AND tts_provider = 'edge' ORDER BY created_at"
        )
    ).all()
    for project_id, voice_name, stage in projects:
        connection.execute(
            sa.text(
                "UPDATE projects SET tts_provider = 'gemini', voice_name = :voice, "
                "updated_at = now() WHERE id = :id"
            ),
            {"voice": NARRATOR_VOICE, "id": project_id},
        )
        _record(
            connection, project_id=project_id, previous_voice=voice_name, new_voice=NARRATOR_VOICE
        )
        if stage != "completed":
            _invalidate_in_progress(connection, project_id, stage, _SCENE_AUDIO_TO_DRAFT)


def _migrate_series(connection: sa.Connection) -> None:
    series_rows = connection.execute(
        sa.text("SELECT id, voice_name FROM series WHERE tts_provider = 'edge' ORDER BY created_at")
    ).all()
    for series_id, voice_name in series_rows:
        connection.execute(
            sa.text(
                "UPDATE series SET tts_provider = 'gemini', voice_name = :voice, "
                "updated_at = now() WHERE id = :id"
            ),
            {"voice": NARRATOR_VOICE, "id": series_id},
        )
        _record(
            connection, series_id=series_id, previous_voice=voice_name, new_voice=NARRATOR_VOICE
        )
        characters = connection.execute(
            sa.text(
                "SELECT id, name, voice_name FROM characters WHERE series_id = :series_id "
                "ORDER BY position"
            ),
            {"series_id": series_id},
        ).all()
        planned = plan_character_voices(
            [CharacterVoice(character_id, voice) for character_id, _, voice in characters]
        )
        for character_id, name, previous_voice in characters:
            new_voice = planned.get(character_id)
            if new_voice is None:
                continue
            connection.execute(
                sa.text(
                    "UPDATE characters SET voice_name = :voice, voice_design_prompt = NULL, "
                    "updated_at = now() WHERE id = :id"
                ),
                {"voice": new_voice, "id": character_id},
            )
            _record(
                connection,
                series_id=series_id,
                character_id=character_id,
                character_name=name,
                previous_voice=previous_voice,
                new_voice=new_voice,
            )
        episodes = connection.execute(
            sa.text(
                "SELECT id, stage FROM projects WHERE series_id = :series_id "
                "AND stage <> 'completed'"
            ),
            {"series_id": series_id},
        ).all()
        for episode_id, stage in episodes:
            _invalidate_in_progress(connection, episode_id, stage, _LINE_AUDIO_TO_DRAFT)


def downgrade() -> None:
    """Downgrade schema. The moved voices stay Gemini voices (edge-tts is gone)."""
    _replace_tts_provider_checks("'edge', 'gemini'")
    op.drop_index(op.f("ix_voice_replacements_project_id"), table_name="voice_replacements")
    op.drop_index(op.f("ix_voice_replacements_series_id"), table_name="voice_replacements")
    op.drop_table("voice_replacements")
