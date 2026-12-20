"""Command line entry point.

    python -m anticipation doctor [--state state.json] [--skip-sources]

``doctor`` is a preflight check. It makes no writes and needs no credentials:
Google access belongs to the connectors in the Claude session, not here.

Given ``--state``, it also validates a Sheet dump the session produced - the
header contract, the week statuses, dangling references - so schema drift is
caught before any planning happens.

Exit codes: 0 all clear (warnings allowed), 1 at least one check failed,
2 configuration could not be loaded at all.
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Iterable

from . import jsonld
from .config import TAB_CONTRACT, WEEK_STATUSES, Config, ConfigError, load_config
from .fetch import USER_AGENT, FetchError, fetch, ssl_context
from .sheet import SheetError, Workbook

OK, WARN, FAIL = "OK", "WARN", "FAIL"


@dataclass
class Check:
    name: str
    status: str
    detail: str


def _render(checks: Iterable[Check]) -> None:
    rows = list(checks)
    width = max((len(c.name) for c in rows), default=0)
    for check in rows:
        print(f"{check.name.ljust(width)}  {check.status:<4}  {check.detail}")


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------


def _check_config(cfg: Config) -> list[Check]:
    enabled = cfg.enabled_sources()
    checks = [
        Check(
            "config",
            OK,
            f"{cfg.config_path.name}: {len(cfg.areas)} areas, "
            f"{len(enabled)}/{len(cfg.sources)} sources enabled, "
            f"{cfg.run.planning_weeks_ahead}-week horizon, "
            f"weekdays from {cfg.run.weekday_earliest_start:%H:%M}",
        ),
    ]

    if cfg.llm.enabled:
        if cfg.anthropic_api_key:
            checks.append(
                Check(
                    "llm",
                    OK,
                    f"{cfg.llm.model}, max {cfg.llm.max_calls_per_run} calls/run, "
                    f"effort {cfg.llm.effort}",
                )
            )
        else:
            checks.append(
                Check(
                    "llm",
                    FAIL,
                    "enabled in config.toml but ANTHROPIC_API_KEY is not set",
                )
            )
    else:
        tier1 = [s for s in cfg.sources if s.parser == "llm"]
        checks.append(
            Check(
                "llm",
                OK,
                "disabled - zero model calls, zero cost "
                f"({len(tier1)} tier-1 source(s) therefore inactive)",
            )
        )
    return checks


def _check_tls(cfg: Config) -> Check:
    """Confirm an HTTPS fetch verifies, and say which trust store did it.

    Only event sources are fetched from here, but a machine doing TLS
    interception will break those too, so it is worth checking once.
    """
    context = ssl_context(cfg.ca_bundle)
    request = urllib.request.Request(
        "https://data.cityofnewyork.us/resource/w3wp-dpdi.json?$limit=1",
        headers={"User-Agent": USER_AGENT},
    )
    source = f"bundle {cfg.ca_bundle.name}" if cfg.ca_bundle else "system trust store"
    try:
        with urllib.request.urlopen(request, timeout=20, context=context) as response:
            return Check("tls", OK, f"verified via {source} (HTTP {response.status})")
    except urllib.error.HTTPError as exc:
        return Check("tls", OK, f"verified via {source} (HTTP {exc.code})")
    except ssl.SSLCertVerificationError as exc:
        return Check(
            "tls",
            FAIL,
            f"certificate verification failed ({exc.verify_message or exc}). "
            "If this machine runs TLS-inspecting software, concatenate its "
            "root CA onto certifi's bundle and point SSL_CERT_FILE at it.",
        )
    except (urllib.error.URLError, OSError) as exc:
        return Check("tls", FAIL, f"no HTTPS connectivity: {exc}")


def _check_state(path: str) -> list[Check]:
    """Validate a Sheet dump produced by the session's connectors."""
    try:
        book = Workbook.from_file(path)
    except SheetError as exc:
        return [Check("state", FAIL, str(exc))]

    checks = [
        Check(
            "state",
            OK,
            f"{path}: tabs {', '.join(book.tab_names)}; "
            f"{len(book.calendar)} calendar event(s)"
            + (f"; today={book.today}" if book.today else ""),
        )
    ]

    for report in book.verify_headers():
        label = f"  tab {report.tab}"
        required = report.tab in TAB_CONTRACT
        if not report.exists:
            checks.append(
                Check(
                    label,
                    FAIL if required else WARN,
                    "not in the state file"
                    + ("" if required else " (optional)"),
                )
            )
        elif report.duplicated:
            checks.append(
                Check(label, FAIL, f"duplicate column(s): {list(report.duplicated)}")
            )
        elif report.missing:
            checks.append(
                Check(label, FAIL, f"missing column(s): {list(report.missing)}")
            )
        elif report.extra:
            checks.append(
                Check(label, OK, f"{len(report.live)} columns (+{list(report.extra)})")
            )
        else:
            checks.append(Check(label, OK, f"{len(report.live)} columns"))

    if any(c.status == FAIL for c in checks):
        return checks
    checks.extend(_check_data(book))
    return checks


