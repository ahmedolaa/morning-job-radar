"""Write the dated HTML report.

Layout: summary + per-source status, then jobs scoring 50+ sorted by score
(highest first), then a collapsed "Weak matches" section (score < 50, closed
by default). Jobs that could not be scored are listed after the strong ones,
never hidden. Styling reuses the WAT scraper's export_html_report.py CSS
(light/dark), so both tools' reports look the same.

Files: reports/YYYY-MM-DD.json (data) + .html. A later run on the same day
gets YYYY-MM-DD-run2, -run3 ... so the morning report is never overwritten.

Rebuild an existing report's HTML from its JSON (no fetching, no scoring):
    python tools/build_report.py reports/2026-11-22.json
"""

import html
import re
import sys
import webbrowser
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import fetch  # noqa: F401,E402  (puts the scraper's tools/ on sys.path)
from common import dataset  # noqa: E402  (scraper package)
import export_html_report  # noqa: E402  (scraper tool: we reuse its CSS)

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
STRONG = 50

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

EXTRA_CSS = """
h2{font-size:17px;margin:26px 0 8px}
.tbl{max-height:none}
.score{font-weight:700;font-size:15px;text-align:right;white-space:nowrap}
.s-hi{color:#1a7f37}.s-mid{color:var(--accent)}.s-lo{color:var(--muted)}
@media (prefers-color-scheme:dark){.s-hi{color:#4ac26b}}
td.why{min-width:260px;max-width:520px}
td.job{min-width:200px;max-width:340px;font-weight:600}
.small{color:var(--muted);font-size:12px}
details.weak>summary{font-size:16px;padding:4px 0}
details.weak[open]>summary{margin-bottom:10px}
.empty{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px;color:var(--muted)}
ul.src{margin:8px 0 0;padding-left:18px}ul.src li{margin:2px 0}
.fail{color:var(--warn)}
"""


def _css() -> str:
    m = re.search(r"<style>(.*?)</style>", export_html_report.TEMPLATE, re.S)
    return (m.group(1) if m else "") + EXTRA_CSS


def report_path(today: date | None = None) -> Path:
    stem = (today or date.today()).isoformat()
    REPORTS.mkdir(parents=True, exist_ok=True)
    p, n = REPORTS / f"{stem}.json", 1
    while p.exists() or p.with_suffix(".html").exists():
        n += 1
        p = REPORTS / f"{stem}-run{n}.json"
    return p


def _sort_key(r):
    s = r.get("score")
    posted = r.get("posted") or ""
    return (s is None, -(s or 0), posted == "", [-ord(c) for c in posted])


def _e(v):
    return html.escape(str(v)) if v not in (None, "") else '<span class="small">—</span>'


def _safe_url(u):
    return u if isinstance(u, str) and re.match(r"https?://", u) else None


def _rows(items) -> str:
    out = []
    for r in items:
        s = r.get("score")
        cls = "s-hi" if s is not None and s >= 70 else "s-mid" if s is not None and s >= STRONG else "s-lo"
        url = _safe_url(r.get("url"))
        title = html.escape(r.get("title") or "")
        job = f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{title}</a>' if url else title
        tracks = ", ".join(r.get("tracks") or [])
        out.append(
            "<tr>"
            f'<td class="score {cls}">{s if s is not None else "—"}</td>'
            f'<td class="job">{job}<div class="small">{_e(r.get("company"))}</div></td>'
            f'<td class="why">{_e(r.get("reason"))}</td>'
            f"<td>{_e(r.get('location'))}</td>"
            f"<td>{_e(r.get('source'))}</td>"
            f'<td style="white-space:nowrap">{_e(r.get("posted"))}</td>'
            f'<td class="small">{_e(tracks)}</td>'
            "</tr>")
    return "".join(out)


def _table(items) -> str:
    head = "".join(f"<th>{h}</th>" for h in ("Score", "Job / company", "Why", "Location", "Source", "Posted", "Track"))
    return f'<div class="tbl"><table><thead><tr>{head}</tr></thead><tbody>{_rows(items)}</tbody></table></div>'


