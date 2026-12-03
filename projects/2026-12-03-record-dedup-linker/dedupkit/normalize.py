"""Field normalizers: turn raw strings into comparable canonical forms."""

from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^\w\s]")
_SPACE = re.compile(r"\s+")

# Common nicknames mapped to a canonical given name. Deliberately small:
# a real deployment would load a curated table.
NICKNAMES = {
    "bob": "robert", "rob": "robert", "bobby": "robert",
    "bill": "william", "will": "william", "liz": "elizabeth",
    "beth": "elizabeth", "jim": "james", "jimmy": "james",
    "kate": "katherine", "katie": "katherine", "tom": "thomas",
    "mike": "michael", "dave": "david", "jon": "jonathan",
    "chris": "christopher", "alex": "alexander", "sam": "samuel",
}

# Street-type abbreviations normalised to one spelling.
STREET_TYPES = {
    "street": "st", "str": "st", "avenue": "ave", "av": "ave",
    "road": "rd", "drive": "dr", "boulevard": "blvd", "lane": "ln",
    "court": "ct", "place": "pl", "apartment": "apt", "suite": "ste",
}


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def text(value: str | None) -> str:
    """Casefold, remove accents and punctuation, collapse whitespace."""
    if not value:
        return ""
    cleaned = _PUNCT.sub(" ", strip_accents(value).casefold())
    return _SPACE.sub(" ", cleaned).strip()


def given_name(value: str | None) -> str:
    name = text(value)
    return NICKNAMES.get(name, name)


def address(value: str | None) -> str:
    tokens = text(value).split()
    return " ".join(STREET_TYPES.get(tok, tok) for tok in tokens)


def email(value: str | None) -> str:
    """Lowercase; drop '+tag' and, for gmail.com, dots in the local part."""
    if not value or "@" not in value:
        return ""
    local, _, domain = value.strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def phone(value: str | None) -> str:
    """Keep digits only; keep the last 10 so '+1 (555) ...' equals '555...'."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    return digits[-10:]


def postcode(value: str | None) -> str:
    return text(value).replace(" ", "").upper()
