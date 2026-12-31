from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from holical.build import build, build_year, render_index
from holical.config import AddEntry, CalendarConfig, CalendarOverride, Config, ConfigError
from holical.http import make_session
from holical.model import Holiday, Kind
from holical.sources import library
from holical.sources.base import OfficialYear
from holical.validate import ValidationFailed, check_final, check_public_count

OFFICIAL_CT_2026 = frozenset(
    date(2026, m, d)
    for m, d in [
        (1, 1),
        (1, 6),
        (4, 3),
        (4, 6),
        (5, 1),
        (6, 24),
        (8, 15),
        (9, 11),
        (10, 12),
        (12, 8),
        (12, 25),
        (12, 26),
    ]
)
TIANA_2026 = frozenset({date(2026, 6, 13), date(2026, 9, 16)})


class FakeSource:
    def __init__(self, public: frozenset[date] | None, local: frozenset[date] | None) -> None:
        self.year = OfficialYear(public=public, local=local)

    def fetch(self, year: int) -> OfficialYear:
        return self.year

    def local_name(self) -> str:
        return "Festa local de Tiana"


CalFactory = Callable[..., CalendarConfig]


def test_merges_public_and_local(make_cal: CalFactory) -> None:
    r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, TIANA_2026), None)
    assert len(r.holidays) == 14
    local = [h for h in r.holidays if h.kind is Kind.LOCAL]
    assert [h.date for h in local] == sorted(TIANA_2026)
    assert all(h.name == "Festa local de Tiana" for h in local)
    assert not r.provisional
    assert not r.missing_local
    assert [h.date for h in r.holidays] == sorted(h.date for h in r.holidays)


def test_names_are_catalan(make_cal: CalFactory) -> None:
    r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, TIANA_2026), None)
    names = {h.date: h.name for h in r.holidays}
    assert names[date(2026, 9, 11)] == "Diada Nacional de Catalunya"
    assert names[date(2026, 12, 26)] == "Sant Esteve"
    assert names[date(2026, 1, 6)] == "Reis"
    assert r.warnings == []


def test_unpublished_official_calendar_is_provisional(make_cal: CalFactory) -> None:
    r = build_year(make_cal(), 2027, FakeSource(None, None), None)
    assert r.provisional
    assert r.missing_local
    assert all(h.provisional for h in r.holidays)


def test_library_mismatch_with_official_calendar_fails(make_cal: CalFactory) -> None:
    official = OFFICIAL_CT_2026 - {date(2026, 12, 26)} | {date(2026, 11, 2)}
    with pytest.raises(ValidationFailed, match="disagrees") as e:
        build_year(make_cal(), 2026, FakeSource(official, TIANA_2026), None)
    assert "2026-11-02" in str(e.value)
    assert "2026-12-26" in str(e.value)


def test_override_can_fix_a_lagging_library(make_cal: CalFactory) -> None:
    # The official calendar moved 26 Dec to 2 Nov; the library doesn't know yet.
    official = OFFICIAL_CT_2026 - {date(2026, 12, 26)} | {date(2026, 11, 2)}
    override = CalendarOverride(
        remove=[date(2026, 12, 26), date(2026, 6, 13)],
        add=[AddEntry(date=date(2026, 11, 2), name="Dia dels Difunts", kind=Kind.PUBLIC)],
    )
    r = build_year(make_cal(), 2026, FakeSource(official, TIANA_2026), override)
    dates = {h.date for h in r.holidays}
    assert date(2026, 11, 2) in dates
    assert date(2026, 12, 26) not in dates
    assert date(2026, 6, 13) not in dates  # local removes still apply after locals merge


def test_local_colliding_with_public_fails(make_cal: CalFactory) -> None:
    with pytest.raises(ValidationFailed, match="collides"):
        build_year(
            make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, frozenset({date(2026, 6, 24)})), None
        )


