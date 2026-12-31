"""Generalitat de Catalunya open data (Socrata).

- b4eh-r8up: "Calendari de festes locals a Catalunya" (local holidays per municipality)
- 8qnu-agns: "Festius generals de Catalunya" (official national + regional calendar)
"""

from __future__ import annotations

import re
from datetime import date, datetime

import requests
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from holical.http import get_json
from holical.sources.base import OfficialYear, SourceError

BASE_URL = "https://analisi.transparenciacatalunya.cat/resource"
LOCAL_DATASET = "b4eh-r8up"
# Preferred over "Calendari laboral de Catalunya" (yf2b-mjr6), which publishes the same
# Catalonia-wide dates months later (2027 was still missing at the end of 2026).
PUBLIC_DATASET = "8qnu-agns"
# The label changed from "Festa local" to "Festiu local" in 2023.
LOCAL_LABELS = frozenset({"Festiu local", "Festa local"})
# Catalonia-wide days some years repeat in the local dataset (2024, 2025). Any other
# label is unknown: older years used holiday names ("Sant Jordi") or test junk
# ("prueba"), so an unknown label fails rather than silently dropping a real holiday.
NON_LOCAL_LABELS = frozenset({"Any nou", "Reis", "La Diada"})
# Rows with another pedania belong to a sub-locality with its own holidays.
MAIN_PEDANIA = "000"
# Some years contain spurious "Festa local" rows attributed to nobody or to an
# autonomous community, e.g. "C. A. de Catalunya", "C. A. de Catalunya - Aran" (2023,
# 2025); only rows naming an actual municipality are trusted.
NOT_A_MUNICIPALITY = frozenset({"", "null"})
REGION_PREFIX = "C. A. "
# Page size; a full page means the answer may be truncated.
ROW_LIMIT = 5000
# codi is "F<year>-G<seq>"; G marks a Catalonia-wide (general) holiday.
GENERAL_CODE = re.compile(r"F(\d{4})-G\d{3}")
# Estatut dels Treballadors art. 37.2: at most two local holidays per year.
MAX_LOCAL = 2


class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: datetime

    def calendar_year(self) -> int:
        raise NotImplementedError


class _PublicRow(_Row):
    # Only Catalonia-wide days; Aran's substitute day is not in this dataset.
    any_: int = Field(alias="any")
    codi: str

    def calendar_year(self) -> int:
        return self.any_


class _LocalRow(_Row):
    any_calendari: int
    codi_municipi_ine: str
    festiu: str
    pedania: str
    ajuntament_o_nucli_municipal: str = ""

    def calendar_year(self) -> int:
        return self.any_calendari

    def is_local(self) -> bool:
        """A local holiday of the municipality or of one of its sub-localities."""
        name = self.ajuntament_o_nucli_municipal.strip()
        return (
            self.festiu.strip() in LOCAL_LABELS
            and name not in NOT_A_MUNICIPALITY
            and not name.startswith(REGION_PREFIX)
        )


def _is_general(codi: str, year: int) -> bool:
    m = GENERAL_CODE.fullmatch(codi.strip())
    return m is not None and int(m[1]) == year


def _of(place: str) -> str:
    """Catalan "de" + place: de Tiana, d'Esplugues, del Masnou, dels Hostalets, de les Borges."""
    for article, joined in (
        ("Els ", "dels "),
        ("El ", "del "),
        ("Les ", "de les "),
        ("La ", "de la "),
        ("L'", "de l'"),
    ):
        if place.startswith(article):
            return joined + place.removeprefix(article)
    return ("d'" if place[:1].lower() in "aeiouàèéíòóúh" else "de ") + place


class CataloniaSource:
    def __init__(self, municipality: str, place: str, session: requests.Session) -> None:
        if not (municipality.isdigit() and len(municipality) == 5):
            raise ValueError(f"invalid INE code {municipality!r}")
        self.municipality = municipality
        self.place = place
        self.session = session

    def local_name(self) -> str:
        return f"Festa local {_of(self.place)}"

    def fetch(self, year: int) -> OfficialYear:
        return OfficialYear(public=self._public(year), local=self._local(year))

    def _public(self, year: int) -> frozenset[date] | None:
        rows = self._rows(PUBLIC_DATASET, f"any='{year}'", _PublicRow, year)
        # Any other kind of row (e.g. Aran-only days) must not pass as a general holiday.
        if bad := [r.codi for r in rows if not _is_general(r.codi, year)]:
            raise SourceError(f"{PUBLIC_DATASET}: rows that aren't general holidays: {bad[:3]}")
        return frozenset(r.data.date() for r in rows) or None

    def _local(self, year: int) -> frozenset[date] | None:
        where = f"any_calendari='{year}' AND codi_municipi_ine='{self.municipality}'"
        rows = self._rows(LOCAL_DATASET, where, _LocalRow, year)
        known = LOCAL_LABELS | NON_LOCAL_LABELS
        if unknown := sorted({r.festiu for r in rows if r.festiu.strip() not in known}):
            raise SourceError(
                f"{LOCAL_DATASET}: {self.municipality} in {year} has unknown labels: {unknown}"
            )
        local = [r for r in rows if r.is_local()]
        dates = frozenset(r.data.date() for r in local if r.pedania == MAIN_PEDANIA)
        if local and not dates:
            # e.g. merged municipalities, listed only under their former ones.
            raise SourceError(
                f"{LOCAL_DATASET}: {self.municipality} in {year} lists local holidays only for "
                f"sub-localities: {sorted({r.ajuntament_o_nucli_municipal for r in local})}"
            )
        if len(dates) > MAX_LOCAL:
            raise SourceError(
                f"{LOCAL_DATASET}: {len(dates)} local holidays for {self.municipality} "
                f"in {year} (legal maximum is {MAX_LOCAL}): {sorted(dates)}"
            )
        return dates or None

    def _rows[R: _Row](self, dataset: str, where: str, model: type[R], year: int) -> list[R]:
        url = f"{BASE_URL}/{dataset}.json"
        try:
            raw = get_json(self.session, url, {"$where": where, "$limit": str(ROW_LIMIT)})
        except (requests.RequestException, ValueError) as e:
            raise SourceError(f"{dataset}: request failed: {e}") from e
        if not isinstance(raw, list):
            raise SourceError(f"{dataset}: expected a JSON array, got {type(raw).__name__}")
        if len(raw) >= ROW_LIMIT:
            raise SourceError(f"{dataset}: {len(raw)} rows, response may be truncated")
        try:
            rows = [model.model_validate(r) for r in raw]
        except ValidationError as e:
            raise SourceError(f"{dataset}: unexpected response schema: {e}") from e
        if bad := [r for r in rows if r.calendar_year() != year or r.data.year != year]:
            raise SourceError(f"{dataset}: rows outside {year}: {bad[:3]}")
        return rows
