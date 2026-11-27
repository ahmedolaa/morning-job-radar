"""Keep only jobs that match one of Ahmed's tracks AND a location he accepts.

Location rule (DESIGN.md): remote, Maiduguri, or anywhere in Nigeria. Not abroad.
- Nigerian city/state named in location (or, if location is blank, in the text) -> keep
- Remote and open to Nigeria (Worldwide / Africa / EMEA / ...) -> keep
- Everything else (e.g. "USA", "United Kingdom") -> drop
"""

import re
from collections import Counter
from datetime import date, timedelta


def _rx(words):
    return re.compile(r"\b(" + "|".join(words) + r")\b", re.I)


class SourceRule:
    """A source's own title + age rule (config sources.<key>):
    only_titles (keep if any matches), exclude_titles (drop if any matches),
    max_age_days (drop if posted longer ago; a blank date is kept).
    Shared by the source module (to skip work on jobs that won't be kept)
    and by JobFilter, so both always apply the same rule."""

    def __init__(self, config, key):
        c = config["sources"].get(key, {})
        join = lambda ws: re.compile("|".join(f"(?:{w})" for w in ws), re.I) if ws else None
        self.include = join(c.get("only_titles"))
        self.exclude = join(c.get("exclude_titles"))
        self.max_age_days = c.get("max_age_days")

    def title_ok(self, title) -> bool:
        t = title or ""
        return bool(self.include and self.include.search(t)) and not (self.exclude and self.exclude.search(t))

    def too_old(self, posted_iso, today=None) -> bool:
        if not self.max_age_days or not posted_iso:
            return False
        today = today or date.today()
        return date.fromisoformat(posted_iso) < today - timedelta(days=self.max_age_days)


class JobFilter:
    # Sources with their own title + age rule (see SourceRule). For these, ONLY
    # that rule decides; the general track keywords are ignored.
    TITLE_ONLY = {"Ingawa Job Bank": ("ingawa", "Graduate trainee")}
    # Nigerian job sites where a blank location still means Nigeria.
    BLANK_IS_NIGERIA = {"Ingawa Job Bank"}

    def __init__(self, config):
        self.tracks = {name: _rx(words) for name, words in config["tracks"].items()}
        self.title_only = {}
        for source, (key, track) in self.TITLE_ONLY.items():
            rule = SourceRule(config, key)
            if rule.include:
                self.title_only[source] = (rule, track)
        loc = config["location"]
        self.nigeria = _rx([re.escape(w) for w in loc["nigeria_words"]])
        self.remote_ok = _rx([re.escape(w) for w in loc["remote_ok_words"]])
        self.remote = _rx([re.escape(w) for w in loc["remote_words"]])

    def tracks_for(self, job):
        if job.source in self.title_only:
            rule, track = self.title_only[job.source]
            return [track] if rule.title_ok(job.title) else []
        found =[name for name, rx in self.tracks.items() if rx.search(job.title or "")]
        if not found:
            text = job.description or ""
            found = [name for name, rx in self.tracks.items() if len(rx.findall(text)) >= 2]
        hint = job.extra.get("track_hint")
        if hint and hint not in found:
            found.append(hint)
        return found

    # Sources whose listings are Nigeria-only by construction: MyJobMag (Nigerian
    # site; "All" / "Niger" there mean Nigerian locations) and ReliefWeb (we read
    # its Nigeria listing; "Cameroon + 2 more" there includes Nigeria).
    NIGERIA_SOURCES = {"MyJobMag", "ReliefWeb"}
    COUNTRY_NOT_REGION = re.compile(r"south africa", re.I)

    def location_ok(self, job):
        loc = job.location or ""
        if job.source in self.NIGERIA_SOURCES or self.nigeria.search(loc):
            return True, "Nigeria"
        if not loc and job.source in self.BLANK_IS_NIGERIA:
            return True, "Nigeria"
        if job.remote or self.remote.search(loc):
            region = self.COUNTRY_NOT_REGION.sub("", loc)
            if not loc or self.remote_ok.search(region) or loc.strip().lower() == "remote":
                return True, "Remote"
            return False, f"remote but limited to {loc}"
        return False, f"location {loc or 'unknown'}"

    def apply(self, jobs):
        kept, dropped = [], []
        for j in jobs:
            tracks = self.tracks_for(j)
            ok, where = self.location_ok(j)
            rule = self.title_only.get(j.source, (None,))[0]
            if not tracks:
                dropped.append((j, "no matching track"))
            elif rule and rule.too_old(j.posted):
                dropped.append((j, f"posted more than {rule.max_age_days} days ago"))
            elif not ok:
                dropped.append((j, where))
            else:
                j.extra["tracks"] = tracks
                j.extra["where"] = where
                kept.append(j)
        reasons = Counter(r if r == "no matching track" or r.startswith("posted more than") else "location"
                          for _, r in dropped)
        return kept, dropped, dict(reasons)
