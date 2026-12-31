from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from holical.config import (
    CalendarConfig,
    Config,
    ConfigError,
    check_overrides_dir,
    load_config,
    load_overrides,
)

ROOT = Path(__file__).parent.parent
CalFactory = Callable[..., CalendarConfig]


def test_repo_config_and_overrides_are_valid() -> None:
    config = load_config(ROOT / "calendars.yaml")
    assert [c.id for c in config.calendars] == [
        "barcelona",
        "berlin",
        "tiana",
    ]
    check_overrides_dir(ROOT / "overrides", config)


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"country": "XX"}, "unsupported country"),
        ({"subdiv": "ZZ"}, "unsupported subdivision"),
        ({"language": "fr"}, "language 'fr' not supported"),
        ({"timezone": "Mars/Olympus"}, "unknown timezone"),
        ({"subdiv": "MD"}, "requires country ES and subdiv CT"),
        ({"id": "Bad Id"}, "pattern"),
        ({"colour": "red"}, "Extra inputs"),
        ({"language": "uk"}, "no provisional label"),
        ({"country": "ESP"}, "pattern"),  # paths use ISO 3166-1 alpha-2
        ({"subdiv": "Barcelona"}, "pattern"),  # library alias, not an ISO 3166-2 code
    ],
)
def test_invalid_calendar(make_cal: CalFactory, kw: dict[str, str], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        make_cal(**kw)


def test_duplicate_paths(make_cal: CalFactory) -> None:
    with pytest.raises(ValidationError, match=r"duplicate calendars: \['es/ct/tiana'\]"):
        Config(start_year=2026, calendars=[make_cal(), make_cal()])


def test_same_id_in_different_regions() -> None:
    springfields = [
        CalendarConfig(
            id="springfield",
            name=f"Springfield {state}",
            place="Springfield",
            country="US",
            subdiv=state,
            language="en_US",
            timezone="America/Chicago",
        )
        for state in ("IL", "MO")
    ]
    config = Config(start_year=2026, calendars=springfields)
    assert [c.key for c in config.calendars] == ["us/il/springfield", "us/mo/springfield"]


def test_years_window(make_cal: CalFactory) -> None:
    c = Config(start_year=2026, calendars=[make_cal()])
    assert list(c.years(date(2026, 12, 30))) == [2026, 2027]
    assert list(c.years(date(2027, 1, 1))) == [2026, 2027, 2028]


def test_load_errors(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text("start_year: [")
    with pytest.raises(ConfigError):
        load_config(tmp_path / "bad.yaml")
    (tmp_path / "empty.yaml").write_text("start_year: 2026\ncalendars: []\n")
    with pytest.raises(ConfigError, match="calendars"):
        load_config(tmp_path / "empty.yaml")
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.yaml")


class TestOverrides:
    @pytest.fixture
    def config(self, make_cal: CalFactory) -> Config:
        return Config(start_year=2026, calendars=[make_cal()])

    def test_missing_file_is_empty(self, tmp_path: Path, config: Config) -> None:
        assert load_overrides(tmp_path, 2026, config) == {}

    @pytest.mark.parametrize(
        ("content", "match"),
        [
            ("nope:\n  remove: [2026-01-01]\n", "unknown calendar"),
            ("es/ct/tiana:\n  remove: [2025-01-01]\n", "outside 2026"),
            ("es/ct/tiana:\n  delete: [2026-01-01]\n", "Extra inputs"),
            ("es/ct/tiana:\n  confirmed_by: not-a-url\n", "pattern"),
            ("es/ct/tiana:\n  add: [{date: 2026-01-01}]\n", "name"),
            ("es/ct/tiana:\n  remove: [2026-01-01, 2026-01-01]\n", "duplicate dates in remove"),
            (
                "es/ct/tiana:\n  add: [{date: 2026-06-13, name: A}, {date: 2026-06-13, name: B}]\n",
                "duplicate dates in add",
            ),
            # YAML would otherwise keep only the last of two entries, dropping one silently.
            (
                "es/ct/tiana:\n  remove: [2026-01-01]\nes/ct/tiana:\n  rename: {2026-06-13: A}\n",
                r"duplicate keys \['es/ct/tiana'\]",
            ),
            ("es/ct/tiana:\n  rename: {2026-06-13: A, 2026-06-13: B}\n", "duplicate keys"),
            ('es/ct/tiana:\n  rename: {2026-06-13: ""}\n', "at least 1 character"),
        ],
    )
    def test_invalid(self, tmp_path: Path, config: Config, content: str, match: str) -> None:
        (tmp_path / "2026.yaml").write_text(content)
        with pytest.raises(ConfigError, match=match):
            load_overrides(tmp_path, 2026, config)

    def test_file_naming(self, tmp_path: Path, config: Config) -> None:
        (tmp_path / "2026.yml").write_text("{}")
        with pytest.raises(ConfigError, match=r"<year>\.yaml"):
            check_overrides_dir(tmp_path, config)

    def test_empty_file_and_missing_dir(self, tmp_path: Path, config: Config) -> None:
        (tmp_path / "2026.yaml").write_text("# nothing yet\n")
        assert check_overrides_dir(tmp_path, config) == [tmp_path / "2026.yaml"]
        assert check_overrides_dir(tmp_path / "none", config) == []


@pytest.mark.parametrize(
    "content",
    [
        "es/ct/tiana:\n  add: [{date: 2026-11-02, name: X, kind: public}]\n"
        "  remove: [2026-11-02]\n",
        "es/ct/tiana:\n  add: [{date: 2026-06-13, name: X}]\n  rename: {2026-06-13: Y}\n",
        "es/ct/tiana:\n  rename: {2026-06-13: Y}\n  remove: [2026-06-13]\n",
    ],
)
def test_contradictory_override(tmp_path: Path, make_cal: CalFactory, content: str) -> None:
    (tmp_path / "2026.yaml").write_text(content)
    with pytest.raises(ConfigError, match="more than one"):
        load_overrides(tmp_path, 2026, Config(start_year=2026, calendars=[make_cal()]))


def test_override_before_start_year(tmp_path: Path, make_cal: CalFactory) -> None:
    (tmp_path / "2025.yaml").write_text("{}")
    with pytest.raises(ConfigError, match="before start_year"):
        check_overrides_dir(tmp_path, Config(start_year=2026, calendars=[make_cal()]))


def test_confirmed_by_without_source(tmp_path: Path, make_cal: CalFactory) -> None:
    (tmp_path / "2026.yaml").write_text("es/ct/tiana:\n  confirmed_by: https://example.org/\n")
    with pytest.raises(ConfigError, match="needs an official source"):
        check_overrides_dir(tmp_path, Config(start_year=2026, calendars=[make_cal(source=None)]))
