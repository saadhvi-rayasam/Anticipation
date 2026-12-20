# Workflow: Weekly Planner (approved 2026-11-23; scheduled 2026-11-24, see ADR-023)

## 1. Objective
Make sure each Mon–Sun week has **one thing to look forward to**, unless the user says to leave it free. Every week the agent looks 4 weeks ahead, proposes 3–4 options for each week that needs one, the user approves one in the Sheet, and the agent puts it on Google Calendar.

## 2. Sources of truth
| What | Where |
|---|---|
| Week status, chosen event | Sheet tab **Weeks** |
| Proposed options + approval | Sheet tab **Options** |
| Saved places + `visited` | Sheet tab **Places** (loaded once; no more bulk loads) |
| Likes, dislikes, constraints, inferred tastes | Sheet tab **Preferences** |
| Everything suggested/decided (never repeat) | Sheet tab **History** |
| Links/names the user wants considered | Sheet tab **Suggestions** |
| What is already planned | Google Calendar (connector) |
| Sheet ID, defaults | `.env` (`PLANNER_SHEET_ID`, …) |

The Sheet is the only memory. Nothing important lives in chat or in the agent's head, so any run can pick up where the last stopped.

## 3. Week status lifecycle (tab: Weeks)
`open` → `proposed` → `approved` → `done`
Side states: `pre-planned` (calendar already has a plan), `skipped` (user wants it free).
- **Only `open` weeks are searched.** `proposed`, `approved`, `done`, `skipped`, `pre-planned` are never searched.
- The user may set any status by hand. A manually set `skipped` always wins and is never overwritten.
- If the user rejects every option, the week returns to `open` (rejected items go to History so they are not suggested again).
- Needs one change to the Sheet: add `done` to the status dropdown.

## 4. Triggers – what starts a run
| Trigger | Does | When |
|---|---|---|
| **Weekly PLAN run** (scheduled) | Section 5 | Sunday 09:00 local |
| **Daily APPLY run** (scheduled) | Section 6; exits in seconds if nothing is approved or rejected | Every day, 08:00 local |
| **On demand in chat** | Any section: "plan now", "skip week of Dec 14", "apply approvals", "show options" | Whenever the user asks |

Notes:
- A Sheet cannot notify the agent when a cell changes. "Approve" is only noticed at the next APPLY run (≤ 24 h) or when the user says so in chat. That is the price of not building a webhook.
- Scheduling mechanism: a **cloud routine** (the `schedule` skill / RemoteTrigger) with the Google Calendar and Sheets connectors attached; it runs even when the laptop is off. A session-only cron (CronCreate) is **not** used because it dies when the session ends and expires after 7 days. Verified: the routines have connector access and can send mail.
- Decided: two routines (plan weekly + apply daily).
- Cron is in UTC; update both routines when daylight saving changes.

## 5. PLAN run (steps)
1. **Window.** Read **Weeks**. Make sure there are rows for the next 4 Mon–Sun weeks (add missing rows as `open`). Mark past `approved` weeks `done`.
2. **Reconcile calendar.** For each `open` week, read calendar events Mon–Sun.
   - **Counts as planned:** any event or task on a weekday evening (after 18:00) or on a weekend, including `FROM_GMAIL` reservations and anything created by this system.
   - **Does not count:** holiday-calendar items, birthdays/anniversary reminders, all-day events marked "free", weekday-daytime items (work), working-location and out-of-office blocks.
   - If a week counts as planned → set `pre-planned`, note the event, stop for that week. When unsure, do not guess: put `open` and add a note "check: <event>" and continue.
3. **Load context.** Read Preferences (constraints, likes, dislikes, inferred), the last ~8 weeks of History, and pending Suggestions. Read Places only if a restaurant option is needed.
4. **Find candidates for each remaining `open` week** (see section 7 for rules). Target 3 event candidates, 1 of them a deliberate "stretch" outside the usual pattern.
5. **Verify** each candidate on its source page: date, start time, location, and whether it is really free. Drop anything unverifiable. Save the source link.
6. **Rank** (section 7), then keep the top 3–4.
7. **Fallback.** If fewer than 2 verified events, add 1–2 restaurant/cafe options from **Places** (`visited` = no, not suggested in the last 8 weeks, diet-friendly per Preferences, confirmed by a quick search, open at the proposed time, reservation need and link noted).
8. **Write.** Append one row per option to **Options** (`status` = `proposed`, `approve` blank). Set that week `proposed`. Small writes only.
9. **Report.** Write a run summary in the week's `notes` and email the user that options are ready (channel decided: email). The email must contain a direct link to the Sheet's Options tab (`https://docs.google.com/spreadsheets/d/<PLANNER_SHEET_ID>/edit`) at the top, so the user can open it and approve in one tap.
10. **Nearby food add-on.** For each event option, add one optional "grab a bite nearby" suggestion chosen **from the Places tab only** (unvisited, near the venue by its lat/lng, diet-friendly, open at the time; if none is near, say so rather than searching elsewhere) in the option's `why_youd_like_it` or as a separate Options row of type `food-addon` linked to the same week. It is optional; the user can attend the event only.
11. **Thin weeks.** If a week ends with fewer than 3 verified events, or the candidates are single-source/uncertain, add the Places restaurant fallback (step 7) up front and say "thin week" in the email. Do not wait for the user to reject.

