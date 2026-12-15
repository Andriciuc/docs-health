# Changelog

Notable changes per release. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
The `v1` tag moves to the latest 1.x release; workflows that pin `@v1` get these changes automatically.

## [Unreleased]

### Changed
- Compare: a commit whose change is on both sides (same pull request number or same diff, as after a cherry-pick) or that was reverted is no longer listed as a candidate to port. `commits_compare.csv` has a new `note` column that says which commit matches it. Anything that reads this file by column position must read by header.
- `docs-compare` workflow: the report issue and the run summary use the new step-by-step layout from `compare_issue.py` instead of `compare.md`. An open compare issue gets one update with the new layout on the next run. `compare.md` is unchanged and still in the run's artifact. `skill_ref` must be this release or later.
- `docs-coverage` workflow: the report issue and the run summary use the step-by-step layout from `coverage_issue.py` instead of `coverage_summary.md`. An open coverage issue gets one update with the new layout on the next run. `coverage_summary.md` is unchanged and still in the run's artifact. `skill_ref` must be this release or later.

### Added
- Compare: `scripts/compare_issue.py` turns a compare run into a writer's to-do list: numbered steps with checkboxes and plain-language text, commit and pull request links to the compared repo, and a "for information" part for what needs no action.
- Coverage: `scripts/coverage_issue.py` turns a coverage run into a writer's to-do list: numbered steps with checkboxes, items grouped by the page they belong on, links to the code and to where the docs already mention each item, and a "for information" part for counts, skipped items and the pages searched.
- Report issues: the compare and coverage issues open with what the issue is and how to work through it, and each step says what the finding means, why it matters, what to do and when to skip it. The coverage issue links to the profile (`--profile-url`) so a writer new to the project can see what each kind of item is.
- Report issues: when an issue is updated, a box ticked in the old report stays ticked if the new report has the same item, even when its wording changed.

## [1.1.0] - 2026-12-10

