"""API keys never survive into log lines, error messages, or error responses."""

import io
import json
import logging

from app.errors import ProviderPermanentError
from app.logging_config import JsonFormatter
from app.providers.gemini_client import to_provider_error
from app.security.redaction import REDACTED, redact, redact_value, register_secret

GOOGLE_SHAPED = "AIza" + "B" * 35
ODD_SHAPED = "sk-test-unusual-format-0123456789"


def test_google_shaped_keys_are_masked() -> None:
    assert redact(f"key={GOOGLE_SHAPED}; done") == f"key={REDACTED}; done"


def test_elevenlabs_shaped_keys_are_masked_unregistered() -> None:
    """M28: the platform's ElevenLabs key (`sk_` + hex) even before it is registered."""
    key = "sk_" + "0123456789abcdef" * 3

    assert redact(f"xi-api-key: {key}") == f"xi-api-key: {REDACTED}"
    assert redact("risk_assessment and sk_short") == "risk_assessment and sk_short"


def test_a_registered_key_is_masked_whatever_its_shape() -> None:
    register_secret(ODD_SHAPED)

    assert ODD_SHAPED not in redact(f"bad key {ODD_SHAPED}!")


def test_short_values_are_never_registered() -> None:
    register_secret("Kore")

    assert redact("Voice Kore") == "Voice Kore"


def test_nested_values_are_masked() -> None:
    masked = redact_value({"a": [GOOGLE_SHAPED, {"b": (GOOGLE_SHAPED,)}], "n": 3})

    assert masked == {"a": [REDACTED, {"b": [REDACTED]}], "n": 3}


def test_errors_mask_their_message_and_details() -> None:
    error = ProviderPermanentError(f"rejected {GOOGLE_SHAPED}", {"echo": GOOGLE_SHAPED})

    assert GOOGLE_SHAPED not in error.message and GOOGLE_SHAPED not in str(error)
    assert error.details == {"echo": REDACTED}


def test_a_provider_error_quoting_the_key_is_masked() -> None:
    class FakeHttpError(Exception):
        status_code = 400

    error = to_provider_error(FakeHttpError(f"API key not valid: {GOOGLE_SHAPED}"))

    assert GOOGLE_SHAPED not in error.message


def test_log_lines_mask_the_message_and_the_exception() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("tests.redaction")
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        logger.info("calling with %s", GOOGLE_SHAPED)
        try:
            raise RuntimeError(f"boom {GOOGLE_SHAPED}")
        except RuntimeError:
            logger.exception("failed")
    finally:
        logger.removeHandler(handler)

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert GOOGLE_SHAPED not in stream.getvalue()
    assert lines[0]["message"] == f"calling with {REDACTED}"
    assert REDACTED in lines[1]["exception"]
