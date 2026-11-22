"""DailyRemote: remote jobs from public listing pages.

robots.txt blocks only /apply/, /resume-builder/ and checkout. We read:
- /remote-worldwide-jobs (pages 1..N): every job there is open worldwide.
- a few category pages: we keep only jobs whose location pill allows Nigeria.
"Company hidden" on a card means no company: we leave it blank.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup  # noqa: E402

from lib.fetch import ScrapeStop  # noqa: E402
from lib.jobs import Job, clean_text, parse_date  # noqa: E402

BASE = "https://dailyremote.com"
NAME = "DailyRemote"


def parse_listing(html):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("article.lst-card"):
        a = card.select_one(".lst-card__title a[href]")
        if not a or "/apply/" in a["href"]:
            continue
        byline = [clean_text(s.get_text()) for s in card.select(".lst-card__byline > span")
                  if "lst-card__dot" not in (s.get("class") or [])]
        company = None
        if byline and not card.select_one(".lst-card__locked"):
            company = byline[0]
        posted = next((parse_date(b) for b in byline if b and parse_date(b)), None)
        pills = card.select(".lst-card__meta .lst-pill")
        location = clean_text(pills[0].get_text(" ")) if pills else None
        summary = card.select_one(".lst-card__summary")
        tags = [clean_text(t.get_text()) for t in card.select(".lst-card__tags .lst-tag")]
        href = a["href"]
        out.append(Job(
            title=clean_text(a.get_text()),
            url=href if href.startswith("http") else BASE + href,
            source=NAME,
            company=company,
            location=location,
            posted=posted,
            description=clean_text(summary.get_text(" ") if summary else None, limit=1500),
            remote=True,
            extra={"tags": tags},
        ))
    return out


def fetch_jobs(fetcher, config, seen=None) -> list[Job]:
    cfg = config["sources"]["dailyremote"]
    ok_words = config["location"]["remote_ok_words"]
    urls = [f"{BASE}/remote-worldwide-jobs" + (f"?page={n}" if n > 1 else "")
            for n in range(1, cfg.get("worldwide_pages", 3) + 1)]
    urls += [BASE + p for p in cfg.get("category_pages", [])]
    jobs, errors = {}, []
    for url in urls:
        try:
            page = fetcher.get(url)
        except ScrapeStop as e:
            errors.append(f"{url}: {e}")
            fetcher.log(f"  DailyRemote {url}: {e}")
            continue
        for j in parse_listing(page.html):
            loc = (j.location or "").lower().replace("south africa", "")
            if not any(w in loc for w in ok_words):
                continue   # e.g. "United States" only: not open to Nigeria
            jobs.setdefault(j.url, j)
    if not jobs and errors:
        raise ScrapeStop("all DailyRemote pages failed: " + "; ".join(errors))
    return list(jobs.values())


if __name__ == "__main__":
    from sources._cli import run
    run(fetch_jobs, NAME)
