"""Sanity rules applied before anything is written."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from holical.model import Holiday

# Plausible number of national + regional holidays per year. A value outside
# these bounds means the library or config is broken, not that the law changed.
PUBLIC_COUNT_BOUNDS: dict[str, tuple[int, int]] = {
    "DE": (9, 13),
    "ES": (10, 14),
}
DEFAULT_BOUNDS = (5, 20)


class ValidationFailed(Exception):
    pass


def check_public_count(cal_id: str, country: str, year: int, dates: Iterable[date]) -> None:
    n = len(set(dates))
    low, high = PUBLIC_COUNT_BOUNDS.get(country, DEFAULT_BOUNDS)
    if not low <= n <= high:
        raise ValidationFailed(
            f"{cal_id} {year}: {n} public holidays, expected {low}-{high} for {country}"
        )


def check_official_match(cal_id: str, year: int, library: set[date], official: set[date]) -> None:
    if library != official:
        missing = sorted(official - library)
        extra = sorted(library - official)
        raise ValidationFailed(
            f"{cal_id} {year}: library disagrees with the official calendar; "
            f"missing={[str(d) for d in missing]} unexpected={[str(d) for d in extra]}. "
            "Upgrade `holidays` or fix it with an override."
        )


def check_final(cal_id: str, year: int, items: Iterable[Holiday]) -> None:
    seen: set[date] = set()
    for h in items:
        if h.date.year != year:
            raise ValidationFailed(f"{cal_id} {year}: {h.date} is outside the year")
        if not h.name.strip():
            raise ValidationFailed(f"{cal_id} {year}: empty name on {h.date}")
        if h.date in seen:
            raise ValidationFailed(f"{cal_id} {year}: duplicate date {h.date}")
        seen.add(h.date)
