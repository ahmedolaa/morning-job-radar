"""Keep only jobs that match one of Ahmed's tracks AND a location he accepts.

Location rule (DESIGN.md): remote, Maiduguri, or anywhere in Nigeria. Not abroad.
- Nigerian city/state named in location (or, if location is blank, in the text) -> keep
- Remote and open to Nigeria (Worldwide / Africa / EMEA / ...) -> keep
- Everything else (e.g. "USA", "United Kingdom") -> drop
"""

import re
from collections import Counter


def _rx(words):
    return re.compile(r"\b(" + "|".join(words) + r")\b", re.I)


class JobFilter:
    # Sources with their own title-only rule (config sources.<key>.only_titles).
    # For these, ONLY that rule decides; the general track keywords are ignored.
    TITLE_ONLY = {"Ingawa Job Bank": ("ingawa", "Graduate trainee")}
    # Nigerian job sites where a blank location still means Nigeria.
    BLANK_IS_NIGERIA = {"Ingawa Job Bank"}

    def __init__(self, config):
        self.tracks = {name: _rx(words) for name, words in config["tracks"].items()}
        self.title_only = {}
        for source, (key, track) in self.TITLE_ONLY.items():
            words = config["sources"].get(key, {}).get("only_titles")
            if words:
                self.title_only[source] = (re.compile("|".join(f"(?:{w})" for w in words), re.I), track)
        loc = config["location"]
        self.nigeria = _rx([re.escape(w) for w in loc["nigeria_words"]])
        self.remote_ok = _rx([re.escape(w) for w in loc["remote_ok_words"]])
        self.remote = _rx([re.escape(w) for w in loc["remote_words"]])

    def tracks_for(self, job):
        if job.source in self.title_only:
            rx, track = self.title_only[job.source]
            return [track] if rx.search(job.title or "") else []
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
            if not tracks:
                dropped.append((j, "no matching track"))
            elif not ok:
                dropped.append((j, where))
            else:
                j.extra["tracks"] = tracks
                j.extra["where"] = where
                kept.append(j)
        reasons = Counter("location" if r != "no matching track" else r for _, r in dropped)
        return kept, dropped, dict(reasons)
