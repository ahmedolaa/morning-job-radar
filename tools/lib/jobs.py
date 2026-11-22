"""Job record, URL canonicalisation and date helpers shared by all sources.

Rule: never invent a value. Anything a page does not show stays None.
"""

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup


@dataclass
class Job:
    title: str
    url: str
    source: str
    company: str | None = None
    location: str | None = None
    posted: str | None = None          # ISO date (YYYY-MM-DD) or None
    description: str | None = None     # plain text, trimmed
    remote: bool | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if k in d})


TRACKING = re.compile(r"^(utm_|ref$|source$|fbclid$|gclid$)", re.I)


def canonical_url(url: str) -> str:
    """Lower-case host, drop tracking params, fragment and trailing slash."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k)]
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower() or "https", p.netloc.lower(), path, urlencode(q), ""))


def clean_text(value, limit: int | None = None) -> str | None:
    if value is None:
        return None
    if "<" in str(value) and ">" in str(value):
        value = BeautifulSoup(str(value), "lxml").get_text(" ")
    t = re.sub(r"\s+", " ", str(value)).strip()
    if not t:
        return None
    if limit and len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0] + " …"
    return t


MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def parse_date(value, today: date | None = None) -> str | None:
    """Turn '3 days ago', 'Nov 20, 2026', '2026-11-20T…' into YYYY-MM-DD, else None."""
    if not value:
        return None
    today = today or date.today()
    s = str(value).strip().lower()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    if s in ("today", "just now", "new") or re.search(r"\b(hour|minute|second)s?\b", s):
        return today.isoformat()
    if s == "yesterday":
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\s*(day|week|month)s?\s*ago", s)
    if m:
        n, unit = int(m[1]), m[2]
        days = n * {"day": 1, "week": 7, "month": 30}[unit]
        return (today - timedelta(days=days)).isoformat()
    # "20 November 2026", "Nov 20, 2026", "November 20 2026"
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*,?\s+(\d{4})", s) or None
    if m:
        d, mon, y = int(m[1]), m[2], int(m[3])
    else:
        m = re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", s)
        if not m:
            return None
        mon, d, y = m[1], int(m[2]), int(m[3])
    if mon not in MONTHS:
        return None
    try:
        return date(y, MONTHS.index(mon) + 1, d).isoformat()
    except ValueError:
        return None


def rfc822_date(value) -> str | None:
    """RSS pubDate -> YYYY-MM-DD."""
    if not value:
        return None
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            return datetime.strptime(value.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return parse_date(value)
