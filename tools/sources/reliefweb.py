"""ReliefWeb: NGO / humanitarian jobs in Nigeria from public HTML pages.

The official API needs an approved appname (not requested yet), so we read
the public Nigeria jobs listing (first page only: robots.txt blocks
`/*&page=*`, `/search` and `/*/rss.xml`). For each job we have not shown
before, we open its job page for the description and details.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup  # noqa: E402

from lib.fetch import ScrapeStop  # noqa: E402
from lib.jobs import Job, canonical_url, clean_text, parse_date  # noqa: E402

NAME = "ReliefWeb"


def parse_listing(html):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for art in soup.select("article.rw-river-article--job"):
        a = art.select_one(".rw-river-article__title a[href]")
        if not a:
            continue
        org = art.select_one(".rw-entity-meta__tag-value--source")
        posted = art.select_one(".rw-entity-meta__tag-value--posted time")
        closing = art.select_one(".rw-entity-meta__tag-value--closing-date time")
        country = art.select_one(".rw-entity-country-slug")
        out.append(Job(
            title=clean_text(a.get_text()),
            url=a["href"] if a["href"].startswith("http") else "https://reliefweb.int" + a["href"],
            source=NAME,
            company=clean_text(org.get_text(" ")) if org else None,
            location=clean_text(country.get_text(" ")) if country else None,
            posted=parse_date(posted.get("datetime")) if posted else None,
            remote=None,
            deadline=parse_date(closing.get("datetime")) if closing else None,   # listing's "Closing date"
            extra={"closing": parse_date(closing.get("datetime")) if closing else None, "track_hint": "NGO"},
        ))
    return out


def add_details(job: Job, html: str):
    soup = BeautifulSoup(html, "lxml")
    meta = {}
    dl = soup.select_one("dl.rw-entity-meta")
    if dl:
        for dt in dl.select("dt"):
            dd = dt.find_next_sibling("dd")
            if dd:
                meta[clean_text(dt.get_text())] = clean_text(dd.get_text(" "))
    for key in ("Type", "Career category", "Years of experience"):
        if meta.get(key):
            job.extra[key.lower().replace(" ", "_")] = meta[key]
    body = soup.select_one(".rw-article__content")
    if body:
        job.description = clean_text(body.get_text(" "), limit=4000)
    # City, if the page's JobPosting data gives one. Never guessed.
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(s.string or "")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            locs = data.get("jobLocation") or []
            locs = locs if isinstance(locs, list) else [locs]
            cities = [((l.get("address") or {}).get("addressLocality")) for l in locs if isinstance(l, dict)]
            cities = [c for c in cities if c]
            if cities:
                job.location = ", ".join(dict.fromkeys(cities)) + ", Nigeria"


def fetch_jobs(fetcher, config, seen=None) -> list[Job]:
    cfg = config["sources"]["reliefweb"]
    seen = seen or set()
    page = fetcher.get(cfg["listing"])      # ScrapeStop propagates: whole source fails
    jobs = parse_listing(page.html)
    budget = cfg.get("max_details", 25)
    for job in jobs:
        if canonical_url(job.url) in seen or budget <= 0:
            continue
        budget -= 1
        try:
            add_details(job, fetcher.get(job.url).html)
        except ScrapeStop as e:
            fetcher.log(f"  ReliefWeb detail {job.url}: {e}")
    return jobs


if __name__ == "__main__":
    from sources._cli import run
    run(fetch_jobs, NAME)
