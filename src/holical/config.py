from __future__ import annotations

import datetime as dt
from collections.abc import Hashable
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import holidays
import yaml
from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from holical.model import PROVISIONAL_LABEL, Kind


class ConfigError(Exception):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceRef(_Strict):
    name: Literal["catalonia"]
    municipality: str = Field(pattern=r"^\d{5}$", description="INE municipality code")


class CalendarConfig(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1)
    place: str = Field(min_length=1)
    # ISO 3166-1 alpha-2 and the ISO 3166-2 subdivision part; together they form the feed path.
    country: str = Field(pattern=r"^[A-Z]{2}$")
    subdiv: str | None = Field(default=None, pattern=r"^[A-Z0-9]{1,3}$")
    language: str
    timezone: str
    source: SourceRef | None = None

    @property
    def key(self) -> str:
        """Unique name, e.g. ``es/ct/barcelona``; the feed is published at ``<key>.ics``."""
        parts = [self.country, self.subdiv, self.id]
        return "/".join(p.lower() for p in parts if p)

    @model_validator(mode="after")
    def _check(self) -> CalendarConfig:
        supported = holidays.list_supported_countries()
        if self.country not in supported:
            raise ValueError(f"unsupported country {self.country!r}")
        if self.subdiv is not None and self.subdiv not in supported[self.country]:
            raise ValueError(f"unsupported subdivision {self.subdiv!r} for {self.country}")
        languages = holidays.list_localized_countries().get(self.country, [])
        if self.language not in languages:
            raise ValueError(
                f"language {self.language!r} not supported for {self.country}; "
                f"choose one of {sorted(languages)}"
            )
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"unknown timezone {self.timezone!r}") from e
        if self.source is not None:
            if self.source.name == "catalonia" and (self.country, self.subdiv) != ("ES", "CT"):
                raise ValueError("source 'catalonia' requires country ES and subdiv CT")
            if self.language not in PROVISIONAL_LABEL:
                raise ValueError(f"no provisional label for language {self.language!r}")
        return self


class Config(_Strict):
    start_year: int = Field(ge=2000, le=2100)
    calendars: list[CalendarConfig] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Config:
        keys = [c.key for c in self.calendars]
        if dupes := sorted({k for k in keys if keys.count(k) > 1}):
            raise ValueError(f"duplicate calendars: {dupes}")
        return self

    def years(self, today: dt.date) -> range:
        """All years published: from start_year through next year."""
        return range(self.start_year, today.year + 2)


class AddEntry(_Strict):
    date: dt.date
    name: str = Field(min_length=1)
    kind: Kind = Kind.LOCAL


class CalendarOverride(_Strict):
    add: list[AddEntry] = []
    rename: dict[dt.date, Annotated[str, Field(min_length=1)]] = {}
    remove: list[dt.date] = []
    # Official page where a person checked the year's public dates while the source
    # still lacks them; publishes the year as confirmed instead of provisional.
    confirmed_by: str | None = Field(default=None, pattern=r"^https?://\S+$")

    @model_validator(mode="after")
    def _no_duplicates(self) -> CalendarOverride:
        for label, dates in (("add", [a.date for a in self.add]), ("remove", self.remove)):
            if dupes := sorted({d for d in dates if dates.count(d) > 1}):
                raise ValueError(f"duplicate dates in {label}: {dupes}")
        # A date in two operations (e.g. add + remove) is contradictory.
        groups = [{a.date for a in self.add}, set(self.rename), set(self.remove)]
        if overlap := sorted(
            {d for i, g in enumerate(groups) for d in g if any(d in o for o in groups[i + 1 :])}
        ):
            raise ValueError(f"dates used by more than one of add/rename/remove: {overlap}")
        return self

    def dates(self) -> list[dt.date]:
        return [a.date for a in self.add] + list(self.rename) + self.remove


class OverrideFile(RootModel[dict[str, CalendarOverride]]):
    pass


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys instead of silently keeping the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) < len(node.value):
            keys = [self.construct_object(k, deep=deep) for k, _ in node.value]
            dupes = sorted({str(k) for k in keys if keys.count(k) > 1})
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate keys {dupes}", node.start_mark
            )
        return mapping


def _load_yaml(path: Path) -> Any:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)  # noqa: S506
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{path}: {e}") from e


def load_config(path: Path) -> Config:
    try:
        return Config.model_validate(_load_yaml(path))
    except ValueError as e:
        raise ConfigError(f"{path}: {e}") from e


def load_overrides(directory: Path, year: int, config: Config) -> dict[str, CalendarOverride]:
    path = directory / f"{year}.yaml"
    if not path.exists():
        return {}
    try:
        overrides = OverrideFile.model_validate(_load_yaml(path) or {}).root
    except ValueError as e:
        raise ConfigError(f"{path}: {e}") from e
    calendars = {c.key: c for c in config.calendars}
    for cal_id, override in overrides.items():
        if cal_id not in calendars:
            raise ConfigError(f"{path}: unknown calendar {cal_id!r}")
        if override.confirmed_by is not None and calendars[cal_id].source is None:
            raise ConfigError(f"{path}: {cal_id}: 'confirmed_by' needs an official source")
        if wrong := [d for d in override.dates() if d.year != year]:
            raise ConfigError(f"{path}: dates outside {year}: {wrong}")
    return overrides


def check_overrides_dir(directory: Path, config: Config) -> list[Path]:
    """Validate every override file; reject files that don't look like <year>.yaml."""
    if not directory.exists():
        return []
    files = sorted(p for p in directory.iterdir() if not p.name.startswith("."))
    for p in files:
        if not (p.suffix == ".yaml" and p.stem.isdigit() and len(p.stem) == 4):
            raise ConfigError(f"{p}: override files must be named <year>.yaml")
        if int(p.stem) < config.start_year:
            raise ConfigError(f"{p}: year is before start_year {config.start_year}; delete it")
        load_overrides(directory, int(p.stem), config)
    return files
