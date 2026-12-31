"""Assemble each calendar from its sources, validate, and render the feeds."""

from __future__ import annotations

import dataclasses
import html
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import requests

from holical import ics, validate
from holical.config import (
    AddEntry,
    CalendarConfig,
    CalendarOverride,
    Config,
    ConfigError,
    load_overrides,
)
from holical.model import Holiday, Kind
from holical.sources import Source, library, make_source
from holical.validate import ValidationFailed


@dataclass
class YearResult:
    holidays: list[Holiday]
    warnings: list[str] = field(default_factory=list)
    missing_local: bool = False
    provisional: bool = False


@dataclass
class Report:
    warnings: list[str] = field(default_factory=list)
    missing_local: list[tuple[str, int]] = field(default_factory=list)
    provisional: list[tuple[str, int]] = field(default_factory=list)
    # (calendar id, year, public holidays, local holidays)
    counts: list[tuple[str, int, int, int]] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), indent=2, ensure_ascii=False) + "\n"

    def to_markdown(self) -> str:
        missing, provisional = set(self.missing_local), set(self.provisional)
        lines = ["| Feed | Year | Public | Local | Status |", "|---|---|---|---|---|"]
        for cal_id, year, public, local in self.counts:
            notes = []
            if (cal_id, year) in provisional:
                notes.append("provisional")
            if (cal_id, year) in missing:
                notes.append("local not published")
            status = ", ".join(notes) or "confirmed"
            lines.append(f"| {cal_id} | {year} | {public} | {local} | {status} |")
        lines += [f"\n> ⚠️ {w}" for w in self.warnings]
        return "\n".join(lines) + "\n"


def build_year(
    cal: CalendarConfig, year: int, source: Source | None, override: CalendarOverride | None
) -> YearResult:
    override = override or CalendarOverride()
    public = library.public_holidays(cal, year)
    result = YearResult(holidays=[])
    if names := library.untranslated(cal, year):
        result.warnings.append(f"{cal.key} {year}: possibly untranslated names: {names}")

    official = source.fetch(year) if source else None
    result.provisional = official is not None and official.public is None
    items = {d: Holiday(d, n, Kind.PUBLIC, result.provisional) for d, n in public.items()}

    # Public-holiday corrections apply before the official cross-check, so an override
    # can fix a library that lags behind the official calendar.
    pending_removes = []
    for d in override.remove:
        if d in items:
            del items[d]
        else:
            pending_removes.append(d)
    # Hand-added public days share the year's status: confirmed only once official.
    public_adds = [a for a in override.add if a.kind is Kind.PUBLIC]
    _add(cal.key, year, items, public_adds, result.provisional)

    public_dates = set(items)
    validate.check_public_count(cal.key, cal.country, year, public_dates)
    if official is not None and official.public is not None:
        validate.check_official_match(cal.key, year, public_dates, set(official.public))

    if source is not None and official is not None:
        result.missing_local = official.local is None
        _add_locals(cal.key, year, items, official.local or frozenset(), source.local_name())

    # Overrides that no longer match the data are errors: they must be cleaned up,
    # not silently ignored.
    for d in pending_removes:
        if d not in items:
            raise ValidationFailed(f"{cal.key} {year}: override removes {d}, which doesn't exist")
        del items[d]
    for d, name in override.rename.items():
        if d not in items:
            raise ValidationFailed(f"{cal.key} {year}: override renames {d}, which doesn't exist")
        items[d] = dataclasses.replace(items[d], name=name)
    local_adds = [a for a in override.add if a.kind is Kind.LOCAL]
    official_local = official.local if official is not None else None
    if official_local is not None:
        result.warnings += _reconcile_local_adds(cal.key, year, items, local_adds, official_local)
        local_adds = [a for a in local_adds if a.date not in official_local]
    _add(cal.key, year, items, local_adds, provisional=False)
    if local_adds:
        result.missing_local = False

    result.holidays = [items[d] for d in sorted(items)]
    validate.check_final(cal.key, year, result.holidays)
    return result


