#!/usr/bin/env python3
"""Write the report issue for a docs compare run, for the writer who acts on it.

Reads the CSVs compare.py wrote and turns them into numbered steps with checkboxes,
then a "for information" part with what needs no action.

usage:
  python compare_issue.py DIR --label-a percona/pmm@pmm-3.11.0 --label-b percona/pmm@main \
      [--run-url URL] [--out DIR/issue.md]

DIR is compare.py's --out folder. The first line of the output holds the run link; report_issue.py
leaves it out when it hashes findings, so keep run-specific text on that line only.
Exit codes: 0 when written, 1 when a CSV is missing or unreadable.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from collections.abc import Callable
from pathlib import Path

Row = dict[str, str]

MAX_CHARS = 60000
MAX_ITEMS = 30
REPO_LABEL = re.compile(r"^([A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100})@")
PR_REF = re.compile(r"\(#(\d+)\)")
MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#@~])")

ISSUE_TEXT: dict[str, Callable[[str, str], str]] = {
    "broken_link": lambda where, detail: f"{code(where)} links to {code(detail)}, which doesn't exist",
    "undefined_variable": lambda where, detail: f"{code(where)} uses the variable {code(detail)}, which isn't defined",
    "orphan": lambda where, detail: f"{code(where)} isn't in the navigation, so readers can't find it",
    "nav_missing_file": lambda where, detail: f"the navigation in {code(where)} lists {code(detail)}, which doesn't exist",
    "multiple_h1": lambda where, detail: f"{code(where)} has more than one top-level heading (H1)",
}

METRIC_TEXT = {
    "pages": "Pages",
    "words_total": "Words",
    "orphans": "Pages not in the navigation",
    "broken_internal": "Broken links",
    "pages_undefined_vars": "Pages with undefined variables",
    "duplicate_paragraph_groups": "Paragraphs repeated on more than one page",
    "median_age_days": "Typical days since a page was last edited",
    "pages_over_365d": "Pages not edited for over a year",
    "pages_with_front_matter": "Pages with front matter",
}


def code(text: str) -> str:
    """Text as inline code; backticks inside are dropped."""
    return f"`{text.replace('`', '')}`" if text else "``"


def plain(text: str) -> str:
    """Untrusted text as literal Markdown: no formatting, links, mentions or issue references."""
    return MD_SPECIAL.sub(r"\\\1", text)


def item(key: str, text: str) -> str:
    """A checkbox line with a hidden id, so report_issue.py can keep the tick when the wording changes."""
    return f"- [ ] {text} <!-- dh:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]} -->"


def explain(meaning: str, why: str, todo: str, skip: str) -> str:
    """The text under a step heading: what the finding means, why it matters, what to do and when to skip it."""
    parts = [f"**What it means:** {meaning}", f"**Why it matters:** {why}", f"**What to do:** {todo}"]
    if skip:
        parts.append(f"**When to skip:** {skip}")
    return "\n\n".join(parts)


HOW_TO = [
    "**How to work through it**",
    "",
    "- Go step by step. Each step says what the finding means, why it matters and what to do.",
    "- Every item is a candidate, not a verdict. Check it against the source before you change anything. If you "
    "can't tell what something does, ask the developer who owns that code.",
    "- Tick a box when the item is fixed or doesn't need fixing. Ticks stay when this issue is updated.",
    "",
]


def read_csv(path: Path) -> list[Row]:
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except OSError as e:
        sys.exit(f"{path}: can't read it ({e.strerror}). Run compare.py with --out pointing at this folder first.")


def repo_of(label: str) -> str:
    m = REPO_LABEL.match(label)
    return m.group(1) if m else ""


def commit_line(r: Row, repo: str) -> str:
    """Short SHA, date and subject, with the SHA and PR numbers linked when the repo is known."""
    sha, subject = r["commit"], plain(r["subject"])
    if repo:
        sha_md = f"[{sha}](https://github.com/{repo}/commit/{sha})"
        subject = re.sub(r"\(\\#(\d+)\)", lambda m: f"([#{m.group(1)}](https://github.com/{repo}/pull/{m.group(1)}))", subject)
    else:
        sha_md = code(sha)
    return f"{sha_md} {r['date']} {subject}"


def metric_label(key: str) -> str:
    if key in METRIC_TEXT:
        return METRIC_TEXT[key]
    if key.startswith("type:"):
        return f"Pages of type {code(key[5:])}"
    parts = key.split(":")
    if len(parts) == 3 and parts[0] == "nav":
        what = {
            "pages": "Pages in the navigation",
            "max_depth": "Deepest navigation level",
            "missing_files": "Navigation entries with no file",
        }
        return f"{what.get(parts[2], plain(parts[2]))} ({code(parts[1])})"
    return plain(key)


def nav_text(r: Row) -> str:
    sa, sb = plain(r["section_a"]) or "top level", plain(r["section_b"]) or "top level"
    return {
        "only_b": f"added to the navigation under {sb}",
        "only_a": f"removed from the navigation (was under {sa})",
        "moved": f"moved in the navigation: {sa} → {sb}",
        "relabeled": f"renamed in the navigation: {plain(r['title_a'])} → {plain(r['title_b'])}",
    }.get(r["status"], plain(r["status"]))


def capped(items: list[str], what: str) -> list[str]:
    if len(items) <= MAX_ITEMS:
        return items
    return items[:MAX_ITEMS] + [f"- …and {len(items) - MAX_ITEMS} more in {code(what)}"]


def build(cmp: Path, label_a: str, label_b: str, run_url: str) -> str:
    pages = read_csv(cmp / "pages_compare.csv")
    nav = read_csv(cmp / "nav_compare.csv")
    issues = read_csv(cmp / "issues_compare.csv")
    commits = read_csv(cmp / "commits_compare.csv")
    metrics = read_csv(cmp / "metrics_compare.csv")
    variables = read_csv(cmp / "variables_compare.csv")
    repo_a, repo_b = repo_of(label_a), repo_of(label_b)

    nav_by_path: dict[str, list[Row]] = {}
    for r in nav:
        nav_by_path.setdefault(r["path"], []).append(r)
    nav_by_path = {p: sorted(rs, key=lambda r: (r["config"], r["status"])) for p, rs in nav_by_path.items()}

    def page_nav(path: str) -> str:
        notes = [nav_text(r) for r in nav_by_path.pop(path, [])]
        return f": {'; '.join(notes)}" if notes else ""

    def title(r: Row) -> str:
        return f" ({plain(r['title'])})" if r.get("title") else ""

    def note_of(r: Row) -> str:
        return r.get("note", "")

    port = sorted((r for r in commits if r["side"] == "only_a" and not note_of(r)), key=lambda r: (r["date"], r["commit"]))
    b_only = sorted((r for r in commits if r["side"] == "only_b" and not note_of(r)), key=lambda r: (r["date"], r["commit"]))
    matched = sorted((r for r in commits if note_of(r)), key=lambda r: (r["side"], r["date"], r["commit"]))
    introduced = sorted(
        (r for r in issues if r["status"] == "introduced_in_b"), key=lambda r: (r["issue"], r["where"], r["detail"])
    )
    fixed = sorted((r for r in issues if r["status"] == "fixed_in_b"), key=lambda r: (r["issue"], r["where"], r["detail"]))
    in_both = [r for r in issues if r["status"] == "both"]
    removed = sorted((r for r in pages if r["status"] == "only_a"), key=lambda r: r["path_a"])
    added = sorted((r for r in pages if r["status"] == "only_b"), key=lambda r: r["path_b"])
    renamed = sorted((r for r in pages if r["status"] == "renamed"), key=lambda r: r["path_a"])
    changed = sorted((r for r in pages if r["status"] == "changed"), key=lambda r: (float(r["similarity"] or 1), r["path_a"]))

    def issue_line(r: Row) -> str:
        text = ISSUE_TEXT.get(r["issue"])
        return text(r["where"], r["detail"]) if text else f"{plain(r['issue'])}: {code(r['where'])} {plain(r['detail'])}"

    steps: list[tuple[str, str, list[str]]] = []
    if port:
        steps.append(
            (
                f"Bring over changes that B doesn't have ({len(port)})",
                explain(
                    "These docs changes were made in A and never reached B.",
                    "A fix made in one version is lost in the next one, and users see the old text again.",
                    "Open each commit. If B needs the change, cherry-pick the commit into B or make the same edit there.",
                    "The change only belongs in A, such as a version number or a note for that release.",
                ),
                [item(f"port {r['commit']}", commit_line(r, repo_a)) for r in port],
            )
        )
    if introduced:
        steps.append(
            (
                f"Fix new problems in B ({len(introduced)})",
                explain(
                    "B has these problems and A doesn't, so recent changes in B caused them.",
                    "They reach users when B is published: a broken link, a page readers can't reach from the navigation.",
                    "Fix each one in B. The line says which page and what is wrong.",
                    "The check is wrong about the item. Tell whoever maintains docs-health for this repo.",
                ),
                [item(f"problem {r['issue']} {r['where']} {r['detail']}", issue_line(r)) for r in introduced],
            )
        )
    if removed:
        steps.append(
            (
                f"Check pages removed from B ({len(removed)})",
                explain(
                    "These pages are in A and not in B.",
                    "Links, bookmarks and search results that point to them stop working.",
                    "If a page was removed by mistake, restore it. If not, check that no page still links to it "
                    "and add a redirect from the old address to the page that replaces it.",
                    "A redirect for the page already exists.",
                ),
                [item(f"removed {r['path_a']}", f"{code(r['path_a'])}{title(r)}{page_nav(r['path_a'])}") for r in removed],
            )
        )
    placed = (
        [item(f"new {r['path_b']}", f"New page {code(r['path_b'])}{title(r)}{page_nav(r['path_b'])}") for r in added]
        + [
            item(
                f"renamed {r['path_a']} {r['path_b']}",
                f"Renamed {code(r['path_a'])} → {code(r['path_b'])}{page_nav(r['path_b'])}",
            )
            for r in renamed
        ]
        + [item(f"nav {p}", f"{code(p)}: {'; '.join(nav_text(r) for r in rs)}") for p, rs in sorted(nav_by_path.items())]
    )
    if placed:
        steps.append(
            (
                f"Check new, renamed and moved pages ({len(placed)})",
                explain(
                    "These pages are new in B, were renamed, or moved to another place in the navigation.",
                    "Readers find pages through the navigation. A page in the wrong place, or with a title that "
                    "doesn't fit there, is hard to find.",
                    "Open each page in the B preview. Check its place in the navigation, its title, and that the "
                    "pages that should link to it do. For a renamed page, add a redirect from the old address.",
                    "",
                ),
                placed,
            )
        )
    has_release_notes = any(r.get("type_b") == "release-notes" for r in pages)
    if b_only and has_release_notes:
        b_heading, b_intro = (
            f"Check that the release notes cover B's changes ({len(b_only)})",
            explain(
                "These docs changes are in B and not in A.",
                "Users read the release notes to learn what changed. A change they don't hear about goes unnoticed.",
                "For each change users will notice, check that the release notes mention it.",
                "Internal changes, such as typo fixes or changes to how the docs are built.",
            ),
        )
    else:
        b_heading, b_intro = (
            f"Review B's changes ({len(b_only)})",
            explain(
                "These docs changes are in B and not in A.",
                "They are what users get when B is published.",
                "Check that each change belongs in B and is finished.",
                "",
            ),
        )
    if b_only:
        steps.append(
            (
                b_heading,
                b_intro,
                ["<details><summary>Show the changes</summary>", ""]
                + [item(f"b-change {r['commit']}", commit_line(r, repo_b)) for r in b_only]
                + ["", "</details>"],
            )
        )

    out = [
        f"A: {code(label_a)} · B: {code(label_b)}" + (f" · [Full report and data]({run_url})" if run_url else ""),
        "",
        f"docs-health compared two versions of the docs: **A** ({code(label_a)}) is the reference and **B** "
        f"({code(label_b)}) is the version being checked. This issue lists only what differs between them, so you "
        "can check that nothing was lost on the way from A to B and that B's changes are ready to publish. "
        "Problems that A and B share are in the regular docs-health report, not here.",
        "",
        *HOW_TO,
    ]
    todo = sum(len([x for x in items if x.startswith("- [ ]")]) for _, _, items in steps)
    if steps:
        items_word, steps_word = ("item" if todo == 1 else "items"), ("step" if len(steps) == 1 else "steps")
        out += [
            f"**{todo} {items_word} to check in {len(steps)} {steps_word}.**",
            "",
        ]
    else:
        out += ["**Nothing to do.** A and B differ only in ways that need no action.", ""]
    for n, (heading, intro, items) in enumerate(steps, 1):
        out += [f"## {n}. {heading}", "", intro, ""] + capped(items, "the CSV files in the run") + [""]

    info: list[str] = []
    if fixed:
        info += [f"**Fixed in B ({len(fixed)}).** These problems are in A and no longer in B:", ""]
        info += capped([f"- {issue_line(r)}" for r in fixed], "issues_compare.csv") + [""]
    if in_both:
        info += [
            f"**Problems in both A and B ({len(in_both)}).** B didn't cause these. They are listed in "
            f"{code('issues_compare.csv')} and in the regular docs-health report.",
            "",
        ]
    if matched:
        info += ["**Already on both sides, or reverted.** These commits need no action:", ""]
        info += capped(
            [f"- {commit_line(r, repo_a if r['side'] == 'only_a' else repo_b)}: {plain(r['note'])}" for r in matched],
            "commits_compare.csv",
        )
        info += [""]
    if variables:
        info += [
            f"**Variables that differ ({len(variables)}).** Usually version numbers; check that B's values are the ones to publish.",
            "",
        ]
        info += ["| Variable | A | B |", "|---|---|---|"]
        info += [f"| {code(r['key'])} | {code(r['a'])} | {code(r['b'])} |" for r in variables[:MAX_ITEMS]] + [""]
    if changed:
        info += [
            f"**Pages that changed most ({len(changed)} changed in all).** For review, if you want to read the biggest rewrites:",
            "",
        ]
        info += ["| Page | Changed | Words added or removed | Edited last in |", "|---|---|---|---|"]
        for r in changed[:15]:
            pct = round((1 - float(r["similarity"] or 1)) * 100)
            info.append(f"| {code(r['path_a'])} | {pct}% | {int(r['words_delta'] or 0):+} | {r['newer_side'].upper() or '?'} |")
        info += [""]
    differing = [r for r in metrics if r["a"] != r["b"]]
    if differing:
        info += ["**Numbers that changed**", "", "| | A | B | Change |", "|---|---|---|---|"]
        info += [f"| {metric_label(r['metric'])} | {r['a']} | {r['b']} | {r['delta']} |" for r in differing] + [""]
    if info:
        out += ["## For information (no action needed)", ""] + info

    out += [
        "---",
        "When the findings change, this issue is updated and the replaced report is added as a comment. Notes you "
        "add at the end of this description, after the hidden marker, are kept.",
    ]
    text = "\n".join(out) + "\n"
    if len(text) > MAX_CHARS:
        text = text[: text.rfind("\n", 0, MAX_CHARS - 200)] + "\n\n…report cut to fit an issue. See the full report in the run.\n"
    return text


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmp", type=Path, help="compare.py output folder")
    ap.add_argument("--label-a", required=True)
    ap.add_argument("--label-b", required=True)
    ap.add_argument("--run-url", default="")
    ap.add_argument("--out", type=Path, help="default: CMP/issue.md")
    a = ap.parse_args(argv)
    out = a.out or a.cmp / "issue.md"
    out.write_text(build(a.cmp, a.label_a, a.label_b, a.run_url), encoding="utf-8")


if __name__ == "__main__":
    main()
