"""Shared hand-test CLI for source modules: python tools/sources/<name>.py"""

import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def load_config() -> dict:
    return json.loads((TOOLS.parent / "config" / "search.json").read_text(encoding="utf-8"))


def run(fetch_jobs, name: str):
    from lib.fetch import get_fetcher
    sys.stdout.reconfigure(encoding="utf-8")
    f = get_fetcher()
    jobs = fetch_jobs(f, load_config())
    print(f"\n{name}: {len(jobs)} jobs  (requests {f.requests_made}, cache hits {f.cache_hits})")
    for j in jobs[:3]:
        d = j.to_dict()
        d["description"] = (d["description"] or "")[:160]
        print(json.dumps(d, ensure_ascii=False, indent=2))
    blanks = {k: sum(1 for j in jobs if getattr(j, k) in (None, "")) for k in ("company", "location", "posted", "description")}
    print("blank fields:", blanks)
