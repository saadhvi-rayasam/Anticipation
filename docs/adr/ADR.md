# Architecture Decision Record – Anticipation

Living log of design decisions. Each entry: context, options with pros/cons, decision, consequences.
Status values: **Proposed** (under discussion), **Accepted**, **Superseded by ADR-N**.
Update this file whenever a decision is made or changed – never delete old entries, supersede them.

Last updated: 2026-12-19

## Index
| # | Decision | Status |
|---|----------|--------|
| 001 | Overall architecture: WAT framework | Accepted |
| 002 | Planning horizon and cadence | Accepted |
| 003 | Calendar integration: official MCP connector vs. Calendar API | Accepted: MCP connector (interactive); scheduled runs revisited in ADR-012 |
| 004 | Source for the Google Maps saved list | Superseded by ADR-025 (scraper removed; names come from the Sheet) |
| 005 | Approval flow | Accepted (v1): Sheet approval, applied by a scheduled check |
| 006 | State store / system of record | Accepted: Google Sheet |
| 007 | Where and how the weekly run executes | Superseded in direction by ADR-012 (Claude cloud routines dropped; hosting still open) |
| 008 | Event discovery sources | Accepted (v1) |
| 009 | Week states, skipping weeks, what counts as "planned" | Accepted |
| 010 | How events are matched to preferences | Proposed |
| 011 | Learning from approvals | Deferred (v2) |
| 012 | Deterministic pipeline: Python does the work, a small LLM only extracts and words | Superseded in direction by ADR-024 |
| 013 | Hard filters, content rules and food policy (decided after the dry run) | Accepted |
| 014 | Notification and approval channel: email with a Sheet link; email-reply approval later | Accepted (v1) / Proposed (replies) |
| 015 | Reliability: tests, dry-run flag, run log, alerting, schema checks | Proposed |
| 016 | Subagents and token cost | Accepted (lesson learned) |
| 017 | Event discovery: curated structured-feed registry, not web search | Accepted (measured 2026-11-23) |
| 018 | Scheduling: Claude routine invoking the deterministic CLI | Accepted (user 2026-11-23) |
| 019 | TLS trust on a machine running interception software | Accepted (found 2026-11-23) |
| 020 | Publishing as a generic open-source tool | Accepted (user 2026-11-23) |
| 021 | Google access: connectors only. Supersedes the standalone-OAuth part of ADR-012 | Accepted (user 2026-11-23) |
| 022 | theskint.com as an event source | Accepted as tier-1, disabled by default |
| 023 | Schedule: two repo-less Claude routines (Sunday 09:00 PLAN, daily 08:00 APPLY) | Accepted (user 2026-11-24; tested) |
| 024 | Drop the deterministic-pipeline direction; the routines are the product | Accepted (user 2026-11-24) |
| 025 | Remove the Google Maps list scraper; places come from the Sheet | Accepted (user 2026-12-19) |

---

## ADR-001: Overall architecture – WAT framework
**Status:** Accepted
**Context:** Repo already follows Workflows (markdown SOPs) / Agent (Claude) / Tools (deterministic Python) per CLAUDE.md.
**Decision:** Judgment work (what is a joyful event, ranking, wording) stays with the agent; deterministic work (calendar reads/writes, sheet IO) lives in `tools/`.
**Consequences:** Anything we can make a script, we make a script – except where a maintained MCP connector does the same job with less code (see ADR-003).

## ADR-002: Planning horizon and cadence
**Status:** Accepted
**Decision:** Run once a week; plan the 4 upcoming Mon–Sun weeks (rolling). Exactly one event per week. Weekdays: evening only (default after 18:30). Weekends: any time. Weeks already containing a user-planned event are skipped. Free events first; a restaurant/cafe from the saved places as fallback.
**Consequences:** Each run is mostly idempotent: it only fills weeks that have no approved event and no pending options.

## ADR-003: Calendar integration – MCP connector vs. Calendar API
**Status:** Accepted – MCP connector (user decision 2026-11-20; supersedes initial API suggestion)
**Context:** Need to (a) read the user's calendar to detect planned weeks and free evenings, (b) create an event after approval. Runs weekly, ideally unattended.

| | Official Google Calendar MCP connector | Direct Google Calendar API (Python tool) |
|---|---|---|
| Setup | Add connector, sign in. No Google Cloud project | Create GCP project, enable API, OAuth consent screen, `credentials.json`, run auth flow |
| Code to maintain | None | ~3 small scripts |
| Auth upkeep | Handled by the connector | Refresh token in `token.json`; OAuth apps in "testing" mode expire refresh tokens after 7 days unless published/internal – a real unattended-run risk |
| Capabilities | list/search events, create/update/delete, free-time suggestion | Everything, incl. precise scopes, extended properties, tagging events we create |
| Determinism / testability | Agent calls tools; behavior depends on tool descriptions | Plain function, unit-testable, same result every time |
| Cloud routine | Works only if the connector is available to the scheduled run (must verify) | Needs `token.json` secret stored in the run environment |
| Security | Broad calendar scope granted to connector | We choose narrowest scope (e.g. events only) |
| Fit with WAT | Bends the "tools are scripts" rule | Matches it exactly |