### Changed
These can change the result of a run that passed on 1.0.5. Check them before you move to this release or keep `@v1`.
- Coverage: a run whose mention globs match no page under `--docs`, or whose item files match nothing under `--code`, exits 1 with a message. Before, it exited 0 and reported every item as a gap. If a run starts failing, check `--docs`, `--code` and the profile's `docs.root` (#69).
- Profiles: a template filter other than `dash` is an error. Before, `{field:other}` was left in the output as literal text (#81).
- `items.csv` and `coverage.csv` have a new `source_line` column. Anything that reads these files by column position must read by header (#74).
- Report issues: when findings change, the issue body gets the new report and the replaced one goes into a comment. Before, the body kept the first report. Notes after the hidden marker stay in the body (#78).
- Report issues: link targets are left out when findings are hashed, so links that change with each commit don't count as new findings. An open issue gets one update the first time a report has links (#74).
- Coverage: names in the docs that aren't in the code are reported as first spelled in the docs, not lowercased; matching is still case-insensitive. `unknown_names.csv` lists every place a name appears, not the first five (#76, #79).
- CI: `mypy --strict` also checks `mdparse`, `report_issue`, `docs_coverage`, `profile_coverage` and `checks/valkey_nav` (#83).

### Added
- Profiles: `docs.root`, the folder the docs globs start from, and `--docs-root` and the `docs_root` workflow input to replace it at run time, so one profile works whether the docs live in the code repo or in their own repo (#70).
- Profiles: `expect: {page, mention: true}`. An item counts as documented only when it is in code formatting on that page; otherwise its status is the new `not_on_page`, with the pages that do mention it (#74).
- Profiles: templates accept `{line}`, the line the item is declared on, and `{field:dash}`, which replaces `_` with `-` (#74, #81).
- Coverage: `--code-url` and `--docs-url` link each finding in the summary and `report.html` to its code line and docs page. `docs-coverage.yml` passes both (#74).
- Coverage summary: a Searched section, and an expandable list of every place a finding is mentioned, up to 20 per finding (#79).
- `report.html` renders `<details>` and `<summary>` lines; all other HTML stays escaped (#79).
- Built-in `pg_tde` profile and `pg_tde-coverage.yml` (#56, #82).
- Built-in `pmm` profile and `pmm-coverage.yml` (#63, #68, #75, #77).
- Docs: Get started covers running docs-health as a GitHub workflow (#55).

### Fixed
- Tests: a regex string with invalid escape sequences warned on Python 3.12+; ruff now checks for them (#80).

## [1.0.5] - 2026-12-02

### Added
- Coverage: the reverse check. A profile item can set `docs_names`, a pattern for how names of that kind appear in the docs; names that match no item in the code go to `unknown_names.csv` and the coverage summary (#51).
- Profiles: `heading.text` is a template, so one reference page can hold a heading per item, e.g. `heading: {text: "{name}"}` (#49).
- `pyproject.toml`: install with `pipx install git+https://github.com/Andriciuc/docs-health.git` to get the `docs-health-*` commands (#37).
- `CLAUDE.md` with the PR and code conventions (#43).
- This changelog (#40).

### Fixed
- inventory: root-relative links resolve against `docs_dir` (#22).
- inventory: git history is read for non-ASCII file names (#23).
- inventory: inbound links are counted for the page a link resolves to (#24).
- A fenced code block closes only on a matching fence (#27).
- metadata_check: front matter is detected the way MkDocs does (#28).
- compare: among pages sharing a title, rename detection picks the closest text (#31).
- Coverage: a function call in a code span (`SELECT ext_fn();`) counts as a mention. Before, only a span that started with the name did, so functions shown inside SQL or API examples came out as not mentioned (#50).

### Security
- inventory: nav entries and links that point outside the repo are no longer checked for existence, so a doc set can't probe files on the runner (#32).

### Changed
- Workflows: one report issue per pair. A run with the same findings opens nothing; changed findings are added as a comment on the open issue. Issues opened before this change have no marker, so the first run after upgrading opens a new one (#44).
- Coverage: a required heading must match a whole name. `Reply` still matches "Reply (RESP3)", but a heading that only extends the word ("Replying") no longer counts (#49).
- Fenced-code and heading parsing is shared in `scripts/mdparse.py` (#26).
- inventory counts duplicate nav entries in one pass; docs_coverage looks up mentions in an index (#29, #30).
- Symlink tests are skipped where symlinks can't be created (#25).
- inventory's `main()` is split into setup and output functions, and compare uses descriptive names (#38, #39).
- CI: tests run with pytest on Python 3.10–3.13 and on Windows, `safeio.py` is type-checked with `mypy --strict`, and the test run removes its temp dirs (#33–#36).
- Docs: `skill_ref` is described as matching the `@ref` you call (#42), the site is refreshed for the current scripts and commands (#51), and the changelog and coverage docs are brought up to date (#52).
- `scripts/` and `tests/` are formatted with `ruff format`, and CI checks the formatting. PRs that change Python files need `ruff format scripts tests` before they pass (#41).
- Dependency bumps from Dependabot (#46).

## [1.0.4] - 2026-11-24

### Changed
- `scripts/coverage.py` is renamed to `scripts/docs_coverage.py`. Anything that called the old path must use the new one.

### Added
- Tests for `inventory.py`, `compare.py` and `join_analytics.py`.

## [1.0.3] - 2026-11-24

### Changed
- PyYAML is installed from one pinned file (`requirements-run.txt`) in CI and in both reusable workflows.
- Dependency bumps from Dependabot.

## [1.0.2] - 2026-11-24

### Added
- PR checks: pip-audit for the pinned packages and zizmor for the workflows.
- Dependabot (monthly, grouped).

### Fixed
- docs-compare: the `history` input.

## [1.0.1] - 2026-11-24

### Security
- Scripts treat scanned repos as untrusted: files must resolve inside the scanned folder, size cap, CSV formula cells neutralized, git never prompts and times out.
- ruff (bug and security rules) runs in CI.

## [1.0.0] - 2026-11-24

First release.

- Inventory of a doc set (`inventory.py`): pages, nav, links, duplicates, freshness, topic-type guesses.
- Comparison of two doc sets (`compare.py`).
- Docs-vs-code coverage driven by YAML profiles (`profile_coverage.py`), with a built-in Valkey profile.
- Metadata and SEO check (`metadata_check.py`).
- Self-contained HTML report for any scan (`html_report.py`).
- Reusable GitHub workflows `docs-coverage` and `docs-compare`.
- Documentation site.

[Unreleased]: https://github.com/Andriciuc/docs-health/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/Andriciuc/docs-health/compare/v1.0.5...v1.1.0
[1.0.5]: https://github.com/Andriciuc/docs-health/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/Andriciuc/docs-health/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/Andriciuc/docs-health/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/Andriciuc/docs-health/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Andriciuc/docs-health/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/Andriciuc/docs-health/releases/tag/v1.0.0
