#!/usr/bin/env python3
"""Write the report issue for a docs coverage run, for the writer who acts on it.

Reads the files profile_coverage.py wrote and turns them into numbered steps with checkboxes,
grouped by the page each fix goes on, then a "for information" part with what needs no action.

usage:
  python coverage_issue.py DIR --profile PROFILE --docs DOCS [--docs-root ROOT]
      --label-docs percona/pmm@main --label-code percona/pmm@v3.11.0
      [--docs-url URL] [--code-url URL] [--run-url URL] [--profile-url URL] [--out DIR/issue.md]

DIR is profile_coverage.py's --out folder. PROFILE, DOCS, --docs-root, --docs-url and --code-url
take the values given to profile_coverage.py, so links and mention line numbers match its run.
The first line of the output holds the run link; report_issue.py leaves it out when it hashes
findings. Exit codes: 0 when written, 1 when a file is missing or the profile is invalid.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs_coverage
import profile_coverage
from compare_issue import HOW_TO, MAX_CHARS, MAX_ITEMS, Row, code, explain, item, plain, read_csv

MENTION_PAGES = 3


def names_in(text: str) -> str:
    """The backticked names in a profile's replaced_by text, as code; the whole text when it has none."""
    names = re.findall(r"`([^`]+)`", text)
    return ", ".join(code(n) for n in names) if names else (plain(text) or "?")


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


