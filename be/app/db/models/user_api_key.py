import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TextEnum, TimestampMixin, enum_check
from app.db.enums import ApiKeyProvider, ApiKeyStatus


class UserApiKey(IdMixin, TimestampMixin, Base):
    """A user's own Gemini key (CLAUDE.md §5 "Gemini key"), envelope-encrypted
    (`app/security/envelope.py`): the ciphertext, its nonce, the wrapped data key, and the
    id of the master key that wrapped it. The plaintext is never stored; only its last four
    characters are, for display."""

    __tablename__ = "user_api_keys"
    __table_args__ = (
        enum_check("provider", ApiKeyProvider),
        enum_check("status", ApiKeyStatus),
        Index(
            "uq_user_api_keys_one_active",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[ApiKeyProvider] = mapped_column(
        TextEnum(ApiKeyProvider), default=ApiKeyProvider.gemini, server_default="gemini"
    )
    status: Mapped[ApiKeyStatus] = mapped_column(
        TextEnum(ApiKeyStatus), default=ApiKeyStatus.active, server_default="active"
    )
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_data_key: Mapped[bytes] = mapped_column(LargeBinary)
    master_key_id: Mapped[str] = mapped_column(Text)
    last4: Mapped[str] = mapped_column(Text)
    validated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        # Never the key material, even in debugging output.
        return f"UserApiKey(id={self.id}, user_id={self.user_id}, status={self.status})"
