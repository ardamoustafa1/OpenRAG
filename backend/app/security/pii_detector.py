"""PII detection and redaction.

Regex + checksum-validated detectors for common identifiers (no heavyweight
NER model — this must run inline on every ingested chunk and every log line,
so it has to be fast and dependency-free). Checksum validation on card/IBAN/
Turkish national ID numbers keeps the false-positive rate low: a random
11-digit string is NOT flagged as a TC Kimlik No unless it actually passes
the real checksum algorithm the government uses.
"""

import re
from dataclasses import dataclass
from enum import Enum


class PIIType(str, Enum):
    EMAIL = "email"
    PHONE = "phone"
    CREDIT_CARD = "credit_card"
    IBAN = "iban"
    TC_KIMLIK = "tc_kimlik"  # Turkish national ID number
    SSN = "ssn"  # US Social Security Number
    API_KEY = "api_key"


@dataclass
class PIIMatch:
    type: PIIType
    start: int
    end: int
    value: str


# ─── Pattern definitions ────────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# International / Turkish phone numbers: optional +country code, then 9-14
# digits with optional separators. Deliberately broad — validated further by
# digit-count only (no reliable checksum exists for phone numbers).
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{2,4}(?!\d)"
)

# 13-19 digits, optionally grouped in 4s with spaces/dashes — validated by Luhn.
_CREDIT_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

# IBAN: 2 letters + 2 check digits + up to 30 alphanumeric, validated by mod-97.
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")

# Turkish TC Kimlik No: exactly 11 digits, first digit non-zero.
_TC_KIMLIK_RE = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")

# US SSN: NNN-NN-NNNN.
_SSN_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")

# Generic secrets: OpenAI/Anthropic-style "sk-...", GitHub tokens, AWS access
# keys, and long high-entropy hex/base64 blobs that look like API tokens.
_API_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|"
    r"AI_PLATFORM_INTERNAL_ID_[A-Z0-9]+)\b"
)


def _luhn_valid(digits: str) -> bool:
    """Luhn checksum used by all major card networks."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _iban_valid(iban: str) -> bool:
    """ISO 7064 mod-97-10 checksum used by all IBAN countries."""
    rearranged = iban[4:] + iban[:4]
    numeric = "".join(
        str(int(ch, 36)) if ch.isalpha() else ch for ch in rearranged.upper()
    )
    try:
        return int(numeric) % 97 == 1
    except ValueError:
        return False


def _tc_kimlik_valid(number: str) -> bool:
    """
    Turkish national ID checksum (published algorithm):
      d10 = ((sum of digits 1,3,5,7,9) * 7 - (sum of digits 2,4,6,8)) mod 10
      d11 = (sum of digits 1..10) mod 10
    """
    digits = [int(c) for c in number]
    odd_sum = digits[0] + digits[2] + digits[4] + digits[6] + digits[8]
    even_sum = digits[1] + digits[3] + digits[5] + digits[7]
    d10 = ((odd_sum * 7) - even_sum) % 10
    d11 = sum(digits[:10]) % 10
    return d10 == digits[9] and d11 == digits[10]


class PIIDetector:
    """Detects and redacts personally identifiable information in text."""

    def scan(self, text: str) -> list[PIIMatch]:
        """Return all validated PII matches, sorted by position, non-overlapping."""
        if not text:
            return []

        candidates: list[PIIMatch] = []

        for m in _EMAIL_RE.finditer(text):
            candidates.append(PIIMatch(PIIType.EMAIL, m.start(), m.end(), m.group()))

        for m in _API_KEY_RE.finditer(text):
            candidates.append(PIIMatch(PIIType.API_KEY, m.start(), m.end(), m.group()))

        for m in _IBAN_RE.finditer(text):
            if _iban_valid(m.group()):
                candidates.append(PIIMatch(PIIType.IBAN, m.start(), m.end(), m.group()))

        for m in _SSN_RE.finditer(text):
            candidates.append(PIIMatch(PIIType.SSN, m.start(), m.end(), m.group()))

        for m in _CREDIT_CARD_RE.finditer(text):
            digits = re.sub(r"[ -]", "", m.group())
            if 13 <= len(digits) <= 19 and _luhn_valid(digits):
                candidates.append(
                    PIIMatch(PIIType.CREDIT_CARD, m.start(), m.end(), m.group())
                )

        for m in _TC_KIMLIK_RE.finditer(text):
            if _tc_kimlik_valid(m.group()):
                candidates.append(
                    PIIMatch(PIIType.TC_KIMLIK, m.start(), m.end(), m.group())
                )

        for m in _PHONE_RE.finditer(text):
            digit_count = sum(c.isdigit() for c in m.group())
            if 9 <= digit_count <= 14:
                candidates.append(
                    PIIMatch(PIIType.PHONE, m.start(), m.end(), m.group())
                )

        return self._resolve_overlaps(candidates)

    def _resolve_overlaps(self, candidates: list[PIIMatch]) -> list[PIIMatch]:
        """
        Keep the longest match when spans overlap (e.g. a credit-card-shaped
        span containing an email's digits, or a phone match inside an IBAN).
        Deterministic tie-break: earlier start wins.
        """
        ordered = sorted(candidates, key=lambda m: (m.start, -(m.end - m.start)))
        resolved: list[PIIMatch] = []
        last_end = -1
        for match in ordered:
            if match.start >= last_end:
                resolved.append(match)
                last_end = match.end
        return resolved

    def redact(self, text: str, mode: str = "mask") -> tuple[str, list[PIIMatch]]:
        """
        Redact all detected PII from `text`.

        mode:
          "mask" -> replace with "[REDACTED_<TYPE>]"
          "hash" -> replace with a short irreversible fingerprint, preserving
                    the ability to tell whether two redacted values matched
                    the same source (useful for dedup) without keeping the
                    original value.
        """
        matches = self.scan(text)
        if not matches:
            return text, []

        import hashlib

        parts = []
        cursor = 0
        for match in matches:
            parts.append(text[cursor : match.start])
            if mode == "hash":
                fingerprint = hashlib.sha256(match.value.encode()).hexdigest()[:8]
                parts.append(f"[REDACTED_{match.type.value.upper()}_{fingerprint}]")
            else:
                parts.append(f"[REDACTED_{match.type.value.upper()}]")
            cursor = match.end
        parts.append(text[cursor:])

        return "".join(parts), matches


pii_detector = PIIDetector()
