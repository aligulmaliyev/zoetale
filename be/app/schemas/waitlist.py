from pydantic import BaseModel, Field

# A plain shape check (no email-validator dependency): something@domain.tld.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class WaitlistCreate(BaseModel):
    """M38: a request for access from the landing page. `website` is a honeypot: people
    never see the field, so a filled one is a bot (nothing is stored)."""

    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN)
    wants: str = Field(min_length=1, max_length=1000, description="What they want to make.")
    company: str = Field(default="", max_length=120)
    locale: str = Field(default="en", max_length=10)
    website: str = Field(default="", max_length=500)
    # M43: where the visitor came from (the landing page's address and referrer).
    utm_source: str = Field(default="", max_length=200)
    utm_medium: str = Field(default="", max_length=200)
    utm_campaign: str = Field(default="", max_length=200)
    referrer: str = Field(default="", max_length=200)


class WaitlistAccepted(BaseModel):
    """The same answer whether the request was stored or not (a bot, a repeat)."""

    status: str = "received"
