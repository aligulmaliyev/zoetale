"""M50: email addresses in logs and the log table (pure)."""

import re

_ADDRESS_PATTERN = re.compile(r"[^\s@<>\"'(),;:]+@[^\s@<>\"'(),;:]+\.[A-Za-z]{2,}")


def normalize_address(address: str) -> str:
    return address.strip().lower()


def mask_email(address: str) -> str:
    """`jane@mail.com` -> `j***@m***.com`: enough to tell two people apart in a log
    line, not enough to write to them."""
    local, at, domain = address.strip().partition("@")
    if not at or not local or not domain:
        return "***"
    name, dot, tld = domain.rpartition(".")
    if not dot:
        name, tld = domain, ""
    masked_domain = f"{name[:1]}***" + (f".{tld}" if tld else "")
    return f"{local[:1]}***@{masked_domain}"


def mask_emails_in(text: str) -> str:
    """Every address in a free text (a provider's error message) masked."""
    return _ADDRESS_PATTERN.sub(lambda match: mask_email(match.group(0)), text)
