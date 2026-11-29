"""M50: the placeholder email sender (`EMAIL_PROVIDER=placeholder`, the default): logs the
kind and the masked address and sends nothing."""

import logging

from app.email.addresses import mask_email
from app.providers.base import OutgoingEmail

logger = logging.getLogger(__name__)

PLACEHOLDER_MESSAGE_ID = "placeholder"


class PlaceholderEmailSender:
    name = "placeholder"

    def __init__(self) -> None:
        # What it was given, for tests (kept in memory only).
        self.sent: list[OutgoingEmail] = []

    async def send(self, email: OutgoingEmail) -> str:
        self.sent.append(email)
        kind = dict(email.tags).get("kind", "?")
        logger.info("Email not sent (placeholder): %s to %s", kind, mask_email(email.to))
        return PLACEHOLDER_MESSAGE_ID
