# Publishing checklist

What to do before and just after the first push to GitHub. Ordered by consequence.

Current state: **this directory is not a git repository yet.** Nothing sensitive is in history, which is
the hardest problem to fix after the fact. Keep it that way: run the checks below *before* `git init`
and the first commit.

## 1. Before the first commit

- [ ] **Never commit `.env`, `config.toml`, `.tmp/` or `.certs/`.** All four are in `.gitignore`. After
      `git init`, run `git status --ignored` and confirm they show as ignored, not untracked.
- [ ] **Search the tree for personal data** (names, emails, your Sheet id, home area, addresses):
      `grep -rIn "<your Sheet id>\|<your email>\|<your neighbourhood>" . --exclude-dir=.venv --exclude-dir=.tmp --exclude-dir=.certs`
      should return nothing outside `.env` and `config.toml`.
- [ ] **Run a secret scan**: `pipx run detect-secrets scan` or `gitleaks detect`.
- [ ] **Make one initial commit** of the cleaned tree, so no intermediate state carries data you later removed.
- [ ] **Publish the code, never the Sheet.** The Sheet holds your saved places and decision history. The
      README only ever shows placeholder ids.

## 2. What the repo deliberately does not contain

- Your areas, likes, dislikes and dietary rules. Areas live in `config.toml` (gitignored; the example uses
  generic Manhattan and Brooklyn anchors). Likes and dislikes live in the Sheet's `Preferences` tab.
- Google credentials. Google access goes through Claude connectors (ADR-021).
- The routine prompts, which embed your Sheet id. They live in your Claude account, not in the repo.


## 4. Repository hygiene

- [x] `LICENSE` (MIT).
- [ ] `pyproject.toml` with project metadata and a console entry point, so `pip install -e .` works.
- [ ] A locked dependency file, for reproducible scheduled runs.
- [ ] `ruff` for lint and format.
- [ ] GitHub Actions CI running `ruff check` and `pytest` on push.
- [ ] An `init` command that creates the tabs and headers in an empty Sheet, and a sample Sheet others can
      copy. Right now a new user builds six tabs by hand (`config.TAB_CONTRACT` is the authoritative list).
- [ ] A sanitised screenshot of the Sheet in the README.

## 5. Things to be honest about in the README

- [ ] Sources are NYC-area specific. The first paragraph says so.
- [ ] Event feeds are third-party and can change shape without notice; the mitigation is `doctor` plus
      fixtures, not a guarantee.
- [ ] Respect the sources: one request per run per source, a real User-Agent, capped retries. Not a
      crawler. Check each source's terms before adding it to the registry.
- [ ] State that the scheduled routines are Claude sessions following `workflows/weekly_planner.md`, and that
      `anticipation/` is helper code they don't use (ADR-024).
