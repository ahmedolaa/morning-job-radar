"""Morning Job Radar: one command, end to end.

    python tools/run_radar.py [--sources remotive,myjobmag,dailyremote,reliefweb]
                              [--no-score] [--dry-run] [--no-open]

fetch all sources -> filter (track + location) -> dedupe -> keep only NEW jobs
-> score vs CV -> write reports/<date>.html -> mark jobs as seen -> open report.

Exit codes: 0 ok | 1 report could not be written | 2 every source failed | 3 no internet
"""

import argparse
import json
import sys
import time
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.fetch import ROOT, ScrapeStop, get_fetcher  # noqa: E402
from lib.fetch import PoliteFetcher  # noqa: E402,F401
import filter_jobs  # noqa: E402
import seen as seen_mod  # noqa: E402
from sources import dailyremote, ingawa, myjobmag, reliefweb, remotive  # noqa: E402

NET_CHECK_HOSTS = ["reliefweb.int", "www.myjobmag.com", "remotive.com"]


def wait_for_network(max_minutes=10, every_s=30) -> bool:
    """Wait until the internet is up (DNS + a TCP connection on port 443).

    A catch-up run starts the moment the laptop wakes, often before Wi-Fi is
    connected. Then every robots.txt is unreachable, which counts as
    "disallow all", and the whole run fails (happened 2026-11-27). This check
    makes no HTTP request, so no page or robots.txt is fetched.
    """
    import socket
    deadline = time.time() + max_minutes * 60
    while True:
        for host in NET_CHECK_HOSTS:
            try:
                socket.create_connection((host, 443), timeout=10).close()
                return True
            except OSError:
                pass
        if time.time() >= deadline:
            return False
        print(f"no internet yet - checking again in {every_s} s")
        time.sleep(every_s)


def add_deadlines(jobs, fetcher, today=None):
    """Find each job's application deadline, then split off the expired ones.

    1. The source's own listing/card value (ReliefWeb closing date, Ingawa card).
    2. If the source module has add_deadline(): its public job page (MyJobMag:
       schema.org validThrough). New jobs only, one polite request each.
    3. Fallback for every source: a date the job text explicitly labels as the
       deadline ("Application deadline: 5th December, 2026").
    No deadline found -> kept, and the report says "check deadline before applying".
    A deadline before today -> dropped as expired. A deadline of today is kept.
    """
    from lib.jobs import deadline_from_text
    today = (today or date.today()).isoformat()
    by_name = {m.NAME: m for m in SOURCES.values()}
    st = {"from_page": 0, "from_text": 0, "page_errors": 0}
    for j in jobs:
        mod = by_name.get(j.source)
        if not j.deadline and hasattr(mod, "add_deadline"):
            try:
                mod.add_deadline(fetcher, j)
                st["from_page"] += bool(j.deadline)
            except ScrapeStop as e:
                st["page_errors"] += 1
                print(f"  deadline: could not read {j.url}: {str(e)[:120]}")
        if not j.deadline:
            j.deadline = deadline_from_text(j.description)
            st["from_text"] += bool(j.deadline)
    keep = [j for j in jobs if not (j.deadline and j.deadline < today)]
    expired = [j for j in jobs if j.deadline and j.deadline < today]
    st["listed"] = sum(1 for j in keep if j.deadline)
    st["none"] = sum(1 for j in keep if not j.deadline)
    return keep, expired, st


def redo_today(seen):
    """--redo-today: forget the jobs first shown today so they are processed again.
    Returns the forgotten count. (Today's report files are moved aside later,
    only once the new report is ready to be written.)"""
    today = date.today().isoformat()
    forget = [u for u, v in seen.items() if str(v.get("first_seen", "")).startswith(today)]
    for u in forget:
        del seen[u]
    return len(forget)


