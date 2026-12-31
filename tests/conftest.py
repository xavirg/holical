from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import responses

from holical.config import CalendarConfig, SourceRef
from holical.sources.catalonia import BASE_URL, LOCAL_DATASET, PUBLIC_DATASET

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_github_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests run inside GitHub Actions from writing to the real run's summary,
    step outputs and annotations; tests that need them set their own."""
    for var in ("GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(var, raising=False)


def _fixture_for(url: str) -> str:
    parsed = urlparse(url)
    where = parse_qs(parsed.query)["$where"][0]
    year = re.search(r"any(?:_calendari)?='(\d{4})'", where)
    assert year
    if parsed.path.endswith(f"{PUBLIC_DATASET}.json"):
        name = f"public-{year[1]}.json"
    else:
        ine = re.search(r"codi_municipi_ine='(\d{5})'", where)
        assert ine
        name = f"local-{ine[1]}-{year[1]}.json"
    path = FIXTURES / name
    return path.read_text(encoding="utf-8") if path.exists() else "[]"


@pytest.fixture
def socrata() -> Iterator[responses.RequestsMock]:
    """Serve recorded Generalitat responses; unknown years return []."""

    def callback(request: Any) -> tuple[int, dict[str, str], str]:
        return 200, {"Content-Type": "application/json"}, _fixture_for(request.url)

    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        for dataset in (LOCAL_DATASET, PUBLIC_DATASET):
            mock.add_callback(
                responses.GET, re.compile(rf"{re.escape(BASE_URL)}/{dataset}\.json.*"), callback
            )
        yield mock


@pytest.fixture
def make_cal() -> Callable[..., CalendarConfig]:
    def factory(**kw: Any) -> CalendarConfig:
        base: dict[str, Any] = {
            "id": "tiana",
            "name": "Festius Tiana",
            "place": "Tiana",
            "country": "ES",
            "subdiv": "CT",
            "language": "ca",
            "timezone": "Europe/Madrid",
            "source": SourceRef(name="catalonia", municipality="08282"),
        }
        base.update(kw)
        return CalendarConfig(**base)

    return factory


@pytest.fixture
def berlin(make_cal: Callable[..., CalendarConfig]) -> CalendarConfig:
    return make_cal(
        id="berlin",
        name="Feiertage Berlin",
        place="Berlin",
        country="DE",
        subdiv="BE",
        language="de",
        timezone="Europe/Berlin",
        source=None,
    )
