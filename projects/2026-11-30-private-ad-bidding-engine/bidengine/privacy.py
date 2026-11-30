"""Privacy layer: everything that enters the engine passes through here first.

Rules enforced:
- Direct identifiers (IP, e-mail, phone, device ids, precise location, user agent,
  names, cookies) are dropped. They are never logged, cached or published.
- The publisher's user id is replaced by a keyed, rotating pseudonym
  (HMAC-SHA256 with a server secret and a time epoch). It is only used for
  frequency capping and expires with the epoch, so it cannot be joined across days.
- Users without consent get no pseudonym at all: their requests are purely contextual.
- Age is generalised to a bucket; geography to country (+ optional region).
- Free text (page text) is scrubbed of e-mail addresses, phone numbers and long
  digit runs before it is embedded or cached; URLs lose query strings and fragments.
- Aggregates released for reporting must pass a k-anonymity threshold and can be
  noised with the Laplace mechanism.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import random
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

RAW_PII_FIELDS = frozenset(
    {
        "ip", "ipv6", "email", "phone", "device_id", "idfa", "gaid", "mac",
        "lat", "lon", "latitude", "longitude", "user_agent", "name",
        "first_name", "last_name", "address", "postcode", "zip", "cookie_id",
        "dob", "birthdate",
    }
)
DEVICE_TYPES = frozenset({"mobile", "desktop", "tablet", "ctv"})
AGE_BUCKETS = ((13, 17, "13-17"), (18, 24, "18-24"), (25, 34, "25-34"), (35, 44, "35-44"),
               (45, 54, "45-54"), (55, 64, "55-64"), (65, 200, "65+"))

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_LONG_DIGITS = re.compile(r"\d{6,}")
_COUNTRY = re.compile(r"^[A-Z]{2}$")
MAX_TEXT_CHARS = 2000


class Pseudonymizer:
    """Keyed, rotating pseudonyms: same user + same epoch -> same key; nothing else links."""

    def __init__(self, secret: bytes, rotation_seconds: int = 86_400):
        if len(secret) < 16:
            raise ValueError("pseudonymizer secret must be at least 16 bytes")
        if rotation_seconds <= 0:
            raise ValueError("rotation_seconds must be positive")
        self._secret = secret
        self.rotation_seconds = rotation_seconds

    def epoch(self, now: float) -> int:
        return int(now // self.rotation_seconds)

    def key(self, user_id: str, now: float) -> str:
        msg = f"{self.epoch(now)}:{user_id}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()[:32]


def age_bucket(age) -> str | None:
    try:
        a = int(age)
    except (TypeError, ValueError):
        return None
    for lo, hi, label in AGE_BUCKETS:
        if lo <= a <= hi:
            return label
    return None


def scrub_text(text: str) -> str:
    """Remove e-mails, phone numbers and long digit runs (card/account numbers)."""
    text = text[:MAX_TEXT_CHARS]
    text = _EMAIL.sub(" ", text)
    text = _PHONE.sub(lambda m: " " if sum(c.isdigit() for c in m.group()) >= 9 else m.group(), text)
    text = _LONG_DIGITS.sub(" ", text)
    return " ".join(text.split())


def sanitize_url(url: str) -> str:
    """Keep host and path only; drop credentials, port, query and fragment; scrub the path."""
    if not url:
        return ""
    try:
        parts = urlsplit(url if "://" in url else "https://" + url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    path = scrub_text(parts.path).replace(" ", "")
    return f"{host}{path}"[:300]


@dataclass(frozen=True)
class SanitizedRequest:
    request_id: str
    slot_id: str
    user_key: str | None      # rotating pseudonym, None without consent
    country: str              # ISO-3166 alpha-2, "ZZ" if unknown
    device_type: str          # mobile | desktop | tablet | ctv | other
    age_bucket: str | None
    page_url: str             # host + scrubbed path
    page_text: str            # scrubbed
    floor_cpm: float

    @property
    def segment(self) -> str:
        """Coarse reporting segment; the only user-level attribute published to Kafka."""
        return f"{self.country}|{self.device_type}|{self.age_bucket or 'unknown'}"


class InvalidRequest(ValueError):
    pass


def sanitize_request(raw: dict, pseudonymizer: Pseudonymizer, now: float | None = None) -> SanitizedRequest:
    """Turn an untrusted bid request into a SanitizedRequest. Raw PII never leaves this function."""
    if not isinstance(raw, dict):
        raise InvalidRequest("request body must be a JSON object")
    now = time.time() if now is None else now
    request_id = str(raw.get("request_id") or "")[:64]
    if not request_id:
        raise InvalidRequest("request_id is required")
    user = raw.get("user") or {}
    if not isinstance(user, dict):
        raise InvalidRequest("user must be an object")
    consent = user.get("consent") is True
    user_id = user.get("id")
    user_key = pseudonymizer.key(str(user_id), now) if (consent and user_id) else None

    geo = raw.get("geo") or {}
    country = str(geo.get("country") or "ZZ").upper() if isinstance(geo, dict) else "ZZ"
    if not _COUNTRY.match(country):
        country = "ZZ"
    device = raw.get("device") or {}
    dtype = str(device.get("type") or "other").lower() if isinstance(device, dict) else "other"
    if dtype not in DEVICE_TYPES:
        dtype = "other"

    page = raw.get("page") or {}
    if not isinstance(page, dict):
        raise InvalidRequest("page must be an object")
    text = page.get("text") or ""
    title = page.get("title") or ""
    if not isinstance(text, str) or not isinstance(title, str):
        raise InvalidRequest("page.text and page.title must be strings")
    page_text = scrub_text(f"{title} {text}")
    page_url = sanitize_url(str(page.get("url") or ""))
    if not page_text and not page_url:
        raise InvalidRequest("page.text, page.title or page.url is required")

    try:
        floor = float(raw.get("floor_cpm") or 0.0)
    except (TypeError, ValueError):
        raise InvalidRequest("floor_cpm must be a number") from None
    if not math.isfinite(floor) or floor < 0:
        raise InvalidRequest("floor_cpm must be a finite, non-negative number")

    return SanitizedRequest(
        request_id=request_id,
        slot_id=str(raw.get("slot_id") or "default")[:64],
        user_key=user_key,
        country=country,
        device_type=dtype,
        age_bucket=age_bucket(user.get("age")) if consent else None,
        page_url=page_url,
        page_text=page_text,
        floor_cpm=floor,
    )


def k_anonymous(rows: list[dict], k: int, users_field: str = "users") -> list[dict]:
    """Drop aggregate rows describing fewer than k distinct users."""
    if k < 1:
        raise ValueError("k must be >= 1")
    return [r for r in rows if r.get(users_field, 0) >= k]


def laplace_count(count: int, epsilon: float, rng: random.Random | None = None) -> int:
    """Release a count with Laplace noise (sensitivity 1). Smaller epsilon = more noise."""
    if epsilon <= 0:
        raise ValueError("epsilon must be positive")
    rng = rng or random.Random()
    u = rng.random() - 0.5
    noise = -(1.0 / epsilon) * math.copysign(1.0, u) * math.log(1 - 2 * abs(u))
    return max(0, round(count + noise))