def move_todays_reports_aside():
    from build_report import REPORTS
    today, stamp = date.today().isoformat(), datetime.now().strftime("%H%M")
    moved = []
    for p in sorted(REPORTS.glob(f"{today}*")):
        if "-replaced-" in p.name or p.suffix not in (".html", ".json"):
            continue
        target = p.with_name(f"{p.stem}-replaced-{stamp}{p.suffix}")
        p.rename(target)
        moved.append(target.name)
    return moved


SOURCES = {"reliefweb": reliefweb, "myjobmag": myjobmag, "remotive": remotive,
           "dailyremote": dailyremote, "ingawa": ingawa}


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", default=",".join(SOURCES))
    ap.add_argument("--no-score", action="store_true", help="skip Claude scoring (quick test)")
    ap.add_argument("--dry-run", action="store_true", help="do not update the seen-jobs memory")
    ap.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    ap.add_argument("--redo-today", action="store_true",
                    help="process again the jobs first shown today (forget them, run, and replace "
                         "today's report; the old one is kept as <date>-replaced-HHMM)")
    a = ap.parse_args(argv)

    t0 = time.time()
    if not wait_for_network():
        print("No internet after 10 minutes - no report written.")
        return 3
    config =json.loads((ROOT / "config" / "search.json").read_text(encoding="utf-8"))
    seen = seen_mod.load()
    redo_note = None
    if a.redo_today:
        n = redo_today(seen)          # only in memory; saved at the end of a successful run
        redo_note = f"re-run of today: {n} jobs first shown today were processed again"
        print(redo_note)
    fetcher = get_fetcher()
    status, all_jobs = {}, []

    def run_source(mod, f):
        print(f"[{mod.NAME}] fetching…")
        try:
            jobs = mod.fetch_jobs(f, config, seen=set(seen))
            status[mod.NAME] = {"found": len(jobs)}
            problems = list(getattr(mod, "LAST_PROBLEMS", []) or [])
            if problems:                          # partial read: keep the jobs, say so in the report
                status[mod.NAME]["warning"] = "; ".join(problems)
            all_jobs.extend(jobs)
            print(f"[{mod.NAME}] {len(jobs)} jobs" + (f"  INCOMPLETE: {'; '.join(problems)}" if problems else ""))
        except ScrapeStop as e:
            status[mod.NAME] = {"error": f"{type(e).__name__}: {e}"}
            print(f"[{mod.NAME}] FAILED: {e}")
        except Exception as e:  # noqa: BLE001 - one broken source must not stop the run
            status[mod.NAME] = {"error": f"{type(e).__name__}: {e}"}
            print(f"[{mod.NAME}] FAILED (bug?): {type(e).__name__}: {e}")

    mods = [SOURCES[s.strip()] for s in a.sources.split(",") if s.strip()]
    for mod in mods:
        run_source(mod, fetcher)
    # One retry for failed sources, with a fresh fetcher so robots.txt is re-read
    # (a robots.txt timeout counts as disallow-all; a moment later it often loads).
    failed = [m for m in mods if "error" in status[m.NAME]]
    if failed:
        print(f"retrying {', '.join(m.NAME for m in failed)} in 30 s…")
        time.sleep(30)
        retry_fetcher = get_fetcher()
        for mod in failed:
            run_source(mod, retry_fetcher)
            if "found" in status[mod.NAME]:
                status[mod.NAME]["retried"] = True
        fetcher.requests_made += retry_fetcher.requests_made
        fetcher.cache_hits += retry_fetcher.cache_hits

    if not any("found" in s for s in status.values()):
        print("Every source failed - no report written.")
        return 2

    kept, dropped, drop_reasons = filter_jobs.JobFilter(config).apply(all_jobs)
    (ROOT / ".tmp").mkdir(exist_ok=True)
    (ROOT / ".tmp" / "filtered_out.json").write_text(json.dumps(
        [{"why": w, "title": j.title, "location": j.location, "source": j.source, "url": j.url}
         for j, w in dropped[:300]], ensure_ascii=False, indent=1), encoding="utf-8")
    unique, dupes = seen_mod.dedupe(kept)
    new = seen_mod.only_new(unique, seen)
    for name, st in status.items():
        if "found" in st:
            st["match"] = sum(1 for j in unique if j.source == name)
            st["new"] = sum(1 for j in new if j.source == name)
    print(f"found {len(all_jobs)} · match {len(kept)} · after dedupe {len(unique)} · NEW {len(new)}")

    # Application deadlines (new jobs only), then drop jobs whose deadline has passed.
    new, expired, dl = add_deadlines(new, fetcher)
    for name, st in status.items():
        if "found" in st:
            st["expired"] = sum(1 for j in expired if j.source == name)
            st["new"] = sum(1 for j in new if j.source == name)
    print(f"deadlines: {dl['listed']} listed ({dl['from_page']} read from job pages, {dl['from_text']} from job text) · "
          f"{len(expired)} expired and dropped · {dl['none']} with no deadline listed · NEW now {len(new)}")

    score_note = "skipped (--no-score)"
    if new and not a.no_score:
        import score_jobs
        print(f"scoring {len(new)} new jobs with Claude…")
        st = score_jobs.score(new)
        score_note = f"{st['scored']} scored, {st['failed']} not scored (model {score_jobs.MODEL})"

    src_line = " · ".join(
        (f"{n}: {s['found']} found / {s['match']} match / {s['new']} new"
         + (f" / {s['expired']} expired" if s.get("expired") else "")
         + (f" (INCOMPLETE: {s['warning'][:200]})" if s.get("warning") else ""))
        if "found" in s else f"{n}: FAILED ({s['error'][:300]})"
        for n, s in status.items())
    meta = {
        "description": f"{len(new)} new jobs" + (" (dry run)" if a.dry_run else ""),
        "source_url": "Sources: " + ", ".join(status),
        "scraped_at": datetime.now().isoformat(timespec="seconds"),
        "items_seen": len(all_jobs),
        "duplicates_removed": dupes + (len(unique) - len(new)),
        "filtered_out": drop_reasons,
        "pages_fetched": fetcher.requests_made,
        "requests_made": fetcher.requests_made,
        "cache_hits": fetcher.cache_hits,
        "stopped_because": "finished",
        "method": "polite requests (WAT scraper PoliteFetcher)",
        "extractor": "radar source modules",
        "dedupe_key": ["canonical link", "title + company"],
        "seconds": round(time.time() - t0),
        "user_agent": fetcher.session.headers.get("User-Agent"),
        "notes": [src_line, f"Scoring: {score_note}",
                  f"Deadlines: {dl['listed']} listed, {dl['none']} not listed, "
                  f"{len(expired)} jobs dropped because their deadline had passed"
                  + (f" ({'; '.join(e.title[:50] for e in expired[:5])}{' …' if len(expired) > 5 else ''})"
                     if expired else "") + ".",
                  "'Duplicates removed' includes jobs already shown in an earlier report."],
        "expired_dropped": len(expired),
        "deadline_listed": dl["listed"],
        "deadline_missing": dl["none"],
        "redo_of": redo_note,
    }
    try:
        from build_report import build
        if a.redo_today and not a.dry_run:
            moved = move_todays_reports_aside()
            if moved:
                print(f"previous report(s) kept as: {', '.join(moved)}")
        out = build(new, meta, open_browser=not a.no_open)
    except Exception as e:  # noqa: BLE001
        print(f"Report failed: {type(e).__name__}: {e}")
        return 1
    print(f"Report: {out}")

    if not a.dry_run:
        seen_mod.mark(new, seen)
        # Expired jobs are remembered too, so their pages are not fetched again every day.
        seen_mod.save(seen_mod.mark(expired, seen, note="expired"))
        print(f"Memory: {len(new)} jobs marked as seen, {len(expired)} as expired ({len(seen)} total)")
    print(src_line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
