"""Regenerate golden files. Review `git diff tests/golden` before committing."""

from datetime import UTC, datetime
from pathlib import Path

from holical import ics
from holical.build import build_year
from holical.config import CalendarConfig

T0 = datetime(2026, 12, 30, 6, 0, tzinfo=UTC)  # must match tests/test_ics.py

cal = CalendarConfig(
    id="berlin",
    name="Feiertage Berlin",
    place="Berlin",
    country="DE",
    subdiv="BE",
    language="de",
    timezone="Europe/Berlin",
)
events = [h for y in (2026, 2027) for h in build_year(cal, y, None, None).holidays]
(Path(__file__).parent / "berlin.ics").write_bytes(ics.render(cal, events, {}, T0))
