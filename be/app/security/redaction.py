"""Keep API keys out of logs, error messages, and responses (CLAUDE.md §5 "Gemini key").

Defence in depth: the code never logs or returns a key, and everything that leaves the
process through a log line or an error is still passed through `redact`. Two rules:

- anything shaped like a Google API key (`AIza` + 35 characters) or an ElevenLabs key
  (`sk_` + at least 20 letters and digits, M28) is masked;
- M50: a Resend API key (`re_` + at least 20 characters) and a webhook signing secret
  (`whsec_` + base64);
- M49: the query of a presigned URL (`X-Amz-Signature`, `X-Amz-Credential`) is masked;
- every key the process has handled (`register_secret`: received in a request or
  decrypted for a job) is masked by its exact value, whatever its shape; M40: so is every
  admin password a request carried.

The registry holds at most `MAX_REGISTERED_SECRETS` values (the oldest are forgotten) and
only lives in memory, like the providers' own clients that hold the same keys.
"""

import re
import threading
from collections import OrderedDict
from typing import Any

REDACTED = "[REDACTED]"
MAX_REGISTERED_SECRETS = 1024
# Shorter values are never registered: masking them would mangle ordinary text.
MIN_SECRET_LENGTH = 16
GOOGLE_API_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
# M28: ElevenLabs API keys (`sk_` followed by hex today; any letters or digits accepted).
ELEVENLABS_API_KEY_PATTERN = re.compile(r"\bsk_[0-9A-Za-z]{20,}")
# M50: Resend API keys (`re_` + letters, digits, `_`) and Svix webhook secrets (`whsec_`).
RESEND_API_KEY_PATTERN = re.compile(r"\bre_[0-9A-Za-z_]{20,}")
WEBHOOK_SECRET_PATTERN = re.compile(r"\bwhsec_[0-9A-Za-z+/=]{16,}")

# M49: a presigned URL (media in R2, handed to ffmpeg or a browser) carries a signature
# and the access key id in its query: the query of any URL with `X-Amz-` parameters is
# masked, the scheme, host, and object path kept (so an error still says which file).
PRESIGNED_URL_PATTERN = re.compile(
    r"(https?://[^\s?'\"<>]+)\?[^\s'\"<>]*X-Amz-(?:Signature|Credential)[^\s'\"<>]*"
)
SIGNED_QUERY = "?[SIGNED]"

_registered: OrderedDict[str, None] = OrderedDict()
_lock = threading.Lock()


def register_secret(value: str, *, min_length: int = MIN_SECRET_LENGTH) -> None:
    """Mask `value` in everything `redact` sees from now on. M40: passwords are registered
    with their own, shorter floor (`min_length`)."""
    if len(value) < min_length:
        return
    with _lock:
        _registered[value] = None
        _registered.move_to_end(value)
        while len(_registered) > MAX_REGISTERED_SECRETS:
            _registered.popitem(last=False)


def redact(text: str) -> str:
    """`text` with every API key masked."""
    if not text:
        return text
    with _lock:
        secrets = list(_registered)
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, REDACTED)
    text = GOOGLE_API_KEY_PATTERN.sub(REDACTED, text)
    text = ELEVENLABS_API_KEY_PATTERN.sub(REDACTED, text)
    text = RESEND_API_KEY_PATTERN.sub(REDACTED, text)
    text = WEBHOOK_SECRET_PATTERN.sub(REDACTED, text)
    if "X-Amz-" in text:
        text = PRESIGNED_URL_PATTERN.sub(lambda match: match.group(1) + SIGNED_QUERY, text)
    return text


def redact_value(value: Any) -> Any:
    """`redact` applied to every string inside a JSON-like value (dicts, lists, tuples)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: redact_value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [redact_value(item) for item in value]
    return value
