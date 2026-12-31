"""Deterministic iCalendar (RFC 5545) rendering.

Unchanged events keep their DTSTAMP and SEQUENCE from the previously published
feed, so rebuilding identical data yields byte-identical output. Changed events
get SEQUENCE+1 so subscribed clients update them in place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from icalendar import Calendar, Event

from holical.config import CalendarConfig
from holical.model import PROVISIONAL_LABEL, Holiday

PRODID = "-//holical//holical//EN"
REFRESH = timedelta(days=1)


class FeedError(Exception):
    """A previously published feed can't be read."""


@dataclass(frozen=True, slots=True)
class PublishedEvent:
    uid: str
    start: date
    summary: str
    status: str
    sequence: int
    dtstamp: datetime
    categories: tuple[str, ...] = ()
    # Every other property and subcomponent, minus bookkeeping (DTSTAMP, LAST-MODIFIED,
    # SEQUENCE); a change here is unexpected and must not slip through the diff unseen.
    other: tuple[str, ...] = ()

    def content(self) -> tuple[str, str, tuple[str, ...]]:
        """Everything that, when changed, must reach subscribers (UID fixes the date)."""
        return self.summary, self.status, self.categories


def uid(cal_key: str, d: date) -> str:
    return f"{cal_key}/{d.isoformat()}@holical"


def summary(cal: CalendarConfig, h: Holiday) -> str:
    return f"{h.name} ({PROVISIONAL_LABEL[cal.language]})" if h.provisional else h.name


# Properties covered by PublishedEvent's named fields (only the first, parameterless
# occurrence: repeats and parameters are not captured there) and bookkeeping.
_NAMED_EVENT_PROPS = frozenset({"UID", "SUMMARY", "STATUS", "CATEGORIES"})
_SKIPPED_EVENT_PROPS = frozenset({"BEGIN", "END", "DTSTAMP", "LAST-MODIFIED", "SEQUENCE"})


def parse(content: bytes) -> tuple[dict[str, str], dict[str, PublishedEvent]]:
    try:
        cal = Calendar.from_ical(content)
    except ValueError as e:
        raise FeedError(f"invalid iCalendar data: {e}") from e
    if not isinstance(cal, Calendar):
        raise FeedError("expected a single VCALENDAR")
    # icalendar skips unparsable lines; anything it skipped would be invisible to the diff.
    if errors := [e for c in cal.walk() for e in c.errors]:
        raise FeedError(f"unparsable content: {errors}")
    events: dict[str, PublishedEvent] = {}
    try:
        for ev in cal.events:
            start, stamp = ev.start, ev.DTSTAMP
            if isinstance(start, datetime) or stamp is None:
                raise FeedError(f"{ev.uid}: expected an all-day event with DTSTAMP")
            if ev.uid in events:
                raise FeedError(f"{ev.uid}: duplicate UID")
            published = PublishedEvent(
                uid=ev.uid,
                start=start,
                summary=ev.summary or "",
                status=str(ev.status or "CONFIRMED"),
                sequence=ev.sequence,
                dtstamp=stamp,
                categories=tuple(sorted(str(c) for c in ev.categories)),
                other=_other(ev),
            )
            events[published.uid] = published
    except ValueError as e:  # icalendar raises InvalidCalendar(ValueError)
        raise FeedError(str(e)) from e
    # Every calendar-level property (with parameters) and non-event component, so any
    # change is seen.
    header: dict[str, str] = {}
    for k, v in cal.property_items(recursive=False):
        if k not in ("BEGIN", "END"):
            line = str(cal.content_line(k, v))
            header[k] = "\n".join(filter(None, (header.get(k), line)))
    for sub in cal.subcomponents:
        if (name := str(sub.name)) != "VEVENT":
            header[name] = "\n".join(filter(None, (header.get(name), _text(sub))))
    return header, events


def _other(ev: Event) -> tuple[str, ...]:
    named: set[str] = set()
    lines = []
    for k, v in ev.property_items(recursive=False):
        if k in _SKIPPED_EVENT_PROPS:
            continue
        if k in _NAMED_EVENT_PROPS and k not in named and not getattr(v, "params", None):
            named.add(k)
            continue
        lines.append(str(ev.content_line(k, v)))
    return tuple(sorted(lines + [_text(sub) for sub in ev.subcomponents]))


def _text(value: Any) -> str:
    raw = value.to_ical() if hasattr(value, "to_ical") else value
    return raw.decode() if isinstance(raw, bytes) else str(raw)


def read_feed(path: Path) -> dict[str, PublishedEvent]:
    if not path.exists():
        return {}
    try:
        return parse(path.read_bytes())[1]
    except FeedError as e:
        raise FeedError(f"{path}: {e}") from e


def render(
    cal: CalendarConfig,
    holidays: list[Holiday],
    previous: dict[str, PublishedEvent],
    now: datetime,
    pending: dict[str, PublishedEvent] | None = None,
) -> bytes:
    """`pending` holds the feed of an open review PR: an event that already matches it
    keeps its stamp and sequence, so re-running the build doesn't churn the PR."""
    now = now.astimezone(UTC).replace(microsecond=0)
    out = Calendar()
    out.add("prodid", PRODID)
    out.add("version", "2.0")
    out.add("calscale", "GREGORIAN")
    out.add("method", "PUBLISH")
    out.add("name", cal.name)
    out.add("x-wr-calname", cal.name)
    out.add("x-wr-timezone", cal.timezone)
    out.add("refresh-interval", REFRESH, parameters={"VALUE": "DURATION"})
    out.add("x-published-ttl", "PT24H")  # vendor hint used by Apple/Google/Outlook

    for h in sorted(holidays, key=lambda h: h.date):
        event_uid = uid(cal.key, h.date)
        title = summary(cal, h)
        status = "TENTATIVE" if h.provisional else "CONFIRMED"
        fields = (title, status, (h.kind.value,))
        prev = previous.get(event_uid)
        pend = (pending or {}).get(event_uid)
        if prev is not None and prev.content() == fields:
            sequence, stamp = prev.sequence, prev.dtstamp
        elif (
            pend is not None
            and pend.content() == fields
            and (prev is None or pend.sequence > prev.sequence)
        ):
            sequence, stamp = pend.sequence, pend.dtstamp
        else:
            sequence, stamp = (prev.sequence + 1 if prev else 0), now

        ev = Event()
        ev.add("uid", event_uid)
        ev.add("dtstamp", stamp)
        ev.add("last-modified", stamp)
        ev.add("dtstart", h.date)
        ev.add("dtend", h.date + timedelta(days=1))
        ev.add("summary", title)
        ev.add("status", status)
        ev.add("transp", "TRANSPARENT")
        ev.add("sequence", sequence)
        ev.add("categories", [h.kind.value])
        out.add_component(ev)
    content: bytes = out.to_ical()
    return content
