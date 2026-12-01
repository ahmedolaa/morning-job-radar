"""Ingawa Job Bank: Nigerian jobs from jobbank.ingawafellowship.org/jobs.

The jobs page is a JavaScript app (the raw HTML has no jobs), so it is driven
in a headless browser through the WAT scraper's BrowserFetcher, exactly like
a person would use it:
  type a search term (config: search_terms) into the page's search box ->
  read the job cards -> click "Next" until the last page.
Search results are ordered by relevance, not date, so every page is read.

Only graduate-trainee titles are kept (config: only_titles). For those cards
we click the card's own "Copy job link" button to get the job's public page
(/jobs/<id>), which becomes the report link. A card without a link is skipped
rather than given an invented one.

Rules (Ahmed, 2026-11-27): public pages only, never call the site's hidden
API directly. robots.txt is re-checked on every run (today it returns the
app's HTML, which parses as "no rules"). 1.5 s pause before every action
that loads data. Not cached: the URL never changes while paging.
"""

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.fetch import FetchFailed, ScrapeStop  # noqa: E402
from lib.jobs import Job, clean_text, parse_date, parse_deadline  # noqa: E402
from common.render import BrowserFetcher  # noqa: E402  (scraper package; path set by lib.fetch)

NAME = "Ingawa Job Bank"
BASE = "https://jobbank.ingawafellowship.org"
# A job card = the smallest block around a "Copy job link" button that also holds
# the job title (h3). (A CSS path like "div.space-y-3 > div" broke after page 1.)
CARD = 'xpath=//button[@title="Copy job link"]/ancestor::div[.//h3][1]'
CARD_READY = 'button[title="Copy job link"]'
SEARCH = 'input[placeholder^="Search jobs"]'
# Third-party ad/analytics hosts. Not loading them stops a Google "anchor" ad
# from covering the buttons (the first test run spent 84 min on blocked clicks)
# and makes the page load faster. The site's own pages and data still load.
BLOCK = ["googlesyndication.com", "doubleclick.net", "googletagmanager.com",
         "google-analytics.com", "adservice.google", "googleadservices.com", "fundingchoicesmessages"]
STEP_TIMEOUT_MS = 10_000
FIRST_LOAD_TIMEOUT_MS = 300_000
PROFILE_DIR = Path(__file__).resolve().parents[2] / ".tmp" / "browser-profile-ingawa"
# Problems from the last fetch_jobs() call (partial read, time limit). run_radar.py
# shows them in the report next to this source, so a partial result is never silent.
LAST_PROBLEMS: list[str] = []
EXCLUDED_FILE =Path(__file__).resolve().parents[2] / ".tmp" / "ingawa_excluded.json"


def source_rule(config):
    """Ingawa's title + age rule, shared with filter_jobs.JobFilter."""
    from filter_jobs import SourceRule
    return SourceRule(config, "ingawa")


def _text(el, sel):
    found = el.query_selector(sel)
    return clean_text(found.inner_text()) if found else None


MONEY = re.compile(r"^(NGN|₦|USD|\$)\s?[\d,]", re.I)


def _read_card(card):
    company = _text(card, "h3 + p")
    paras = [clean_text(p.inner_text()) for p in card.query_selector_all("p")]
    paras = [p for p in paras if p and p != company]
    salary = next((p for p in paras if MONEY.match(p)), None)
    texts = [p for p in paras if p != salary]
    tags = [clean_text(t.inner_text()) for t in card.query_selector_all("span.rounded-full")]
    tags = [t for t in tags if t]
    deadline = next((t for t in (clean_text(s.inner_text()) for s in card.query_selector_all("span"))
                     if t and t.lower().startswith("deadline")), None)
    return {
        "title": _text(card, "h3"),
        "company": company,
        "description": clean_text(max(texts, key=len), limit=4000) if texts else None,
        "salary": salary,
        "location": _text(card, ".lucide-map-pin + span"),
        "posted_text": _text(card, ".lucide-clock + span"),
        "tags": [t for t in tags if t not in ("Verified",)],
        "deadline": deadline,
    }


