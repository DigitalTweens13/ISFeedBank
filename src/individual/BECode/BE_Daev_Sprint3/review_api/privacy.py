"""Recognisable contact and banking identifiers in incoming free text (F06).

Keep offsets in Unicode code points so that ML spans and the visible quote agree.
Rules do not infer names, locations or other context-dependent identifiers.
"""
import re
from typing import Annotated

from pydantic import AfterValidator

# Horizontal separators only. Do not join numbers across lines or mask ordinary dates.
_SEPARATOR = r"[ \t\u00a0\u2009\u202f().‐‑–—-]{0,4}"
_PRIVATE = re.compile(
    # A timestamp contains enough digits for a phone number. Match its date separately.
    r"(?P<date>\b(?:\d{2}[./-]\d{2}[./-]\d{4}|\d{4}-\d{2}-\d{2})\b)"
    r"|"
    r"(?<![\w.+%-])[\w.+%-]+@[\w.-]+\.[\w-]+"
    rf"|(?<!\d)\+?\d(?:{_SEPARATOR}\d){{9,19}}(?!\d)"
    r"|(?<!\d)\d{20,}"
)


def mask_contacts(text: str) -> str:
    return _PRIVATE.sub(lambda match: match[0] if match.lastgroup == "date" else "█" * len(match[0]), text)


ProtectedText = Annotated[str, AfterValidator(mask_contacts)]
