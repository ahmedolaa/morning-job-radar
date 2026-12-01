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
    deadline: str | None = None        # application deadline, ISO date, only if the page shows one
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


# ---------- application deadlines ----------
# Only a date the page itself states as the deadline is used. Never guessed:
# no deadline found -> None -> the report says "check deadline before applying".

_DATE = (r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?"
         r"(?:\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[A-Za-z]{3,9}\.?,?\s+\d{4}"      # 5th December, 2026
         r"|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"                 # December 5, 2026
         r"|\d{4}-\d{2}-\d{2}"                                                     # 2026-12-05
         r"|\d{1,2}/\d{1,2}/\d{4})")                                              # 05/12/2026 (day first)
_LABEL = (r"(?:application\s+)?deadline(?:\s+(?:for|of)\s+(?:applications?|submissions?))?"
          r"|closing\s+date|closes?(?:\s+on)?"
          r"|applications?\s+(?:will\s+)?(?:close|closes|end|ends)(?:\s+on)?"
          r"|apply\s+(?:before|by|not\s+later\s+than|on\s+or\s+before)"
          r"|last\s+date(?:\s+(?:for|of)\s+(?:applications?|submissions?))?"
          r"|expiry\s+date|valid\s+(?:until|through|till)")
DEADLINE_TEXT = re.compile(
    r"\b(?:" + _LABEL + r")\b\s*(?:is|:|-|–|—|by)?\s*(?:on\s+)?(?:the\s+)?(" + _DATE + r")", re.I)


def parse_deadline(value) -> str | None:
    """A deadline value (ISO, '30 November 2026', 'Nov 30, 2026', '30/11/2026') -> YYYY-MM-DD."""
    if not value:
        return None
    s = re.sub(r"\b(?:of)\b", " ", str(value))
    s = re.sub(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day,?", " ", s, flags=re.I)
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", s)
    if m:                                   # Nigerian sites write day first
        try:
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            return None
    if not re.search(r"\d{4}", s):          # a date without a year is too vague to use
        return None
    return parse_date(re.sub(r"\s+", " ", s).strip())


def deadline_from_text(text) -> str | None:
    """First date the text explicitly labels as a deadline, e.g.
    'Application Deadline: 5th December, 2026'. Loose phrases such as
    'meet project deadlines' or 'apply before 500+ others' never match."""
    if not text:
        return None
    for m in DEADLINE_TEXT.finditer(str(text)):
        d = parse_deadline(m.group(1))
        if d:
            return d
    return None


def jsonld_jobposting_dates(html) -> tuple[str | None, str | None]:
    """(datePosted, validThrough) from a schema.org JobPosting block in the page, if present."""
    import json
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict) and obj.get("@type") == "JobPosting":
                return (parse_date(str(obj["datePosted"])) if obj.get("datePosted") else None,
                        parse_date(str(obj["validThrough"])) if obj.get("validThrough") else None)
    return None, None


def deadline_from_jsonld(html) -> str | None:
    """validThrough from a schema.org JobPosting block in the page, if present."""
    return jsonld_jobposting_dates(html)[1]
