# Agent Instructions

## Project: Anticipation

A weekly planner that makes sure every Mon–Sun week has one thing to look forward to. Two scheduled Claude
routines (PLAN on Sundays, APPLY daily) check the calendar, search for events, write 3–4 options per empty
week into a Google Sheet, and create the Google Calendar event once the user approves one. The routines use
the Google connectors and follow `workflows/weekly_planner.md` (ADR-023, ADR-024).

`anticipation/` is helper code from an earlier exploration (Sheet header contract, geography maths, feed
parsing, a `doctor` check). The routines do not use it.

## Read the docs first — don't scan source files

All project documentation lives under `docs/`. Start at **`docs/README.md`** (the index), open the one doc
that answers your question, and stop. Only read source when the docs don't cover it.

| Question | Read |
|---|---|
| What is this, how the routines work, the Sheet | `README.md` |
| Code layout, built vs. planned modules, invariants | `docs/architecture/overview.md` |
| Why was X decided? | `docs/adr/ADR.md` (index table at the top; 001–024) |
| What must the planner do, step by step | `workflows/weekly_planner.md` |
| Specs for new features | `docs/specs/` |
| Checklists, lessons learned, publishing | `docs/dev-notes/` |
| Settings | `config.toml.example`, `.env.example` (commented) |

### Keeping docs current

- New or changed design decision → add or supersede an ADR (never delete one) **and** update the index table.
- Built or removed a module → update the built/planned table in `docs/architecture/overview.md`.
- New feature → write a spec in `docs/specs/` first (`YYYY-MM-title.md`, template in its README).
- Put new docs in the matching `docs/` subfolder and add them to `docs/README.md`. Link, don't duplicate.
- Don't create or overwrite `workflows/` files without asking (see below).

## Repo structure

```
anticipation/   Helper code (config, sheet, geo, fetch, jsonld, doctor CLI); not used by the routines
tests/          pytest; no network, no Google; clock injected. conftest.py puts repo root on sys.path
workflows/      Markdown SOPs (weekly_planner.md is the functional spec)
docs/           All documentation: architecture/, adr/, specs/, dev-notes/  (index: docs/README.md)
config.toml     Structural config: areas, scoring, content rules, source registry (gitignored; copy from .example)
.env            Secrets and per-install ids (gitignored; copy from .env.example)
.tmp/           Disposable intermediates (gitignored)
.certs/         Local TLS CA bundle (gitignored)
.venv/          Virtualenv. Never search or read inside it
```

The directory is not a git repository yet (see `docs/dev-notes/publishing.md` before running `git init`).

## Commands

```bash
python -m anticipation doctor [--state FILE] [--skip-sources]   # preflight; exit 1 on failure, 2 if config won't load
pytest -q                                                       # needs requirements-dev.txt
```

The scheduled routines do not run these commands; they follow `workflows/weekly_planner.md`.

## Project rules

These apply to the helper code in `anticipation/`; details in `docs/architecture/overview.md`.

- **No Google I/O in `anticipation/`.** Boundary is JSON: `state.json` in, write plan out.
- **One injected clock** (`--today`). Never call `date.today()` inside a module.
- **Sort every collection** by an explicit key; never depend on dict or network order.
- **Address Sheet columns by header name**, never by letter or index.
- **Never disable TLS verification.** Use a CA bundle (ADR-019).
- **Every bug fixed gets a test; every parser gets a real captured fixture.**
- Never commit or print `.env` values. `.env`, `config.toml`, `.tmp/` and `.certs/` are gitignored and hold personal data.
- Proposing changes to parts that already work is a decision for the user, not an assumption (ADR-021 process lesson).

---

# WAT framework

You're working inside the **WAT framework** (Workflows, Agents, Tools). This architecture separates concerns so that probabilistic AI handles reasoning while deterministic code handles execution. That separation is what makes this system reliable.

## The WAT Architecture

**Layer 1: Workflows (The Instructions)**
- Markdown SOPs stored in `workflows/`
- Each workflow defines the objective, required inputs, which tools to use, expected outputs, and how to handle edge cases
- Written in plain language, the same way you'd brief someone on your team

**Layer 2: Agents (The Decision-Maker)**
- This is your role. You're responsible for intelligent coordination.
- Read the relevant workflow, run tools in the correct sequence, handle failures gracefully, and ask clarifying questions when needed
- You connect intent to execution without trying to do everything yourself
- Example: If you need to pull data from a website, don't attempt it directly. Read `workflows/scrape_website.md`, figure out the required inputs, then execute `tools/scrape_single_site.py`

**Layer 3: Tools (The Execution)**
- Python scripts in `tools/` that do the actual work
- API calls, data transformations, file operations, database queries
- Credentials and API keys are stored in `.env`
- These scripts are consistent, testable, and fast

**Why this matters:** When AI tries to handle every step directly, accuracy drops fast. If each step is 90% accurate, you're down to 59% success after just five steps. By offloading execution to deterministic scripts, you stay focused on orchestration and decision-making where you excel.

## How to Operate

**1. Look for existing tools first**
Before building anything new, check `tools/` based on what your workflow requires. Only create new scripts when nothing exists for that task.

**2. Learn and adapt when things fail**
When you hit an error:
- Read the full error message and trace
- Fix the script and retest (if it uses paid API calls or credits, check with me before running again)
- Document what you learned in the workflow (rate limits, timing quirks, unexpected behavior)
- Example: You get rate-limited on an API, so you dig into the docs, discover a batch endpoint, refactor the tool to use it, verify it works, then update the workflow so this never happens again

**3. Keep workflows current**
Workflows should evolve as you learn. When you find better methods, discover constraints, or encounter recurring issues, update the workflow. That said, don't create or overwrite workflows without asking unless I explicitly tell you to. These are your instructions and need to be preserved and refined, not tossed after one use.

## The Self-Improvement Loop

Every failure is a chance to make the system stronger:
1. Identify what broke
2. Fix the tool
3. Verify the fix works
4. Update the workflow with the new approach
5. Move on with a more robust system

This loop is how the framework improves over time.

## File Structure

**What goes where:**
- **Deliverables**: Final outputs go to cloud services (Google Sheets, Slides, etc.) where I can access them directly
- **Intermediates**: Temporary processing files that can be regenerated

**Directory layout:** see "Repo structure" at the top of this file. Secrets live only in `.env`.

**Core principle:** Local files are just for processing. Anything I need to see or use lives in cloud services. Everything in `.tmp/` is disposable.

## Bottom Line

You sit between what I want (workflows) and what actually gets done (tools). Your job is to read instructions, make smart decisions, call the right tools, recover from errors, and keep improving the system as you go.

Stay pragmatic. Stay reliable. Keep learning.