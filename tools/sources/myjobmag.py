"""MyJobMag: Nigerian company jobs from category listing pages.

robots.txt has `Disallow: /*?` so we NEVER build an address with "?".
Pagination is path-based (/jobs-by-field/<field>/2), which is allowed.
Listing cards give title ("<role> at <company>"), a short description,
the date (day + month, no year), and location.
"""

import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup  # noqa: E402

from lib.fetch import ScrapeStop  # noqa: E402
from lib.jobs import MONTHS, Job, clean_text, deadline_from_text, jsonld_jobposting_dates  # noqa: E402

BASE = "https://www.myjobmag.com"
NAME = "MyJobMag"


def card_date(text, today=None):
    """'14 November' -> YYYY-MM-DD. Year assumed current, or last year if that would be in the future."""
    today = today or date.today()
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*", text or "")
    if not m or m[2].lower() not in MONTHS:
        return None
    try:
        d = date(today.year, MONTHS.index(m[2].lower()) + 1, int(m[1]))
    except ValueError:
        return None
    if d > today:
        d = d.replace(year=today.year - 1)
    return d.isoformat()


def split_title(text):
    """'Data Officer at Save the Children' -> ('Data Officer', 'Save the Children')."""
    m = re.match(r"(.+)\s+at\s+(.+)$", text)
    return (m[1].strip(), m[2].strip()) if m else (text, None)


def parse_listing(html, page_path):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("ul > li.mag-b"):
        ul = card.parent
        a = card.select_one('a[href^="/job/"]')
        if not a:
            continue
        title, company = split_title(clean_text(a.get_text()) or "")
        date_li = ul.select_one("#job-date")
        loc = date_li.select_one('a[href^="/jobs-location/"]') if date_li else None
        salary = ul.select_one(".job-salary")
        out.append(Job(
            title=title,
            url=BASE + a["href"],
            source=NAME,
            company=company,
            location=clean_text(loc.get_text()) if loc else None,
            posted=card_date(date_li.get_text(" ") if date_li else None),
            description=clean_text(ul.select_one(".job-desc").get_text(" ") if ul.select_one(".job-desc") else None, limit=1500),
            remote=("remote" in page_path) or None,
            extra={"salary": clean_text(salary.get_text()) if salary else None, "listing": page_path},
        ))
    return out, soup


def fetch_jobs(fetcher, config, seen=None) -> list[Job]:
    cfg = config["sources"]["myjobmag"]
    jobs, errors = {}, []
    for path in cfg["pages"]:
        for n in range(1, cfg.get("max_pages", 2) + 1):
            url = BASE + path + (f"/{n}" if n > 1 else "")
            assert "?" not in url, "MyJobMag: never fetch addresses with '?'"
            try:
                page = fetcher.get(url)
            except ScrapeStop as e:
                errors.append(f"{url}: {e}")
                fetcher.log(f"  MyJobMag {url}: {e}")
                break
            found, soup = parse_listing(page.html, path)
            new = [j for j in found if j.url not in jobs]
            for j in new:
                if "ngo" in path:
                    j.extra["track_hint"] = "NGO"
                jobs[j.url] = j
            has_next = soup.find("a", href=f"{path}/{n + 1}") is not None
            if not new or not has_next:
                break
    if not jobs and errors:
        raise ScrapeStop("all MyJobMag pages failed: " + "; ".join(errors))
    return list(jobs.values())


SITE_DEFAULT_EXPIRY_DAYS = 30


def add_deadline(fetcher, job: Job):
    """Read the job's own public page for its application deadline.

    Called by run_radar.py for NEW jobs only (one polite request each).
    1. A deadline written in the job's own text (div.job-details, e.g.
       "Deadline: 1st March, 2027") wins.
    2. Else the page's schema.org validThrough, BUT NOT when it is exactly
       datePosted + 30 days: that is MyJobMag's automatic listing expiry, not
       the employer's deadline (2026-12-01: 10 of 16 pages had it, and one
       contradicted a "Deadline: 1st March, 2027" in the text).
    3. Else no deadline -> "check deadline before applying".
    """
    html = fetcher.get(job.url).html
    body = BeautifulSoup(html, "lxml").select_one("div.job-details")
    stated = deadline_from_text(body.get_text(" ")) if body else None
    posted, valid = jsonld_jobposting_dates(html)
    site_default = bool(posted and valid and
                        (date.fromisoformat(valid) - date.fromisoformat(posted)).days == SITE_DEFAULT_EXPIRY_DAYS)
    if stated:
        job.deadline, job.extra["deadline_from"] = stated, "job text"
    elif valid and not site_default:
        job.deadline, job.extra["deadline_from"] = valid, "job page data"
    elif site_default:
        job.extra["deadline_from"] = "none (site's automatic 30-day expiry ignored)"


if __name__ == "__main__":
    from sources._cli import run
    run(fetch_jobs, NAME)
