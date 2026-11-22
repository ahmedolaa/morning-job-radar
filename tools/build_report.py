"""Write the dated HTML report, reusing the WAT scraper's HTML exporter.

The scraper's export_html_report.export() turns a dataset JSON into one
self-contained, searchable, sortable page and keeps the row order we give it,
so we pass the jobs pre-sorted by score (highest first).

Files: reports/YYYY-MM-DD.json + .html. A later run on the same day gets
YYYY-MM-DD-run2, -run3 ... so the morning report is never overwritten.
"""

import sys
from datetime import date
from pathlib import Path

from lib import fetch  # noqa: F401  (puts the scraper's tools/ on sys.path)
from common import dataset  # scraper package  # noqa: E402
import export_html_report  # scraper tool  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"

COLUMNS = [
    {"key": "title", "label": "Job", "type": "text", "width": 40},
    {"key": "score", "label": "Score", "type": "number", "width": 8},
    {"key": "reason", "label": "Why", "type": "text", "width": 60},
    {"key": "company", "label": "Company", "type": "text", "width": 24},
    {"key": "location", "label": "Location", "type": "text", "width": 18},
    {"key": "source", "label": "Source", "type": "text", "width": 12},
    {"key": "posted", "label": "Posted", "type": "text", "width": 11},
    {"key": "tracks", "label": "Track", "type": "list", "width": 18},
    {"key": "url", "label": "Link", "type": "url", "width": 40},
]


def report_path(today: date | None = None) -> Path:
    stem = (today or date.today()).isoformat()
    REPORTS.mkdir(parents=True, exist_ok=True)
    p, n = REPORTS / f"{stem}.json", 1
    while p.exists() or p.with_suffix(".html").exists():
        n += 1
        p = REPORTS / f"{stem}-run{n}.json"
    return p


def build(jobs, meta: dict, open_browser=True) -> Path:
    def key(j):
        s = j.extra.get("score")
        return (s is None, -(s or 0), j.posted is None, "" if j.posted is None else _neg(j.posted))
    rows = []
    for j in sorted(jobs, key=key):
        rows.append({
            "title": j.title, "score": j.extra.get("score"), "reason": j.extra.get("reason"),
            "company": j.company, "location": j.location, "source": j.source,
            "posted": j.posted, "tracks": j.extra.get("tracks") or [], "url": j.url,
        })
    if not rows:
        meta.setdefault("notes", []).insert(0, "No new jobs since last run.")
    path = report_path()
    meta = {"site": f"Morning Job Radar {path.stem}", **meta,
            "missing_values": dataset.missing_counts(rows, COLUMNS)}
    dataset.write(path, meta, COLUMNS, rows)
    return export_html_report.export(path, open_browser=open_browser)


def _neg(iso):  # newest first among equal scores
    return "".join(chr(255 - ord(c)) for c in iso)


if __name__ == "__main__":
    sys.exit("Run tools/run_radar.py instead.")
