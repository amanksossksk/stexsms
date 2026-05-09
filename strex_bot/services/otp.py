"""OTP code extraction from raw SMS message bodies."""

from __future__ import annotations

import re

# OTP usually appears in the SMS as 4-8 digits, optionally separated by - or space.
# We search the message and prefer the LONGEST consecutive digit run, which is almost
# always the verification code (and more reliable than picking the "first" match).
_DIGIT_RUN = re.compile(r"\d{4,8}")
_DIGIT_GROUPED = re.compile(r"\b(?:\d[\s-]?){4,8}\d\b")


def extract_otp(message: str) -> str | None:
    """Return the most likely OTP code in `message`, or None if nothing plausible was found."""
    if not message:
        return None

    # First try grouped patterns like "123-456" or "12 34 56"; collapse whitespace/dashes.
    grouped = _DIGIT_GROUPED.findall(message)
    candidates: list[str] = []
    for g in grouped:
        digits = re.sub(r"[\s-]", "", g)
        if 4 <= len(digits) <= 8:
            candidates.append(digits)

    candidates.extend(_DIGIT_RUN.findall(message))
    if not candidates:
        return None

    # Pick the longest, then the first occurrence among ties.
    candidates.sort(key=lambda c: (-len(c), message.find(c)))
    return candidates[0]