class Report:
    """Builds the issue text from one coverage run."""

    def __init__(self, cov: Path, docs: Path, docs_url: str, code_url: str) -> None:
        self.docs, self.docs_url, self.code_url = docs, docs_url, code_url
        self.rows = sorted(read_csv(cov / "coverage.csv"), key=lambda r: (r["kind"], r["id"]))
        self.orphans = sorted(read_csv(cov / "orphans.csv"), key=lambda r: (r["kind"], r["page"]))
        unknown = cov / "unknown_names.csv"
        self.unknown = sorted(read_csv(unknown), key=lambda r: (r["kind"], r["name"])) if unknown.exists() else []
        nav = cov / "nav_summary.md"
        self.nav = nav.read_text(encoding="utf-8") if nav.exists() else ""

    def page_link(self, page: str, line: int | str = "") -> str:
        return docs_coverage.md_link(page, docs_coverage.url(self.docs_url, page, line))

    def code_link(self, r: Row) -> str:
        if not (self.code_url and r.get("source_path")):
            return ""
        target = docs_coverage.url(self.code_url, r["source_path"], r.get("source_line", ""))
        return f" · {docs_coverage.md_link('found in the code', target)}"

    def mentioned_on(self, r: Row) -> str:
        """Where else the docs already mention the item: page links with line numbers."""
        pages = [p for p in r.get("pages", "").split(";") if p]
        if not pages:
            return ""
        names = docs_coverage.item_names(r)
        shown = []
        for page in pages[:MENTION_PAGES]:
            lines = docs_coverage.mention_lines(self.docs / page, names) if (self.docs / page).is_file() else []
            where = (
                f" (line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines[:5]))}{', …' if len(lines) > 5 else ''})"
                if lines
                else ""
            )
            shown.append(self.page_link(page, lines[0] if lines else "") + where)
        more = int(r.get("mentions") or len(pages)) - len(shown)
        return " · appears on " + ", ".join(shown) + (f" and {plural(more, 'more page')}" if more > 0 else "")

    def by_page(self, status: str, line: str, heading: str) -> list[str]:
        """Items with one status, under a heading per expected page."""
        groups: defaultdict[str, list[Row]] = defaultdict(list)
        for r in self.rows:
            if r["status"] == status:
                groups[r.get("expected_page", "")].append(r)
        out: list[str] = []
        for page, rows in sorted(groups.items()):
            kinds = {r["kind"] for r in rows}
            where = self.page_link(page) if page else "No page set"
            out += [heading.format(page=where, items=plural(len(rows), "item")), ""]
            for r in rows:
                kind = f" ({code(r['kind'])})" if len(kinds) > 1 else ""
                text = line.format(name=code(r["name"]), heading=code(r.get("require_heading", "")))
                out.append(item(f"{status} {r['kind']} {r['id']}", f"{text}{kind}{self.code_link(r)}{self.mentioned_on(r)}"))
            out.append("")
        return out

    def steps(self) -> list[tuple[str, str, list[str]]]:
        count = Counter(r["status"] for r in self.rows)
        internal = (
            "Users should never set or use the item: it's internal or for development only. Tick the box and ask "
            "whoever maintains docs-health for this repo to exclude it from the check."
        )
        find_out = (
            "Find out what it does: read the pages it **appears on**. If none of them explains it, open **found in "
            "the code** or ask the developer who owns that code."
        )
        steps: list[tuple[str, str, list[str]]] = []
        if count["not_on_page"]:
            steps.append(
                (
                    f"Add missing items to their reference pages ({count['not_on_page']})",
                    explain(
                        "A reference page is meant to list every item of one kind, such as every environment "
                        "variable or every setting. These items are in the code, but their reference page doesn't "
                        "mention them.",
                        "Users look items up on the reference page. If an item isn't there, they don't know it "
                        "exists or how to use it.",
                        f"For each item:\n\n1. {find_out}\n2. Add it to the reference page the way the page lists "
                        "similar items: a table row, a list entry or a section.",
                        internal,
                    ),
                    self.by_page("not_on_page", "{name}", "{page} doesn't mention these {items}:"),
                )
            )
        if count["undocumented"]:
            steps.append(
                (
                    f"Create missing pages ({count['undocumented']})",
                    explain(
                        "Each of these items should have a page of its own, and the page doesn't exist.",
                        "Links and search lead users to that page. Without it, they find nothing.",
                        f"{find_out} Then create the page at the path shown. Copy the layout of a similar page.",
                        "The item is documented on another page on purpose. Tick the box and ask whoever maintains "
                        "docs-health for this repo to point the check at that page.",
                    ),
                    self.by_page("undocumented", "Create this page for {name}", "{page} doesn't exist yet:"),
                )
            )
        if count["missing_heading"]:
            steps.append(
                (
                    f"Add missing headings ({count['missing_heading']})",
                    explain(
                        "The page exists, but it has no heading for the item.",
                        "Readers can't link to the item or find it in the page's table of contents.",
                        "Add a heading that starts with the name shown, where the page covers the item.",
                        "The page covers the item under another heading on purpose. Ask whoever maintains "
                        "docs-health for this repo to accept it.",
                    ),
                    self.by_page("missing_heading", "Add a heading {heading} for {name}", "{page} needs a heading for {items}:"),
                )
            )
        if count["not_mentioned"]:
            steps.append(
                (
                    f"Document items no page mentions ({count['not_mentioned']})",
                    explain(
                        "No page shows these items in code formatting.",
                        "Users can't find them in the docs at all.",
                        "Open **found in the code** or ask a developer what each item does. Then add it where users "
                        "would look for it, with its name in code formatting so the check finds it.",
                        internal,
                    ),
                    [
                        item(f"not_mentioned {r['kind']} {r['id']}", f"{code(r['name'])} ({code(r['kind'])}){self.code_link(r)}")
                        for r in self.rows
                        if r["status"] == "not_mentioned"
                    ],
                )
            )
        deprecated = [r for r in self.rows if r.get("deprecated_in_use")]
        if deprecated:
            steps.append(
                (
                    f"Replace deprecated names ({len(deprecated)})",
                    explain(
                        "The code marks these items as deprecated, and these pages still use them without naming "
                        "the replacement.",
                        "Users copy the old name, and it stops working in a later release.",
                        "On each page, switch to the replacement, or name both while the old one still works.",
                        "The page is about an older release that still uses the old name.",
                    ),
                    [
                        item(
                            f"deprecated {r['kind']} {r['id']}",
                            f"{code(r['name'])}, deprecated since {plain(r.get('deprecated_since', ''))}, replaced by "
                            f"{names_in(r.get('replaced_by') or '')}: "
                            + ", ".join(self.page_link(p) for p in r["deprecated_in_use"].split(";") if p),
                        )
                        for r in deprecated
                    ],
                )
            )
        if self.unknown:
            steps.append(
                (
                    f"Check names the docs use that the code doesn't have ({len(self.unknown)})",
                    explain(
                        "These look like item names, but the code has nothing by that name.",
                        "It may be a typo, or an item that was renamed or removed. Users who copy it get an error "
                        "or nothing happens.",
                        "Compare each name with the code. Fix the typo, update the renamed item, or remove the one "
                        "that no longer exists.",
                        "The name is right but comes from somewhere else, such as another product or a placeholder "
                        "in an example. Tick the box and ask whoever maintains docs-health for this repo to add it "
                        "to the ignore list.",
                    ),
                    [
                        item(f"unknown {r['kind']} {r['name']}", f"{code(r['name'])} on {self.refs(r['refs'])}")
                        for r in self.unknown
                    ],
                )
            )
        no_source = [o for o in self.orphans if o["reason"] == "no_source"]
        if no_source:
            steps.append(
                (
                    f"Check pages with no matching item in the code ({len(no_source)})",
                    explain(
                        "Each page is where an item's page would be, but the code has no item with that name.",
                        "The item was probably removed or renamed, so the page describes something users can't use.",
                        "Check the code or ask a developer. Delete or rename the page, and add a redirect from the old address.",
                        "The page documents something the check doesn't read from the code. Ask whoever maintains "
                        "docs-health for this repo to ignore it.",
                    ),
                    [
                        item(f"orphan {o['kind']} {o['page']}", f"{self.page_link(o['page'])} ({code(o['kind'])})")
                        for o in no_source
                    ],
                )
            )
        return steps

    def refs(self, refs: str) -> str:
        parts = [x for x in refs.split("; ") if x]
        shown = []
        for ref in parts[:5]:
            page, _, line = ref.rpartition(":")
            target = docs_coverage.url(self.docs_url, page, line) if page and line.isdigit() else ""
            shown.append(docs_coverage.md_link(ref, target))
        return ", ".join(shown) + (f" and {plural(len(parts) - 5, 'more place')}" if len(parts) > 5 else "")

    def info(self, pages: dict[str, docs_coverage.Page], scope: str) -> list[str]:
        out: list[str] = []
        kinds = sorted({r["kind"] for r in self.rows})
        if kinds:
            gap = {"not_on_page", "undocumented", "missing_heading", "not_mentioned"}
            out += ["| Kind | In the code | Documented | To fix | Skipped |", "|---|---|---|---|---|"]
            for k in kinds:
                rows = [r for r in self.rows if r["kind"] == k]
                st = Counter(r["status"] for r in rows)
                done = st["documented"] + st["mentioned"] + st["documented_elsewhere"] + st["no_page_mentioned"]
                out.append(f"| {code(k)} | {len(rows)} | {done} | {sum(st[s] for s in gap)} | {st['skipped']} |")
            out.append("")
        skipped = Counter((r["kind"], r.get("detail") or "no reason") for r in self.rows if r["status"] == "skipped")
        if skipped:
            parts = [f"{code(k)} {plain(reason)}: {n}" for (k, reason), n in sorted(skipped.items())]
            out += [f"**Skipped, not checked:** {'; '.join(parts)}. The profile skips these on purpose.", ""]
        elsewhere = [r for r in self.rows if r["status"] == "no_page_mentioned"]
        if elsewhere:
            out += [f"**No page of their own, but covered on other pages ({len(elsewhere)}):**", ""]
            out += [
                f"- {code(r['name'])}: " + ", ".join(self.page_link(p) for p in r["pages"].split(";") if p)
                for r in elsewhere[:MAX_ITEMS]
            ]
            out.append("")
        not_scanned = [o for o in self.orphans if o["reason"] == "source_not_scanned"]
        if not_scanned:
            out += [f"**Pages whose code wasn't checked ({len(not_scanned)}).** The profile doesn't extract their source.", ""]
        if pages:
            per = Counter(p.split("/", 1)[0] if "/" in p else "(top level)" for p in pages)
            out += [
                f"**Searched {plural(len(pages), 'page')}** matching {scope}. An item counts as mentioned when a page shows it in code formatting.",
                "",
            ]
            out += ["<details><summary>Pages per folder</summary>", ""]
            out += [f"- {code(f if f == '(top level)' else f + '/')}: {n}" for f, n in sorted(per.items())] + [
                "",
                "</details>",
                "",
            ]
        if self.nav:
            body = [("###" + ln[1:]) if ln.startswith("## ") else ln for ln in self.nav.splitlines()[1:]]
            out += ["<details><summary>Menu coverage</summary>", *body, "", "</details>", ""]
        return out


