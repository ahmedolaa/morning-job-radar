"""Score jobs against Ahmed's CV with Claude Code headless (`claude -p`).

Runs on the existing Claude subscription (no API key). Claude gets no tools,
only the CV text and the job text, and must answer in a fixed JSON schema.
Every job must come back with an integer score 0-100 and a 1-2 line reason;
if a batch fails twice, those jobs stay "not scored" (never a made-up score).

Hand test:  python tools/score_jobs.py            (scores 3 sample jobs)
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bs4 import BeautifulSoup  # noqa: E402

from lib.fetch import ROOT  # noqa: E402  (also loads .env)
from lib.jobs import Job, clean_text  # noqa: E402

TMP = ROOT / ".tmp"
CV_CACHE = TMP / "cv.txt"
BATCH = 8
DESC_LIMIT = 1500
MODEL = os.getenv("RADAR_SCORING_MODEL", "sonnet")
TIMEOUT = 300

SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "score": {"type": "integer", "minimum": 0, "maximum": 100},
                    "reason": {"type": "string"},
                },
                "required": ["id", "score", "reason"],
            },
        }
    },
    "required": ["results"],
}

INSTRUCTIONS = """You are screening job adverts for one candidate. Compare each job with the candidate's CV below.

For every job give:
- score: integer 0-100 for how well the candidate fits (skills, experience, level, location).
  90-100 near-perfect fit; 70-89 strong; 50-69 partial; 30-49 weak; 0-29 poor.
  Heavily penalise roles needing many years of experience or skills the CV does not show.
- reason: 1-2 short sentences: which CV experience fits, and what is missing.

Location: the candidate accepts remote work and will relocate anywhere in Nigeria, so do NOT count a Nigerian city
against a job. Only count location against a job if it is restricted to people outside Nigeria.

Rules: use ONLY facts written in the CV and the job text. Do not invent skills, employers or requirements.
If the job text is too thin to judge, say so in the reason and score conservatively.
Return one result per job id, using the exact ids given.

=== CANDIDATE CV ===
{cv}

=== JOBS ===
{jobs}
"""


def cv_text() -> str:
    cv_path = Path(os.getenv("CV_PATH", ""))
    if not cv_path.is_file():
        raise SystemExit(f"CV_PATH in .env does not point to a file: {cv_path}")
    if CV_CACHE.exists() and CV_CACHE.stat().st_mtime >= cv_path.stat().st_mtime:
        return CV_CACHE.read_text(encoding="utf-8")
    soup = BeautifulSoup(cv_path.read_text(encoding="utf-8", errors="replace"), "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    lines = [clean_text(x) for x in soup.get_text("\n").splitlines()]
    text = "\n".join(x for x in lines if x)
    TMP.mkdir(parents=True, exist_ok=True)
    CV_CACHE.write_text(text, encoding="utf-8")
    return text


def _job_block(i, j: Job) -> str:
    parts = [f"[id {i}] {j.title}", f"Company: {j.company or 'not stated'}",
             f"Location: {j.location or 'not stated'}", f"Source: {j.source}"]
    for k in ("years_of_experience", "type", "career_category", "salary"):
        if j.extra.get(k):
            parts.append(f"{k.replace('_', ' ').capitalize()}: {j.extra[k]}")
    parts.append("Text: " + (clean_text(j.description, DESC_LIMIT) or "(no description on the listing)"))
    return "\n".join(parts)


def _claude(prompt: str) -> dict:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("`claude` command not found on PATH")
    cmd = [exe, "-p", "--output-format", "json", "--model", MODEL, "--tools", "",
           "--no-session-persistence", "--json-schema", json.dumps(SCHEMA)]
    TMP.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                       timeout=TIMEOUT, cwd=TMP)
    if r.returncode != 0:
        raise RuntimeError(f"claude exited {r.returncode}: {(r.stderr or r.stdout)[:300]}")
    env = json.loads(r.stdout)
    if env.get("is_error"):
        raise RuntimeError(f"claude error: {str(env.get('result'))[:300]}")
    data = env.get("structured_output")
    if data is None:                       # fall back to parsing the text result
        txt = (env.get("result") or "").strip().strip("`")
        txt = txt[txt.find("{"): txt.rfind("}") + 1]
        data = json.loads(txt)
    return data


def _validate(data, ids):
    out = {}
    for r in data.get("results", []):
        i, s, why = r.get("id"), r.get("score"), clean_text(r.get("reason"))
        if i in ids and isinstance(s, int) and 0 <= s <= 100 and why and i not in out:
            out[i] = (s, why)
    missing = set(ids) - set(out)
    if missing:
        raise ValueError(f"missing or invalid results for ids {sorted(missing)}")
    return out


def score(jobs: list[Job], log=print) -> dict:
    """Sets job.extra['score'] / ['reason'] in place. Returns stats."""
    cv = cv_text()
    stats = {"scored": 0, "failed": 0}
    for start in range(0, len(jobs), BATCH):
        batch = jobs[start:start + BATCH]
        ids = list(range(1, len(batch) + 1))
        prompt = INSTRUCTIONS.replace("{cv}", cv).replace(
            "{jobs}", "\n\n".join(_job_block(i, j) for i, j in zip(ids, batch)))
        result, err = None, None
        for attempt in (1, 2):
            try:
                result = _validate(_claude(prompt), ids)
                break
            except Exception as e:  # noqa: BLE001 - any failure -> retry once, then "not scored"
                err = e
                log(f"  scoring batch {start // BATCH + 1} attempt {attempt} failed: {e}")
        for i, j in zip(ids, batch):
            if result:
                j.extra["score"], j.extra["reason"] = result[i]
                stats["scored"] += 1
            else:
                j.extra["score"], j.extra["reason"] = None, f"Not scored ({str(err)[:80]})"
                stats["failed"] += 1
        log(f"  scored {min(start + BATCH, len(jobs))}/{len(jobs)}")
    return stats


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    from sources._cli import load_config
    from lib.fetch import get_fetcher
    from sources import reliefweb, myjobmag
    f = get_fetcher()
    cfg = load_config()
    sample = reliefweb.fetch_jobs(f, cfg)[:1] + myjobmag.fetch_jobs(f, cfg)[:2]
    print(f"CV text: {len(cv_text())} chars. Scoring {len(sample)} sample jobs with model '{MODEL}'...")
    print(score(sample))
    for j in sample:
        print(f"- {j.extra['score']:>3}  {j.title} | {j.company}\n       {j.extra['reason']}")
