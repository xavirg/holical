"""National and regional holidays from the `holidays` library."""

from __future__ import annotations

from datetime import date

import holidays

from holical.config import CalendarConfig


def public_holidays(cal: CalendarConfig, year: int, language: str | None = None) -> dict[date, str]:
    h = holidays.country_holidays(
        cal.country, subdiv=cal.subdiv, years=year, language=language or cal.language
    )
    return dict(sorted(h.items()))


def untranslated(cal: CalendarConfig, year: int) -> list[str]:
    """Names identical to the country's default language: likely missing translations."""
    default = holidays.country_holidays(cal.country).default_language
    if default is None or default == cal.language:
        return []
    ours = public_holidays(cal, year)
    theirs = public_holidays(cal, year, language=default)
    return [name for d, name in ours.items() if theirs.get(d) == name]
