"""Every configured calendar must build cleanly for the coming years.

Catches `holidays` upgrades that drop a region, a translation, or produce an
implausible number of days, long before those years are published.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from holical.build import build_year
from holical.config import CalendarConfig, load_config
from holical.sources.base import OfficialYear

CONFIG = load_config(Path(__file__).parent.parent / "calendars.yaml")
YEARS = range(CONFIG.start_year, CONFIG.start_year + 7)


class Unpublished:
    def fetch(self, year: int) -> OfficialYear:
        return OfficialYear(public=None, local=None)

    def local_name(self) -> str:
        return "unused"


@pytest.mark.parametrize("cal", CONFIG.calendars, ids=lambda c: c.id)
@pytest.mark.parametrize("year", YEARS)
def test_calendar_builds(cal: CalendarConfig, year: int) -> None:
    source = Unpublished() if cal.source else None
    r = build_year(cal, year, source, None)
    assert r.warnings == []
    assert r.provisional == (source is not None)
    names = [h.name for h in r.holidays]
    assert len(set(names)) == len(names), "two holidays with the same name"
    # The library's own Christmas is always there; guards against an empty calendar.
    assert date(year, 12, 25) in {h.date for h in r.holidays}
