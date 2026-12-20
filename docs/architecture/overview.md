# Architecture overview

Current state of the system. For history and reasoning see [`../adr/ADR.md`](../adr/ADR.md); for the
product description see [`../../README.md`](../../README.md).

## In one paragraph

Anticipation makes sure each Mon–Sun week has one thing to look forward to. Two scheduled Claude routines
(ADR-023, ADR-024) read a Google Sheet and Google Calendar through connectors, search for events, write
options into the Sheet, and, after the user approves one, create the calendar event. The Sheet is the only
state. The routines follow `workflows/weekly_planner.md`.

## Runtime

```
Sunday 09:00 ET   PLAN routine   Calendar + Sheet in -> options out -> email with Sheet link
Daily  08:00 ET   APPLY routine  approved Options rows -> calendar event + Sheet/History updates
                  (both: Claude session with Sheets, Calendar and Gmail connectors; no repo)
```

- PLAN never creates calendar events. APPLY never searches for events.
- Each routine's prompt carries the relevant steps of the workflow and the Sheet id. No secrets are stored in
  this repo.
- Verified by running each routine by hand against the live Sheet and Calendar.

## Layers

| Layer | Location | Role |
|---|---|---|
| Workflow | `workflows/weekly_planner.md` | The spec the routines follow |
| Routines | Claude account (not in the repo) | PLAN and APPLY schedules and prompts |
| State | Google Sheet | Weeks, Options, Places, Preferences, History, Suggestions; human-editable |
| Helper code | `anticipation/`, `tools/` | Not used by the routines; see below |

## Helper code

Written while exploring a Python-based design (ADR-012). That direction was dropped (ADR-024), but the code
works and is tested, so it stays for now.

| Module | Responsibility |
|---|---|
| `config.py` | Env and `config.toml` loading, the Sheet header contract (`TAB_CONTRACT`) |
| `sheet.py` | Sheet tabs as data in, write plan out; rows addressed by header name |
| `geo.py` | Haversine distance; area and walking-distance tests |
| `fetch.py` | HTTP with capped retries on transient failures only; TLS bundle handling |
| `jsonld.py` | schema.org `Event` extraction from HTML |
| `cli.py` | `python -m anticipation doctor [--state FILE] [--skip-sources]` |

## Data and config locations

| What | Where |
|---|---|
| Sheet tabs (contract in `config.py` `TAB_CONTRACT`) | Google Sheet; id in `.env` `PLANNER_SHEET_ID` and in the routine prompts |
| Areas, scoring, content rules, source registry (helper code only) | `config.toml` (template: `config.toml.example`) |
| Secrets and per-install ids | `.env` (template: `.env.example`), gitignored |
| Scraped or intermediate data | `.tmp/` (disposable, gitignored) |
| Tests | `tests/`; no network, no Google |