def test_berlin_matches_official_list(berlin: CalendarConfig) -> None:
    # https://www.berlin.de/sen/arbeit/beschaeftigung/feiertage/
    expected = {
        2026: [
            "01-01",
            "03-08",
            "04-03",
            "04-06",
            "05-01",
            "05-14",
            "05-25",
            "10-03",
            "12-25",
            "12-26",
        ],
        2027: [
            "01-01",
            "03-08",
            "03-26",
            "03-29",
            "05-01",
            "05-06",
            "05-17",
            "10-03",
            "12-25",
            "12-26",
        ],
    }
    for year, days in expected.items():
        r = build_year(berlin, year, None, None)
        assert [h.date.isoformat()[5:] for h in r.holidays] == days
        assert not r.provisional
        assert not r.missing_local
    names = {h.date: h.name for h in build_year(berlin, 2027, None, None).holidays}
    assert names[date(2027, 3, 8)] == "Frauentag"
    assert names[date(2027, 10, 3)] == "Tag der Deutschen Einheit"


class TestOverrides:
    def run(
        self,
        cal: CalendarConfig,
        override: CalendarOverride,
        local: frozenset[date] | None = TIANA_2026,
    ) -> list[tuple[date, str]]:
        r = build_year(cal, 2026, FakeSource(OFFICIAL_CT_2026, local), override)
        return [(h.date, h.name) for h in r.holidays]

    def test_rename(self, make_cal: CalFactory) -> None:
        out = self.run(make_cal(), CalendarOverride(rename={date(2026, 9, 16): "Sant Cebrià"}))
        assert (date(2026, 9, 16), "Sant Cebrià") in out

    def test_add_fills_missing_local(self, make_cal: CalFactory) -> None:
        override = CalendarOverride(add=[AddEntry(date=date(2026, 6, 13), name="Festa")])
        r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, None), override)
        assert not r.missing_local
        assert date(2026, 6, 13) in {h.date for h in r.holidays}

    def test_add_later_confirmed_by_source_keeps_name(self, make_cal: CalFactory) -> None:
        override = CalendarOverride(add=[AddEntry(date=date(2026, 9, 16), name="Sant Cebrià")])
        r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, TIANA_2026), override)
        names = {h.date: h.name for h in r.holidays}
        assert names[date(2026, 9, 16)] == "Sant Cebrià"
        assert names[date(2026, 6, 13)] == "Festa local de Tiana"
        assert "now official" in r.warnings[0]

    def test_remove(self, make_cal: CalFactory) -> None:
        out = self.run(make_cal(), CalendarOverride(remove=[date(2026, 6, 13)]))
        assert date(2026, 6, 13) not in {d for d, _ in out}

    @pytest.mark.parametrize(
        ("override", "match"),
        [
            (CalendarOverride(remove=[date(2026, 2, 2)]), "removes"),
            (CalendarOverride(rename={date(2026, 2, 2): "x"}), "renames"),
            (
                CalendarOverride(
                    add=[AddEntry(date=date(2026, 6, 24), name="x", kind=Kind.PUBLIC)]
                ),
                "already",
            ),
            (CalendarOverride(add=[AddEntry(date=date(2026, 7, 1), name="x")]), "official source"),
        ],
    )
    def test_stale_overrides_fail(
        self, make_cal: CalFactory, override: CalendarOverride, match: str
    ) -> None:
        with pytest.raises(ValidationFailed, match=match):
            self.run(make_cal(), override)


def test_public_count_bounds() -> None:
    with pytest.raises(ValidationFailed, match="expected 10-14"):
        check_public_count("x", "ES", 2026, [date(2026, 1, 1)])
    check_public_count("x", "FR", 2026, [date(2026, 1, d) for d in range(1, 12)])


def test_check_final_rejects_bad_items() -> None:
    with pytest.raises(ValidationFailed, match="outside"):
        check_final("x", 2026, [Holiday(date(2027, 1, 1), "a", Kind.PUBLIC)])
    with pytest.raises(ValidationFailed, match="empty"):
        check_final("x", 2026, [Holiday(date(2026, 1, 1), " ", Kind.PUBLIC)])
    with pytest.raises(ValidationFailed, match="duplicate"):
        h = Holiday(date(2026, 1, 1), "a", Kind.PUBLIC)
        check_final("x", 2026, [h, h])


