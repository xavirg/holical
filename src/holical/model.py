from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Kind(StrEnum):
    PUBLIC = "public"  # national or regional, from the `holidays` library
    LOCAL = "local"  # municipal, from an official per-region source


@dataclass(frozen=True, slots=True)
class Holiday:
    date: date
    name: str
    kind: Kind
    # True when the date comes from the library's rules but the official calendar
    # for that year is not published yet.
    provisional: bool = False


# Suffix for provisional events, in the calendar's language. A calendar with an
# official source must use a language listed here (enforced in config).
PROVISIONAL_LABEL: dict[str, str] = {
    "ca": "provisional",
    "de": "vorläufig",
    "en_US": "provisional",
    "es": "provisional",
    "fr": "provisoire",
    "sl": "začasno",
}
