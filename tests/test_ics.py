from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from icalendar import Calendar

from holical import ics
from holical.build import build_year
from holical.config import CalendarConfig
from holical.model import Holiday, Kind

GOLDEN = Path(__file__).parent / "golden"
T0 = datetime(2026, 12, 30, 6, 0, tzinfo=UTC)
T1 = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)


def berlin_events(cal: CalendarConfig) -> list[Holiday]:
    return [h for y in (2026, 2027) for h in build_year(cal, y, None, None).holidays]


def test_golden_berlin(berlin: CalendarConfig) -> None:
    # Regenerate on intended changes: see tests/golden/README.md
    assert ics.render(berlin, berlin_events(berlin), {}, T0) == (GOLDEN / "berlin.ics").read_bytes()


def test_structure(berlin: CalendarConfig) -> None:
    cal = Calendar.from_ical(ics.render(berlin, berlin_events(berlin), {}, T0))
    assert cal["X-WR-CALNAME"] == "Feiertage Berlin"
    assert cal["X-WR-TIMEZONE"] == "Europe/Berlin"
    assert cal["VERSION"] == "2.0"
    assert isinstance(cal, Calendar)
    events = cal.events
    assert len(events) == 20
    for ev in events:
        start, end = ev.start, ev.end
        assert type(start) is date
        assert type(end) is date
        assert (end - start).days == 1
        assert ev["TRANSP"] == "TRANSPARENT"
        assert ev["UID"] == f"de/be/berlin/{start.isoformat()}@holical"
    assert b"\r\n" in ics.render(berlin, berlin_events(berlin), {}, T0)


def test_rebuild_is_byte_identical(berlin: CalendarConfig) -> None:
    first = ics.render(berlin, berlin_events(berlin), {}, T0)
    previous = ics.parse(first)[1]
    assert ics.render(berlin, berlin_events(berlin), previous, T1) == first


def test_changed_event_bumps_sequence_and_stamp(make_cal: object, berlin: CalendarConfig) -> None:
    d = date(2027, 1, 1)
    old = ics.parse(ics.render(berlin, [Holiday(d, "Neujahr", Kind.PUBLIC, True)], {}, T0))[1]
    new = ics.parse(ics.render(berlin, [Holiday(d, "Neujahr", Kind.PUBLIC)], old, T1))[1]
    (o,), (n,) = old.values(), new.values()
    assert o.summary == "Neujahr (vorläufig)"
    assert o.status == "TENTATIVE"
    assert (n.summary, n.status, n.sequence, n.dtstamp) == ("Neujahr", "CONFIRMED", 1, T1)


def test_pending_review_keeps_its_stamp(berlin: CalendarConfig) -> None:
    d = date(2027, 1, 1)
    published = ics.parse(ics.render(berlin, [Holiday(d, "Neujahr", Kind.PUBLIC)], {}, T0))[1]
    change = [Holiday(d, "Neujahrstag", Kind.PUBLIC)]
    pending = ics.parse(ics.render(berlin, change, published, T1))[1]
    later = datetime(2027, 3, 2, 6, 0, tzinfo=UTC)
    # Rebuilding the same pending change the next day reproduces the review PR byte for byte.
    assert ics.render(berlin, change, published, later, pending) == ics.render(
        berlin, change, published, T1
    )
    # A different change, or a stale pending feed, gets a fresh stamp.
    (n,) = ics.parse(
        ics.render(berlin, [Holiday(d, "Neujahr!", Kind.PUBLIC)], published, later, pending)
    )[1].values()
    assert (n.sequence, n.dtstamp) == (1, later)
    # Published moved on since the PR was opened: its sequence would no longer advance.
    moved = ics.parse(ics.render(berlin, [Holiday(d, "Neujahr?", Kind.PUBLIC)], published, T1))[1]
    (n,) = ics.parse(ics.render(berlin, change, moved, later, pending))[1].values()
    assert (n.sequence, n.dtstamp) == (2, later)


def test_read_missing_feed(tmp_path: Path) -> None:
    assert ics.read_feed(tmp_path / "nope.ics") == {}


def test_corrupt_previous_feed(tmp_path: Path, berlin: CalendarConfig) -> None:
    bad = tmp_path / "berlin.ics"
    bad.write_bytes(b"not a calendar")
    with pytest.raises(ics.FeedError, match=r"berlin\.ics"):
        ics.read_feed(bad)
    timed = ics.render(berlin, [Holiday(date(2027, 1, 1), "Neujahr", Kind.PUBLIC)], {}, T0)
    timed = timed.replace(b"DTSTART;VALUE=DATE:20270101", b"DTSTART:20270101T100000Z")
    bad.write_bytes(timed.replace(b"DTEND;VALUE=DATE:20270102", b"DTEND:20270101T110000Z"))
    with pytest.raises(ics.FeedError, match="all-day"):
        ics.read_feed(bad)
    bad.write_bytes(timed)  # DTSTART/DTEND of different types
    with pytest.raises(ics.FeedError, match="same type"):
        ics.read_feed(bad)


def test_duplicate_uid_is_rejected(berlin: CalendarConfig) -> None:
    feed = ics.render(berlin, [Holiday(date(2027, 1, 1), "Neujahr", Kind.PUBLIC)], {}, T0)
    start = feed.index(b"BEGIN:VEVENT")
    end = feed.index(b"END:VEVENT") + len(b"END:VEVENT\r\n")
    with pytest.raises(ics.FeedError, match="duplicate UID"):
        ics.parse(feed[:end] + feed[start:])


def test_unparsable_lines_are_rejected(berlin: CalendarConfig) -> None:
    # icalendar would skip them silently, hiding them from the diff.
    feed = ics.render(berlin, [Holiday(date(2027, 1, 1), "Neujahr", Kind.PUBLIC)], {}, T0)
    with pytest.raises(ics.FeedError, match="unparsable"):
        ics.parse(feed.replace(b"END:VEVENT", b"garbage\r\nEND:VEVENT"))
