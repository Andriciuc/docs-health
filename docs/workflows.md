---
title: "GitHub workflows"
description: "Run docs-vs-code coverage and doc set comparisons on GitHub Actions, monthly or on demand, with pairs you define."
---

docs-health has two reusable workflows that anyone can call from their own repo. You define the pairs: which docs, which code or second doc set, and which refs. Both workflows are deterministic. They don't call an AI model and don't open PRs. Each run produces:

- the report in the run summary;
- an artifact with `report.html` (everything in one page) and the CSVs;
- optionally, one issue per pair for a person to triage.

Refs accept a branch, a tag, a commit, or `latest-tag` (the newest `X.Y.Z` / `vX.Y.Z` tag, release candidates excluded).

## docs-coverage: docs vs code

| Input | Default | Meaning |
|---|---|---|
| `docs_repo`, `docs_ref` | required, `main` | The docs |
| `docs_root` | `""` | Folder in the docs repo that the profile's docs globs start from. Empty uses the profile's `docs.root`; `.` is the repo root. See [Write your own profile](checks/write-a-profile.md) |
| `code_repo`, `code_ref` | required, `latest-tag` | The code they document |
| `profile` | required | Built-in name (`valkey`) or `./path/to/profile.yml` in the calling repo. See [Write your own profile](checks/write-a-profile.md). If the profile sets `docs_names`, the report and the issue also list [names in the docs that aren't in the code](checks/docs-vs-code.md#names-in-the-docs-that-arent-in-the-code) |
| `name` | derived | Label for titles and artifact names |
| `open_issue`, `assignee` | `false`, empty | One report issue per pair in the calling repo. A run with the same findings as the open issue, or as the newest closed one, opens nothing; when findings change, the issue body gets the new report and the replaced report is added as a comment. Notes you add below the report, after the hidden `docs-health` marker, stay in the body. Issues opened before v1.0.5 have no marker, so the first run after upgrading opens a new one. |
| `retention_days` | `30` | Artifact retention (public repos allow up to 90) |
| `skill_repo`, `skill_ref` | `Andriciuc/docs-health`, `v1` | Where the scripts come from. Keep `skill_ref` equal to the `@ref` you call |

## docs-compare: doc set A vs doc set B

| Input | Default | Meaning |
|---|---|---|
| `a_repo`, `a_ref` | required, `main` | Reference side |
| `b_repo`, `b_ref` | `a_repo`, required | Side being checked: another branch, tag, fork or repo |
| `inventory_args` | empty | Extra `inventory.py` arguments for both sides, e.g. `--docs-dir . --type-rule 'commands/*.md=reference'` |
| `history` | `true` | Full git history, so ages and one-sided commits are reported (slower) |
| `name`, `open_issue`, `assignee`, `retention_days`, `skill_repo`, `skill_ref` | | As above |

## Use it from your repo

Copy `examples/docs-coverage.yml` or `examples/docs-compare.yml` into `.github/workflows/` and edit the matrix: one entry per pair. For example, docs against `unstable` and against `latest-tag`:

```yaml
jobs:
  coverage:
    strategy:
      fail-fast: false
      matrix:
        include:
          - { name: docs vs unstable,       code_ref: unstable }
          - { name: docs vs latest release, code_ref: latest-tag }
    uses: Andriciuc/docs-health/.github/workflows/docs-coverage.yml@v1
    with:
      profile: valkey                 # or ./.github/docs-health/myproject.yml in your repo
      docs_repo: valkey-io/valkey-doc
      code_repo: valkey-io/valkey
      code_ref: ${{ matrix.code_ref }}
      name: ${{ matrix.name }}
      skill_ref: v1
```

Notes:

- Choose a version and set `skill_ref` to the same value as the `@ref` you call:
    - `@v1`: follows the latest 1.x release. You get fixes, never breaking changes. This is the default `skill_ref`.
    - `@v1.0.0`: a fixed release. Update when you choose.
    - `@<commit-sha>`: the strictest pin. A tag can be moved; a SHA cannot.
    - `@main`: unreleased work. Every change here reaches your runs without review.
- Releases and changes: [GitHub releases](https://github.com/Andriciuc/docs-health/releases) and the [changelog](https://github.com/Andriciuc/docs-health/blob/main/CHANGELOG.md).
- The calling workflow needs `contents: read`, plus `issues: write` only if `open_issue` is true.
- Forks have Issues off by default, so turn them on or leave `open_issue: false`.
- Organizations may only allow actions from their own repos. An admin has to allow `Andriciuc/docs-health`.
- Scheduled workflows run from the default branch only. GitHub pauses them in public repos after 60 days without repo activity.
- Private repos as sources: the default token can only read the calling repo. Other private repos aren't supported yet.

## This repo's runs

`.github/workflows/valkey-coverage.yml` checks `valkey-io/valkey-doc@main` against `valkey-io/valkey@unstable` and `@latest-tag` on the 1st of each month, and keeps one report issue per pair, assigned to the owner. Run it on demand from Actions → **Valkey docs coverage** → **Run workflow**: leave `code_ref` empty for both presets, or enter any branch, tag or `latest-tag`. It only reads the valkey-io repos.

`.github/workflows/pg_tde-coverage.yml` does the same for Percona pg_tde, whose docs and code share `percona/pg_tde`. It checks the docs on `main` against the code on `main` and on the latest tag, using the built-in `pg_tde` profile, and compares the docs on the release branch with `main`. It runs on the 1st of each month, or on demand from Actions → **pg_tde docs coverage** → **Run workflow**, where you can set the docs ref, a code ref, the release branch to compare, and whether to open report issues (off by default for manual runs).

`.github/workflows/pmm-coverage.yml` runs the same checks for Percona Monitoring and Management in `percona/pmm`, with the built-in `pmm` profile, and compares the docs on the release branch (default `pmm-3.11.0`) with `main`. Run it on demand from Actions → **PMM docs coverage** → **Run workflow**. Its inputs are the same as for pg_tde.
