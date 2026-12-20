"""Unit tests for the helper code: geography, time, parsing, Sheet rows.

None of these touch the network or Google. They are the pieces whose
correctness the whole plan rests on, so they are the pieces with tests.
"""

from __future__ import annotations

import urllib.error
from datetime import date
from zoneinfo import ZoneInfo

import pytest

from anticipation import jsonld
from anticipation.config import Area, Clock
from anticipation.fetch import FetchError, build_url, fetch
from anticipation.geo import haversine_km, parse_coordinates
from anticipation.sheet import Row, SheetError, Workbook, _a1_column

TZ = ZoneInfo("America/New_York")

BROOKLYN = Area("Downtown Brooklyn", 40.6928, -73.9903, 1.5)
NYC = Area("New York City", 40.7549, -73.9840, 15.0)


# --------------------------------------------------------------------------
# Geography
# --------------------------------------------------------------------------


def test_haversine_known_distance():
    # Downtown Brooklyn to Rockefeller Center is a little over 7 km.
    km = haversine_km(40.6928, -73.9903, 40.7587, -73.9787)
    assert 7.0 < km < 8.5


def test_haversine_is_symmetric_and_zero_for_same_point():
    assert haversine_km(40.0, -74.0, 40.0, -74.0) == 0.0
    assert haversine_km(40.7, -74.0, 40.8, -73.9) == pytest.approx(
        haversine_km(40.8, -73.9, 40.7, -74.0)
    )


def test_area_contains_respects_radius():
    # Rockefeller Center is inside the NYC circle but outside Downtown Brooklyn's.
    assert NYC.contains(40.7587, -73.9787)
    assert not BROOKLYN.contains(40.7587, -73.9787)
    assert BROOKLYN.contains(40.6928, -73.9903)


def test_area_rejects_far_away_places():
    # Edison, NJ: well outside every area.
    assert not NYC.contains(40.5287, -74.3281)
    assert not BROOKLYN.contains(40.5287, -74.3281)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("40.12345678900000000, -73.98765432100000000", (40.1235, -73.9877)),
        ("(40.5, -74.1)", (40.5, -74.1)),
        ("40.5,-74.1", (40.5, -74.1)),
    ],
)
def test_parse_coordinates_accepts_feed_formats(raw, expected):
    lat, lng = parse_coordinates(raw)
    assert (round(lat, 4), round(lng, 4)) == expected


@pytest.mark.parametrize(
    "raw", [None, "", "not coords", "40.5", "0, 0", "999, -74", "40.5, abc"]
)
def test_parse_coordinates_rejects_junk(raw):
    # "0, 0" in particular must be rejected: treated as real it places an
    # event in the Atlantic, which would quietly fail the area filter.
    assert parse_coordinates(raw) is None


# --------------------------------------------------------------------------
# Clock
# --------------------------------------------------------------------------


def test_week_start_is_monday_for_every_weekday():
    # 2026-11-23 is a Monday; every day that week maps back to it.
    clock = Clock.fixed(TZ, date(2026, 11, 23))
    for day in range(23, 30):
        assert clock.week_start(date(2026, 11, day)) == date(2026, 11, 23)


def test_week_start_on_sunday_returns_the_monday_before():
    clock = Clock.fixed(TZ, date(2026, 11, 29))  # a Sunday
    assert clock.week_start() == date(2026, 11, 23)


def test_planning_weeks_are_contiguous_monday_to_sunday():
    clock = Clock.fixed(TZ, date(2026, 11, 23))
    weeks = clock.planning_weeks(4)
    assert weeks[0] == (date(2026, 11, 23), date(2026, 11, 29))
    assert weeks[-1] == (date(2026, 12, 14), date(2026, 12, 20))
    for (start, end) in weeks:
        assert start.weekday() == 0 and end.weekday() == 6
        assert (end - start).days == 6


