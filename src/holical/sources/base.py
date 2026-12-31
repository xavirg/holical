from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


class SourceError(Exception):
    """The official source is unreachable or returned data we can't trust."""


@dataclass(frozen=True, slots=True)
class OfficialYear:
    # None means "not published yet" for that year.
    public: frozenset[date] | None  # national + regional dates
    local: frozenset[date] | None  # municipal dates


class Source(Protocol):
    def fetch(self, year: int) -> OfficialYear: ...

    def local_name(self) -> str:
        """Event title for a local holiday, in the calendar's language."""
        ...
