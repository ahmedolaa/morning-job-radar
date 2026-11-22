"""Remotive: remote jobs from Remotive's public per-category RSS feeds.

Why RSS and not the API: on 2026-11-22 remotive.com/robots.txt disallows
/api/* (and /*search=), so the JSON API is off-limits for us. The category
feeds at /remote-jobs/feed/<category> are allowed and are Remotive's own
public feeds. Every job links back to its Remotive page. Personal use only.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup  # noqa: E402

from lib.fetch import ScrapeStop  # noqa: E402
from lib.jobs import Job, clean_text, rfc822_date  # noqa: E402

BASE = "https://remotive.com/remote-jobs/feed/"
NAME = "Remotive"


def _t(item, tag):
    el = item.find(tag)
    return clean_text(el.get_text()) if el else None


def fetch_jobs(fetcher, config, seen=None) -> list[Job]:
    feeds = config["sources"]["remotive"]["feeds"]
    jobs, errors = {}, []
    for feed in feeds:
        try:
            page = fetcher.get(BASE + feed)
        except ScrapeStop as e:
            errors.append(f"{feed}: {e}")
            fetcher.log(f"  Remotive {feed}: {e}")
            continue
        soup = BeautifulSoup(page.html, "xml")
        for item in soup.find_all("item"):
            link = _t(item, "link")
            title = _t(item, "title")
            if not link or not title or link in jobs:
                continue
            desc = item.find("description")
            jobs[link] = Job(
                title=title,
                url=link,
                source=NAME,
                company=_t(item, "company"),
                location=_t(item, "location"),
                posted=rfc822_date(_t(item, "pubDate")),
                description=clean_text(desc.get_text() if desc else None, limit=4000),
                remote=True,
                extra={"type": _t(item, "type"), "category": _t(item, "category")},
            )
    if not jobs and errors:
        raise ScrapeStop("all Remotive feeds failed: " + "; ".join(errors))
    return list(jobs.values())


if __name__ == "__main__":
    from sources._cli import run
    run(fetch_jobs, NAME)
