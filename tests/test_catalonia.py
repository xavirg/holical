from __future__ import annotations

from datetime import date

import pytest
import requests
import responses

from holical.http import make_session
from holical.sources.base import SourceError
from holical.sources.catalonia import BASE_URL, LOCAL_DATASET, PUBLIC_DATASET, CataloniaSource

LOCAL_URL = f"{BASE_URL}/{LOCAL_DATASET}.json"
PUBLIC_URL = f"{BASE_URL}/{PUBLIC_DATASET}.json"


def source(ine: str = "08282", place: str = "Tiana") -> CataloniaSource:
    return CataloniaSource(ine, place, make_session(retries=0))


@pytest.mark.usefixtures("socrata")
class TestRecorded:
    def test_local_2026(self) -> None:
        assert source().fetch(2026).local == frozenset({date(2026, 6, 13), date(2026, 9, 16)})
        assert source("08019", "Barcelona").fetch(2026).local == frozenset(
            {
                date(2026, 5, 25),
                date(2026, 9, 24),
            }
        )

    def test_ametlla_de_mar(self) -> None:
        src = source("43013", "L'Ametlla de Mar")
        assert src.fetch(2026).local == frozenset({date(2026, 2, 2), date(2026, 6, 29)})
        assert src.local_name() == "Festa local de l'Ametlla de Mar"

    def test_2025_ignores_rows_not_attributed_to_the_municipality(self) -> None:
        assert source("08019", "Barcelona").fetch(2025).local == frozenset(
            {
                date(2025, 6, 9),
                date(2025, 9, 24),
            }
        )

    def test_2025_ignores_rows_attributed_to_aran(self) -> None:
        assert source("25063", "Canejan").fetch(2025).local == frozenset(
            {
                date(2025, 8, 29),
                date(2025, 9, 8),
            }
        )

    def test_municipality_listed_only_by_sub_locality_fails(self) -> None:
        with pytest.raises(SourceError, match="only for sub-localities"):
            source("08023", "Bigues i Riells del Fai").fetch(2026)

    def test_public_2026_is_the_official_catalan_calendar(self) -> None:
        public = source().fetch(2026).public
        assert public is not None
        assert len(public) == 12
        assert date(2026, 9, 11) in public
        assert date(2026, 11, 1) not in public  # Sunday, not moved

    def test_2027_public_published_before_local(self) -> None:
        y = source().fetch(2027)
        # Ordre EMT/52/2026, DOGC 9637.
        assert y.public == frozenset(
            date(2027, m, d)
            for m, d in [
                (1, 1),
                (1, 6),
                (3, 26),
                (3, 29),
                (5, 1),
                (6, 24),
                (9, 11),
                (10, 12),
                (11, 1),
                (12, 6),
                (12, 8),
                (12, 25),
            ]
        )
        assert y.local is None

    def test_unpublished_year(self) -> None:
        y = source().fetch(2028)
        assert y.public is None
        assert y.local is None


def _row(day: str, festiu: str = "Festiu local", **kw: str) -> dict[str, str]:
    row = {
        "any_calendari": day[:4],
        "data": f"{day}T00:00:00.000",
        "codi_municipi_ine": "08282",
        "pedania": "000",
        "festiu": festiu,
        "ajuntament_o_nucli_municipal": "Tiana",
    }
    row.update(kw)
    return row


@responses.activate
def test_more_than_two_local_holidays_is_rejected() -> None:
    responses.get(PUBLIC_URL, json=[])
    responses.get(LOCAL_URL, json=[_row("2026-06-13"), _row("2026-09-16"), _row("2026-10-01")])
    with pytest.raises(SourceError, match="legal maximum"):
        source().fetch(2026)


@responses.activate
def test_sub_localities_and_other_labels_are_ignored() -> None:
    responses.get(PUBLIC_URL, json=[])
    responses.get(
        LOCAL_URL,
        json=[
            _row("2026-06-13"),
            _row("2026-07-01", pedania="001"),
            _row("2026-09-11", festiu="La Diada"),
            _row("2026-10-01", festiu="Festa local", ajuntament_o_nucli_municipal="null"),
        ],
    )
    assert source().fetch(2026).local == frozenset({date(2026, 6, 13)})


