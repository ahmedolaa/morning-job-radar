# Morning Job Radar: design brief

Decided with Ahmed, 2026-11-20 to 2026-11-21.

## Goal
Every morning at 9am, find new jobs that fit Ahmed, score each one against his CV with reasons, and save one report on his laptop to read before the 10am team meeting.

## What to look for
- IT Support
- AI Automation
- AI Content Creator
- Graduate trainee roles at Nigerian companies
- NGO roles

## Where
Remote, Maiduguri, or anywhere else in Nigeria (he would relocate). Not abroad.

## Sources (robots.txt checked 2026-11-20)
| Source | Covers | Rules |
|---|---|---|
| ReliefWeb (reliefweb.int/jobs) | NGO / humanitarian jobs in Nigeria | Job pages allowed; /search is blocked. The official API needs an approved appname (not requested yet). |
| MyJobMag (myjobmag.com) | Nigerian companies, graduate roles | Never use addresses with "?" (`Disallow: /*?`). Use category pages. |
| Remotive (remotive.com/api/remote-jobs) | Remote tech and AI jobs | Official API. Personal use only, link back to each job, never republish. |
| DailyRemote (dailyremote.com) | Remote jobs | Only /apply/ and checkout are blocked. |
| Ingawa Job Bank (jobbank.ingawafellowship.org/jobs) | Nigerian jobs. **Only graduate trainee titles are kept** ("Graduate Trainee", "Graduate Intern", "Trainee", "Entry level graduate programme"); all its other jobs are ignored. | Added 2026-11-27. No real robots.txt (the URL returns the app's HTML, so there are no rules); re-checked every run anyway. The page is a JavaScript app, so it is rendered and driven (search box, Next button, "Copy job link") in a headless browser using the scraper's render code. Public pages only: never call the site's hidden API directly. |

Not used: Jobberman (blocks /job/ pages and pagination), HotNigerianJobs (blocks AI bots such as ClaudeBot; we respect the owner's intent).

## Rules (same as the web scraper)
- Public pages only. No logins, no private APIs.
- Check robots.txt before every fetch. Honest User-Agent from `.env` (SCRAPER_CONTACT).
- 1.5 s delay between requests. Cache pages for 12 hours.
- Never invent a job or a detail. If a field is missing, leave it blank.
- No paid services (no Firecrawl) without Ahmed's OK.
- Reuse the existing scraper where it helps: https://github.com/ahmedolaa/wat-web-scraper (local copy: `Documents\Agentic worflow\WEBSITE SCRAPER`).

## Memory
Keep a file of jobs already shown (by link). Each morning, show only NEW jobs.

## Scoring
Claude reads each new job and compares it with Ahmed's CV (`Documents\Ahmed_Lateef_CV_Nov2026.html`):
- Match score from 0 to 100
- 1–2 lines on why (which CV experience fits, and what's missing)
- Sort the highest scores first

## Deadlines (added 2026-12-01)
The posted date is not the deadline. For every new job, the radar reads the application deadline wherever a public page or card shows one:
- **MyJobMag:** the job page.
- **ReliefWeb:** the "Closing date".
- **Ingawa:** the card's "Deadline".
- **Every source:** a sentence in the job text that labels a date as the deadline.

Rules:
- Jobs whose deadline has passed are dropped.
- The report shows "closes in X days" and flags jobs closing within 7 days.
- A job with no deadline listed is kept but marked "check deadline before applying".
- Deadlines are never guessed.

## Output
One HTML report in `reports/` named by date, e.g. `reports/2026-11-21.html`, opened in a browser. Each job shows title, company, location, source, posted date, score, reason and a link.

## Cover letters
None by default. Ahmed asks for one when he wants it. He always reviews and sends applications himself; the radar never applies to anything.

## Schedule
A local scheduled task at 9am WAT every day. The laptop is often off, so if a run was missed, it runs as soon as the laptop is back on.

## Done when
- One run produces a report with real, new jobs from at least 3 of the 4 sources.
- A second run on the same day shows no repeated jobs.
- Every job links back to its source, and none are invented.
- The scheduled task runs at 9am (or catches up after the laptop was off).
