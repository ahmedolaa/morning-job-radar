"""Polite fetching for the radar, reusing the WAT web scraper's PoliteFetcher.

Everything about politeness (robots.txt on every request, honest User-Agent
from SCRAPER_CONTACT, 1.5 s per-host delay, retries, 12 h cache, login /
bot-wall detection) lives in the scraper. This module only points it at the
radar's own cache folder.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
# Load the radar's .env FIRST: load_dotenv never overrides variables that are
# already set, so these values win over the scraper's own .env.
load_dotenv(ROOT / ".env")

_scraper = os.getenv("WAT_SCRAPER_DIR", "").strip()
if not _scraper or not (Path(_scraper) / "tools" / "common" / "http.py").exists():
    raise SystemExit(
        "WAT_SCRAPER_DIR in .env must point to the WEBSITE SCRAPER folder "
        f"(got {_scraper!r})."
    )
# Add <scraper>/tools, never <scraper>/tools/common: common/http.py would
# shadow the standard-library 'http' module and break requests.
_tools = str(Path(_scraper) / "tools")
if _tools not in sys.path:
    sys.path.insert(1, _tools)

from common.http import (  # noqa: E402  (scraper package)
    BotBlocked,
    FetchFailed,
    LoginRequired,
    PoliteFetcher,
    RobotsBlocked,
    ScrapeStop,
)

CACHE_DIR = ROOT / ".tmp" / "cache"
JSON_HEADERS = {"Accept": "application/json"}


def get_fetcher(log=print, use_cache: bool = True) -> PoliteFetcher:
    return PoliteFetcher(delay=1.5, use_cache=use_cache, log=log, cache_dir=CACHE_DIR)


__all__ = [
    "get_fetcher", "JSON_HEADERS", "ROOT",
    "ScrapeStop", "RobotsBlocked", "BotBlocked", "LoginRequired", "FetchFailed",
]
