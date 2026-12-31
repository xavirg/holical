from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from holical import ics
from holical.config import CalendarConfig
from holical.diff import Change, diff_dirs, diff_feed, overall, to_markdown
from holical.model import Holiday, Kind

T0 = datetime(2026, 12, 30, tzinfo=UTC)
D1, D2 = date(2027, 1, 1), date(2027, 1, 6)


def feed(cal: CalendarConfig, *hs: Holiday) -> bytes:
    return ics.render(cal, list(hs), {}, T0)


def test_identical(berlin: CalendarConfig) -> None:
    f = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    assert diff_feed("berlin", f, f).change is Change.NONE


def test_new_event_and_new_feed_are_additive(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    b = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC), Holiday(D2, "x", Kind.PUBLIC))
    assert diff_feed("berlin", a, b).change is Change.ADDITIVE
    assert diff_feed("berlin", None, b).change is Change.ADDITIVE


def test_confirmation_is_additive(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC, provisional=True))
    b = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    d = diff_feed("berlin", a, b)
    assert d.change is Change.ADDITIVE
    assert d.confirmed


def test_destructive_changes(berlin: CalendarConfig, make_cal: object) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC), Holiday(D2, "x", Kind.PUBLIC))
    removed = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    renamed = feed(berlin, Holiday(D1, "Neujahrstag", Kind.PUBLIC), Holiday(D2, "x", Kind.PUBLIC))
    unconfirmed = feed(
        berlin, Holiday(D1, "Neujahr", Kind.PUBLIC, provisional=True), Holiday(D2, "x", Kind.PUBLIC)
    )
    for new in (removed, renamed, unconfirmed, None):
        assert diff_feed("berlin", a, new).change is Change.DESTRUCTIVE


def test_calendar_rename_is_destructive(berlin: CalendarConfig) -> None:
    h = Holiday(D1, "Neujahr", Kind.PUBLIC)
    other = berlin.model_copy(update={"name": "Berlin"})
    assert diff_feed("berlin", feed(berlin, h), feed(other, h)).change is Change.DESTRUCTIVE


def test_dirs_and_markdown(tmp_path: Path, berlin: CalendarConfig) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old / "de/be", new / "de/be", old / ".git"):
        d.mkdir(parents=True)
    (old / "de/be/berlin.ics").write_bytes(feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC)))
    (new / "de/be/berlin.ics").write_bytes(feed(berlin, Holiday(D2, "x", Kind.PUBLIC)))
    (new / "index.html").write_text("ignored")
    (old / ".git" / "HEAD").write_text("not a feed")
    diffs = diff_dirs(old, new)
    assert [d.feed for d in diffs] == ["index.html", "de/be/berlin"]
    assert overall(diffs) is Change.DESTRUCTIVE
    md = to_markdown(diffs)
    assert "Change: destructive" in md
    assert "2027-01-01 Neujahr" in md
    assert "2027-01-06 x" in md
    assert overall([]) is Change.NONE


def test_deleting_a_dotfile_is_destructive(tmp_path: Path) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / ".nojekyll").write_text("")
    diffs = diff_dirs(old, new)
    assert [d.feed for d in diffs] == [".nojekyll"]
    assert overall(diffs) is Change.DESTRUCTIVE


def test_confirmation_with_rename_is_destructive(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC, provisional=True))
    b = feed(berlin, Holiday(D1, "Neujahrstag", Kind.PUBLIC))
    d = diff_feed("berlin", a, b)
    assert d.change is Change.DESTRUCTIVE
    assert not d.confirmed


def test_kind_and_header_changes_are_detected(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    kind = feed(berlin, Holiday(D1, "Neujahr", Kind.LOCAL))
    tz = ics.render(
        berlin.model_copy(update={"timezone": "Europe/Paris"}),
        [Holiday(D1, "Neujahr", Kind.PUBLIC)],
        {},
        T0,
    )
    assert diff_feed("berlin", a, kind).change is Change.DESTRUCTIVE
    assert "X-WR-TIMEZONE" in diff_feed("berlin", a, tz).changed[0]


def test_kind_change_bumps_sequence(berlin: CalendarConfig) -> None:
    old = ics.parse(feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC)))[1]
    new = ics.parse(ics.render(berlin, [Holiday(D1, "Neujahr", Kind.LOCAL)], old, T0))[1]
    assert next(iter(new.values())).sequence == 1


def test_index_changes(tmp_path: Path) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "index.html").write_text("a")
    (new / "index.html").write_text("b")
    assert overall(diff_dirs(old, new)) is Change.ADDITIVE
    (new / "index.html").unlink()
    assert overall(diff_dirs(old, new)) is Change.DESTRUCTIVE


def test_any_other_event_change_is_destructive(berlin: CalendarConfig) -> None:
    old = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    # Each edit leaves summary/status/categories alone; an added event must not mask it.
    added = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC), Holiday(D2, "x", Kind.PUBLIC))
    edits = [
        (b"DTEND;VALUE=DATE:20270102", b"DTEND;VALUE=DATE:20270103"),
        (b"TRANSP:TRANSPARENT", b"TRANSP:OPAQUE"),
        (b"STATUS:CONFIRMED\r\n", b"STATUS:CONFIRMED\r\nDESCRIPTION:new\r\n"),
        (
            b"END:VEVENT",
            b"BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT1H\r\nEND:VALARM\r\nEND:VEVENT",
        ),
        # Repeats and parameters of the properties PublishedEvent names.
        (b"SUMMARY:Neujahr\r\n", b"SUMMARY:Neujahr\r\nSUMMARY:Other\r\n"),
        (b"SUMMARY:Neujahr\r\n", b"SUMMARY;LANGUAGE=en:Neujahr\r\n"),
        (b"STATUS:CONFIRMED", b"STATUS;X-A=1:CONFIRMED"),
        (b"UID:", b"UID;X-A=1:"),
    ]
    for before, after in edits:
        assert before in added
        d = diff_feed("berlin", old, added.replace(before, after, 1))
        assert d.change is Change.DESTRUCTIVE, after
        assert "Neujahr" in d.changed[0]


def test_confirmation_with_other_change_is_destructive(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC, provisional=True))
    b = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC)).replace(b"TRANSPARENT", b"OPAQUE")
    d = diff_feed("berlin", a, b)
    assert d.change is Change.DESTRUCTIVE
    assert not d.confirmed


def test_any_header_change_is_destructive(berlin: CalendarConfig) -> None:
    a = feed(berlin, Holiday(D1, "Neujahr", Kind.PUBLIC))
    for b in (
        a.replace(b"METHOD:PUBLISH", b"METHOD:REQUEST"),
        a.replace(b"X-WR-CALNAME:", b"X-WR-CALNAME;LANGUAGE=en:"),
        a.replace(b"BEGIN:VEVENT", b"BEGIN:VTODO\r\nUID:t\r\nEND:VTODO\r\nBEGIN:VEVENT", 1),
    ):
        assert diff_feed("berlin", a, b).change is Change.DESTRUCTIVE
