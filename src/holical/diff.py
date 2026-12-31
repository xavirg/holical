"""Classify the difference between the published feeds and a fresh build.

ADDITIVE changes (new events, new feeds, provisional events becoming confirmed)
are safe to publish automatically. Anything else (removed events, renamed events,
removed feeds, renamed calendars) is DESTRUCTIVE and needs human review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from holical import ics
from holical.model import PROVISIONAL_LABEL


class Change(StrEnum):
    NONE = "none"
    ADDITIVE = "additive"
    DESTRUCTIVE = "destructive"


@dataclass
class FeedDiff:
    feed: str
    added: list[str] = field(default_factory=list)
    confirmed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)

    @property
    def change(self) -> Change:
        if self.removed or self.changed:
            return Change.DESTRUCTIVE
        if self.added or self.confirmed:
            return Change.ADDITIVE
        return Change.NONE


def _line(e: ics.PublishedEvent) -> str:
    return f"{e.start} {e.summary}"


def diff_feed(name: str, old: bytes | None, new: bytes | None) -> FeedDiff:
    d = FeedDiff(name)
    old_head, old_ev = ics.parse(old) if old is not None else ({}, {})
    new_head, new_ev = ics.parse(new) if new is not None else ({}, {})
    if old is not None and new is None:
        d.removed.append(f"feed {name} deleted")
    if old is not None and new is not None:
        for key in sorted(old_head.keys() | new_head.keys()):
            if old_head.get(key) != new_head.get(key):
                d.changed.append(f"{key}: {old_head.get(key)!r} → {new_head.get(key)!r}")
    for uid in sorted(old_ev.keys() - new_ev.keys()):
        d.removed.append(_line(old_ev[uid]))
    for uid in sorted(new_ev.keys() - old_ev.keys()):
        d.added.append(_line(new_ev[uid]))
    for uid in sorted(old_ev.keys() & new_ev.keys()):
        a, b = old_ev[uid], new_ev[uid]
        if a.other == b.other:
            if a.content() == b.content():
                continue
            if _is_confirmation(a, b):
                d.confirmed.append(f"{_line(a)} → {b.summary}")
                continue
        line = f"{_line(a)} → {b.summary} [{b.status}]"
        if a.other != b.other:
            line += f" {sorted(set(a.other) ^ set(b.other))}"
        d.changed.append(line)
    return d


def _is_confirmation(a: ics.PublishedEvent, b: ics.PublishedEvent) -> bool:
    """Provisional → confirmed with nothing else changed (title just loses its suffix)."""
    return (
        a.status == "TENTATIVE"
        and b.status == "CONFIRMED"
        and a.categories == b.categories
        and a.summary in {f"{b.summary} ({label})" for label in PROVISIONAL_LABEL.values()}
    )


def _files(directory: Path) -> set[str]:
    """Relative paths of all files except git metadata. Dotfiles count: publishing replaces
    everything but .git, so deleting one must go through review like any other file."""
    if not directory.is_dir():  # rglob would silently yield nothing
        raise FileNotFoundError(f"{directory}: not a directory")
    paths = (p.relative_to(directory) for p in directory.rglob("*") if p.is_file())
    return {p.as_posix() for p in paths if p.parts[0] != ".git"}


def diff_dirs(old_dir: Path, new_dir: Path) -> list[FeedDiff]:
    old_files, new_files = _files(old_dir), _files(new_dir)
    result = []
    # Non-feed files (index.html): updates are safe, deletions need review.
    for name in sorted(
        (old_files | new_files) - {n for n in old_files | new_files if n.endswith(".ics")}
    ):
        d = FeedDiff(name)
        old, new = old_dir / name, new_dir / name
        if name not in new_files:
            d.removed.append(f"{name} deleted")
        elif name not in old_files or old.read_bytes() != new.read_bytes():
            d.added.append(f"{name} updated")
        result.append(d)
    for name in sorted(n for n in old_files | new_files if n.endswith(".ics")):
        old, new = old_dir / name, new_dir / name
        result.append(
            diff_feed(
                name.removesuffix(".ics"),
                old.read_bytes() if old.exists() else None,
                new.read_bytes() if new.exists() else None,
            )
        )
    return result


def overall(diffs: list[FeedDiff]) -> Change:
    changes = {d.change for d in diffs}
    for c in (Change.DESTRUCTIVE, Change.ADDITIVE):
        if c in changes:
            return c
    return Change.NONE


def to_markdown(diffs: list[FeedDiff]) -> str:
    out = [f"**Change: {overall(diffs)}**", ""]
    sections = (
        ("Removed", "removed"),
        ("Changed", "changed"),
        ("Added", "added"),
        ("Confirmed", "confirmed"),
    )
    for d in diffs:
        if d.change is Change.NONE:
            continue
        out.append(f"### {d.feed} ({d.change})")
        for title, attr in sections:
            if lines := getattr(d, attr):
                out.append(f"- {title}:")
                out += [f"  - {line}" for line in lines]
        out.append("")
    return "\n".join(out).rstrip() + "\n"
