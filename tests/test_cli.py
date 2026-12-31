from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path
from typing import Self

import pytest
import responses

from holical import cli
from holical.build import Report

ROOT = Path(__file__).parent.parent


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(2026, 12, 30, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the build's clock: the published years and the fixtures depend on it."""
    monkeypatch.setattr(cli, "datetime", FrozenDatetime)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    shutil.copy(ROOT / "calendars.yaml", tmp_path)
    shutil.copytree(ROOT / "overrides", tmp_path / "overrides")
    return tmp_path


def run(repo: Path, *args: str) -> int:
    return cli.main(
        ["--config", str(repo / "calendars.yaml"), "--overrides", str(repo / "overrides"), *args]
    )


@pytest.mark.usefixtures("socrata")
def test_end_to_end(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, report = repo / "dist", repo / "report.json"
    assert run(repo, "check") == 0
    assert (
        run(
            repo,
            "build",
            "--out",
            str(out),
            "--report",
            str(report),
            "--base-url",
            "https://example.github.io/holical",
        )
        == 0
    )
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()) == [
        "de/be/berlin.ics",
        "es/ct/barcelona.ics",
        "es/ct/tiana.ics",
        "index.html",
    ]
    bcn = (out / "es/ct/barcelona.ics").read_bytes().decode()
    assert "SUMMARY:La Mercè" in bcn
    assert "DTSTART;VALUE=DATE:20260924" in bcn
    assert "SUMMARY:Diada Nacional de Catalunya\r\n" in bcn
    assert "webcal://example.github.io/holical/es/ct/tiana.ics" in (out / "index.html").read_text()
    data = json.loads(report.read_text())
    assert data["missing_local"] == data["provisional"] == []  # 2027 confirmed via overrides
    assert ["es/ct/tiana", 2027, 12, 2] in data["counts"]
    assert ["es/ct/tiana", 2026, 12, 2] in data["counts"]

    # Rebuilding against the published feeds changes nothing.
    out2 = repo / "dist2"
    url = "https://example.github.io/holical"
    assert run(repo, "build", "--out", str(out2), "--previous", str(out), "--base-url", url) == 0
    for feed in out.rglob("*.ics"):
        assert feed.read_bytes() == (out2 / feed.relative_to(out)).read_bytes()

    gh_output = repo / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    capsys.readouterr()
    assert run(repo, "diff", str(out), str(out2), "--summary", str(repo / "s.md")) == 0
    assert gh_output.read_text() == "change=none\n"

    # Removing an event from the published feed makes the rebuild an addition.
    published = (out / "es/ct/tiana.ics").read_bytes().decode()
    start = published.index("BEGIN:VEVENT")
    end = published.index("END:VEVENT", start) + len("END:VEVENT\r\n")
    (out / "es/ct/tiana.ics").write_bytes((published[:start] + published[end:]).encode())
    gh_output.unlink()
    assert run(repo, "diff", str(out), str(out2)) == 0
    assert gh_output.read_text() == "change=additive\n"

    # A changed override is destructive.
    (repo / "overrides" / "2026.yaml").write_text(
        "es/ct/barcelona:\n  rename:\n    2026-09-24: Festa de la Mercè\n"
    )
    out3 = repo / "dist3"
    assert run(repo, "build", "--out", str(out3), "--previous", str(out2), "--base-url", url) == 0
    gh_output.unlink()
    assert run(repo, "diff", str(out2), str(out3)) == 0
    assert gh_output.read_text() == "change=destructive\n"


def test_errors_return_1(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "overrides" / "2026.yaml").write_text("nope: {}\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert run(repo, "check") == 1
    assert "::error::" in capsys.readouterr().err


def test_annotations_are_single_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    cli._annotate("error", "a\n::warning::b 100%\r")
    assert capsys.readouterr().err == "::error::a%0A::warning::b 100%25%0D\n"


@responses.activate
def test_source_outage_fails_build(repo: Path) -> None:
    responses.get("https://analisi.transparenciacatalunya.cat/resource/8qnu-agns.json", status=503)
    assert run(repo, "build", "--out", str(repo / "dist")) == 1
    assert not (repo / "dist").exists()


def test_alerts() -> None:
    report = Report(
        missing_local=[("tiana", 2027), ("tiana", 2028)], provisional=[("barcelona", 2027)]
    )
    assert cli.alerts(report, date(2027, 1, 14)) == []
    titles = [a["title"] for a in cli.alerts(report, date(2027, 1, 15))]
    assert titles == ["Local holidays missing: tiana 2027", "Provisional calendar: barcelona 2027"]


def test_alerts_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "r.json"
    report = Report(
        warnings=["w"],
        missing_local=[("tiana", 2027)],
        provisional=[("barcelona", 2027)],
        counts=[("tiana", 2027, 12, 0)],
    )
    path.write_text(report.to_json())
    assert cli.main(["alerts", str(path), "--today", "2027-02-01"]) == 0
    assert json.loads(capsys.readouterr().out) == cli.alerts(report, date(2027, 2, 1))
    assert len(cli.alerts(report, date(2027, 2, 1))) == 2


def test_step_summary(tmp_path: Path) -> None:
    report = Report(
        warnings=["w"],
        missing_local=[("tiana", 2027)],
        provisional=[("tiana", 2027)],
        counts=[("tiana", 2026, 12, 2), ("tiana", 2027, 12, 0)],
    )
    md = report.to_markdown()
    assert "| tiana | 2026 | 12 | 2 | confirmed |" in md
    assert "| tiana | 2027 | 12 | 0 | provisional, local not published |" in md
    assert "> ⚠️ w" in md


@pytest.mark.usefixtures("socrata")
def test_build_writes_step_summary(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    summary = repo / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert run(repo, "build", "--out", str(repo / "dist")) == 0
    assert "| de/be/berlin | 2027 | 10 | 0 | confirmed |" in summary.read_text()


@pytest.mark.parametrize("content", [None, "{", '{"warnings": []}'])
def test_alerts_bad_report(tmp_path: Path, content: str | None) -> None:
    path = tmp_path / "r.json"
    if content is not None:
        path.write_text(content)
    assert cli.main(["alerts", str(path)]) == 1


def test_diff_missing_dir(tmp_path: Path) -> None:
    assert cli.main(["diff", str(tmp_path / "nope"), str(tmp_path)]) == 1


def test_alerts_invalid_today(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "r.json"
    path.write_text(Report().to_json())
    with pytest.raises(SystemExit) as e:
        cli.main(["alerts", str(path), "--today", "2027-13-01"])
    assert e.value.code == 2
    assert "--today" in capsys.readouterr().err
