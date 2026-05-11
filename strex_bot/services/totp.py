"""2FA / TOTP helpers.

Given a base32 secret (with or without whitespace/dashes), produces the current
6-digit RFC-6238 time-based one-time password and the seconds remaining in the
current 30-second window.

Detection is tolerant: spaces, dashes, underscores and case are ignored so users
can paste keys exactly as authenticator apps display them (e.g.
``HHP7 VLOL 6ROM GU5J RZQX CR5Y B57L HU56``).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import pyotp

# Base32 alphabet (uppercase) + optional `=` padding at the end.
_BASE32_RE = re.compile(r"^[A-Z2-7]+=*$")

# How long a normalized secret may be. 16 chars = 80-bit (smallest common
# practical TOTP secret); 128 chars is generous for 640-bit secrets.
_MIN_LEN = 16
_MAX_LEN = 128

# Default TOTP period (30 s). Most services use this; pyotp.TOTP defaults to 30.
_DEFAULT_INTERVAL = 30


@dataclass(slots=True, frozen=True)
class OtpResult:
    code: str  # e.g. "482915"
    seconds_remaining: int  # 1..30
    interval: int  # 30 (always, for TOTP)


def normalize_secret(text: str | None) -> str | None:
    """Return a normalized base32 secret if ``text`` looks like a 2FA key, else ``None``.

    Normalization:
    - strip surrounding whitespace
    - drop all internal spaces, tabs, newlines, dashes, and underscores
    - uppercase

    Validation:
    - only A-Z and 2-7 (optionally followed by `=` padding)
    - length between 16 and 128 chars after normalization
    """
    if not text:
        return None
    cleaned = re.sub(r"[\s\-_]", "", text).upper()
    if not (_MIN_LEN <= len(cleaned) <= _MAX_LEN):
        return None
    if not _BASE32_RE.match(cleaned):
        return None
    return cleaned


def generate_otp(secret: str, *, interval: int = _DEFAULT_INTERVAL) -> OtpResult:
    """Generate the current TOTP for ``secret``.

    ``secret`` must already be normalized (no whitespace, uppercase base32).
    Raises ``ValueError`` if pyotp can't decode it as base32.
    """
    # pyotp.TOTP doesn't validate up-front; surface decode errors with a clean
    # message instead of a binascii.Error.
    try:
        totp = pyotp.TOTP(secret, interval=interval)
        code = totp.now()
    except Exception as exc:  # pyotp raises generic Exception on bad base32
        raise ValueError(f"invalid base32 secret: {exc}") from exc

    now = int(time.time())
    seconds_remaining = interval - (now % interval)
    return OtpResult(code=code, seconds_remaining=seconds_remaining, interval=interval)
