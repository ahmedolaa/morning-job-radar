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
from datetime import datetime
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


SOURCES = {"reliefweb": reliefweb, "myjobmag": myjobmag, "remotive": remotive,
           "dailyremote": dailyremote, "ingawa": ingawa}


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", default=",".join(SOURCES))
    ap.add_argument("--no-score", action="store_true", help="skip Claude scoring (quick test)")
    ap.add_argument("--dry-run", action="store_true", help="do not update the seen-jobs memory")
    ap.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    a = ap.parse_args(argv)

    t0 = time.time()
    if not wait_for_network():
        print("No internet after 10 minutes - no report written.")
        return 3
    config =json.loads((ROOT / "config" / "search.json").read_text(encoding="utf-8"))
    seen = seen_mod.load()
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

    score_note = "skipped (--no-score)"
    if new and not a.no_score:
        import score_jobs
        print(f"scoring {len(new)} new jobs with Claude…")
        st = score_jobs.score(new)
        score_note = f"{st['scored']} scored, {st['failed']} not scored (model {score_jobs.MODEL})"

    src_line = " · ".join(
        (f"{n}: {s['found']} found / {s['match']} match / {s['new']} new"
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
                  "'Duplicates removed' includes jobs already shown in an earlier report."],
    }
    try:
        from build_report import build
        out = build(new, meta, open_browser=not a.no_open)
    except Exception as e:  # noqa: BLE001
        print(f"Report failed: {type(e).__name__}: {e}")
        return 1
    print(f"Report: {out}")

    if not a.dry_run:
        seen_mod.save(seen_mod.mark(new, seen))
        print(f"Memory: {len(new)} jobs marked as seen ({len(seen)} total)")
    print(src_line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