**Thinking:** The API route was my default only because CLAUDE.md mentions Google OAuth, not because it is clearly better. For this project the calendar operations are tiny (list a date range, insert one event). The MCP removes the biggest risk – unattended OAuth token expiry – and a lot of setup. The API's real advantages (determinism, tests, scoped permissions) matter less for a personal low-stakes tool.
**Open question to verify:** can the scheduled run use the Calendar connector? If yes → MCP. If no → API.
**Possible hybrid:** MCP for interactive/approval sessions now; wrap behind a thin "calendar port" in the workflow so we can swap to the API later without rewriting the SOP.
**Decision:** Use the Google Calendar MCP connector. The workflow refers to "read calendar range" and "create event" abstractly so the API can be swapped in later if needed.
**Consequences / corrections:**
- Token cost was part of the user's reasoning. In fact the reverse holds: a Python script calling the API costs zero model tokens, while each connector call returns its result into the model context. At a handful of calls per week the cost is negligible, so this does not change the decision, but it is not an advantage of the connector.
- The connector creates calendar **events** (time, location, description), not Google Tasks. Whether it can read Google Tasks is unverified; to check at setup.
- Events we create get a marker in the description (`Created by Anticipation`, plus the Options row id) so we can recognise them later and avoid duplicates.
- Still to verify: that the scheduled run can use the connector (ADR-007).