## 6. APPLY run (steps)
For each Options row where `approve` is filled and `status` = `proposed`:
- **approve**
  1. Check the calendar for an existing event with the same Options id in its description (avoid duplicates).
  2. Create the event via the Calendar connector: title, start/end, location, link, why-you'd-like-it, reservation note; description ends with `Created by Anticipation | option_id=<id>`. Notifications off, no attendees.
     - Time defaults when the source gives none: events 2 h, restaurants 1.5 h; weekday start never before 18:30.
  3. Weeks: `approved`, `chosen_event`, `calendar_event_id`. Options: this row `chosen`, siblings `not chosen`.
  4. If it is a place from the list: set Places `visited` = `yes` (as agreed) and `last_suggested`.
  5. History: append row (outcome `approved`, tags).
- **reject**: Options status `rejected`; History row with reason if the user gave one. If all options for the week are rejected, set the week back to `open`.
- Also: if an `approved` week's calendar event no longer exists, do not recreate it silently – set the week's note to "event removed – confirm" and leave the status for the user.
- Never create a calendar event from a row that is not explicitly approved.

## 7. How candidates are found and ranked
**Hard filters (must pass):** inside the configured areas (`config.toml` `[[areas]]`, or the location constraint in Preferences); weekday after 18:30 or any weekend time; free (a clearly labelled low-cost option, under ~$20, is allowed only if no free option is good); not in History/Options already; **not in an excluded category** (categories listed as dislikes in Preferences); date, time and place verified; matches the dietary preference if food is the point.
**Search:** web search plus NYC Parks and free-venue calendars; names/links the user drops into Suggestions. Instagram and login-walled pages are not readable – the user can paste links or text into Suggestions. Big one-off events (parades, tree lightings, festivals) are looked for explicitly each run.
**Ranking (agent judgment, always explained):**
1. Fit with explicit likes in Preferences.
2. Fit with inferred tastes (section 8).
3. Special-occasion bonus (rare, milestone, seasonal).
4. Practical: travel time from home, weather/season for outdoor events, crowd/ticket risk.
Each option gets a one-line "why you'd like it" and tags (category, cost, area, day-type) – the tags are what learning uses.

## 8. Self-learning (what it is and what it is not)
**What it is:** a visible feedback loop, not hidden model training. The agent's only memory is the Sheet, so everything it "learns" can be seen and edited by the user.
1. **Collect.** Every decision goes into **History** with tags: approved, rejected (with an optional reason), week skipped, option ignored when another was approved (weak signal).
2. **Summarise.** Every 4 weeks (or after 8+ decisions) the PLAN run looks at History and writes/updates rows in **Preferences** with category `inferred`, e.g. "prefers free outdoor/live-music on weekends – evidence: 5 of 6 approvals". Each row stores evidence count and a confidence level.
3. **Use.** Inferred rows feed the ranking in section 7 as a mild boost, never as a filter.
4. **Stay in control.**
   - Explicit user rows always override inferred ones; deleting an inferred row removes it for good.
   - Nothing is inferred from fewer than 5 decisions.
   - Hard constraints (location, timing, free, diet) are never relaxed by learning.
   - One option in every set is deliberately outside the pattern, so suggestions do not get stuck in a rut.
5. **Process learning (separate):** when a run hits an error or a rule proves wrong, this document is updated with the fix (per CLAUDE.md). That changes the workflow, not the user's taste profile.
Version 1 ships steps 1 and 4's guardrails. Steps 2–3 switch on once there are enough decisions.

## 9. Failure handling
- Calendar or Sheets call fails → retry once; if still failing, stop, write the error into the week's `notes`, change no status, report to the user.
- No acceptable candidates for a week → leave it `open` with note "nothing good found" and say so; do not invent options.
- Conflicting or unclear data → prefer asking the user over guessing.
- Idempotency: running PLAN twice must not create duplicate options; running APPLY twice must not create duplicate events (marker check).
- Learned in dry runs: Sheets `append_values` / `update_values` take `spreadsheetId`, `range`, `values` only. Some sites return 403 to the agent's fetcher but 200 to a plain Python request; prefer open-data feeds and JSON-LD sources and mark single-source options as such. Cloud sessions can fetch only allow-listed domains (blocked hosts fail DNS), so verify through search or allow the domain. Address Weeks columns by header name (notes is the last column, not the event-id column). Food suggestions come ONLY from the Places tab. Many seasonal events start before 18:30 on weekdays and fail the filter. APPLY tested: duplicate check via list_events fullText on the option_id marker, create_event with notificationLevel NONE, then Weeks/Options/History/Places writes. Do not propose an option whose start time or hours cannot be verified.
- Cost control: reads are cheap; writes pass through the agent, so write only what changed.

## 10. Current state
Scheduled 2026-11-24 as two routines (ADR-023). PLAN and APPLY were each tested end to end against the live Sheet and Calendar. The routines follow sections 5 and 6 directly.

## 11. Decisions
1. Lifecycle and PLAN/APPLY split (sections 3–6): approved.
2. Schedule: two routines, Sunday 09:00 PLAN and daily 08:00 APPLY.
3. Notification when options are ready: email with a link to the Sheet.
4. Weekday start after 18:30; weekends any time; allowed areas come from `config.toml`.
5. Low-cost (under ~$20) is acceptable when no free option is good; it must be labelled with the price.
6. `done` is a valid Weeks status.