def render(data: dict) -> str:
    meta, items = data["meta"], sorted(data["items"], key=_sort_key)
    strong = [r for r in items if r.get("score") is not None and r["score"] >= STRONG]
    unscored = [r for r in items if r.get("score") is None]
    weak = [r for r in items if r.get("score") is not None and r["score"] < STRONG]
    title = meta.get("site", "Morning Job Radar")

    cards = [(len(items), "New jobs"), (len(strong), f"Score {STRONG}+"), (len(weak), "Weak matches"),
             (meta.get("items_seen"), "Jobs found"), (meta.get("duplicates_removed"), "Already shown / dupes")]
    cards_html = "".join(
        f'<div class="card"><div class="n">{c if c is not None else "—"}</div><div class="l">{lbl}</div></div>'
        for c, lbl in cards)

    notes = meta.get("notes") or []
    src_items = notes[0].split(" · ") if notes else []   # notes[0] = per-source status line
    src_html = "".join(f'<li class="{"fail" if "FAILED" in s else ""}">{html.escape(s)}</li>' for s in src_items)
    other_notes = " · ".join(html.escape(n) for n in notes[1:] if n)

    if strong or unscored:
        main = ""
        if strong:
            main += _table(strong)
        if unscored:
            main += f'<h2>Not scored ({len(unscored)})</h2><p class="small">Claude could not score these; check them yourself.</p>' + _table(unscored)
    else:
        msg = "No new jobs since the last run." if not items else f"No new jobs scored {STRONG} or more today."
        main = f'<div class="empty">{msg}</div>'

    weak_html = ""
    if weak:
        weak_html = (f'<details class="weak" style="margin-top:26px"><summary>Weak matches ({len(weak)}) '
                     f'<span class="small">score under {STRONG} · click to open</span></summary>{_table(weak)}</details>')

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>{_css()}</style></head><body><div class="wrap">
<h1>{html.escape(title)}</h1>
<p class="sub">{html.escape(meta.get("description") or "")} · run {html.escape((meta.get("scraped_at") or "").replace("T", " "))}</p>
<div class="cards">{cards_html}</div>
<details><summary>Sources and run details</summary><ul class="src">{src_html}</ul>
<p class="small">{other_notes}</p>
<p class="small">Requests {meta.get("requests_made", "?")} · cache hits {meta.get("cache_hits", "?")} · {meta.get("seconds", "?")} s · User-Agent: {html.escape(str(meta.get("user_agent") or ""))}</p>
<p class="small">Every job links to its original page. Blank (—) means the site did not show that detail; nothing is guessed. Personal use only; the radar never applies to anything.</p>
</details>
<h2>Best matches ({len(strong)}) <span class="small">score {STRONG}+ · highest first</span></h2>
{main}
{weak_html}
</div></body></html>"""


def write_html(json_path: Path, open_browser=False) -> Path:
    out = Path(json_path).with_suffix(".html")
    out.write_text(render(dataset.read(Path(json_path))), encoding="utf-8")
    if open_browser:
        webbrowser.open(out.resolve().as_uri())
    return out


def build(jobs, meta: dict, open_browser=True) -> Path:
    rows = [{
        "title": j.title, "score": j.extra.get("score"), "reason": j.extra.get("reason"),
        "company": j.company, "location": j.location, "source": j.source,
        "posted": j.posted, "tracks": j.extra.get("tracks") or [], "url": j.url,
    } for j in jobs]
    rows.sort(key=_sort_key)
    path = report_path()
    meta = {"site": f"Morning Job Radar {path.stem}", **meta,
            "missing_values": dataset.missing_counts(rows, COLUMNS)}
    dataset.write(path, meta, COLUMNS, rows)
    return write_html(path, open_browser=open_browser)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit("Usage: python tools/build_report.py reports/<date>.json [--open]")
    print(f"HTML: {write_html(Path(sys.argv[1]), open_browser='--open' in sys.argv)}")
