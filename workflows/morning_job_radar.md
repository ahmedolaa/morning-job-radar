# Workflow: Morning Job Radar

## Objective
Find **new** jobs that fit Ahmed, score each one against his CV with a short reason, and write one dated HTML report to `reports/` for him to read before the 10am meeting. The radar never applies to anything.

## Inputs (in `.env`)
| Variable | What |
|---|---|
| `SCRAPER_CONTACT` | Contact shown in the User-Agent (honest bot identity) |
| `WAT_SCRAPER_DIR` | Path to the `WEBSITE SCRAPER` project (the polite fetcher is imported from there) |
| `CV_PATH` | Ahmed's CV (HTML). Text is cached in `.tmp/cv.txt` and refreshed when the file changes |
| `RADAR_SCORING_MODEL` | Optional. Model alias for `claude -p` (default `sonnet`) |

Search terms, locations and source pages are in `config/search.json`.

## Run
```
.venv\Scripts\python tools\run_radar.py                 # normal morning run (opens the report)
.venv\Scripts\python tools\run_radar.py --no-score --dry-run --no-open   # quick test: no Claude, no memory update
.venv\Scripts\python tools\run_radar.py --sources reliefweb,myjobmag     # only some sources
```
Hand-test one piece:
```
.venv\Scripts\python tools\sources\remotive.py      (or myjobmag / dailyremote / reliefweb)
.venv\Scripts\python tools\score_jobs.py            scores 3 sample jobs
```

## Schedule (Windows Task Scheduler)
- **Task "Morning Job Radar"** runs daily at 09:00 (the laptop is on WAT, UTC+1).
  - "Run as soon as possible after a missed start" is on. A missed run starts once, when the laptop is back on and Ahmed is logged in.
  - Starts and keeps running on battery.
  - 1 h time limit, and only one copy runs at a time.
  - Runs only while Ahmed is logged in (needed for the browser and the `claude` login).
- **Chain:** `wscript.exe run_radar_hidden.vbs` (no window) → `run_radar.cmd` (adds the npm and node folders to PATH, runs Python with `-u`) → `tools\run_radar.py`. The log is `.tmp\scheduler.log`.
- **Check it exists:** `Get-ScheduledTask -TaskName "Morning Job Radar" | Get-ScheduledTaskInfo`, or open Task Scheduler and find it in the Library.
- **Run it now:** `Start-ScheduledTask -TaskName "Morning Job Radar"`.
- **Remove it:** `Unregister-ScheduledTask -TaskName "Morning Job Radar"`.
- **Task history:** it's off on this laptop, so `.tmp\scheduler.log` is the record of what ran.
- **Result 0 isn't proof:** `LastTaskResult 0` alone doesn't prove the radar ran. Confirm a new "run start" line in the log.

## What happens
1. **Fetch.** Each source runs on its own, so one failure never stops the run. Failed sources are retried once after 30 s with a fresh fetcher, which re-reads robots.txt.
2. **Filter** (`filter_jobs.py`).
   - A job must match a track (title, or two hits in the description), or come from an NGO listing.
   - It must also be in Nigeria, or remote and open to Nigeria (Worldwide / Africa / EMEA …).
   - A sample of dropped jobs goes to `.tmp/filtered_out.json` for tuning.
3. **Dedupe** by canonical link and by title + company, then keep only jobs **not** in `data/seen_jobs.json`.
4. **Score** (`score_jobs.py`).
   - Sends batches of 8 to `claude -p` with no tools and a JSON schema. A score is 0–100 plus a 1–2 line reason.
   - A failed batch is retried once. If it fails again, those jobs show "Not scored" and never get an invented score.
   - Takes about 40 s per batch.
5. **Report** (`build_report.py`).
   - "Best matches" lists jobs scoring 50+, highest first. Any "Not scored" jobs come right after. Jobs under 50 sit in a collapsed **Weak matches** section at the bottom, closed by default.
   - Styling reuses the scraper's `export_html_report.py` CSS. The scraper's exporter draws a single table, so it couldn't hold the collapsed section.
   - Rebuild a report's HTML from its JSON without fetching or scoring: `python tools\build_report.py reports\<date>.json`.
   - Output is `reports/YYYY-MM-DD.html` (+ `.json`). Later runs the same day write `-run2`, `-run3` …, so the morning report is never overwritten.
6. **Memory.** Jobs go into `data/seen_jobs.json` **after** the report is written (skipped with `--dry-run`).

Exit codes: `0` ok · `1` report could not be written · `2` every source failed.

## Sources and their rules (robots.txt re-checked 2026-11-22)
| Source | How we read it | Rules |
|---|---|---|
| ReliefWeb | `reliefweb.int/jobs?advanced-search=(C175)` (Nigeria), first page only, plus each new job's page | `/search`, `/*/rss.xml` and `/*&page=*` are blocked. The API needs an approved appname (not requested) |
| MyJobMag | Category pages in `config/search.json`, path pagination `/<page>/2` | **Never** an address with `?` (`Disallow: /*?`). The tool asserts this |
| Remotive | Category RSS feeds `remotive.com/remote-jobs/feed/<category>` | **`/api/*` and `/*search=` are disallowed in robots.txt**, so the API in DESIGN.md is not used. Personal use only, every job links back to Remotive, never republish |
| DailyRemote | `/remote-worldwide-jobs?page=1..4` + category pages, keeping only Worldwide/Africa/Nigeria | Only `/apply/`, `/resume-builder/` and checkout are blocked |

Not used: Jobberman (blocks job pages), HotNigerianJobs (blocks AI bots).

## Troubleshooting
- **A source shows FAILED in the report.**
  - Read the message.
  - `RobotsBlocked`: either robots.txt changed (re-read it and update this table, never work around it) or robots.txt was unreachable twice.
  - `BotBlocked`: the site served a challenge. Don't fake a browser; tell Ahmed.
- **0 jobs from a source with no error.** The site's HTML changed. Run the source tool by hand, open a cached page in `.tmp/cache/`, and fix the selectors.
- **"Not scored".** Check that `claude` is on PATH and logged in (`claude -p "hi"`).
- **Want to see everything again.** Delete or rename `data/seen_jobs.json`.

## Lessons
- 2026-11-22: Remotive's robots.txt disallows `/api/*`. We switched to its public category RSS feeds, which give title, company, location, date, link and full description.
- 2026-11-22: The radar's helper package is `tools/lib`, not `tools/common`. A `common` package would shadow the scraper's `common` and break the import.
- 2026-11-22: DailyRemote's robots.txt timed out once. That correctly counts as disallow-all (RFC 9309), so the run now retries failed sources once after 30 s.
- 2026-11-22: On MyJobMag, a location of "All" or "Niger" (Niger State) still means Nigeria. ReliefWeb's "Cameroon + 2 more" comes from the Nigeria listing, so it includes Nigeria. Both sources count as Nigeria by construction.
- 2026-11-22: The first scheduled run used a visible `cmd` window and ended with `0xC000013A` (console closed or Ctrl+C). We switched to a hidden launcher.
- 2026-11-23: `conhost.exe --headless` as the task action exits without running anything, yet reports result 0. A `wscript` + `.vbs` launcher (window style 0, waits for exit) works.
- 2026-11-23: Catch-up confirmed: the laptop was off at 09:00, and the task started at 10:03 when it came back on.
- 2026-11-22: Many DailyRemote jobs hide the company ("Company hidden"). The company is left blank, never guessed.