def test_fixed_clock_is_reproducible():
    a = Clock.fixed(TZ, date(2026, 12, 14))
    b = Clock.fixed(TZ, date(2026, 12, 14))
    assert a == b and a.now == b.now


# --------------------------------------------------------------------------
# JSON-LD extraction
# --------------------------------------------------------------------------


def _page(*blobs: str) -> str:
    scripts = "".join(
        f'<script type="application/ld+json">{b}</script>' for b in blobs
    )
    return f"<html><head>{scripts}</head><body>x</body></html>"


def test_extracts_plain_event():
    html = _page('{"@context":"https://schema.org","@type":"Event","name":"Carols"}')
    assert [n["name"] for n in jsonld.iter_event_nodes(html)] == ["Carols"]


@pytest.mark.parametrize(
    "type_value",
    ["Event", "MusicEvent", "Festival", "schema:MusicEvent", "http://schema.org/Event"],
)
def test_accepts_event_subtypes_and_prefixed_types(type_value):
    """Regression: a previous version used lstrip("schema:") to strip the
    prefix. lstrip removes any leading character in that set, so "event"
    became "vent" and matched nothing - every JSON-LD source silently
    reported zero events while returning HTTP 200."""
    html = _page('{"@type":%s,"name":"X"}' % repr(type_value).replace("'", '"'))
    assert jsonld.count_events(html) == 1


def test_ignores_non_event_types():
    html = _page(
        '{"@type":"Organization","name":"A venue"}',
        '{"@type":"EventVenue","name":"Not an event"}',
        '{"@type":"BreadcrumbList","itemListElement":[]}',
    )
    assert jsonld.count_events(html) == 0


def test_finds_events_nested_in_graph_and_lists():
    html = _page(
        '{"@graph":[{"@type":"Event","name":"nested"},'
        '{"@type":"WebPage","name":"page"}]}',
        '[{"@type":"MusicEvent","name":"in a list"}]',
    )
    assert sorted(n["name"] for n in jsonld.iter_event_nodes(html)) == [
        "in a list",
        "nested",
    ]


def test_malformed_blob_does_not_break_the_page():
    html = _page(
        "{this is not json",
        '{"@type":"Event","name":"survivor"}',
    )
    assert [n["name"] for n in jsonld.iter_event_nodes(html)] == ["survivor"]


def test_multiple_types_on_one_node():
    html = _page('{"@type":["MusicEvent","Thing"],"name":"Concert"}')
    assert jsonld.count_events(html) == 1


def test_free_flag_is_preserved_for_the_cost_filter():
    html = _page(
        '{"@type":"MusicEvent","name":"Recital","isAccessibleForFree":true,'
        '"startDate":"2026-12-17T19:00:00"}'
    )
    node = next(jsonld.iter_event_nodes(html))
    assert node["isAccessibleForFree"] is True
    assert node["startDate"].startswith("2026-12-17")


# --------------------------------------------------------------------------
# Sheet rows
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "index,letter", [(0, "A"), (5, "F"), (13, "N"), (25, "Z"), (26, "AA"), (27, "AB")]
)
def test_a1_column(index, letter):
    assert _a1_column(index) == letter


def test_a1_column_rejects_negative():
    with pytest.raises(ValueError):
        _a1_column(-1)


def _week_row() -> Row:
    return Row(
        "Weeks",
        5,
        {
            "week_start": "2026-12-14",
            "week_end": "2026-12-20",
            "status": "open",
            "chosen_event": "",
            "calendar_event_id": "",
            "notes": "",
        },
    )


def test_row_is_clean_until_changed():
    row = _week_row()
    assert not row.dirty
    row["status"] = "proposed"
    assert row.dirty
    assert row.changes == {"status": ("open", "proposed")}


def test_row_writing_an_unknown_column_raises():
    """The bug this prevents: notes were written to calendar_event_id because
    the column was addressed by position. Here a wrong name fails loudly."""
    row = _week_row()
    with pytest.raises(KeyError, match="unknown column"):
        row["note"] = "typo for notes"