def _copy_link(pg, card):
    btn = card.query_selector('button[title="Copy job link"]')
    if not btn:
        return None
    pg.evaluate("navigator.clipboard.writeText('')")
    btn.dispatch_event("click")   # JS click: no overlay can intercept it
    for _ in range(10):
        pg.wait_for_timeout(200)
        link = (pg.evaluate("navigator.clipboard.readText()") or "").strip()
        if link:
            return link if re.match(re.escape(BASE) + r"/jobs/[A-Za-z0-9_-]+$", link) else None
    return None


PAGER_JS = """() => {
  const b = [...document.querySelectorAll('button')].find(x => x.innerText.trim() === 'Next');
  const m = b && b.parentElement.innerText.match(/Page\\s+(\\d+)\\s+of\\s+(\\d+)/i);
  return m ? [parseInt(m[1]), parseInt(m[2])] : null;
}"""


def _pager(pg):
    """(current page, total pages) from the page's own 'Page N of M' text, or None."""
    return pg.evaluate(PAGER_JS)


SIGNATURE_JS = """() => {
  const titles = [...document.querySelectorAll('button[title="Copy job link"]')].map(b => {
    let el = b.parentElement;
    while (el && !el.querySelector('h3')) el = el.parentElement;
    const h = el && el.querySelector('h3');
    return h ? h.innerText.trim() : '';
  });
  const m = document.body.innerText.match(/(\\d[\\d,]*)\\s+opportunit(?:y|ies) available/i);
  return [m ? m[1] : null, titles];
}"""


def _signature(pg):
    """What is on screen now: pager position, result count, every card title.
    Read in one JS call that never waits (the count text vanishes while
    loading, and waiting on it crashed a run). First title alone is not
    enough: the same job title can start two pages."""
    count, titles = pg.evaluate(SIGNATURE_JS)
    return (_pager(pg), count, tuple(t for t in titles if t))


def _wait_change(pg, old_sig, timeout_ms=30_000, extra_ms=30_000):
    """_wait_list_change, with one extra wait when the site is slow."""
    return _wait_list_change(pg, old_sig, timeout_ms) or _wait_list_change(pg, old_sig, extra_ms)


