# Anticipation

A weekly planner that makes sure every Mon–Sun week has **one thing to look forward to**.

Every Sunday morning a scheduled Claude run looks at the next four weeks, checks your Google Calendar,
searches the web and a handful of event sources for things worth doing, and writes 3–4 options for each
empty week into a Google Sheet. You approve one in the Sheet. The next daily run puts it on your calendar.

The event sources are NYC-area (New York City and nearby New Jersey); the approach works anywhere, but
the sources and filters in this repo are set up for that area.

---

## How it works

Two scheduled **Claude routines** do all the work. Each one is a Claude session with the Google Sheets,
Google Calendar and Gmail connectors attached, following the steps in
[`workflows/weekly_planner.md`](workflows/weekly_planner.md). That workflow document is the spec.

| Routine | When (America/New_York) | What it does |
|---|---|---|
| **PLAN** | Sundays, 09:00 | Adds Sheet rows for the next 4 weeks, checks the calendar for weeks that are already planned, searches for events, verifies each one on its source page, writes the best 3–4 options per open week, and emails you a link to the Sheet. |
| **APPLY** | Daily, 08:00 | Looks for options you approved or rejected. If there are none it stops straight away. Otherwise it creates the calendar event, updates the Sheet, and records the decision in History. |

A Sheet can't notify anyone when a cell changes, so an approval is picked up by the next APPLY run
(within 24 hours), or sooner if you ask Claude to apply it in a chat.

### How options are chosen

- **Hard rules:** inside your allowed areas, weekday start after 18:30 (weekends any time), free (or a
  clearly labelled low cost), never repeated, and nothing from the categories you've marked as dislikes.
- **Verified:** the date, time, place and price are checked on the source page. Anything that can't be
  verified is dropped, not guessed.
- **Ranked by fit:** your likes in the Preferences tab, patterns learned from past approvals, special
  occasions, and practicality (travel, weather, crowds). Each option gets a one-line "why you'd like it".
- **One stretch pick** per week, deliberately outside your usual pattern.
- **Thin weeks:** if few events qualify, restaurants and cafes from your saved Places tab are added, and
  the email says so.
- **Food nearby:** each event can come with an optional bite nearby, taken only from your Places tab.

### Sources

Claude searches the web plus NYC Open Data (NYC Parks), clubfreetime.com, lu.ma, Eventbrite and free-venue
calendars, and also looks for big one-offs (parades, tree lightings, festivals). Links or names you drop
into the Suggestions tab are considered too. Instagram and login-walled pages can't be read.

---

## The Sheet

The Sheet is the only memory. Nothing important lives in a chat, so any run can pick up where the last one
stopped, and you can read and edit all of it by hand.

| Tab | Holds |
|---|---|
| `Weeks` | one row per Mon–Sun week, with its status |
| `Options` | proposed options and your approval |
| `Places` | saved places and their `visited` flag |
| `Preferences` | constraints, likes, dislikes |
| `History` | everything ever suggested, with outcome and tags |
| `Suggestions` | places and ideas you want considered |

Week lifecycle: `open` → `proposed` → `approved` → `done`, plus `pre-planned` (the calendar already has
something) and `skipped` (you want the week free). Only `open` weeks are searched, and a `skipped` week you
set by hand is never overwritten. To approve an option, put `yes` in its `approve` cell; `no` rejects it.

Column names for each tab are listed in `anticipation/config.py` (`TAB_CONTRACT`).

---

## Setup

1. Enable the **Google Sheets, Google Calendar and Gmail** connectors in your Claude account.
2. Create a Sheet with the six tabs above and their columns, and fill in `Preferences` (location, timing,
   cost, diet, likes, dislikes).
3. Create two routines (in Claude Code, `/schedule`) with the connectors attached. Each routine's prompt
   carries the steps from `workflows/weekly_planner.md` for PLAN or APPLY, plus your Sheet id.
4. Run each routine once by hand and read its log before relying on the schedule.

Notes:

- Routine schedules are in UTC, so both times shift by an hour at daylight-saving changes and need updating.
- Cloud routine sessions can only fetch allow-listed domains. If a source can't be reached, Claude falls
  back to web search; allow the domain in the routine environment to read it directly.

---

## What's in the repo

| Path | What |
|---|---|
| `workflows/weekly_planner.md` | The step-by-step spec the routines follow |
| `docs/` | Architecture notes, the decision log (`docs/adr/ADR.md`), specs and dev notes. Start at `docs/README.md` |
| `anticipation/`, `tests/` | Helper code written along the way: Sheet header contract, geography maths, feed fetching and JSON-LD parsing, and a `doctor` preflight check. The scheduled routines don't use it |
| `config.toml.example`, `.env.example` | Settings for the helper code |

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows; use bin/activate on POSIX
pip install -r requirements-dev.txt
pytest -q
python -m anticipation doctor --skip-sources
```

## Limits

- Results come from web search and third-party feeds, so they vary run to run and sources can change
  without notice. The mitigation is verification against the source page and your review in the Sheet.
- Nothing is created on your calendar unless you approve it.
- Sources and defaults are specific to the NYC area.

## License

MIT.