def capped(lines: list[str], limit: int = MAX_ITEMS * 3) -> list[str]:
    """lines with at most limit checkboxes, and a pointer to coverage.csv for the rest."""
    total = sum(ln.startswith("- [ ]") for ln in lines)
    if total <= limit:
        return lines
    kept: list[str] = []
    boxes = 0
    for ln in lines:
        boxes += ln.startswith("- [ ]")
        if not (ln.startswith("- [ ]") and boxes > limit):
            kept.append(ln)
    return kept + [f"- …and {total - limit} more in {code('coverage.csv')}", ""]


def build(
    cov: Path,
    profile_spec: str,
    docs: Path,
    docs_root: str | None,
    label_docs: str,
    label_code: str,
    docs_url: str = "",
    code_url: str = "",
    run_url: str = "",
    profile_url: str = "",
) -> str:
    try:
        profile = profile_coverage.load_profile(profile_coverage.resolve_profile(profile_spec))
    except profile_coverage.ProfileError as e:
        sys.exit(f"{profile_spec}: {e}")
    docs_dir, docs_url = profile_coverage.docs_location(profile, docs, docs_root, docs_url)
    d = profile.get("docs") or {}
    globs, exclude = d.get("mention_globs") or ["**/*.md"], d.get("exclude_globs") or []
    scope = ", ".join(code(g) for g in globs) + (" excluding " + ", ".join(code(g) for g in exclude) if exclude else "")
    rep = Report(cov, docs_dir, docs_url, profile_coverage.safe_link_base(code_url))
    steps = rep.steps()
    kinds = ", ".join(code(k) for k in sorted({r["kind"] for r in rep.rows})) or "none"
    profile_ref = f"[profile]({profile_url})" if profile_url else f"profile ({code(profile_spec)})"

    out = [
        f"Docs: {code(label_docs)} · Code: {code(label_code)}" + (f" · [Full report and data]({run_url})" if run_url else ""),
        "",
        f"docs-health compared the code in {code(label_code)} with the docs in {code(label_docs)}. It lists the items "
        "in the code that users need to know about, such as settings, environment variables, commands or functions, "
        f"and checks that the docs cover each one. This run checks these kinds of item: {kinds}. The {profile_ref} "
        "says what each kind is and which page should document it.",
        "",
        *HOW_TO,
    ]
    todo = sum(1 for _, _, lines in steps for ln in lines if ln.startswith("- [ ]"))
    if steps:
        out += [
            f"**{plural(todo, 'item')} to check in {plural(len(steps), 'step')}.**",
            "",
        ]
    else:
        out += ["**Nothing to do.** Every item the profile checks is documented.", ""]
    for n, (heading, intro, lines) in enumerate(steps, 1):
        shown = capped(lines)
        out += [f"## {n}. {heading}", "", intro, "", *shown]
        if shown and shown[-1] != "":
            out.append("")
    pages = docs_coverage.page_index(docs_dir, globs, exclude) if docs_dir.is_dir() else {}
    info = rep.info(pages, scope)
    if info:
        out += ["## For information (no action needed)", "", *info]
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
    ap.add_argument("cov", type=Path, help="profile_coverage.py output folder")
    ap.add_argument("--profile", required=True)
    ap.add_argument("--docs", type=Path, required=True)
    ap.add_argument("--docs-root")
    ap.add_argument("--label-docs", required=True)
    ap.add_argument("--label-code", required=True)
    ap.add_argument("--docs-url", default="")
    ap.add_argument("--code-url", default="")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--profile-url", default="", help="link to the profile file, shown in the issue")
    ap.add_argument("--out", type=Path, help="default: COV/issue.md")
    a = ap.parse_args(argv)
    try:
        profile_url = profile_coverage.safe_link_base(a.profile_url)
    except profile_coverage.ProfileError as e:
        sys.exit(f"--profile-url: {e}")
    text = build(
        a.cov, a.profile, a.docs, a.docs_root, a.label_docs, a.label_code, a.docs_url, a.code_url, a.run_url, profile_url
    )
    (a.out or a.cov / "issue.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
