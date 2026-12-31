from __future__ import annotations

import requests

from holical.config import CalendarConfig
from holical.sources.base import OfficialYear, Source, SourceError
from holical.sources.catalonia import CataloniaSource

__all__ = ["OfficialYear", "Source", "SourceError", "make_source"]


def make_source(cal: CalendarConfig, session: requests.Session) -> Source | None:
    if cal.source is None:
        return None
    match cal.source.name:
        case "catalonia":
            return CataloniaSource(cal.source.municipality, cal.place, session)