def test_row_reading_an_unknown_column_raises_with_available_columns():
    row = _week_row()
    with pytest.raises(KeyError, match="available"):
        _ = row["nope"]


def test_row_coerces_values_to_strings_and_none_to_blank():
    row = _week_row()
    row["notes"] = None
    row["chosen_event"] = 42
    assert row["notes"] == ""
    assert row["chosen_event"] == "42"


def test_mark_clean_resets_the_baseline():
    row = _week_row()
    row["status"] = "approved"
    row.mark_clean()
    assert not row.dirty and row.changes == {}


def test_blank_row_detection():
    assert Row("Weeks", 9, {"a": "", "b": "  "}).is_blank()
    assert not Row("Weeks", 9, {"a": "", "b": "x"}).is_blank()


def test_row_columns_cannot_be_deleted():
    with pytest.raises(SheetError):
        del _week_row()["notes"]


# --------------------------------------------------------------------------
# Workbook and the write plan: state in, exact writes out
# --------------------------------------------------------------------------


def _state() -> dict:
    """A state file shaped like what the Sheets connector returns."""
    return {
        "today": "2026-11-23",
        "tabs": {
            "Weeks": {
                "headers": [
                    "week_start", "week_end", "status", "chosen_event",
                    "calendar_event_id", "notes",
                ],
                "rows": [
                    ["2026-11-23", "2026-11-29", "pre-planned", "Example Restaurant", "abc", ""],
                    ["2026-11-30", "2026-12-06", "open", "", "", ""],
                ],
            },
            "Options": {
                "headers": [
                    "option_id", "week_start", "type", "title", "date",
                    "start_time", "end_time", "location", "cost", "link",
                    "why_youd_like_it", "source", "approve", "status",
                ],
                "rows": [],
            },
        },
        "calendar": [{"summary": "Example Restaurant", "id": "abc"}],
    }


def test_workbook_loads_rows_with_sheet_row_numbers():
    book = Workbook(_state())
    weeks = book["Weeks"].read()
    # Row 1 is the header, so data starts at 2.
    assert [w.number for w in weeks] == [2, 3]
    assert weeks[1]["week_start"] == "2026-11-30"
    assert book.today == "2026-11-23"
    assert len(book.calendar) == 1


def test_workbook_pads_short_rows():
    state = _state()
    state["tabs"]["Weeks"]["rows"] = [["2026-11-30", "2026-12-06", "open"]]
    row = Workbook(state)["Weeks"].read()[0]
    assert row["notes"] == "" and row["calendar_event_id"] == ""


def test_save_produces_an_exact_range_from_the_live_headers():
    book = Workbook(_state())
    weeks = book["Weeks"]
    row = weeks.find(week_start="2026-11-30")
    row["status"] = "proposed"
    row["notes"] = "3 options"
    assert weeks.save(row) is True

    write = book.plan.writes[0]
    assert write.op == "update"
    # Six columns -> A..F, and the row is sheet row 3.
    assert write.range == "Weeks!A3:F3"
    assert write.values == [
        ["2026-11-30", "2026-12-06", "proposed", "", "", "3 options"]
    ]


def test_reordered_columns_still_write_to_the_right_cells():
    """The original bug: notes went into calendar_event_id because the column
    was addressed by letter. Here the Sheet has notes and calendar_event_id
    swapped, and the emitted row follows the live header order."""
    state = _state()
    state["tabs"]["Weeks"]["headers"] = [
        "week_start", "week_end", "status", "chosen_event", "notes",
        "calendar_event_id",
    ]
    state["tabs"]["Weeks"]["rows"] = [["2026-11-30", "2026-12-06", "open", "", "", ""]]

    book = Workbook(state)
    row = book["Weeks"].read()[0]
    row["notes"] = "a note"
    row["calendar_event_id"] = "evt123"
    book["Weeks"].save(row)

    values = book.plan.writes[0].values[0]
    assert values[4] == "a note"
    assert values[5] == "evt123"


