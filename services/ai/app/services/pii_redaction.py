"""Best-effort removal of personal details from visitor questions (specs/site-assistant-feedback).
Pure and order-sensitive: each pass sees the previous pass's placeholders, which hold no digits."""

import re
from collections.abc import Callable
from dataclasses import dataclass

_HEX = r"[0-9A-Fa-f]{1,4}"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_URL_QUERY_RE = re.compile(r"\b(https?://[^\s?#<>\"']+)\?[^\s#<>\"']+", re.IGNORECASE)
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
_CARD_RE = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
# Full 8-group form, or a compressed form with "::"; clock times like 10:30:45 never match.
_IPV6_RE = re.compile(
    rf"(?<![\w:])(?:(?:{_HEX}:){{7}}{_HEX}"
    rf"|(?:{_HEX}(?::{_HEX}){{0,6}})?::(?:{_HEX}(?::{_HEX}){{0,6}})?)(?![\w:])"
)
# Nine or more digits so years, counts and comma-grouped amounts like 1,000,000 survive.
_PHONE_RE = re.compile(r"(?<!\w)\+?\(?\d(?:[ .\-()]{0,3}\d){8,}(?!\w)")

REDACTION_TYPES = ("email", "url_query", "iban", "card", "ip", "phone")


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts: dict[str, int]


def _iban(match: re.Match[str]) -> str | None:
    return "[iban]" if 15 <= len(match.group().replace(" ", "")) <= 34 else None


def _ipv6(match: re.Match[str]) -> str | None:
    return None if match.group() == "::" else "[ip]"


_PASSES: list[tuple[str, re.Pattern[str], Callable[[re.Match[str]], str | None]]] = [
    ("email", _EMAIL_RE, lambda m: "[email]"),
    ("url_query", _URL_QUERY_RE, lambda m: f"{m.group(1)}?[query]"),
    ("iban", _IBAN_RE, _iban),
    ("card", _CARD_RE, lambda m: "[card]"),
    ("ip", _IPV4_RE, lambda m: "[ip]"),
    ("ip", _IPV6_RE, _ipv6),
    ("phone", _PHONE_RE, lambda m: "[phone]"),
]


def redact(text: str) -> RedactionResult:
    """Replace emails, URL query strings, IBANs, card numbers, IPs and phone numbers."""
    counts = dict.fromkeys(REDACTION_TYPES, 0)
    for kind, pattern, replace in _PASSES:
        pieces: list[str] = []
        last = 0
        for match in pattern.finditer(text):
            replacement = replace(match)
            if replacement is None:
                continue
            start = match.start()
            pieces.append(text[last:start])
            pieces.append(replacement)
            counts[kind] += 1
            last = match.end()
        text = "".join(pieces) + text[last:]
    return RedactionResult(text=text, counts=counts)
