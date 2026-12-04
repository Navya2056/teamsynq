"""Keep confidential details (for example from a company system a teammate uses) out of team messages, tasks, intros and reports.

Team text should say what was done in general terms ("checked the client's quote in the CRM"), never the details.
This is a pattern-based safety net: the team rules tell each Claude to stay vague, and this refuses text that looks
like it carries specifics. Extra words (client names, product codes) can be listed in server.json
as "confidential_terms".
"""
import re

from . import config

_CHECKS = [
    ("an Indian PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)),
    ("an obfuscated email address", re.compile(
        r"(?i)\b[\w.+-]+\s*(?:@|\[at\]|\(at\)|\bat\b)\s*[\w-]+\s*(?:\.|\[dot\]|\(dot\)|\bdot\b)\s*[a-z]{2,}\b")),
    ("an amount of money", re.compile(
        r"(?i)\b(?:\d[\d,.]*|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
        r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
        r"million|billion)(?:[\s-]+(?:and[\s-]+)?(?:zero|one|two|three|four|five|six|seven|"
        r"eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
        r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
        r"hundred|thousand|million|billion))*\s+(?:lakh|lakhs|crore|crores|thousand|rupees)\b")),
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("an obfuscated email address", re.compile(
        r"(?i)\b[\w.+-]+\s*(?:@|\[at\]|\(at\)|\bat\b)\s*[\w-]+"
        r"(?:\.(?=[a-z])|\s*(?:\[dot\]|\(dot\)|\bdot\b)\s*)[a-z]{2,}\b")),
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
