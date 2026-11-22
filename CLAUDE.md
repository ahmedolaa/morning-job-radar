# Agent Instructions: Morning Job Radar

You're working inside the **WAT framework** (Workflows, Agents, Tools): AI handles reasoning, deterministic scripts handle execution.

- **Workflows** (`workflows/`): markdown SOPs. Start with `workflows/morning_job_radar.md`.
- **Agent** (you): read the workflow, run the tools in order, handle failures, ask when unsure.
- **Tools** (`tools/`): Python scripts that do the work. Secrets and paths live in `.env` only.

`DESIGN.md` is the brief agreed with Ahmed. Its rules are binding.

## How to operate
1. **Look for existing tools first.** Network politeness comes from the WAT web scraper (`WAT_SCRAPER_DIR` in `.env`), imported through `tools/lib/fetch.py`. Don't rewrite it. If it needs a change, make a small, backward-compatible one in the scraper repo, on a branch, and tell Ahmed.
2. **Rules that never bend:**
   - Public pages only.
   - Robots.txt is checked before every fetch. Never work around a block.
   - Honest User-Agent, 1.5 s delay, 12 h cache.
   - Never invent a job or a detail: blank stays blank.
   - No paid services (e.g. Firecrawl) without Ahmed's OK.
   - Never apply to anything.
3. **When something fails**, read the error, fix the tool, retest by hand, and add what you learned to the workflow's *Lessons* section. Don't create or overwrite workflows without asking.
4. **Scoring** uses `claude -p` on Ahmed's subscription. Don't switch it to the paid API without asking.

## Layout
```
tools/run_radar.py      one command, end to end
tools/sources/*.py      one module per job site (each runnable on its own for hand tests)
tools/filter_jobs.py    track + location rules (driven by config/search.json)
tools/seen.py           memory of jobs already shown (data/seen_jobs.json)
tools/score_jobs.py     CV vs job scoring via claude -p
tools/build_report.py   reports/<date>.html via the scraper's HTML exporter
tools/lib/              fetch wrapper + Job helpers (named lib, not common, so the scraper's `common` package is not shadowed)
config/search.json      keywords, locations, source pages: edit here, not in code
.tmp/                   disposable: page cache, CV text, filtered-out sample
```