def test_save_queues_nothing_when_unchanged():
    book = Workbook(_state())
    row = book["Weeks"].read()[0]
    assert book["Weeks"].save(row) is False
    assert book.plan.is_empty


def test_append_rejects_unknown_columns():
    book = Workbook(_state())
    with pytest.raises(SheetError, match="unknown columns"):
        book["Options"].append([{"option_id": "x", "nope": "1"}])


def test_append_fills_missing_columns_in_header_order():
    book = Workbook(_state())
    assert book["Options"].append([{"option_id": "2026-11-30-A", "title": "Concert"}]) == 1
    write = book.plan.writes[0]
    assert write.op == "append" and write.range is None
    assert write.values[0][0] == "2026-11-30-A"
    assert write.values[0][3] == "Concert"
    assert len(write.values[0]) == 14


def test_write_plan_json_is_byte_stable():
    def build():
        book = Workbook(_state())
        row = book["Weeks"].find(week_start="2026-11-30")
        row["status"] = "proposed"
        book["Weeks"].save(row)
        book.plan.summary = "1 week proposed"
        return book.plan.to_json()

    assert build() == build()


def test_missing_required_column_is_refused_on_access():
    state = _state()
    state["tabs"]["Weeks"]["headers"] = ["week_start", "status"]
    with pytest.raises(SheetError, match="missing required column"):
        Workbook(state)["Weeks"]


def test_verify_headers_reports_missing_and_absent_tabs():
    reports = {r.tab: r for r in Workbook(_state()).verify_headers()}
    assert reports["Weeks"].ok
    assert not reports["Places"].exists
    assert reports["Options"].ok


def test_unknown_tab_names_the_tabs_present():
    with pytest.raises(SheetError, match="Present"):
        Workbook(_state())["Nope"]


def test_state_without_tabs_is_refused():
    with pytest.raises(SheetError, match="no 'tabs'"):
        Workbook({"today": "2026-11-23"})


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------


def test_build_url_sorts_params_so_the_url_is_stable():
    first = build_url("https://x.test/a", {"$limit": "10", "$offset": "5"})
    second = build_url("https://x.test/a", {"$offset": "5", "$limit": "10"})
    assert first == second
    assert first == "https://x.test/a?$limit=10&$offset=5"


def test_build_url_appends_to_an_existing_query():
    assert build_url("https://x.test/a?b=1", {"c": "2"}) == "https://x.test/a?b=1&c=2"


class _FakeResponse:
    status = 200

    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self, _n=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x.test", code, "boom", {}, None)


def test_fetch_retries_a_transient_503_then_succeeds(monkeypatch):
    """The real failure this encodes: NYC Open Data returned 503 once and 200
    on the next attempt for an identical URL."""
    calls = []

    def fake_urlopen(request, timeout=None, context=None):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise _http_error(503)
        return _FakeResponse(b'[{"title":"ok"}]')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    response = fetch("https://x.test/a", retries=2, sleep=lambda _s: None)
    assert response.status == 200
    assert response.attempts == 2
    assert b"ok" in response.body


def test_fetch_does_not_retry_a_404(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None, context=None):
        calls.append(1)
        raise _http_error(404)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(FetchError) as exc:
        fetch("https://x.test/missing", retries=3, sleep=lambda _s: None)
    assert exc.value.status == 404
    assert len(calls) == 1, "a 404 is a bad request, not a transient failure"


def test_fetch_gives_up_after_the_retry_budget(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None, context=None):
        calls.append(1)
        raise _http_error(503)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(FetchError, match="3 attempt"):
        fetch("https://x.test/a", retries=2, sleep=lambda _s: None)
    assert len(calls) == 3
