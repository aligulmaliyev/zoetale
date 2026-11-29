"""M47: credit gifts (`plans/milestones/M47/M47-decisions.md`)."""

import uuid
from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, model_validator

from app.db.enums import GiftKind


class GiftOfferRead(BaseModel):
    """A gift as the studio and the landing show it."""

    id: uuid.UUID
    name: dict[str, str]
    credits: int
    max_claims: int | None
    remaining: int | None = Field(description="Slots left; null: no limit.")


class GiftAvailableRead(BaseModel):
    gift: GiftOfferRead | None


class GiftClaim(BaseModel):
    gift_id: uuid.UUID


class GiftRedeem(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class GiftClaimResult(BaseModel):
    credits: int = Field(description="The credits added.")
    gift: GiftOfferRead


# --- The admin panel ------------------------------------------------------------------------


class GiftName(BaseModel):
    en: str = Field(min_length=1, max_length=120)
    az: str = Field(min_length=1, max_length=120)


class CreditGiftRead(BaseModel):
    id: uuid.UUID
    name: dict[str, str]
    credits: int
    kind: GiftKind
    max_claims: int | None
    code: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    is_active: bool
    claims_count: int
    remaining: int | None
    total_credits: int = Field(description="Credits given: claims times credits.")
    note: str
    is_auto_grant_existing: bool = Field(
        description="M51: also given by itself to the earliest users who signed up before it "
        "went live (`first_n` only)."
    )
    live_since: datetime | None = Field(
        description="M51: the first moment it was live; users who signed up before are early."
    )
    automatic_claims_count: int = Field(description="M51: claims given by the early-user grant.")
    created_at: datetime


class CreditGiftCreate(BaseModel):
    name: GiftName
    credits: int = Field(ge=1, le=1_000_000)
    kind: GiftKind
    max_claims: int | None = Field(default=None, ge=1, le=1_000_000)
    code: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{3,32}$")
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = False
    note: str = Field(default="", max_length=500)
    is_auto_grant_existing: bool = False
    pause_live_code: bool = Field(
        default=False,
        description="M51 A2: the admin confirmed pausing the live code gift this one replaces.",
    )

    @model_validator(mode="after")
    def _kind_fields(self) -> Self:
        if self.kind is GiftKind.first_n and self.max_claims is None:
            raise ValueError("A gift for the first users needs a number of gifts.")
        if (self.kind is GiftKind.code) != (self.code is not None):
            raise ValueError("A code gift needs a code, and only a code gift has one.")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("The gift must end after it starts.")
        return self


class CreditGiftUpdate(BaseModel):
    """Every field is optional; `credits`, `kind`, and `code` are read-only once the gift
    has a claim (409 `gift_has_claims`). An explicit null clears a date or the limit."""

    name: GiftName | None = None
    credits: int | None = Field(default=None, ge=1, le=1_000_000)
    kind: GiftKind | None = None
    code: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{3,32}$")
    max_claims: int | None = Field(default=None, ge=1, le=1_000_000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool | None = None
    note: str | None = Field(default=None, max_length=500)
    is_auto_grant_existing: bool | None = None
    pause_live_code: bool = Field(
        default=False,
        description="M51 A2: the admin confirmed pausing the live code gift this one replaces.",
    )


class CreditGiftClaimRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    email: str | None
    claimed_at: datetime
    is_automatic: bool = Field(description="M51: given by the early-user grant.")


class GiftEarlyUsersRead(BaseModel):
    """M51 A: what the early-user switch would do now."""

    cutoff: datetime = Field(
        description="Users who signed up before it count (when it first went live, or now)."
    )
    is_cutoff_fixed: bool = Field(description="True once the gift has been live.")
    eligible: int = Field(description="Early users who have not got it yet.")
    will_get: int = Field(description="How many of them get it: at most the slots left.")
    credits: int
    slots_left_after: int = Field(description="Slots that stay for new sign-ups.")
