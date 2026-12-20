# Anticipation docs

The single home for project documentation. If you need to know *why* or *how* something
works, start here rather than reading source files.

**Rule of thumb:** read this index, open the one doc that matches your question, and stop.

## Map

| I want to know… | Read |
|---|---|
| What the product does and how the routines work | [`../README.md`](../README.md) |
| How the code is laid out, what is built vs. planned, module responsibilities | [`architecture/overview.md`](architecture/overview.md) |
| Why a design choice was made (or reversed) | [`adr/ADR.md`](adr/ADR.md) — index table at the top, ADR-001…024 |
| What the planner must do, step by step (the functional spec / SOP) | [`../workflows/weekly_planner.md`](../workflows/weekly_planner.md) |
| Specs for new features | [`specs/`](specs/README.md) |
| Operational notes, checklists, lessons learned | [`dev-notes/`](dev-notes/) |

## Folders

| Folder | Holds | Naming |
|---|---|---|
| `architecture/` | How the system fits together. Current state, not history. | `overview.md`, then one file per subsystem if it outgrows it |
| `adr/` | Decision log. Append-only: supersede old entries, never delete them. | Single `ADR.md` today; split into `NNN-title.md` if it gets unwieldy |
| `specs/` | What a feature must do, written before it is built. | `YYYY-MM-title.md` |
| `dev-notes/` | Checklists, how-tos, lessons learned, anything that doesn't fit above. | `kebab-case.md` |

Not in `docs/` on purpose:

- `../workflows/` — the runnable SOPs for the agent (WAT layer 1). They are the functional spec for the
  weekly planner; link to them rather than copying.
- `../config.toml.example` and `../.env.example` — self-documenting; every setting is commented.
- Docstrings in `../anticipation/*.py` — each module opens with a docstring saying what it is for.

## Keeping docs honest

- Made or changed a design decision → add or supersede an ADR **and** update the index table.
- Built or removed a module → update `architecture/overview.md` (the built/planned table).
- New behaviour worth specifying → add a spec first, link it from the ADR if it embodies a decision.
- Don't duplicate. Link to the single source instead.