def test_start_year_after_next_year(tmp_path: Path, berlin: CalendarConfig) -> None:
    with pytest.raises(ConfigError, match="after next year"):
        build(
            Config(start_year=2030, calendars=[berlin]),
            tmp_path,
            tmp_path / "out",
            previous_dir=None,
            session=make_session(),
            now=datetime(2026, 12, 30, tzinfo=UTC),
        )


@pytest.mark.usefixtures("socrata")
def test_failure_writes_nothing(
    tmp_path: Path, make_cal: CalFactory, berlin: CalendarConfig
) -> None:
    (tmp_path / "ov").mkdir()
    (tmp_path / "ov" / "2026.yaml").write_text("es/ct/tiana:\n  remove: [2026-02-02]\n")
    config = Config(start_year=2026, calendars=[berlin, make_cal()])
    with pytest.raises(ValidationFailed):
        build(
            config,
            tmp_path / "ov",
            tmp_path / "out",
            previous_dir=None,
            session=make_session(retries=0),
            now=datetime(2026, 12, 30, tzinfo=UTC),
        )
    assert not (tmp_path / "out").exists()


def test_index_escapes_and_links(berlin: CalendarConfig) -> None:
    cfg = Config(start_year=2026, calendars=[berlin.model_copy(update={"name": "<b>&Co</b>"})])
    page = render_index(cfg, None)
    assert "&lt;b&gt;&amp;Co&lt;/b&gt;" in page
    assert "webcal://" not in page
    assert '<a href="de/be/berlin.ics">' in page
    page = render_index(cfg, "https://u.github.io/holical/")
    assert 'href="webcal://u.github.io/holical/de/be/berlin.ics"' in page


def test_untranslated_names_warn(make_cal: CalFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    real = library.public_holidays

    def fake(cal: CalendarConfig, year: int, language: str | None = None) -> dict[date, str]:
        names = real(cal, year, language)
        names[date(year, 1, 1)] = "Año Nuevo"  # same in Catalan and Spanish: untranslated
        return names

    monkeypatch.setattr(library, "public_holidays", fake)
    r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, TIANA_2026), None)
    assert r.warnings == ["es/ct/tiana 2026: possibly untranslated names: ['Año Nuevo']"]


def test_confirmed_by_publishes_unofficial_year_as_confirmed(make_cal: CalFactory) -> None:
    override = CalendarOverride(confirmed_by="https://example.org/festius")
    r = build_year(make_cal(), 2027, FakeSource(None, None), override)
    assert not r.provisional
    assert not any(h.provisional for h in r.holidays)
    assert r.warnings == []


def test_confirmed_by_is_stale_once_official(make_cal: CalFactory) -> None:
    override = CalendarOverride(confirmed_by="https://example.org/festius")
    r = build_year(make_cal(), 2026, FakeSource(OFFICIAL_CT_2026, TIANA_2026), override)
    assert not r.provisional
    assert r.warnings == [
        "es/ct/tiana 2026: the official calendar is now published; "
        "remove the override 'confirmed_by'"
    ]


def test_confirmed_by_without_source_fails(berlin: CalendarConfig) -> None:
    override = CalendarOverride(confirmed_by="https://example.org/feiertage")
    with pytest.raises(ValidationFailed, match="no official source"):
        build_year(berlin, 2027, None, override)


def test_public_add_in_provisional_year_is_provisional(make_cal: CalFactory) -> None:
    override = CalendarOverride(
        add=[AddEntry(date=date(2027, 8, 16), name="Dilluns", kind=Kind.PUBLIC)]
    )
    r = build_year(make_cal(), 2027, FakeSource(None, None), override)
    assert next(h for h in r.holidays if h.date == date(2027, 8, 16)).provisional
