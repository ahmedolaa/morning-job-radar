"""Memory of jobs already shown, keyed by canonical link (data/seen_jobs.json).

Jobs are marked as seen only after the report is written, so a crash never
hides a job. Same-run duplicates across sources are removed by link and by
title + company.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from lib.jobs import canonical_url

ROOT = Path(__file__).resolve().parents[1]
SEEN_FILE = ROOT / "data" / "seen_jobs.json"


def load() -> dict:
    if SEEN_FILE.exists():
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    return {}


def save(seen: dict):
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SEEN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(SEEN_FILE)


def _tc(job):
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    return f"{norm(job.title)}|{norm(job.company)}" if job.company else None


def dedupe(jobs):
    """Remove duplicates within one run (same link, or same title + company)."""
    out, urls, tcs = [], set(), set()
    for j in jobs:
        u, tc = canonical_url(j.url), _tc(j)
        if u in urls or (tc and tc in tcs):
            continue
        urls.add(u)
        if tc:
            tcs.add(tc)
        out.append(j)
    return out, len(jobs) - len(out)


def only_new(jobs, seen):
    return [j for j in jobs if canonical_url(j.url) not in seen]


def mark(jobs, seen, note=None):
    """note='expired': dropped because its deadline had passed (never shown)."""
    now = datetime.now().isoformat(timespec="seconds")
    for j in jobs:
        entry = {"first_seen": now, "title": j.title, "source": j.source}
        if note:
            entry["status"] = note
        if j.deadline:
            entry["deadline"] = j.deadline
        seen.setdefault(canonical_url(j.url), entry)
    return seen
