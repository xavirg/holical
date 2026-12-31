from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from holical import diff
from holical.build import Report, build
from holical.config import ConfigError, check_overrides_dir, load_config
from holical.http import make_session
from holical.ics import FeedError
from holical.sources import SourceError
from holical.validate import ValidationFailed

# After this day, missing data for the current year is worth an issue.
ALERT_AFTER = (1, 15)


def _annotate(level: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Workflow commands are one line; unescaped newlines would truncate the annotation.
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level}::{escaped}", file=sys.stderr)
    else:
        print(f"{level}: {message}", file=sys.stderr)


def _github_output(key: str, value: str) -> None:
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def cmd_build(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    report = build(
        config,
        args.overrides,
        args.out,
        previous_dir=args.previous,
        pending_dir=args.pending,
        session=make_session(),
        now=datetime.now(UTC),
        base_url=args.base_url,
    )
    for w in report.warnings:
        _annotate("warning", w)
    for cal_id, year in report.missing_local:
        _annotate("notice", f"{cal_id} {year}: local holidays not published yet")
    for cal_id, year in report.provisional:
        _annotate("notice", f"{cal_id} {year}: official calendar not published; dates provisional")
    if args.report:
        args.report.write_text(report.to_json(), encoding="utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Build\n\n" + report.to_markdown() + "\n")
    print(f"built {len(config.calendars)} feeds in {args.out}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    files = check_overrides_dir(args.overrides, config)
    print(f"ok: {len(config.calendars)} calendars, {len(files)} override files")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    diffs = diff.diff_dirs(args.old, args.new)
    change = diff.overall(diffs)
    md = diff.to_markdown(diffs)
    print(md, end="")
    if args.summary:
        args.summary.write_text(md, encoding="utf-8")
    _github_output("change", change.value)
    return 0


def alerts(report: Report, today: date) -> list[dict[str, str]]:
    if (today.month, today.day) < ALERT_AFTER:
        return []
    found = []
    for cal_id, year in report.missing_local:
        if year == today.year:
            found.append(
                {
                    "title": f"Local holidays missing: {cal_id} {year}",
                    "body": f"The official source has no local holidays for `{cal_id}` in {year}. "
                    f"Add them to `overrides/{year}.yaml` if they were published elsewhere.",
                }
            )
    for cal_id, year in report.provisional:
        if year == today.year:
            found.append(
                {
                    "title": f"Provisional calendar: {cal_id} {year}",
                    "body": f"The official {year} calendar for `{cal_id}` is still not available; "
                    "public holidays are published as provisional.",
                }
            )
    return found


def cmd_alerts(args: argparse.Namespace) -> int:
    try:
        data = json.loads(args.report.read_text(encoding="utf-8"))
        report = Report(
            warnings=data["warnings"],
            missing_local=[tuple(x) for x in data["missing_local"]],
            provisional=[tuple(x) for x in data["provisional"]],
            counts=[tuple(x) for x in data.get("counts", [])],
        )
    except (ValueError, KeyError, TypeError) as e:
        raise ConfigError(f"{args.report}: not a valid build report: {e!r}") from e
    today = args.today or datetime.now(UTC).date()
    print(json.dumps(alerts(report, today), ensure_ascii=False))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="holical", description="Public holiday calendars as iCalendar feeds."
    )
    p.add_argument("--config", type=Path, default=Path("calendars.yaml"))
    p.add_argument("--overrides", type=Path, default=Path("overrides"))
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="fetch sources, validate and write feeds")
    b.add_argument("--out", type=Path, default=Path("dist"))
    b.add_argument(
        "--previous", type=Path, help="currently published feeds (keeps DTSTAMP/SEQUENCE)"
    )
    b.add_argument(
        "--pending",
        type=Path,
        help="feeds of an open review PR (reuses their DTSTAMP/SEQUENCE so the PR doesn't churn)",
    )
    b.add_argument("--report", type=Path, help="write a JSON build report")
    b.add_argument("--base-url", help="public URL of the feeds, for webcal links")
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("check", help="validate config and overrides offline")
    c.set_defaults(func=cmd_check)

    d = sub.add_parser("diff", help="classify changes between two feed directories")
    d.add_argument("old", type=Path)
    d.add_argument("new", type=Path)
    d.add_argument("--summary", type=Path, help="write the markdown summary here")
    d.set_defaults(func=cmd_diff)

    a = sub.add_parser("alerts", help="list issues to open for a build report")
    a.add_argument("report", type=Path)
    a.add_argument("--today", type=date.fromisoformat, help="YYYY-MM-DD (default: today, UTC)")
    a.set_defaults(func=cmd_alerts)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, FeedError, OSError, SourceError, ValidationFailed) as e:
        _annotate("error", str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
