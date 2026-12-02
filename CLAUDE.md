# Working on docs-health

## Pull requests

- One conceptual change per commit. Bug fixes, refactors, lint cleanups, tests and CI changes go in separate commits, and bug fixes in their own PR.
- The PR description is a few sentences: the problem and why. No section headings, per-file lists or tables that restate the diff. It describes only what is merged, not steps that were later undone.
- Say which code is LLM-generated and where the reviewer should look. End the description with: "Code written with Claude (Claude Code); lovingly curated by a human."
- Document compatibility changes (renames, new defaults, new required inputs) for every user, not only workflow callers.

## Code

- Comments say what the code does. No multi-line rationale or history comments; put the why in the commit message.
- Keep refactors separate from behavior changes, and don't re-indent or move code in a way that hides a change in the diff.
- No dense one-liners, including inline Python in workflow files; use a script.
- Document each thing in one place and link to it.

## Checks

Run these before opening a PR:

```bash
pip install -r requirements-ci.txt
ruff format --check scripts tests && ruff check scripts tests
python -m coverage run --source=scripts -m unittest discover -s tests && python -m coverage report
pipx run zizmor .github
```

## Releases

Tag `vX.Y.Z` on `main`, move `v1` to it, add the release to `CHANGELOG.md`, and attach the skill zip to the GitHub release.