def _add_locals(
    cal_id: str, year: int, items: dict[date, Holiday], dates: frozenset[date], name: str
) -> None:
    for d in sorted(dates):
        if d in items:
            raise ValidationFailed(
                f"{cal_id} {year}: local holiday {d} collides with {items[d].name!r}"
            )
        items[d] = Holiday(d, name, Kind.LOCAL)


def _reconcile_local_adds(
    cal_id: str,
    year: int,
    items: dict[date, Holiday],
    adds: list[AddEntry],
    official: frozenset[date],
) -> list[str]:
    """Local holidays added by hand ahead of the official source, once it publishes.

    Same date: the source confirms it; keep the override's name and suggest a rename.
    Different date: the hand-entered data was wrong or changed; a human must look.
    """
    if unconfirmed := sorted(a.date for a in adds if a.date not in official):
        raise ValidationFailed(
            f"{cal_id} {year}: override adds local holidays {[str(d) for d in unconfirmed]}, "
            f"but the official source lists {[str(d) for d in sorted(official)]}"
        )
    warnings = []
    for a in adds:
        items[a.date] = dataclasses.replace(items[a.date], name=a.name)
        warnings.append(
            f"{cal_id} {year}: local holiday {a.date} is now official; "
            f"replace its override 'add' with 'rename'"
        )
    return warnings


def _add(
    cal_id: str, year: int, items: dict[date, Holiday], adds: list[AddEntry], provisional: bool
) -> None:
    for a in adds:
        if a.date in items:
            raise ValidationFailed(
                f"{cal_id} {year}: override adds {a.date}, but the sources already have "
                f"{items[a.date].name!r}; remove the 'add' or use 'rename'"
            )
        items[a.date] = Holiday(a.date, a.name, a.kind, provisional)


def build(
    config: Config,
    overrides_dir: Path,
    out_dir: Path,
    *,
    previous_dir: Path | None,
    session: requests.Session,
    now: datetime,
    base_url: str | None = None,
) -> Report:
    report = Report()
    years = config.years(now.date())
    if not years:
        raise ConfigError(f"start_year {config.start_year} is after next year")
    overrides = {y: load_overrides(overrides_dir, y, config) for y in years}
    feeds: dict[str, bytes] = {}

    # Everything is computed before anything is written: a failure leaves out_dir untouched.
    for cal in config.calendars:
        source = make_source(cal, session)
        events: list[Holiday] = []
        for year in years:
            r = build_year(cal, year, source, overrides[year].get(cal.key))
            events += r.holidays
            report.warnings += r.warnings
            n_local = sum(h.kind is Kind.LOCAL for h in r.holidays)
            report.counts.append((cal.key, year, len(r.holidays) - n_local, n_local))
            if r.missing_local:
                report.missing_local.append((cal.key, year))
            if r.provisional:
                report.provisional.append((cal.key, year))
        previous = ics.read_feed(previous_dir / f"{cal.key}.ics") if previous_dir else {}
        feeds[cal.key] = ics.render(cal, events, previous, now)

    out_dir.mkdir(parents=True, exist_ok=True)
    for key, content in feeds.items():
        path = out_dir / f"{key}.ics"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (out_dir / "index.html").write_text(render_index(config, base_url), encoding="utf-8")
    return report


def render_index(config: Config, base_url: str | None) -> str:
    rows = []
    for cal in config.calendars:
        name, file = html.escape(cal.name), f"{cal.key}.ics"
        links = [f'<a href="{file}">{file}</a>']
        if base_url:
            webcal = "webcal://" + base_url.rstrip("/").split("://", 1)[-1] + "/" + file
            links.append(f'<a href="{html.escape(webcal)}">subscribe</a>')
        rows.append(f"<li><strong>{name}</strong> — {' · '.join(links)}</li>")
    items = "\n".join(rows)
    return (
        '<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>holical</title></head>\n<body>\n<h1>Holiday calendars</h1>\n"
        f"<ul>\n{items}\n</ul>\n"
        "<p>Subscribe by URL in Google Calendar on a computer (Other calendars → + → From URL), "
        "in the iPhone Calendar app (Calendars → Add Calendar → Add Subscription Calendar, "
        "Account: iCloud), or on a Mac (Calendar → File → New Calendar Subscription, "
        "Location: iCloud).</p>\n"
        "</body>\n</html>\n"
    )
