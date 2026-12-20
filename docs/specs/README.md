# Specs

Specs say what a feature must do *before* it is built. They are short and testable.

## Current specs

| Spec | Where |
|---|---|
| Weekly planner: lifecycle, PLAN/APPLY runs, ranking, failure handling | [`../../workflows/weekly_planner.md`](../../workflows/weekly_planner.md) |
| Product behaviour, how the routines work, the Sheet | [`../../README.md`](../../README.md) |

New specs go in this folder as `YYYY-MM-title.md` and get a row in the table above.

## Template

```markdown
# Spec: <feature>

Status: Draft | Approved | Built
Related ADR: ADR-NNN (if it embodies a decision)

## Goal
One or two sentences.

## Behaviour
What it does, as testable statements.

## Inputs / outputs
Files, Sheet tabs, CLI flags.

## Edge cases and failure handling

## Out of scope

## Acceptance
How we know it is done (tests, a doctor check, a dry run).
```
