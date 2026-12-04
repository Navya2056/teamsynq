"""Keep confidential details (for example from a company system a teammate uses) out of team messages, tasks, intros and reports.

Team text should say what was done in general terms ("checked the client's quote in the CRM"), never the details.
This is a pattern-based safety net: the team rules tell each Claude to stay vague, and this refuses text that looks
like it carries specifics. Extra words (client names, product codes) can be listed in server.json
as "confidential_terms".
"""
import re

from . import config

_CHECKS = [
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("a link", re.compile(r"(?i)\b(?:https?://|www\.)\S+")),
    ("a phone number", re.compile(r"(?<![\w.])\+?\d(?:[\s-]?\d){9,13}(?![\w.])")),
    ("an amount of money", re.compile(r"(?i)(?:₹|\brs\.?\s?|\binr\s?|\$|€|£)\s?\d|\b\d[\d,.]*\s?(?:lakh|lakhs|crore|crores|/-)")),
    ("a long number or ID", re.compile(r"\b\d{6,}\b")),
    ("an ID or code", re.compile(r"\b(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9]{4,}-[A-Za-z0-9-]{4,}\b|"
                                 r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)),
    ("a reference number", re.compile(r"(?i)\b[a-z]{1,6}\s?[-/#]\s?\d{3,}(?:[-/]\d+)*\b|#\d{3,}\b")),
    ("a GST number", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")),
]

ADVICE = ("Describe it in general terms instead, for example \"tested in the CRM\" or \"checked the client's quote\", "
          "without names, numbers, amounts, links or IDs.")


def problems(*texts) -> list:
    """What looks confidential in the given texts (empty list when they are fine)."""
    found = []
    terms = [t for t in (config.CONFIDENTIAL_TERMS or []) if str(t).strip()]
    for text in texts:
        if not text:
            continue
        for label, rx in _CHECKS:
            if rx.search(text) and label not in found:
                found.append(label)
        low = text.casefold()
        for t in terms:
            if str(t).casefold() in low and "a confidential name or term" not in found:
                found.append("a confidential name or term")
    return found


def check(*texts) -> None:
    """Raise a 422 if any text looks confidential."""
    found = problems(*texts)
    if found:
        from fastapi import HTTPException
        raise HTTPException(422, "Not saved: this looks like it contains " + ", ".join(found) + ". " + ADVICE)