@pytest.mark.parametrize("label", ["Sant Jordi", "prueba", "Festa Local 1"])
@responses.activate
def test_unknown_local_labels_fail(label: str) -> None:
    responses.get(PUBLIC_URL, json=[])
    responses.get(LOCAL_URL, json=[_row("2026-06-13"), _row("2026-04-23", festiu=label)])
    with pytest.raises(SourceError, match="unknown labels"):
        source().fetch(2026)


@responses.activate
def test_schema_drift_fails_loudly() -> None:
    responses.get(PUBLIC_URL, json=[{"year": "2026", "date": "2026-01-01"}])
    with pytest.raises(SourceError, match="unexpected response schema"):
        source().fetch(2026)


@responses.activate
def test_local_row_without_pedania_is_schema_drift() -> None:
    row = _row("2026-06-13")
    del row["pedania"]
    responses.get(PUBLIC_URL, json=[])
    responses.get(LOCAL_URL, json=[row])
    with pytest.raises(SourceError, match="unexpected response schema"):
        source().fetch(2026)


@responses.activate
def test_public_row_without_codi_is_schema_drift() -> None:
    responses.get(PUBLIC_URL, json=[{"any": "2026", "data": "2026-01-01T00:00:00.000"}])
    with pytest.raises(SourceError, match="unexpected response schema"):
        source().fetch(2026)


@pytest.mark.parametrize("codi", ["F2026-A001", "F2025-G001", "G001", ""])
@responses.activate
def test_public_rows_that_are_not_general_holidays_fail(codi: str) -> None:
    rows = [
        {"codi": "F2026-G001", "any": "2026", "data": "2026-01-01T00:00:00.000"},
        {"codi": codi, "any": "2026", "data": "2026-06-17T00:00:00.000"},
    ]
    responses.get(PUBLIC_URL, json=rows)
    with pytest.raises(SourceError, match="aren't general holidays"):
        source().fetch(2026)


@responses.activate
def test_rows_from_another_year_fail() -> None:
    row = {"codi": "F2026-G001", "any": "2026", "data": "2025-12-31T00:00:00"}
    responses.get(PUBLIC_URL, json=[row])
    with pytest.raises(SourceError, match="outside 2026"):
        source().fetch(2026)


@responses.activate
def test_http_errors_are_source_errors() -> None:
    responses.get(PUBLIC_URL, status=500)
    with pytest.raises(SourceError, match="request failed"):
        source().fetch(2026)


@responses.activate
def test_non_json_is_source_error() -> None:
    responses.get(PUBLIC_URL, body="<html>maintenance</html>")
    with pytest.raises(SourceError, match="request failed"):
        source().fetch(2026)


@responses.activate
def test_timeout_is_source_error() -> None:
    responses.get(PUBLIC_URL, body=requests.ConnectTimeout())
    with pytest.raises(SourceError):
        source().fetch(2026)


def test_invalid_ine_code() -> None:
    with pytest.raises(ValueError, match="INE"):
        CataloniaSource("8282' OR 1=1", "Tiana", make_session())


@pytest.mark.parametrize(
    ("place", "name"),
    [
        ("Tiana", "Festa local de Tiana"),
        ("Esplugues", "Festa local d'Esplugues"),
        ("Hostalric", "Festa local d'Hostalric"),
        ("El Masnou", "Festa local del Masnou"),
        ("Els Hostalets de Pierola", "Festa local dels Hostalets de Pierola"),
        ("Les Franqueses del Vallès", "Festa local de les Franqueses del Vallès"),
        ("La Garriga", "Festa local de la Garriga"),
        ("L'Hospitalet de Llobregat", "Festa local de l'Hospitalet de Llobregat"),
    ],
)
def test_local_name_uses_catalan_elision(place: str, name: str) -> None:
    assert CataloniaSource("08282", place, make_session()).local_name() == name


@responses.activate
def test_non_array_response_is_source_error() -> None:
    responses.get(PUBLIC_URL, json={"error": True, "message": "query timeout"})
    with pytest.raises(SourceError, match="JSON array"):
        source().fetch(2026)


@responses.activate
def test_truncated_response_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holical.sources.catalonia.ROW_LIMIT", 2)
    rows = [{"codi": "F2026-G001", "any": "2026", "data": "2026-01-01T00:00:00.000"}] * 2
    responses.get(PUBLIC_URL, json=rows)
    with pytest.raises(SourceError, match="truncated"):
        source().fetch(2026)