## ADR-004: Source for the Google Maps saved list
**Status:** Proposed
**Context:** The user keeps saved places in shared Google Maps lists. Goal: suggest saved places that have not been visited yet and fit the user's preferences, automatically.
**Findings (researched 2026-11-19):**
- No official Google API for saved lists/"Your places". A related My Maps API was deprecated.
- No Maps-saved-list MCP server was found (Google's Maps MCP/Places API covers places search, not your personal lists).
- Takeout exports only lists you own, as CSV per list (title, note, URL). Custom tags are not exported.
- Public shared-list scrapers exist (e.g. Apify actors) and work on public share links; they are scrapers, so fragile and subject to terms.

| Option | Pros | Cons |
|---|---|---|
| A. One-time Takeout/copy into Google Sheet (Sheet is the master) | Reliable, no ToS risk, Visited column is under our control, enables history | Manual re-sync when user adds new places; "visited" tracked in two places unless Sheet becomes master |
| B. Scrape the public share link each run | Fully automated, always current | Fragile, may break silently, possible ToS issue, can't read visited tag unless encoded in a separate list/note |
| C. Hybrid: Sheet is master; periodic scrape/import adds new places only | Automation for adding, reliability for state | More moving parts |
| D. Use Places API (New) to enrich | Gets hours, rating, dietary hints (`servesVegetarianFood`) and price | Needs API key + billing; not a source of the list itself |

**Thinking:** The real issue is not fetching the list – it is **where "visited" lives**. Maps has no per-item status, so whatever we do, the visited state must live in our own store. That argues for Sheet-as-master (ADR-006) with Option A first, and C later if re-importing becomes annoying. D is a good optional enrichment step (confirm dietary options, opening hours, whether reservations are needed).
**Question for user:** how do you mark visited today (separate list, note text, star, emoji)? Is the list public via link?
**Decision (v1):** User provides the shared-list link. We try to read place names from it (test needed: Maps pages are JavaScript-rendered and a plain fetch may return nothing). If that fails, fall back to Takeout CSV or pasting names into the Places tab. Either way, the Sheet's Places tab holds the visited flag and is the master; names are imported, never the visited state.
**PoC result (2026-11-20):** Works. The share links resolve to a list id; the unofficial `maps/preview/entitylist/getlist` endpoint (what the Maps page itself calls) returns the full list as JSON with no login. `tools/fetch_maps_list.py` read both lists. Fields: name, note, address, lat/lng. Maps URLs are kept in `.env` (gitignored; `.env.example` holds blanks). Risk: unofficial endpoint, may change; mitigation is the Sheet copy plus the Takeout/paste fallback. The lists have no visited marker; visited is tracked in the Sheet.
**Visited tracking (decided 2026-11-20):** Maps has no exportable visited status, so the user marks visited places once, manually, in the Sheet's Places tab. After that, a place is marked visited automatically when the user approves an option for it.
**Connector check (2026-11-20):** Google Calendar connector works (read verified: calendars listed, next 4 weeks of events read). Google Sheets connector tools are available but have no "create spreadsheet" tool, so the user creates the Sheet and shares its ID. Neither connector exposes Google Tasks; calendar events only.
**Consequences:** Names only (no tags) is enough for suggestions; enrichment (hours, dietary options, reservation needs) is done at suggestion time via web search.

## ADR-005: Approval flow
**Status:** Proposed
**Context:** User wants to review 3–4 options per week and approve one with minimal friction; approval triggers a calendar event.

| Option | Pros | Cons |
|---|---|---|
| A. Sheet "Approve" cell/dropdown | Async, visible all 4 weeks at once, doubles as audit log | Needs a later run to notice the approval; Sheet UI is plain |
| B. Chat with Claude (interactive) | Richest (can discuss, swap, refine instantly) | Not unattended; user must open a session |
| C. Email/push notification + reply | Low friction on phone | Needs a notification channel and inbound parsing |
| D. Tentative calendar holds per option | Native calendar UX | Clutters calendar; cleanup logic; harder to compare |

**Thinking:** Two-phase design fits best: the weekly run *proposes* (writes to store, notifies); a separate "apply approvals" step *commits* (creates events). Start with A as the record plus B for conversational approval ("approve week 2 option 1"), add C once the loop works. Keep proposing and committing as separate workflows so a failure never creates a wrong event.
**Decision (v1):** User approves by setting the Approve column in the Options tab (and may also say "skip week N" or "approve X" in chat). A Google Sheet cannot push a signal to Claude, so approvals are applied by a scheduled **apply-approvals** run (e.g. daily, exits immediately if nothing is approved) or on demand in chat.
**Alternative noted for later:** a Google Apps Script `onEdit` trigger bound to the Sheet could create the calendar event instantly with no model involved (Apps Script has built-in Google auth). Trade-off: a second place with logic, outside the connector decision (ADR-003).

## ADR-006: State store / system of record
**Status:** Proposed
**Context:** We need persistent state: preferences/likes/dislikes, saved places + visited flag, proposed options, approvals, history (so we don't re-suggest the same event).
**Options:** Google Sheet (visible and editable by user, but weak schema, needs Sheets API/auth) vs. local JSON/SQLite (simple, testable, but not visible to user and not available to a cloud run unless committed) vs. Notion/Airtable (more features, another service).
**Thinking:** CLAUDE.md says deliverables live in cloud services the user can see; a Sheet matches that and is the natural approval surface. Cost: another Google auth (Sheets) – note this weakens the "skip OAuth with MCP" benefit in ADR-003 unless a Sheets/Drive connector is also available.
**Decision:** Google Sheet is the single source of truth (user approved 2026-11-20). Tabs: Weeks, Options, Places, Preferences, Pre-planned, History. Dedupe against History/Options (by URL, title and venue) so nothing already suggested, attended or rejected is proposed again.

## ADR-007: Where and how the weekly run executes
**Status:** Proposed
**Options:** Cloud routine (runs unattended; needs connectors/secrets available there) vs. local scheduled task on the user's Windows machine (access to local files, but laptop must be on) vs. manual command.
**Thinking:** Decide after ADR-003/006, because the available integrations constrain where it can run. Build and test manually first; schedule last.
**Update 2026-11-20:** Draft schedule written in `workflows/weekly_planner.md` section 4: weekly PLAN routine (Sunday evening) plus daily APPLY routine, both as cloud routines with Calendar and Sheets connectors attached (the routine trigger API attaches connected connectors by default; still to verify in a real run). Session-only cron rejected: dies with the session and expires after 7 days.
**Decision:** _pending user approval of the workflow_ (earlier stated preference: cloud routine)

## ADR-008: Event discovery sources
**Status:** Accepted (v1)
**Decision:** Agent web search + NYC Parks / free venue calendars. Eventbrite, Meetup, Luma and Ticketmaster/Songkick deferred.
**Consequences:** No API keys needed, but results are less structured; every candidate must be verified on its source page for date, time, location, and free status before being proposed. Revisit if quality is poor.

## ADR-009: Week states, skipping weeks, what counts as "planned"
**Status:** Accepted
**Context:** User does not want an event every week (upskilling, rest, errands). A skipped week must not be searched again on later runs.
**Decision:** A **Weeks** tab has one row per Mon–Sun week with a status: `open` → `proposed` → `approved` (event on calendar) | `skipped` (user wants it free) | `pre-planned` (already has something). The run only searches weeks that are `open`; `proposed` weeks are not re-searched until the user rejects all options; `skipped` weeks are never searched. The user sets `skipped` in the Sheet or by telling Claude in chat.
**"Planned" detection:** Any event or task on the calendar in that week counts as planned, **except** holidays, birthdays, and work events. Judgment applies for all-day events and for weekday daytime items (a weekday 2pm meeting is work, not a plan). Events on weekday evenings and on weekends count. Rules refined in the workflow as we see real data.
**Consequences:** Searching is skipped for non-open weeks, which saves effort and avoids noisy re-suggestion.

## ADR-010: How events are matched to preferences
**Status:** Proposed
**Context:** The agent must pick events the user will actually enjoy, including big one-offs (e.g. the 100th Macy's Thanksgiving Day Parade, Thursday 2026-11-26) that no filter would catch.
**Proposed design:**
1. **Hard constraints (filter):** location (configured areas), timing (weekday evening or weekend), free (or cheap, labelled), not already seen/rejected, verifiable date/time.
2. **Soft scoring (rank):** match to the likes list in the Preferences tab, novelty, and a "special occasion" bonus for rare or milestone events. Each option shows a one-line "why you'd like it".
3. **Mix:** 3–4 options per week: mostly best matches, plus one deliberate stretch pick.
4. **Source limits:** web search finds public pages; it cannot read login-walled or Instagram-only posts. User can drop links, screenshots or names into a "Suggestions" input in the Sheet for Claude to evaluate.
**Decision:** _pending user review of the rubric once we have a first real run_

## ADR-011: Learning from approvals
**Status:** Deferred (v2)
**Idea:** Log every approve/reject (with optional one-word reason) in History. Periodically summarise patterns (e.g. "picks outdoor free music, skips ticketed comedy") into an **Inferred tastes** section of the Preferences tab that the user can edit, and feed it into ADR-010 scoring. Keep an exploration slot so suggestions don't narrow into a rut.
**Prerequisite for v1:** History records the data we'll need (event type tags, outcome, reason).

## ADR-012: Deterministic pipeline – Python does the work, a small LLM only extracts and words
**Status:** Proposed. The direction (deterministic, scheduled script, cheap model only where needed) is the user's decision of 2026-11-23. The hosting, search-source and build-order details are awaiting user answers.
**Context:** The dry run (2026-11-23) proved the full flow works, but it ran as Claude sessions. Measured cost from the session logs: three search subagents used about 71k output and about 330k fresh input tokens, and the main session used about 70k output, about 360k fresh input and about 3.6M cached reads. The planned cloud routines would also have been Claude sessions re-reading the workflow on every run, even on days with nothing to do. Problems with that design:
- it costs tokens on quiet days
- behaviour varies from run to run
- checks that code can do exactly (dates, times, areas, cost, duplicates) were being done by an LLM
- bugs showed up only after they had written to the Sheet (e.g. notes written to the wrong column, ADR-015)

**Options considered:**
| Option | Pros | Cons |
|---|---|---|
| A. Scheduled Claude routines (previous plan, ADR-007) | No code, quick to set up, flexible judgment | Token cost every run, non-deterministic, hard to test, connector availability in routines unverified |
| B. Python pipeline on a scheduler, LLM only for extraction and wording (chosen direction) | Quiet days cost nothing, testable, same result every time, cost is cents per week with a small model | Real build effort; needs its own Google auth; fixed sources find fewer one-off events than free-form search |
| C. Python only, no LLM | Cheapest | Cannot turn arbitrary event pages into structured data or write the "why you'd like it" line |

**Decision (direction):** Option B. Split the work by what each part is good at:
- **Deterministic code (~90%)**: 4-week window and week status transitions; calendar reconciliation by rule; all hard filters (ADR-013); dedupe against History/Options by normalized title and URL; nearest unvisited Places by lat/lng; the whole APPLY run (read `approve`, duplicate check by `option_id` marker, create event, write Sheet); email sending; retries, logging, idempotency.
- **LLM steps (small model, e.g. Haiku)**: (1) extract: fetched page text in, schema-validated JSON out (title, date, time, venue, cost, link, excluded-category flag); code rejects malformed output. (2) write the one-line "why you'd like it" for the 3–4 survivors only. A larger model is only a fallback for pages the small one cannot parse.
- **APPLY costs nothing on a quiet day** because it is pure Python.

**Proposed layout** (`tools/`): `config.py` (env + Sheet header validation), `sheets.py`, `calendar.py`, `mail.py`, `sources/` (one fetcher per source), `extract.py`, `filters.py`, `rank.py`, `food.py`, `plan.py`, `apply.py`. The workflow file shrinks to a spec of what the code does. The Sheet remains the only memory (ADR-006).

**Gaps this design closes** (identified in the 2026-11-23 design review): no tests or dry-run mode; implicit Sheet schema; no alerting; undecided auth; ad hoc search; self-judged verification.

**Open decisions (user to answer):**
1. **Hosting.** Windows Task Scheduler (simplest, laptop must be on) vs GitHub Actions cron (recommended: runs with laptop off, secrets managed, run logs; needs a git repo, runs on UTC so daylight-saving needs handling) vs a small cloud function (more setup than needed).
2. **Search sources.** Replace free-form web search with an explicit Sources tab (URL, fetch method, last success) that the user can edit; optionally add a search API later for discovery. Some sites block fetchers (two returned 403), so those need a workaround or get dropped.
3. **Build order.** Proposed: (1) `sheets.py`, `calendar.py`, `apply.py` (no LLM; testable now with the approval already made) → (2) `mail.py`, Runs tab, alerting → (3) `sources/`, `extract.py`, `filters.py` tested on saved pages → (4) `plan.py` with `--dry-run` → (5) scheduling → (6) email-reply approval and day-before reminder.

**Consequences:**
- Supersedes the "Claude routines" plan in ADR-007, and supersedes the connector choice in ADR-003 **for scheduled runs** (a Python run needs its own Google OAuth; the 7-day refresh-token expiry for apps in "testing" mode must be handled by publishing the OAuth app or using a service account for Sheets). Interactive chat sessions may keep using the connectors.
- Nothing is scheduled until the pipeline passes a dry run (carries over the rule in the workflow).
- The APPLY flow was already tested end to end by hand on 2026-11-23 (event created, Weeks/Options/History/Places updated); that sequence is the spec for `apply.py`.

## ADR-013: Hard filters, content rules and food policy (decided after the dry run)
**Status:** Accepted (user decisions 2026-11-23)
**Decisions:**
- **Areas:** the anchors and radii in `config.toml` (`[[areas]]`). Anything else is out.
- **Timing:** weekday start after 18:30; weekends any time. (This removed Broadway Under the Stars and several tree lightings.)
- **Cost:** free first; a clearly labelled low-cost option under about $20 is allowed only if no free option is good.
- **Food:** the dietary rule recorded in the Preferences tab.
- **Never repeat** anything already in History or Options.
- **Excluded content:** categories the user lists as dislikes in Preferences are a hard filter.
- **Thin weeks:** if a week has fewer than 3 verified events, or candidates are single-source/uncertain, include the restaurant fallback up front and say "thin week" in the email instead of waiting for the user to reject.
- **Food next to an event:** each event option gets an optional nearby food suggestion. It comes **only from the Places tab** (unvisited, near the venue by lat/lng, diet-friendly, open at the time). If nothing on the list is near, say so; never search outside sources for food.
- **Learning data:** every suggested/approved/rejected/ignored option is logged in History with tags, to support ADR-011 later.
**Consequences:** All filters except the content-exclusion flag are checkable in code (ADR-012). That flag is the one extraction-time LLM judgement and is also logged in the Preferences tab as a dislike.

## ADR-014: Notification and approval channel
**Status:** Accepted for v1 (email with link); email-reply approval is Proposed
**Decisions:**
- **Notification:** email (user, 2026-11-23). Gmail send works from the connector; from Python it needs the `gmail.send` scope.
- **Email must open with a link to the Sheet** so the user can open it and approve in one tap (user feedback after the dry run).
- **Approval stays in the Sheet** (ADR-005) for v1.
- **Reply-by-email approval** ("approve B", "reject all"): feasible. With Python it is a regex parser, no LLM, and anything unparseable gets a "didn't understand" reply. Pros: approve from a phone without opening the Sheet. Cons: still only noticed at the next daily run; free text can be misread; adds Gmail-read logic and scope to every daily run; creates a second place approvals can happen. Recommended as step 6 in the build order, after the Sheet flow has worked for a few weeks.
- **Day-before reminder** email with time, address and food pick is a cheap code-only addition.

## ADR-015: Reliability and engineering practices
**Status:** Proposed (part of the ADR-012 build)
- **Header validation:** every run checks the Sheet's column headers and stops loudly if they changed. Motivation: on 2026-11-23 the Weeks `notes` column was believed to be E but is F (E is `calendar_event_id`); notes were written into the wrong column until corrected.
- **Tests:** saved fixture pages per source; unit tests for the extraction schema and every filter.
- **`--dry-run` flag:** print what would be written instead of writing.
- **Runs tab:** one row per run (time, what ran, counts, errors, tokens).
- **Alerting:** any failure emails the user; heartbeat alert if no PLAN run succeeded in 8 days.
- **Cost cap:** hard token limit per run; abort and alert when exceeded.
- **Idempotency:** PLAN twice never duplicates options; APPLY twice never duplicates events (marker `Created by Anticipation | option_id=<id>`, checked via a calendar text search before creating).
- **Auth:** publish the OAuth app or use a service account for Sheets, so refresh tokens do not expire after 7 days (ADR-003, ADR-012).

## ADR-016: Subagents and token cost
**Status:** Accepted (lesson learned, 2026-11-23)
**Context:** The dry run used three subagents for web fetching to keep search results out of the main conversation and to run in parallel.
**Finding:** It was not cheaper. From the logs, the subagents added about 71k output and about 330k fresh input tokens, and the main session carried a large cached context on top. Doing the searches inline would probably have cost less in total.
**Decision:** Do not use subagents for the scheduled run; it starts with an empty context and, under ADR-012, extraction is a small direct model call per page. Subagents remain acceptable only in interactive sessions for large fetch jobs.

## ADR-017: Event discovery – curated structured-feed registry, not web search
**Status:** Accepted (measured 2026-11-23)
**Context:** ADR-008 chose agent web search. The dry run showed why that is weak: results vary by day, several options ended up single-source, and verification was an LLM judging its own output. Before designing the replacement, the candidate sources were probed for machine-readable data.
**Measured findings (2026-11-23):**

| Source | Shape | LLM needed |
|---|---|---|
| NYC Parks via NYC Open Data (`w3wp-dpdi`) | Socrata JSON, 553 rows, with `coordinates` and a pipe-delimited `categories` taxonomy | No |
| clubfreetime.com | 199 `schema.org/MusicEvent` JSON-LD objects in one fetch, with explicit `isAccessibleForFree` | No |
| lu.ma, Eventbrite | 20 `schema.org/Event` JSON-LD objects each | No |
| nycforfree.co, hobokennj.gov | Plain HTML, no structured data | Yes, or drop |

**Decision:** Discovery is a registry of sources in `config.toml`, each with a parser (`socrata`, `jsonld`, `ics`, `llm`), a `free_policy` and a `horizon_days`. Tier 0 is parsed in code. Tier 1 needs the optional LLM and is disabled by default. No open-ended web search in the scheduled path.
**Consequences:**
- About 790 candidate events per run for zero tokens, reproducible and auditable.
- `isAccessibleForFree` is ground truth where present; otherwise the source declares its policy, so nothing guesses whether an event is free.
- **Correction to ADR-012 / section 9 of the workflow:** nycgovparks.org and the other "403" sites return **200** to a plain Python request with a browser User-Agent. The 403s were an artifact of the agent's fetcher, not the sites. The open-data API is still preferred because it is structured.
- NYC Parks' feed is a rolling 14-day window while the planner looks 4 weeks ahead, so runs accumulate into an **event pool** rather than planning straight from a fetch. Nobody had noticed this mismatch; it would have left the far week permanently empty.
- Risk: third-party page shapes change. Mitigated by `doctor` reporting per-source event counts, and by fixtures in the test suite — not eliminated.

## ADR-018: Scheduling – a Claude routine that invokes the deterministic CLI
**Status:** Accepted (user decision 2026-11-23, after reviewing the alternatives)
**Context:** ADR-007 planned Claude cloud routines; ADR-012 moved the logic into Python. The remaining question was only what pulls the trigger. Options offered: GitHub Actions cron, Windows Task Scheduler, or a Claude routine.
**Decision:** A Claude routine, invoking `python -m anticipation plan|apply`.
**Thinking:** This keeps the determinism that matters — all logic, all filters and all Google writes happen in tested Python; the model invokes a command rather than deciding anything. It trades a small per-firing session cost for zero infrastructure to maintain.
**Consequences / to verify at setup:**
- The routine's environment needs `token.json`, `.env` and the repo. This is the open problem: a cloud session has none of them by default.
- Each firing still costs a session, unlike a bare cron. Much cheaper than the ADR-007 design (no workflow re-reading, no model-made API calls), but not free.
- Because the entire interface is the CLI, switching to Actions or Task Scheduler later is a configuration change, not a rewrite. The DST-safe double-cron pattern is documented in the README for that case.
- `doctor` exits non-zero, so whatever schedules the run can gate on it.

## ADR-019: TLS trust on a machine running interception software
**Status:** Accepted (discovered while installing dependencies, 2026-11-23)
**Context:** `pip install` failed with `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`, while plain `urllib` reached the same host successfully.
**Cause:** Antivirus software intercepts TLS on this machine. It registered its root CA for Node (`NODE_EXTRA_CA_CERTS`), and Python's `ssl` module succeeds because on Windows it reads the system certificate store. But `pip`, `requests` and `httplib2` use a vendored `certifi` bundle that does not contain the antivirus CA — so the libraries the Google client depends on fail where the interpreter works.
**Decision:** Concatenate certifi's bundle with the interception root CA into `.certs/ca-bundle.pem` (gitignored, machine-specific), and have `config._resolve_ca_bundle()` find it and set `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` for the whole process. `doctor` has a `tls` check that reports which trust store verified the connection.
**Rejected:** disabling certificate verification (`verify=False`, `--trusted-host`) anywhere in the project. This code carries an OAuth token that can read a calendar and send mail as the user; unverified TLS is not an acceptable shortcut, and `fetch.py` never retries a certificate error precisely so it cannot be mistaken for a transient blip.
**Consequences:** Any machine doing TLS inspection needs the same one-time step, documented in `.env.example` and the README. Worth knowing it is environmental, not a project bug.

## ADR-020: Publishing as a generic open-source tool
**Status:** Accepted (user decision 2026-11-23)
**Decision:** The repo is prepared as a tool other people can run, not as a personal setup published as-is.
**Consequences:**
- Structural config (areas, sources, scoring, keyword rules) lives in `config.toml`, with `config.toml.example` committed; personal preferences stay in the Sheet. Nothing personal is hardcoded in `anticipation/`.
- Needs an `init` command to create the six tabs in an empty Sheet, otherwise nobody else can realistically start.
- The unofficial Maps-list endpoint (ADR-004) must not sit on the critical path of a scheduled run, and needs an explicit unofficial label.
- `docs/adr/ADR.md` is the best documentation here. Personal specifics were generalised before publishing (ADR-025 records the scraper removal; the rest was done 2026-12-19).
- Full checklist in `docs/dev-notes/publishing.md`.

## ADR-021: Google access – connectors only (supersedes the standalone-OAuth part of ADR-012)
**Status:** Accepted (user decision 2026-11-23)
**Context:** ADR-012 made the pipeline deterministic Python. I then assumed "deterministic Python" meant "standalone Python", which implied the script needed its own Google access, which meant OAuth, `credentials.json`, `token.json`, publishing the consent screen, the Google client libraries, and a TLS trust workaround (ADR-019). The user had asked only for the existing connector-based system to be made deterministic and cheaper. The rebuild was unrequested scope, and it cost real tokens.
**The fact that settles it:** MCP connectors exist only inside a Claude session. A `python` subprocess cannot call them. So OAuth is required *only* if the scheduled thing is a standalone script — and under ADR-018 the scheduler is a Claude routine, where the connectors are already present and authorised. The OAuth layer was therefore redundant.
**Decision:** Nothing in `anticipation/` talks to Google. The boundary is JSON:
1. The session reads the tabs and the calendar with the connectors and writes one `state.json`.
2. `plan` / `apply` load it, decide everything in tested Python, and emit a **write plan**: exact A1 ranges and exact values, plus any calendar event specs and email body.
3. The session applies the plan with the connectors.
**Why this keeps the determinism that mattered:** every range in the plan is computed from the live header row, so the model transports data but never chooses a cell. All filtering, scoring, dedupe and ranking are pure functions with tests.
**Consequences:**
- Deleted: `google_auth.py`, `sheetsio.py`. Dropped `google-api-python-client`, `google-auth`, `google-auth-httplib2`, `google-auth-oauthlib` from requirements. `PLANNER_SHEET_ID` is now optional, for reference only.
- Added `sheet.py` (`Workbook`, `Tab`, `Row`, `WritePlan`) and `doctor --state FILE`, which validates a connector dump against the header contract. Verified against the live Sheet: all six tabs pass.
- ADR-019 (the TLS CA bundle) still applies, but only to fetching public event feeds and to `pip install` — not to Google.
- The model stays in the data path, so a malformed or truncated transcription is a residual risk that the standalone design would not have had. Accepted deliberately: the setup cost of the alternative is not worth it for a personal planner.
- Cost: still one session per firing, as ADR-018 notes. Far below the ADR-007 design, not zero.
**Process lesson:** when a request is "make what exists cheaper and more predictable", changes to the parts that already work need to be proposed, not assumed. The measurement in ADR-017 was the valuable part of that session; the re-plumbing was not, and roughly 60% of the code written (`config`, `geo`, `fetch`, `jsonld`, and the row/header logic) survived the reversal only because it never depended on how Google I/O happened.

## ADR-022: theskint.com as an event source
**Status:** Accepted as tier-1, disabled by default (2026-11-23)
**Finding:** WordPress site with an RSS feed (10 posts). Content is prose with no JSON-LD. Dated posts are published Tue and Fri covering the next 3–4 days, so the posts for the week of 14 Dec will not exist until about 15 and 18 Dec; it suits same-week planning, not a 4-week horizon. The evergreen holiday-market pages look recycled (the 12/17-20 page says "opening 12/3-6"); most markets are in Brooklyn/Queens, outside the allowed areas. Sponsored posts must be filtered.
**Decision:** Add as a tier-1 source (`parser = "llm"`) that stays off until the Haiku extractor is enabled; use it only for the current and next week.

## Dry run #2 and cleanup (2026-11-23)
- A thin week was filled with restaurants from Places and set `proposed`. The write plan came from the new `sheet.py` boundary and targeted the correct row and notes column.
- Deleted nine scratch files from `.tmp/`; fixed stale OAuth references in `.env.example`, `docs/dev-notes/publishing.md` and the workflow.

---
## Open questions log
- Can a scheduled cloud run use the Calendar connector? (ADR-003, ADR-007)
- RESOLVED: Maps share link readable for place names (ADR-004). Visited is tracked in the Sheet.
- RESOLVED: connector sees calendar events only, not Google Tasks (ADR-003, ADR-009).
- RESOLVED: a second Maps list is part of the place pool (user, 2026-11-20); Places tab has a source_list column.
- RESOLVED: Planner Sheet created by user; ID stored in `.env` as PLANNER_SHEET_ID.
- RESOLVED (2026-11-23): discovery is a curated structured-feed registry; measured, ~790 events/run, zero tokens (ADR-017).
- RESOLVED (2026-11-23): scheduling is a Claude routine invoking the CLI (ADR-018).
- RESOLVED (2026-11-23): the "403" sites were a fetcher artifact; plain requests get 200 (ADR-017).
- RESOLVED (2026-11-23): no credentials needed in the routine at all - the connectors do Google I/O and the CLI is a pure function between them (ADR-021).
- RESOLVED (2026-11-24): the routines need no repo; they follow the workflow through the connectors until `plan`/`apply` are built (ADR-023).
- RESOLVED (2026-12-19): personal specifics generalised in the ADR log, config example and tests before publishing (ADR-020). The 2026-11-24 entry that said this was done was wrong; it was not done until now.
- OPEN: `init` command to create Sheet tabs for a new user (ADR-020).
- RESOLVED (2026-11-24): a routine can send mail through the Gmail connector (ADR-023).

## Dry run and APPLY test log (2026-11-23)
- Dry run: calendar had nothing for two weeks; 3 options each written to Options, weeks set `proposed`, email sent to the user. Some options were single-source because two sites returned 403 to the agent fetcher.
- User feedback: add Sheet link to email; exclude disliked categories; thin weeks include restaurants up front; optional nearby food (from Places only). All recorded in ADR-013/014 and the workflow.
- One week: all three options rejected as excluded content, week reset to `open`.
- APPLY test: user approved one option. Duplicate check found nothing; event created with notifications off; Weeks `approved` with event id, Options chosen/not chosen, History rows, Places `last_suggested`. Worked first time after the notes-column fix.
- Section 9/10 of `workflows/weekly_planner.md` hold the learned quirks (Sheets tool takes only `spreadsheetId`, `range`, `values`; 403 sites).

## PoC log (2026-11-20)
- Sheets connector: read/write verified (tabs created, places loaded, dropdowns set). Writing large batches means passing values through the model, so bulk imports are costly in tokens; keep bulk loads rare. Places far from the allowed areas and unnamed address pins were left out of the Sheet; full data remains in `.tmp/maps_places.json` (regenerable).
- Calendar connector: write verified (test event created with no notifications, then deleted and confirmed gone).
- A week with an existing plan was marked `pre-planned`; planning started from the following week.
- Sheet structure: Weeks, Options, Places, Preferences, History, Suggestions. Dropdowns: Places.visited, Options.approve, Weeks.status.
- Travel limits within NYC, dislikes, weekday start time. (preferences)

## ADR-023: Schedule – two Claude routines, no repo yet
**Status:** Accepted (user 2026-11-24). Tested end to end the same day.
**Decision:** Two cloud routines with the Sheets, Calendar and Gmail connectors attached:
- **PLAN**, Sunday 09:00 America/New_York (`0 14 * * 0` UTC): fills missing week rows, reconciles the calendar, proposes 3–4 options per open week, emails the Sheet link.
- **APPLY**, daily 08:00 (`0 13 * * *` UTC): does nothing unless an Options row has `approve` filled; then creates the event and updates the Sheet.
**Context:** `plan` and `apply` are not built into the CLI yet, so the routines carry the workflow steps in their prompts and need no repo. This supersedes the Sunday-evening time in ADR-018.
**Tested:** PLAN wrote options and sent the email; APPLY created one event with notifications off and updated Weeks, Options and History. Cloud sessions can only fetch allow-listed domains, so direct feed fetching (which the Python pipeline needs) requires those domains to be allowed in the routine environment.
**Consequences:** Cron is in UTC, so both times shift by an hour at daylight-saving changes and must be updated. When `plan`/`apply` exist and the repo is on GitHub, attach the repo and switch the prompts to run the CLI.

## ADR-024: Drop the deterministic-pipeline direction
**Status:** Accepted (user 2026-11-24). Supersedes the direction of ADR-012 and the registry-only discovery of ADR-017; amends the last sentence of ADR-023's consequences.
**Context:** ADR-012 explored making the planner a deterministic Python pipeline with zero LLM calls. That was an idea tinkered with along the way, not a goal. The scheduled Claude routines (ADR-023) already work well, and the point of the project is to find something worth looking forward to by looking across many places and judging what is right, which suits a model with web search better than a fixed parser registry.
**Decision:** The product is the two Claude routines following `workflows/weekly_planner.md`. Determinism, zero-LLM operation and byte-identical output are not requirements. Discovery may use web search alongside the structured feeds. Verification against the source page, the hard filters and the Sheet as the only memory all stay.
**Consequences:**
- The README and docs describe the routines, not a Python pipeline. The ADR-023 plan to attach the repo and switch the prompts to run a CLI is dropped.
- `anticipation/` (config, sheet, geo, fetch, jsonld, doctor) stays as tested helper code for now. Whether to keep or remove it is open.
- ADR-012, ADR-017 and ADR-021 stay as history; ADR-021's connector decision remains in force.

## ADR-025: Remove the Google Maps list scraper
**Status:** Accepted (user 2026-12-19). Supersedes ADR-004's PoC decision to read the list through the unofficial endpoint.
**Context:** The Maps lists were already imported into the Sheet's Places tab, so the scheduled routines never need the scraper. The tool called an undocumented Google endpoint, which is a terms-of-service risk for a public repo.
**Decision:** Delete `tools/fetch_maps_list.py` and its references (`MAPS_LIST_URL_*` in `.env.example`, README, CLAUDE.md, publishing checklist). Places are maintained in the Sheet, by hand or by a one-off import.
**Consequences:** Re-importing a Maps list later means a manual copy or Takeout export into the Places tab. ADR-004's visited-tracking decision still holds.
