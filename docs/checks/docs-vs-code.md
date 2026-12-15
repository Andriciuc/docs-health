---
title: "Check docs against code"
description: "Find undocumented commands and settings, pages for removed items, deprecated names still taught, and names in the docs that the code doesn't have."
---

This check uses the code as the list of things the docs should cover. A profile (a small YAML file) says where those items are declared and what each one needs in the docs. `profile_coverage.py` extracts the items and checks the docs for them. It can also check the other way: names in the docs that look like an item but aren't in the code. Valkey example, with `valkey` and `valkey-doc` checked out side by side:

```bash
python scripts/profile_coverage.py valkey --code ../valkey --docs ../valkey-doc --out cov
```

`valkey` is a built-in profile (`profiles/valkey.yml`), and so are `pg_tde` (`profiles/pg_tde.yml`) and `pmm` (`profiles/pmm.yml`), for Percona pg_tde and Percona Monitoring and Management. Each keeps its docs and code in one repo, so pass the same checkout as `--code` and `--docs`. Pass a path instead to use your own: `python scripts/profile_coverage.py ./my-profile.yml --code … --docs …`.

To make the summary link each finding, pass `--code-url` and `--docs-url`, the https addresses of the top of each checkout, such as `https://github.com/percona/pmm/blob/<commit>` for the code and `https://github.com/percona/pmm/blob/main` for the docs. Each gap then links the code file at the line the item is declared on, and the page the profile expects it on, if there is one. Names in the docs that aren't in the code link every page and line they appear on, the first five inline and the rest in an expandable list. Each gap also gets an expandable list of the exact lines where it is mentioned on other pages, and a Searched section lists the pages that were searched, per folder, with a link to each folder. The workflow passes both, with the code at the commit it checked.

The run exits with 0 when it completes, with or without findings, and with 1 on a profile error. A profile error includes docs globs that match no page under `--docs`, or an item's `files` that match nothing under `--code`.

An item can need its own page, a heading (on its own page, or a heading per item on a shared reference page), or a mention: its name in code formatting, including a function call inside an example such as `SELECT ext_fn();`. [Write a profile](write-a-profile.md) has the details.

| File | Contents |
|---|---|
| `items.csv` | Everything the profile extracted from the code, with the file (`source_path`) and, for `regex` items, the line (`source_line`) it was found on |
| `coverage.csv` | One row per item: `documented`, `missing_heading`, `not_on_page`, `undocumented`, `no_page_mentioned`, `mentioned`, `not_mentioned`, `documented_elsewhere`, `skipped`; pages mentioning it; deprecated pages still using it |
| `orphans.csv` | Doc pages with no matching item (removed or renamed in the code) |
| `unknown_names.csv` | Names in the docs that look like an item but match none in the code, with every `page:line` reference. Empty unless the profile sets `docs_names` |
| `coverage_summary.md` | Counts and gap lists, plus the unknown names |
| `nav_coverage.csv` / `nav_summary.md` | Valkey profile only: menu coverage, unused menu entries, groups missing from `groups.json` |

For a writer's to-do list, run `python scripts/coverage_issue.py OUT --profile PROFILE --docs DOCS --label-docs LABEL --label-code LABEL` with the profile, docs folder and link options of the coverage run. It writes `OUT/issue.md`: numbered steps with checkboxes, items grouped by the page they belong on, with links to the code and to where the docs already mention them, then what needs no action. The `docs-coverage` workflow uses it for the report issue.

Match the code branch to the release the docs target: development branches carry items that aren't released yet.

## Names in the docs that aren't in the code

Coverage from code to docs finds what the docs miss. It can't find a setting the docs spell wrong, a function that was renamed, or one that was removed but is still shown in a guide. For that, give an item kind a `docs_names` pattern: what a name of that kind looks like in the docs.

```yaml
  - kind: setting
    source: regex
    files: [src/guc.c]
    pattern: 'DefineCustom\w+Variable\(\s*"(?P<name>myext\.[a-z_]+)"'
    docs_names:
      pattern: '(?<![\w.])myext\.[a-z_]+'          # any myext.something in the docs
      exclude: ["docs/release-notes/**"]          # release notes name old settings on purpose
```

Every match on the searched pages (`mention_globs`) that isn't an item from the code goes to `unknown_names.csv`. A name is known if it's the id, name or alias of any item of any kind. Each finding is usually a typo, an item that was renamed, or one that was removed. On pg_tde's docs this found six. Two were setting names that don't exist (`pg_tde.inherit_global_keys` and `pg_tde.inherit_global_key_providers`, where the real one is `pg_tde.inherit_global_providers`), and one was a truncated `pg_tde.inherit_global`. The other three were functions: grant and revoke functions that are no longer in the code, and a call to a function that never existed.

The pattern searches all text, prose and code blocks alike, so make it distinctive: anchor it on the project's prefix, and for functions, match the call (`(myext_\w+)\s*\(`). Placeholders such as `myext_set_<type>` or `myext_set_(global/local)` are skipped when they start a known name. List names that are right but not in the code (a file name, a third-party function) under `docs_names.ignore`.
