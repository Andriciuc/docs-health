---
title: "Install and get started"
description: "Use docs-health as a Claude skill, as scripts or commands, or as a GitHub workflow in your own repo; requirements and repository layout."
---

## Install

There are three ways to use docs-health. Pick the one that fits:

| Way | Needs | Good for |
|---|---|---|
| [Claude skill](#claude-code-personal-skill) | Claude Code or the Claude apps | Audits, restructures and reviews you ask for in plain language |
| [Scripts or commands](#scripts-only) | Python 3.10+ | Running single checks yourself, locally or in your own scripts |
| [GitHub workflow](#github-workflow) | A GitHub repo | Monthly or on-demand checks of any public docs and code, with no install |

The skill and the workflows run the same scripts.

### Claude Code (personal skill)

The repo root is the skill folder, since `SKILL.md` sits at the top.

```bash
git clone https://github.com/Andriciuc/docs-health.git ~/.claude/skills/docs-health
```

To install it for a single project instead, clone it into that project's `.claude/skills/docs-health/`.

### Claude apps (claude.ai, desktop)

Build a `.skill` file whose top-level folder is the skill, then upload it from the Skills section of Claude's settings:

```bash
git archive --format=zip --prefix=docs-health/ -o docs-health.skill HEAD SKILL.md README.md LICENSE SECURITY.md agents references scripts profiles docs
```

The `.skill` file is a ZIP with the skill folder at the top; the tests, fixtures and workflows stay in the repo. The uploaded copy doesn't track this repo, so upload a new file after each change.

docs-health used to be called `docs-architecture`. If you installed it under the old name, delete that copy so Claude doesn't see two skills. GitHub redirects the old repo URL.

### Scripts only

The scripts in `scripts/` run from a clone without installing anything:

```bash
pip install -r requirements-run.txt
python scripts/inventory.py ../my-docs --out inv
```

To get them as commands instead, install the package:

```bash
pipx install git+https://github.com/Andriciuc/docs-health.git
```

| Command | Script |
|---|---|
| `docs-health-inventory` | `inventory.py` |
| `docs-health-compare` | `compare.py` |
| `docs-health-coverage` | `profile_coverage.py` |
| `docs-health-items-coverage` | `docs_coverage.py` |
| `docs-health-metadata` | `metadata_check.py` |
| `docs-health-report` | `html_report.py` |
| `docs-health-analytics` | `join_analytics.py` |

The commands take the same arguments as the scripts, and built-in profiles such as `valkey` ship with the package.

### GitHub workflow

docs-health's reusable workflows run in GitHub Actions and need nothing installed. Add a workflow file to any repo you own. It can check that repo, or other public repos: the docs and code you name don't have to be in the repo that runs the workflow. A docs-vs-code check of a project whose docs and code share a repo looks like this:

```yaml
# .github/workflows/docs-health.yml
name: docs-health
on:
  schedule:
    - cron: "17 6 1 * *"     # monthly
  workflow_dispatch:          # and from Actions > Run workflow
permissions:
  contents: read
jobs:
  coverage:
    uses: Andriciuc/docs-health/.github/workflows/docs-coverage.yml@v1
    with:
      profile: ./.github/docs-health/myproject.yml   # what in the code should be documented
      docs_repo: my-org/myproject
      code_repo: my-org/myproject
      code_ref: latest-tag                           # or a branch, tag or commit
      skill_ref: v1
```

Each run writes a summary and a `report.html` artifact. It can also open one report issue per pair if you set `open_issue: true`. It never opens PRs.

Next steps:

1. Write the profile: [Write a profile](checks/write-a-profile.md). Valkey has a built-in one (`profile: valkey`).
2. See all inputs, the compare workflow and version pinning: [GitHub workflows](workflows.md).
3. Copy a full template from [`examples/`](https://github.com/Andriciuc/docs-health/tree/main/examples).

## Requirements for the scripts

- Python 3.10+
- PyYAML (`pip install -r requirements-run.txt`)
- git (page ages and commit counts come from history)
- Optional: pandas, for slicing the CSVs

## Repository layout

```
SKILL.md                  Skill entry point: scope rules, workflow, report shape
references/
  ia.md                   Information architecture checklist + restructure procedure
  content-model.md        Topic types, templates, front matter, reuse, single-sourcing
  metrics.md              Metric catalog, prioritization, coverage, analytics, CI automation
  compare.md              Two-source comparison workflow
  coverage.md             Docs vs code: running, verifying and reporting coverage
  google-metadata-rules.md   Google Search Central: titles, rewrites, snippets, robots, canonicals
  docs-frontmatter-patterns.md  Docs-specific SEO: titles, front matter template, build check, versions, JSON-LD, GEO
  seo-sources.md          Official specs, platform guides and books behind the SEO rules
  repos.md                Known layouts of some Percona and Valkey doc repos
agents/
  optimizer.md            Prompt for the independent reviewer agent
scripts/
  inventory.py            Build the per-page dataset for one doc set
  compare.py              Run inventory.py on two sources and diff them
  join_analytics.py       Join pages.csv with a GA4 / Search Console / Plausible export
  docs_coverage.py        Match items against a docs tree (used by profile_coverage.py)
  html_report.py          Compile a scan folder's Markdown and CSVs into one HTML page
  metadata_check.py       Titles, descriptions and H1s from front matter (SEO step)
  profile_coverage.py     Docs vs code for any project, driven by a YAML profile; also the reverse check
  mdparse.py              Shared Markdown parsing: fenced code blocks and headings
  safeio.py               Safe file reads and CSV writes for untrusted repos
  report_issue.py         Workflow helper: open, update or skip the report issue for a pair
  checks/
    valkey_nav.py         Optional Valkey-only check: nav.yml / modules-nav / groups.json vs command groups
profiles/
  valkey.yml              Built-in profile: valkey commands and config vs valkey-doc
  pg_tde.yml              Built-in profile: pg_tde settings, SQL functions and CLI tools vs its docs
  pmm.yml                 Built-in profile: PMM Server and pmm-agent environment variables vs its docs
tests/                    Fixtures, unit tests and security regression tests
.github/workflows/
  docs-coverage.yml       Reusable: docs vs code, for any pair you define
  docs-compare.yml        Reusable: doc set A vs doc set B, for any pair you define
  valkey-coverage.yml     This repo's runs: valkey-doc vs valkey unstable and vs the latest tag
  pg_tde-coverage.yml     This repo's runs: pg_tde docs vs its code, and release-branch docs vs main
  pmm-coverage.yml        This repo's runs: PMM docs vs its code, and release-branch docs vs main
  ci.yml                  Tests, a strict docs build, and smoke runs of both reusable workflows on every PR
  pages.yml               Builds and publishes this site when a push to main changes the docs
examples/
  docs-coverage.yml       Caller template: matrix of docs-vs-code pairs
  docs-compare.yml        Caller template: scheduled pairs + a one-off pair from the Run workflow form
SECURITY.md               What the workflows can access, and how to report a problem
CHANGELOG.md              Notable changes per release
CLAUDE.md                 PR and code conventions for contributors (and for Claude)
pyproject.toml            Package metadata and the docs-health-* commands
docs/, mkdocs.yml         This documentation site (MkDocs Material), published by pages.yml
```