def _check_data(book: Workbook) -> list[Check]:
    """Sanity-check the contents, not just the shape."""
    checks: list[Check] = []

    weeks = book["Weeks"].read()
    bad = sorted({w["status"] for w in weeks if w["status"] not in WEEK_STATUSES})
    if bad:
        checks.append(
            Check(
                "  weeks",
                FAIL,
                f"{len(weeks)} rows; unrecognised status value(s) {bad}; "
                f"allowed: {sorted(WEEK_STATUSES)}",
            )
        )
    else:
        tally: dict[str, int] = {}
        for week in weeks:
            tally[week["status"]] = tally.get(week["status"], 0) + 1
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(tally.items()))
        checks.append(Check("  weeks", OK, f"{len(weeks)} rows ({summary})"))

    # An approved week with no event id means the calendar write and the Sheet
    # write got out of step - exactly the state `apply` is built to reconcile.
    orphans = [
        w["week_start"]
        for w in weeks
        if w["status"] == "approved" and not w["calendar_event_id"].strip()
    ]
    if orphans:
        checks.append(
            Check(
                "  weeks/calendar",
                WARN,
                f"approved with no calendar_event_id: {orphans} - "
                "`apply` will reconcile",
            )
        )

    options = book["Options"].read()
    known_weeks = {w["week_start"] for w in weeks}
    dangling = sorted(
        {o["week_start"] for o in options if o["week_start"] not in known_weeks}
    )
    awaiting = [o for o in options if o["approve"].strip() and o["status"] == "proposed"]
    detail = f"{len(options)} rows; {len(awaiting)} approved and awaiting `apply`"
    checks.append(
        Check("  options", WARN if dangling else OK, detail)
        if not dangling
        else Check(
            "  options", WARN, f"{detail}; week_start not in Weeks: {dangling}"
        )
    )

    places = book["Places"].read()
    no_coords = [p for p in places if not (p["lat"].strip() and p["lng"].strip())]
    unvisited = [p for p in places if p["visited"].strip().lower() != "yes"]
    detail = f"{len(places)} rows, {len(unvisited)} unvisited"
    if no_coords:
        checks.append(
            Check(
                "  places",
                WARN,
                f"{detail}; {len(no_coords)} without lat/lng "
                "(excluded from nearby-food matching)",
            )
        )
    else:
        checks.append(Check("  places", OK, detail))

    prefs = book["Preferences"].read()
    by_category: dict[str, int] = {}
    for pref in prefs:
        key = pref["category"].strip().lower()
        by_category[key] = by_category.get(key, 0) + 1
    checks.append(
        Check(
            "  preferences",
            OK if by_category.get("like") else WARN,
            ", ".join(f"{k}: {v}" for k, v in sorted(by_category.items()))
            or "empty - nothing to score against",
        )
    )
    return checks


def _check_sources(cfg: Config) -> list[Check]:
    """Fetch each enabled source and report what a parser would actually get.

    Counts real Event objects, not script blocks: one block can hold two
    hundred of them, so a block count says nothing about coverage.
    """
    checks: list[Check] = []

    for source in cfg.enabled_sources():
        label = f"  src {source.id}"
        try:
            response = fetch(source.url, params=source.params, ca_bundle=cfg.ca_bundle)
        except FetchError as exc:
            checks.append(Check(label, FAIL, f"{exc} ({exc.url})"))
            continue

        retried = "" if response.attempts == 1 else f", {response.attempts} attempts"
        detail = f"HTTP {response.status}, {response.kilobytes}KB{retried}"

        if source.parser == "socrata":
            try:
                rows = json.loads(response.text)
            except json.JSONDecodeError:
                checks.append(Check(label, FAIL, f"{detail}, not valid JSON"))
                continue
            count = len(rows) if isinstance(rows, list) else 0
            checks.append(Check(label, OK if count else WARN, f"{detail}, {count} rows"))
        elif source.parser == "jsonld":
            count = jsonld.count_events(response.text)
            checks.append(
                Check(
                    label,
                    OK if count else FAIL,
                    f"{detail}, {count} events"
                    + ("" if count else " - page shape may have changed"),
                )
            )
        else:
            checks.append(
                Check(label, OK, f"{detail}, tier {source.tier} ({source.parser})")
            )
    return checks


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"config  FAIL  {exc}", file=sys.stderr)
        return 2

    checks = _check_config(cfg)
    checks.append(_check_tls(cfg))

    if args.state:
        checks.extend(_check_state(args.state))
    else:
        checks.append(
            Check(
                "state",
                WARN,
                "no --state given; Sheet contents not checked "
                "(dump the tabs with the connector to validate them)",
            )
        )

    if args.skip_sources:
        checks.append(Check("sources", WARN, "skipped (--skip-sources)"))
    else:
        checks.extend(_check_sources(cfg))

    _render(checks)

    failures = sum(1 for c in checks if c.status == FAIL)
    warnings = sum(1 for c in checks if c.status == WARN)
    print()
    print(
        f"{len(checks)} checks: {len(checks) - failures - warnings} ok, "
        f"{warnings} warning(s), {failures} failure(s)"
    )
    return 1 if failures else 0


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {"doctor": cmd_doctor}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m anticipation",
        description="Anticipation helper checks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="preflight checks; makes no writes")
    doctor.add_argument(
        "--state",
        metavar="FILE",
        help="a Sheet dump produced by the session's connectors, to validate",
    )
    doctor.add_argument(
        "--skip-sources",
        action="store_true",
        help="do not fetch event sources (faster, no outbound requests)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
