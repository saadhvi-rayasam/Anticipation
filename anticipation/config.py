"""Configuration, the Sheet contract, and the one clock.

Two kinds of settings, kept deliberately apart:

* ``.env`` holds secrets and per-install identifiers (Sheet id, credential
  paths, API key). Never committed.
* ``config.toml`` holds structural configuration that needs shape: area
  coordinates, source URLs, scoring weights, keyword rules.

Your likes, dislikes and week-by-week decisions are in neither. They live in
the Google Sheet so you can change them without editing a file.

There is exactly one clock, created here and passed down. No module below this
one calls ``date.today()``; that is what makes a run reproducible.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .geo import haversine_km

ROOT = Path(__file__).resolve().parent.parent

# Google access is the connectors' job, inside a Claude session. Nothing in
# this package authenticates to Google or calls it; see sheet.py for the
# state-in / write-plan-out boundary that replaces it.

# The Sheet contract. Every listed header must exist on the tab; column ORDER
# is irrelevant, because rows are addressed by header name. Extra columns are
# preserved untouched. This is what prevents a reordered Sheet from writing a
# note into the calendar-id column.
TAB_CONTRACT: dict[str, tuple[str, ...]] = {
    "Weeks": (
        "week_start", "week_end", "status", "chosen_event",
        "calendar_event_id", "notes",
    ),
    "Options": (
        "option_id", "week_start", "type", "title", "date", "start_time",
        "end_time", "location", "cost", "link", "why_youd_like_it", "source",
        "approve", "status",
    ),
    "Places": (
        "name", "address", "note", "lat", "lng", "source_list", "visited",
        "last_suggested",
    ),
    "Preferences": ("category", "item", "notes"),
    "History": (
        "date", "week_start", "type", "title", "venue", "link", "outcome",
        "reason", "tags",
    ),
    "Suggestions": ("added_on", "link_or_name", "notes", "status"),
}

# Created by `init`, not required for the planner to run.
OPTIONAL_TAB_CONTRACT: dict[str, tuple[str, ...]] = {
    "Runs": (
        "started_at", "finished_at", "command", "status", "weeks_touched",
        "options_written", "llm_calls", "cost_usd", "error",
    ),
}

WEEK_STATUSES: frozenset[str] = frozenset(
    {"open", "proposed", "approved", "done", "pre-planned", "skipped"}
)
OPTION_STATUSES: frozenset[str] = frozenset(
    {"proposed", "chosen", "not chosen", "rejected"}
)

# Calendar events carry this key so they can be looked up exactly, rather than
# by searching description text.
CALENDAR_KEY = "anticipation_option_id"

REQUIRED_ENV: tuple[str, ...] = ()


class ConfigError(RuntimeError):
    """Raised with an actionable message when configuration is unusable."""


# --------------------------------------------------------------------------
# Clock
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Clock:
    """The single source of time.

    ``Clock.fixed`` is what tests and ``--today`` use: it pins the date and
    sets the wall clock to local midday, far from any boundary that could make
    a result depend on when the test ran.
    """

    tz: ZoneInfo
    now: datetime

    @classmethod
    def live(cls, tz: ZoneInfo) -> "Clock":
        return cls(tz=tz, now=datetime.now(tz))

    @classmethod
    def fixed(cls, tz: ZoneInfo, day: date) -> "Clock":
        return cls(tz=tz, now=datetime.combine(day, time(12, 0), tzinfo=tz))

    @property
    def today(self) -> date:
        return self.now.date()

    def week_start(self, day: date | None = None) -> date:
        """The Monday of the week containing ``day``."""
        d = day or self.today
        return d - timedelta(days=d.weekday())

    def planning_weeks(self, count: int) -> list[tuple[date, date]]:
        """``count`` consecutive (Monday, Sunday) pairs, starting this week."""
        first = self.week_start()
        return [
            (first + timedelta(days=7 * i), first + timedelta(days=7 * i + 6))
            for i in range(count)
        ]


# --------------------------------------------------------------------------
# Config sections
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Area:
    """An allowed area, as an anchor point and a radius."""

    name: str
    lat: float
    lng: float
    radius_km: float

    def contains(self, lat: float, lng: float) -> bool:
        return haversine_km(self.lat, self.lng, lat, lng) <= self.radius_km

    def distance_km(self, lat: float, lng: float) -> float:
        return haversine_km(self.lat, self.lng, lat, lng)


@dataclass(frozen=True)
class Source:
    """One entry in the source registry."""

    id: str
    tier: int
    enabled: bool
    parser: str
    url: str
    free_policy: str
    horizon_days: int
    params: dict[str, str] = field(default_factory=dict)

    VALID_PARSERS = frozenset({"socrata", "jsonld", "ics", "llm"})
    VALID_FREE_POLICIES = frozenset({"field", "assume_free", "verify"})


@dataclass(frozen=True)
class Scoring:
    like_match: int
    inferred_match: int
    special_occasion: int
    novelty: int
    travel_penalty_per_km: float
    crowd_risk: int
    registration_risk: int


@dataclass(frozen=True)
class LlmConfig:
    enabled: bool
    model: str
    max_calls_per_run: int
    effort: str
    max_chars_per_page: int


@dataclass(frozen=True)
class RunConfig:
    timezone: str
    planning_weeks_ahead: int
    weekday_earliest_start: time
    max_cost_usd: float


@dataclass(frozen=True)
class Config:
    run: RunConfig
    llm: LlmConfig
    scoring: Scoring
    areas: tuple[Area, ...]
    sources: tuple[Source, ...]
    exclude_keywords: tuple[str, ...]
    exclude_categories: tuple[str, ...]
    crowd_risk_keywords: tuple[str, ...]
    sheet_id: str | None
    calendar_id: str
    notify_email: str | None
    anthropic_api_key: str | None
    ca_bundle: Path | None
    tz: ZoneInfo
    config_path: Path

    def clock(self, today: date | None = None) -> Clock:
        return Clock.fixed(self.tz, today) if today else Clock.live(self.tz)

    def enabled_sources(self) -> tuple[Source, ...]:
        """Enabled sources in a stable order, so runs are comparable."""
        return tuple(sorted((s for s in self.sources if s.enabled), key=lambda s: s.id))

    def area_for(self, lat: float, lng: float) -> Area | None:
        """The tightest matching area, or None if the point is out of bounds.

        Sorted by radius so a venue in a small neighbourhood circle is reported as that
        neighbourhood rather than the larger city circle that also contains it.
        """
        matches = [a for a in self.areas if a.contains(lat, lng)]
        return min(matches, key=lambda a: (a.radius_km, a.name)) if matches else None


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def _require(table: dict[str, Any], key: str, where: str) -> Any:
    if key not in table:
        raise ConfigError(f"config.toml: [{where}] is missing required key '{key}'")
    return table[key]


def _parse_hhmm(raw: str, where: str) -> time:
    try:
        hh, mm = (int(part) for part in str(raw).split(":", 1))
        return time(hh, mm)
    except (ValueError, TypeError) as exc:
        raise ConfigError(
            f"config.toml: [{where}] expected a HH:MM time, got {raw!r}"
        ) from exc


def _resolve_ca_bundle() -> Path | None:
    """Find a CA bundle and make every HTTP library in the process use it.

    Some machines run TLS-inspecting software (antivirus, Zscaler, corporate
    proxies) whose root CA is in the Windows certificate store. Python's own
    ``ssl`` reads that store, but ``requests``, ``httplib2`` and ``pip`` use a
    bundled ``certifi`` file that does not contain it, so they fail where the
    interpreter succeeds. Pointing all of them at one combined bundle fixes
    that without ever disabling verification.
    """
    for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        value = os.environ.get(var)
        if value and Path(value).is_file():
            bundle = Path(value)
            break
    else:
        default = ROOT / ".certs" / "ca-bundle.pem"
        bundle = default if default.is_file() else None

    if bundle:
        resolved = str(bundle)
        os.environ.setdefault("SSL_CERT_FILE", resolved)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", resolved)
    return bundle


def load_config(
    config_path: Path | None = None, env_path: Path | None = None
) -> Config:
    """Load and validate ``.env`` and ``config.toml``.

    Fails loudly and specifically. A run that starts with bad configuration is
    worse than one that refuses to start.
    """
    from dotenv import load_dotenv

    load_dotenv(env_path or ROOT / ".env")

    path = config_path or ROOT / "config.toml"
    if not path.is_file():
        raise ConfigError(
            f"{path.name} not found. Copy config.toml.example to config.toml "
            f"and edit it (expected at {path})."
        )
    with path.open("rb") as handle:
        raw = tomllib.load(handle)

    missing_env = [key for key in REQUIRED_ENV if not os.environ.get(key)]
    if missing_env:
        raise ConfigError(
            f".env is missing: {', '.join(missing_env)}. "
            "Copy .env.example to .env and fill it in."
        )

    run_table = raw.get("run", {})
    tz_name = run_table.get("timezone", "America/New_York")
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(
            f"config.toml: unknown timezone {tz_name!r}. On Windows this also "
            "means the 'tzdata' package is required; see requirements.txt."
        ) from exc

    weeks_ahead = int(run_table.get("planning_weeks_ahead", 4))
    if not 1 <= weeks_ahead <= 12:
        raise ConfigError(
            f"config.toml: [run] planning_weeks_ahead must be 1-12, got {weeks_ahead}"
        )

    run = RunConfig(
        timezone=tz_name,
        planning_weeks_ahead=weeks_ahead,
        weekday_earliest_start=_parse_hhmm(
            run_table.get("weekday_earliest_start", "18:30"), "run"
        ),
        max_cost_usd=float(run_table.get("max_cost_usd", 20.0)),
    )

    llm_table = raw.get("llm", {})
    llm = LlmConfig(
        enabled=bool(llm_table.get("enabled", False)),
        model=str(llm_table.get("model", "claude-haiku-5-5")),
        max_calls_per_run=int(llm_table.get("max_calls_per_run", 0)),
        effort=str(llm_table.get("effort", "low")),
        max_chars_per_page=int(llm_table.get("max_chars_per_page", 40000)),
    )
    if llm.enabled and llm.max_calls_per_run <= 0:
        raise ConfigError(
            "config.toml: [llm] enabled = true but max_calls_per_run is 0, so "
            "every call would be refused. Raise the cap or disable the LLM."
        )

    scoring_table = raw.get("scoring", {})
    scoring = Scoring(
        like_match=int(scoring_table.get("like_match", 10)),
        inferred_match=int(scoring_table.get("inferred_match", 4)),
        special_occasion=int(scoring_table.get("special_occasion", 6)),
        novelty=int(scoring_table.get("novelty", 3)),
        travel_penalty_per_km=float(scoring_table.get("travel_penalty_per_km", -0.4)),
        crowd_risk=int(scoring_table.get("crowd_risk", -3)),
        registration_risk=int(scoring_table.get("registration_risk", -4)),
    )

    areas: list[Area] = []
    for entry in raw.get("areas", []):
        areas.append(
            Area(
                name=str(_require(entry, "name", "[[areas]]")),
                lat=float(_require(entry, "lat", "[[areas]]")),
                lng=float(_require(entry, "lng", "[[areas]]")),
                radius_km=float(_require(entry, "radius_km", "[[areas]]")),
            )
        )
    if not areas:
        raise ConfigError(
            "config.toml: no [[areas]] defined, so every event would be "
            "rejected as out of bounds."
        )

    sources: list[Source] = []
    seen_ids: set[str] = set()
    for entry in raw.get("sources", []):
        source_id = str(_require(entry, "id", "[[sources]]"))
        if source_id in seen_ids:
            raise ConfigError(f"config.toml: duplicate source id {source_id!r}")
        seen_ids.add(source_id)

        parser = str(_require(entry, "parser", f"[[sources]] {source_id}"))
        if parser not in Source.VALID_PARSERS:
            raise ConfigError(
                f"config.toml: source {source_id!r} has unknown parser "
                f"{parser!r}; expected one of {sorted(Source.VALID_PARSERS)}"
            )
        free_policy = str(entry.get("free_policy", "verify"))
        if free_policy not in Source.VALID_FREE_POLICIES:
            raise ConfigError(
                f"config.toml: source {source_id!r} has unknown free_policy "
                f"{free_policy!r}; expected one of "
                f"{sorted(Source.VALID_FREE_POLICIES)}"
            )
        source = Source(
            id=source_id,
            tier=int(entry.get("tier", 0)),
            enabled=bool(entry.get("enabled", False)),
            parser=parser,
            url=str(_require(entry, "url", f"[[sources]] {source_id}")),
            free_policy=free_policy,
            horizon_days=int(entry.get("horizon_days", 30)),
            params={str(k): str(v) for k, v in (entry.get("params") or {}).items()},
        )
        if source.enabled and source.parser == "llm" and not llm.enabled:
            raise ConfigError(
                f"config.toml: source {source_id!r} needs the LLM parser but "
                "[llm] enabled is false. Enable the LLM or disable the source."
            )
        sources.append(source)

    if not any(s.enabled for s in sources):
        raise ConfigError("config.toml: no [[sources]] are enabled, so no events can be found.")

    return Config(
        run=run,
        llm=llm,
        scoring=scoring,
        areas=tuple(areas),
        sources=tuple(sources),
        exclude_keywords=tuple(
            str(k).lower() for k in raw.get("exclude", {}).get("keywords", [])
        ),
        exclude_categories=tuple(
            str(k).lower() for k in raw.get("exclude", {}).get("categories", [])
        ),
        crowd_risk_keywords=tuple(
            str(k).lower()
            for k in raw.get("crowd_risk_keywords", {}).get("keywords", [])
        ),
        # Recorded for reference only - the connectors do the reading and
        # writing, so nothing here needs it to run.
        sheet_id=os.environ.get("PLANNER_SHEET_ID") or None,
        calendar_id=os.environ.get("CALENDAR_ID", "primary"),
        notify_email=os.environ.get("NOTIFY_EMAIL") or None,
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
        ca_bundle=_resolve_ca_bundle(),
        tz=tz,
        config_path=path,
    )