def _wait_list_change(pg, old_sig, timeout_ms):
    """Wait until the result list shows NEW, fully rendered cards.

    A list with no titles is still loading (that was read as "changed" before
    and gave pages with 0 cards). After a change, wait until it stops moving.
    """
    step = 250
    for _ in range(timeout_ms // step):
        pg.wait_for_timeout(step)
        sig = _signature(pg)
        if sig[2] and sig != old_sig:
            last = -1
            for _ in range(12):                 # up to 3 s for the rest of the list
                n = len(pg.query_selector_all(CARD))
                if n == last and n > 0:
                    break
                last = n
                pg.wait_for_timeout(step)
            return True
    return False


def fetch_jobs(fetcher, config, seen=None, log=None) -> list[Job]:
    cfg = config["sources"]["ingawa"]
    log = log or fetcher.log
    rule = source_rule(config)
    url = BASE + "/jobs"
    jobs, stats = {}, {"cards": 0, "title_match": 0, "too_old": 0, "no_link": 0, "pages": 0, "empty_pages": 0,
                       "problems": []}
    LAST_PROBLEMS.clear()
    pages_before = 0
    excluded = set()          # titles dropped by only_titles, saved for checking the filter
    deadline = time.monotonic() + 60 * cfg.get("max_minutes", 12)
    stopped = None
    browser = BrowserFetcher(fetcher, permissions=["clipboard-read", "clipboard-write"], block=BLOCK,
                             profile_dir=PROFILE_DIR)
    try:
        # The site's 597 KB app bundle is served at ~2-3 KB/s. It is "immutable", so the
        # persistent profile caches it: only the first run (or a site update) is slow.
        pg = browser.open(url, wait_for=CARD_READY, timeout=FIRST_LOAD_TIMEOUT_MS)
        pg.set_default_timeout(STEP_TIMEOUT_MS)
        try:
            for term in cfg["search_terms"]:
                if stopped:
                    break
                box = pg.locator(SEARCH).first
                sig = _signature(pg)
                browser.pause(url)
                box.fill(term)
                if not _wait_change(pg, sig):
                    stats["problems"].append(f"'{term}': search results did not load")
                    continue
                total = (_pager(pg) or [None, None])[1]
                for page_no in range(1, cfg.get("max_pages", 40) + 1):
                    if time.monotonic() > deadline:
                        stopped = f"time limit ({cfg.get('max_minutes', 12)} min) reached on '{term}' page {page_no}"
                        break
                    stats["pages"] += 1
                    cards = pg.query_selector_all(CARD)
                    if not cards:
                        stats["empty_pages"] += 1
                    for card in cards:
                        d = _read_card(card)
                        if not d["title"]:
                            continue
                        stats["cards"] += 1
                        if not rule.title_ok(d["title"]):
                            excluded.add(d["title"])
                            continue
                        stats["title_match"] += 1
                        posted = parse_date(d["posted_text"])
                        if rule.too_old(posted):
                            stats["too_old"] += 1         # no link needed for a job we won't keep
                            continue
                        link = _copy_link(pg, card)
                        if not link:
                            stats["no_link"] += 1
                            continue
                        if link in jobs:
                            continue
                        jobs[link] = Job(
                            title=d["title"], url=link, source=NAME, company=d["company"],
                            location=d["location"], posted=posted,
                            description=d["description"],
                            remote=True if "Remote" in d["tags"] else None,
                            deadline=parse_deadline(d["deadline"]),   # card's "Deadline <date>", if shown
                            extra={"tags": d["tags"], "deadline": d["deadline"], "salary": d["salary"],
                                   "search": term},
                        )
                    pos = _pager(pg)
                    nxt = pg.get_by_role("button", name="Next")
                    if (pos and pos[0] >= pos[1]) or not nxt.count() or nxt.first.is_disabled():
                        break                        # last page, per the site's own pager
                    sig = _signature(pg)
                    browser.pause(url)
                    nxt.first.dispatch_event("click")
                    if not _wait_change(pg, sig):
                        stats["problems"].append(f"'{term}': page {page_no + 1} did not load")
                        break
                read = stats["pages"] - pages_before
                if total and read < total and not stopped:
                    stats["problems"].append(f"'{term}': read {read} of {total} pages")
                log(f"  Ingawa '{term}': read {read} of {total or '?'} pages")
                pages_before = stats["pages"]
                pg.evaluate("window.scrollTo(0, 0)")
        finally:
            pg.close()
    finally:
        browser.close()
    log(f"  Ingawa: {stats['cards']} cards read on {stats['pages']} pages "
        f"({stats['empty_pages']} empty), "
        f"{stats["title_match"]} graduate-trainee titles ({stats["too_old"]} older than {rule.max_age_days} days), {stats['no_link']} skipped (no link), "
        f"{len(jobs)} unique" + (f" - STOPPED EARLY: {stopped}" if stopped else "")
        + (f" - INCOMPLETE: {'; '.join(stats['problems'])}" if stats["problems"] else ""))
    EXCLUDED_FILE.parent.mkdir(parents=True, exist_ok=True)
    EXCLUDED_FILE.write_text(json.dumps(sorted(excluded), ensure_ascii=False, indent=1), encoding="utf-8")
    LAST_PROBLEMS[:] = ([stopped] if stopped else []) + stats["problems"]
    if stats["cards"] == 0:
        raise ScrapeStop("Ingawa: no job cards read" + (f" ({'; '.join(LAST_PROBLEMS)})" if LAST_PROBLEMS
                         else " - the page layout may have changed"))
    return list(jobs.values())


if __name__ == "__main__":
    from sources._cli import run
    run(fetch_jobs, NAME)
