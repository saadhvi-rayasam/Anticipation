"""The Sheet as data in, writes out. No network, no Google credentials.

The connectors already handle Google access, and they only exist inside a
Claude session. So this module never calls Google. Instead:

    1. The session reads the tabs with the Sheets connector and saves them,
       plus the calendar, into one state JSON file.
    2. ``plan`` / ``apply`` load that file, decide everything here in tested
       Python, and emit a write plan: exact ranges and exact values.
    3. The session applies that plan with the connectors.

The model moves data; it never decides what goes where. Every range in the
plan is computed from the live header row, so a reordered column cannot send a
note into the calendar-id field — which is the bug this design exists to stop.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import OPTIONAL_TAB_CONTRACT, TAB_CONTRACT


class SheetError(RuntimeError):
    """Raised for a contract violation or an unusable state file."""


def _a1_column(index: int) -> str:
    """0-based column index to an A1 letter (0 -> A, 26 -> AA)."""
    if index < 0:
        raise ValueError(f"column index must be non-negative, got {index}")
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


class Row(MutableMapping):
    """One Sheet row, addressed by header name and aware of its own position."""

    __slots__ = ("tab_name", "number", "_values", "_original")

    def __init__(self, tab_name: str, number: int, values: dict[str, str]) -> None:
        self.tab_name = tab_name
        self.number = number
        self._values = dict(values)
        self._original = dict(values)

    def __getitem__(self, key: str) -> str:
        try:
            return self._values[key]
        except KeyError:
            raise KeyError(
                f"{self.tab_name} has no column {key!r}; "
                f"available: {sorted(self._values)}"
            ) from None

    def __setitem__(self, key: str, value: Any) -> None:
        if key not in self._values:
            raise KeyError(
                f"cannot set unknown column {key!r} on {self.tab_name}; "
                f"available: {sorted(self._values)}"
            )
        self._values[key] = "" if value is None else str(value)

    def __delitem__(self, key: str) -> None:
        raise SheetError("columns cannot be deleted through a Row")

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f"Row({self.tab_name}!{self.number} {self._values!r})"

    @property
    def dirty(self) -> bool:
        return self._values != self._original

    @property
    def changes(self) -> dict[str, tuple[str, str]]:
        """``{column: (before, after)}`` for changed cells only."""
        return {
            key: (self._original[key], value)
            for key, value in self._values.items()
            if self._original.get(key) != value
        }

    def mark_clean(self) -> None:
        self._original = dict(self._values)

    def is_blank(self) -> bool:
        return not any(str(v).strip() for v in self._values.values())


@dataclass
class HeaderReport:
    tab: str
    exists: bool
    missing: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    duplicated: tuple[str, ...] = ()
    live: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.exists and not self.missing and not self.duplicated


@dataclass
class Write:
    """One instruction for the session to carry out with a connector."""

    op: str  # "update" or "append"
    tab: str
    values: list[list[str]]
    range: str | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"op": self.op, "tab": self.tab, "values": self.values}
        if self.range:
            payload["range"] = self.range
        if self.note:
            payload["note"] = self.note
        return payload


class Tab:
    """A single tab, loaded from the state file."""

    def __init__(
        self,
        name: str,
        headers: tuple[str, ...],
        rows: list[Row],
        plan: "WritePlan",
    ) -> None:
        self.name = name
        self.headers = headers
        self._rows = rows
        self._plan = plan

    @property
    def last_column(self) -> str:
        return _a1_column(len(self.headers) - 1)

    def read(self) -> list[Row]:
        return self._rows

    def find(self, **criteria: str) -> Row | None:
        for row in self._rows:
            if all(row.get(k, "") == v for k, v in criteria.items()):
                return row
        return None

    def find_all(self, **criteria: str) -> list[Row]:
        return [
            row
            for row in self._rows
            if all(row.get(k, "") == v for k, v in criteria.items())
        ]

    def save(self, row: Row, note: str = "") -> bool:
        """Queue a row update. Returns False if nothing changed."""
        if not row.dirty:
            return False
        if row.tab_name != self.name:
            raise SheetError(
                f"row belongs to {row.tab_name!r}, cannot be saved to {self.name!r}"
            )
        self._plan.add(
            Write(
                op="update",
                tab=self.name,
                range=(
                    f"{self.name}!A{row.number}:{self.last_column}{row.number}"
                ),
                values=[[row.get(h, "") for h in self.headers]],
                note=note
                or ", ".join(
                    f"{col}: {before!r} -> {after!r}"
                    for col, (before, after) in sorted(row.changes.items())
                ),
            )
        )
        row.mark_clean()
        return True

    def save_all(self, rows: list[Row]) -> int:
        return sum(1 for row in rows if self.save(row))

    def append(self, records: list[dict[str, Any]], note: str = "") -> int:
        """Queue appended rows, each a mapping of column name to value."""
        if not records:
            return 0
        values: list[list[str]] = []
        for record in records:
            unknown = set(record) - set(self.headers)
            if unknown:
                raise SheetError(
                    f"cannot append to {self.name}: unknown columns "
                    f"{sorted(unknown)}; available: {list(self.headers)}"
                )
            values.append(
                [
                    "" if record.get(h) is None else str(record.get(h, ""))
                    for h in self.headers
                ]
            )
        self._plan.add(
            Write(op="append", tab=self.name, values=values, note=note)
        )
        return len(values)


@dataclass
class WritePlan:
    """Everything a run wants changed, as data the session can apply."""

    writes: list[Write] = field(default_factory=list)
    calendar_events: list[dict[str, Any]] = field(default_factory=list)
    email: dict[str, str] | None = None
    summary: str = ""

    def add(self, write: Write) -> None:
        self.writes.append(write)

    @property
    def is_empty(self) -> bool:
        return not (self.writes or self.calendar_events or self.email)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "writes": [w.to_dict() for w in self.writes],
            "calendar_events": self.calendar_events,
            "email": self.email,
        }

    def to_json(self, indent: int = 2) -> str:
        # sort_keys keeps the output byte-stable for golden tests.
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, ensure_ascii=False)

    def describe(self) -> str:
        """Human-readable form, for --dry-run."""
        if self.is_empty:
            return "no changes"
        lines: list[str] = []
        for write in self.writes:
            target = write.range or f"{write.tab} (append)"
            lines.append(f"  {write.op:<6} {target}")
            if write.note:
                lines.append(f"         {write.note}")
        for event in self.calendar_events:
            lines.append(
                f"  create calendar: {event.get('summary')} "
                f"@ {event.get('startTime')}"
            )
        if self.email:
            lines.append(f"  email: {self.email.get('subject')}")
        return "\n".join(lines)


class Workbook:
    """The tabs and calendar a run was given, plus the plan it produces."""

    def __init__(self, state: dict[str, Any]) -> None:
        raw_tabs = state.get("tabs")
        if not isinstance(raw_tabs, dict) or not raw_tabs:
            raise SheetError(
                "state file has no 'tabs' object. Expected "
                '{"tabs": {"Weeks": {"headers": [...], "rows": [[...]]}, ...}}'
            )

        self.plan = WritePlan()
        self.calendar: list[dict[str, Any]] = list(state.get("calendar") or [])
        self.today: str | None = state.get("today")
        self._tabs: dict[str, Tab] = {}
        self._headers: dict[str, tuple[str, ...]] = {}

        for name, block in raw_tabs.items():
            if not isinstance(block, dict):
                raise SheetError(f"tab {name!r} must be an object with headers and rows")
            headers = tuple(str(h).strip() for h in (block.get("headers") or []))
            if not headers:
                raise SheetError(f"tab {name!r} has no header row")
            self._headers[name] = headers

            rows: list[Row] = []
            for offset, raw in enumerate(block.get("rows") or [], start=2):
                padded = list(raw) + [""] * (len(headers) - len(raw))
                row = Row(name, offset, dict(zip(headers, map(_as_text, padded))))
                if not row.is_blank():
                    rows.append(row)
            self._tabs[name] = Tab(name, headers, rows, self.plan)

        self.tab_names: tuple[str, ...] = tuple(self._tabs)

    @classmethod
    def from_file(cls, path: Path | str) -> "Workbook":
        file = Path(path)
        if not file.is_file():
            raise SheetError(f"state file not found: {file}")
        try:
            return cls(json.loads(file.read_text(encoding="utf8")))
        except json.JSONDecodeError as exc:
            raise SheetError(f"state file is not valid JSON: {exc}") from exc

    def __getitem__(self, tab_name: str) -> Tab:
        if tab_name not in self._tabs:
            raise SheetError(
                f"Tab {tab_name!r} is not in the state file. Present: "
                f"{list(self.tab_names)}"
            )
        tab = self._tabs[tab_name]
        required = {**TAB_CONTRACT, **OPTIONAL_TAB_CONTRACT}.get(tab_name)
        if required:
            missing = [h for h in required if h not in tab.headers]
            if missing:
                raise SheetError(
                    f"Tab {tab_name!r} is missing required column(s) {missing}. "
                    "Run `python -m anticipation doctor --state <file>`."
                )
        return tab

    def verify_headers(self) -> list[HeaderReport]:
        """Compare the supplied headers with the contract. Order is not checked."""
        contracts = {**TAB_CONTRACT, **OPTIONAL_TAB_CONTRACT}
        reports: list[HeaderReport] = []
        for tab_name, required in contracts.items():
            if tab_name not in self._headers:
                reports.append(HeaderReport(tab=tab_name, exists=False))
                continue
            live = self._headers[tab_name]
            seen: set[str] = set()
            duplicated = tuple(h for h in live if h in seen or bool(seen.add(h)))
            reports.append(
                HeaderReport(
                    tab=tab_name,
                    exists=True,
                    missing=tuple(h for h in required if h not in live),
                    extra=tuple(h for h in live if h not in required),
                    duplicated=duplicated,
                    live=live,
                )
            )
        return reports


def _as_text(value: Any) -> str:
    return "" if value is None else str(value)
