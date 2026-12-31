"""Protected words: a change in any of these can reverse the meaning, so it is high severity.

Numbers and amounts (any token with a digit, and number words), dates (month names),
negations, and approve/reject style decision words. Keys are case-folded (see
``normalize.key_of``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from enum import StrEnum


class Kind(StrEnum):
    NUMBER = "number"
    DATE = "date"
    NEGATION = "negation"
    DECISION = "decision"


NUMBER_WORDS = frozenset(
    [
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "million",
        "billion",
        "half",
        "double",
        "triple",
        "percent",
    ]
)
MONTHS = frozenset(
    [
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    ]
)
NEGATIONS = frozenset(
    [
        "not",
        "no",
        "never",
        "none",
        "nothing",
        "nobody",
        "nowhere",
        "neither",
        "nor",
        "without",
        "cannot",
        "can't",
        "won't",
        "don't",
        "doesn't",
        "didn't",
        "isn't",
        "aren't",
        "wasn't",
        "weren't",
        "hasn't",
        "haven't",
        "hadn't",
        "shouldn't",
        "wouldn't",
        "couldn't",
        "mustn't",
        "n't",
        "non",
    ]
)
DECISIONS = frozenset(
    [
        "approve",
        "approved",
        "approves",
        "approval",
        "unapproved",
        "accept",
        "accepted",
        "accepts",
        "acceptance",
        "reject",
        "rejected",
        "rejects",
        "rejection",
        "decline",
        "declined",
        "declines",
        "deny",
        "denied",
        "denies",
        "refuse",
        "refused",
        "refusal",
        "grant",
        "granted",
        "revoke",
        "revoked",
        "pass",
        "passed",
        "fail",
        "failed",
        "failure",
        "paid",
        "unpaid",
        "void",
        "voided",
        "cancel",
        "cancelled",
        "canceled",
        "cancellation",
        "valid",
        "invalid",
        "confirmed",
        "unconfirmed",
        "authorized",
        "unauthorized",
        "authorised",
        "unauthorised",
        "eligible",
        "ineligible",
        "guilty",
        "innocent",
        "liable",
        "yes",
        "true",
        "false",
        "correct",
        "incorrect",
        "safe",
        "unsafe",
        "overdue",
        "allowed",
        "forbidden",
        "permitted",
        "prohibited",
    ]
)


def kind_of(key: str) -> Kind | None:
    if any(ch.isdigit() for ch in key):
        return Kind.NUMBER
    if key in MONTHS:
        return Kind.DATE
    if key in NEGATIONS:
        return Kind.NEGATION
    if key in DECISIONS:
        return Kind.DECISION
    if key in NUMBER_WORDS:
        return Kind.NUMBER
    return None


NOISE_MAX_CHARS = 2


def is_noise(key: str, conf: float | None, max_conf: float) -> bool:
    """A short, unsure OCR reading that carries no protected meaning."""
    return (
        len(key) <= NOISE_MAX_CHARS
        and conf is not None
        and conf < max_conf
        and kind_of(key) is None
    )


def protected_change(page_keys: Iterable[str], file_keys: Iterable[str]) -> set[Kind]:
    """Kinds of protected words that differ between the two sides (as multisets)."""
    a = Counter(k for k in page_keys if kind_of(k))
    b = Counter(k for k in file_keys if kind_of(k))
    changed = (a - b) + (b - a)
    return {k for key in changed if (k := kind_of(key)) is not None}
