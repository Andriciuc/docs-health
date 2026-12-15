#!/usr/bin/env python3
"""Check docs coverage of items extracted from code (commands, config options, functions...).

Usage:
  python docs_coverage.py ITEMS.csv [ITEMS.csv ...] --docs DOCS_ROOT [--out DIR]
                     [--page-glob KIND=GLOB ...] [--ignore-glob GLOB ...]
                     [--mention-glob GLOB ...] [--exclude-glob GLOB ...]

ITEMS.csv: items.csv from profile_coverage.py (common format:
kind, id, name, aliases, expected_page, require_heading, skip_reason, source_path, ...).

Per item:
  skipped          skip_reason set (internal / hidden / debug); reported, not counted as a gap
  documented       expected_page exists (and has the required heading, if any)
  missing_heading  expected_page exists but no heading starts with require_heading as a whole name
  undocumented     expected_page given but missing, and no mention elsewhere
  no_page_mentioned  expected_page missing, but the item is mentioned in searched pages
  mentioned        no expected_page; the item appears in code formatting in a searched page
  not_mentioned    no expected_page; no such mention
  not_on_page      expected_page exists, but with require_mention the item isn't mentioned on it
  (profiles can add documented_elsewhere: found in a code-side reference file instead)

A mention is a backticked span or a fenced code line that equals the item's
name (or an alias), starts with it plus a space (`maxmemory 2mb`,
`SENTINEL MASTER <name>`), or calls it as a function anywhere in the span
(`SELECT ext_verify_key();`). Bare words in prose don't count: short names like
`port` or `dir` would match everywhere. The item's own expected_page is not
counted as a mention.

Bold spans (**SENTINEL MASTERS**) count as code spans too, since reference
lists often use them.

Items with deprecated_since: deprecated_in_use lists the pages that mention the
item without also mentioning its replacement (backticked names in replaced_by).

Reverse check (--page-glob KIND=GLOB): pages matching GLOB whose file stem is no
item id of KIND are reported in orphans.csv as no_source, or as
source_not_scanned when they also match an --ignore-glob (e.g. module
commands whose JSON you didn't extract).

Writes to --out (default ./docs-coverage):
  coverage.csv          one row per item: status, detail, pages (first 5), mentions, passthrough columns
  orphans.csv           doc pages with no source item
  coverage_summary.md   counts per kind and status, plus the gap lists

Stdlib only. Read-only on both trees.
"""

import argparse
import fnmatch
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mdparse
import safeio

Row = dict[str, Any]
Page = tuple[list[str], set[str]]


def read_items(paths: Iterable[str | Path]) -> list[Row]:
    items: list[Row] = []
    for p in paths:
        items.extend(safeio.read_csv(p))
    return items


def line_spans(text: str) -> list[tuple[int, list[str], set[str]]]:
    """(line number, headings, code spans) for each line of a page; see scan_page()."""
    out: list[tuple[int, list[str], set[str]]] = []
    for n, (kind, line) in enumerate(mdparse.scan(text), 1):
        if kind in ("open", "close"):
            continue
        heads: list[str] = []
        spans: set[str] = set()
        if kind == "code":
            w = " ".join(line.split()).lower()
            if w:
                spans.add(w)
        else:
            h = mdparse.heading(line)
            if h:
                heads.append(h[1])
            for t in re.findall(r"`([^`\n]+)`", line):
                spans.add(" ".join(t.split()).lower())
            for t in re.findall(r"\*\*([^*\n]+)\*\*", line):  # **SENTINEL MASTERS** style lists
                spans.add(" ".join(t.replace("`", "").split()).lower())
        out.append((n, heads, spans))
    return out


def scan_page(text: str) -> Page:
    """(headings, code spans) of one page: backticked text, bold text and fenced code lines, lowercased."""
    heads: list[str] = []
    spans: set[str] = set()
    for _n, h, s in line_spans(text):
        heads += h
        spans |= s
    return heads, spans


def item_names(it: Row) -> set[str]:
    """The lowercase names an item is matched by: its id, its name and its aliases."""
    names = {it["id"].lower(), " ".join((it.get("name") or "").split()).lower()} - {""}
    return names | {a.lower() for a in (it.get("aliases") or "").split(";") if a}


def page_index(root: Path, globs: Iterable[str], exclude: Iterable[str]) -> dict[str, Page]:
    """relative path -> (headings, code spans) for each page matching globs and not exclude"""
    out: dict[str, Page] = {}
    for g in globs:
        for f in safeio.files(root, g):
            rel = f.relative_to(root).as_posix()
            if rel in out or any(fnmatch.fnmatch(rel, x) for x in exclude):
                continue
            out[rel] = scan_page(safeio.read_text(f))
    return out


CALL = re.compile(r"(?<![\w.])([a-z_][\w.]*)\s*\(")


def calls(span: str) -> set[str]:
    """Names called as functions anywhere in a span: `select pg_tde_verify_key();` -> {"pg_tde_verify_key"}."""
    return set(CALL.findall(span))


def mentioned(names: Iterable[str], spans: Iterable[str]) -> bool:
    """True when a code span is the name, starts with it followed by a space (`maxmemory 2mb`),
    or calls it as a function anywhere (`select ext_fn(1);`)."""
    for n in names:
        for sp in spans:
            if sp == n or sp.startswith(n + " ") or n in calls(sp):
                return True
    return False


def mention_index(pages: dict[str, Page]) -> dict[str, set[str]]:
    """span word-prefix -> pages, so a lookup replaces the scan in mentioned().

    A span "sentinel master <name>" adds "sentinel", "sentinel master" and the whole span, plus
    any name it calls as a function: exactly the names for which mentioned() is true.
    """
    index: defaultdict[str, set[str]] = defaultdict(set)
    for page, (_, spans) in pages.items():
        for sp in spans:
            prefix: str | None = None
            for word in sp.split(" "):
                prefix = word if prefix is None else prefix + " " + word
                index[prefix].add(page)
            for name in calls(sp):
                index[name].add(page)
    return index


def has_heading(path: Path, want: str) -> bool:
    """A heading that starts with `want` as a whole name: "Reply" matches "Reply (RESP3)",
    but "ext_add" doesn't match "ext_add_file"."""
    pat = re.compile(re.escape(want) + r"(?![\w.-])", re.I)
    return any(pat.match(t) for _, t in mdparse.headings(safeio.read_text(path)))


def url(base: str, path: str, line: int | str = "") -> str:
    """base/path[#Lline] with the path percent-encoded, or "" without a base. Markdown files get
    ?plain=1 with a line, since GitHub ignores line anchors on rendered Markdown."""
    if not base:
        return ""
    if not path:
        return base.rstrip("/")
    plain = "?plain=1" if line and path.lower().endswith((".md", ".markdown")) else ""
    return f"{base.rstrip('/')}/{quote(path, safe='/')}" + (f"{plain}#L{line}" if line else "")


def md_link(text: str, target: str) -> str:
    """[text](target) with brackets in text escaped, or `text` when there is no target."""
    if not target:
        return f"`{text}`"
    return "[" + text.replace("[", "\\[").replace("]", "\\]") + f"]({target})"


MAX_REFS = 20
DETAILS_BUDGET = 40000  # characters of summary after which mention lists are left out


def mention_lines(path: Path, names: Iterable[str]) -> list[int]:
    """Line numbers of a page where an item is mentioned, by the same rule as mentioned()."""
    return [n for n, _h, spans in line_spans(safeio.read_text(path)) if mentioned(names, spans)]


def details(summary: str, refs: list[tuple[str, int]], docs_url: str, more_in: str) -> list[str]:
    """A collapsible list of page:line references, linked when docs_url is set."""
    shown = [f"- {md_link(f'{p}:{n}', url(docs_url, p, n)) if docs_url else f'{p}:{n}'}" for p, n in refs[:MAX_REFS]]
    if len(refs) > MAX_REFS:
        shown.append(f"- … {len(refs) - MAX_REFS} more in {more_in}")
    return ["", "<details>", f"<summary>{summary}</summary>", "", *shown, "", "</details>", ""]


def searched(pages: dict[str, Page], mention_globs: list[str], exclude_globs: list[str], docs_url: str) -> list[str]:
    """The Searched section: which pages were searched for mentions, counted per top folder."""
    per = Counter(p.split("/", 1)[0] if "/" in p else "." for p in pages)
    tree = docs_url.replace("/blob/", "/tree/", 1) if docs_url else ""
    scope = ", ".join(f"`{g}`" for g in mention_globs) + (
        " excluding " + ", ".join(f"`{g}`" for g in exclude_globs) if exclude_globs else ""
    )
    md = ["", "## Searched", "", f"{len(pages)} pages matching {scope}. Items marked not mentioned appear on none of them.", ""]
    for folder, n in sorted(per.items()):
        label = "(top level)" if folder == "." else f"{folder}/"
        md.append(
            f"- {md_link(label, url(tree, '' if folder == '.' else folder) or tree) if tree else label}: {n} page{'s' if n != 1 else ''}"
        )
    return md


def gap_line(r: Row, code_url: str, docs_url: str) -> str:
    """One gap in the summary: name and detail, then links to the code and to the target page."""
    detail = r["detail"]
    if docs_url and r.get("expected_page") and r["status"] == "not_on_page":
        detail = detail.removeprefix(f"not on {r['expected_page']}").lstrip("; ")  # the docs link names the page
    line = f"- {r['kind']} `{r['name']}` {detail}".rstrip()
    links = []
    if code_url and r.get("source_path"):
        links.append("code: " + md_link(r["source_path"], url(code_url, r["source_path"], r.get("source_line", ""))))
    if docs_url and r.get("expected_page"):
        links.append("docs: " + md_link(r["expected_page"], url(docs_url, r["expected_page"])))
    return line + (" · " + " · ".join(links) if links else "")


def run(
    items: list[Row],
    docs: str | Path,
    out: str | Path,
    page_globs: list[str],
    ignore_globs: list[str],
    mention_globs: list[str],
    exclude_globs: list[str],
    adjust: Callable[[Row], Row] | None = None,
    code_url: str = "",
    docs_url: str = "",
) -> tuple[list[Row], list[Row]]:
    docs, out = Path(docs), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    pages = page_index(docs, mention_globs, exclude_globs) if mention_globs else {}
    index, order = mention_index(pages), {p: i for i, p in enumerate(pages)}
    ids_by_kind: defaultdict[str, set[str]] = defaultdict(set)
    rows: list[Row] = []
    hit_pages: dict[tuple[str, str], tuple[list[str], set[str]]] = {}
    for it in items:
        kind, iid = it["kind"], it["id"]
        ids_by_kind[kind].add(iid)
        names = item_names(it)
        own = it.get("expected_page", "")
        hits = sorted({p for n in names for p in index.get(n, ())} - {own}, key=order.__getitem__)
        exp, req = it.get("expected_page", ""), it.get("require_heading", "")
        detail = ""
        if it.get("skip_reason"):
            status, detail = "skipped", it["skip_reason"]
        elif exp:
            p = docs / exp
            if not safeio.readable(p, docs):  # missing, or a name like ../../x escaping docs/
                if hits:
                    status, detail = "no_page_mentioned", f"no {exp}; covered only in other pages"
                else:
                    status, detail = "undocumented", f"no {exp}"
            elif req and not has_heading(p, req):
                status, detail = "missing_heading", f"no '## {req}' heading"
            elif it.get("require_mention") == "yes" and not mentioned(
                names, (pages.get(exp) or scan_page(safeio.read_text(p)))[1]
            ):
                status, detail = "not_on_page", f"not on {exp}" + (f"; mentioned on {', '.join(hits[:3])}" if hits else "")
            else:
                status = "documented"
        else:
            status = "mentioned" if hits else "not_mentioned"
        row = dict(it)
        dep_pages: list[str] = []
        if it.get("deprecated_since") and hits:
            repl = {" ".join(x.split()).lower() for x in re.findall(r"`([^`]+)`", it.get("replaced_by") or "")}
            dep_pages = [p for p in hits if not (repl and mentioned(repl, pages[p][1]))]
        row.update(
            status=status, detail=detail, mentions=len(hits), pages=";".join(hits[:5]), deprecated_in_use=";".join(dep_pages)
        )
        rows.append(row)
        hit_pages[(kind, iid)] = (hits, names)

    orphans: list[Row] = []
    for spec in page_globs:
        kind, _, g = spec.partition("=")
        for page in safeio.files(docs, g):
            rel = page.relative_to(docs).as_posix()
            if page.stem in ids_by_kind[kind] or page.stem in ("index", "_index"):
                continue
            reason = "source_not_scanned" if any(fnmatch.fnmatch(rel, x) for x in ignore_globs) else "no_source"
            orphans.append({"kind": kind, "page": rel, "reason": reason})

    if adjust:
        rows = [adjust(r) for r in rows]

    lead = ["kind", "id", "name", "status", "detail", "mentions", "pages"]
    cols = list(lead)
    for r in rows:  # union: extractors may add their own columns (e.g. in_conf)
        cols += [c for c in r if c not in cols]
    with open(out / "coverage.csv", "w", newline="", encoding="utf-8") as f:
        w = safeio.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with open(out / "orphans.csv", "w", newline="", encoding="utf-8") as f:
        w = safeio.DictWriter(f, fieldnames=["kind", "page", "reason"])
        w.writeheader()
        w.writerows(orphans)

    counts = Counter((r["kind"], r["status"]) for r in rows)
    md = [f"# Coverage: {docs}", "", "| kind | status | count |", "|---|---|---|"]
    md += [f"| {k} | {s} | {n} |" for (k, s), n in sorted(counts.items())]
    oc = Counter((o["kind"], o["reason"]) for o in orphans)
    md += [f"| {k} | orphan page: {r} | {n} |" for (k, r), n in sorted(oc.items())]
    cap = 50
    gap_statuses = ("undocumented", "missing_heading", "not_on_page", "not_mentioned")
    if any(r["status"] in gap_statuses for r in rows):
        md += searched(pages, mention_globs, exclude_globs, docs_url)
    trimmed = False
    for status in gap_statuses:
        gap = [r for r in rows if r["status"] == status]
        if gap:
            md += ["", f"## {status} ({len(gap)})", ""]
            for r in gap[:cap]:
                md.append(gap_line(r, code_url, docs_url))
                hits, names = hit_pages[(r["kind"], r["id"])]
                refs = [(p, n) for p in hits for n in mention_lines(docs / p, names)]
                if refs and len("\n".join(md)) > DETAILS_BUDGET:
                    if not trimmed:
                        md.append("- (mention lists for the rest are left out to keep the report short; see coverage.csv)")
                        trimmed = True
                elif refs:
                    md += details(
                        f"Mentioned in {len(refs)} place" + ("s" if len(refs) != 1 else ""),
                        refs,
                        docs_url,
                        "coverage.csv (pages)",
                    )
            if len(gap) > cap:
                md.append(f"- … {len(gap) - cap} more in coverage.csv")
    dep = [r for r in rows if r["deprecated_in_use"]]
    if dep:
        md += ["", f"## deprecated but still used in docs ({len(dep)})", ""]
        md += [
            f"- `{r['name']}` deprecated since {r['deprecated_since']}, replaced by {r.get('replaced_by') or '?'}: {r['deprecated_in_use']}"
            for r in dep
        ]
    nmp = [r for r in rows if r["status"] == "no_page_mentioned"]
    if nmp:
        md += ["", f"## no page of their own, covered elsewhere ({len(nmp)})", ""] + [
            f"- `{r['name']}`: {r['pages']}" for r in nmp
        ]
    nos = [o for o in orphans if o["reason"] == "no_source"]
    if nos:
        md += ["", f"## pages with no source ({len(nos)})", ""] + [f"- {o['page']}" for o in nos]
    (out / "coverage_summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return rows, orphans


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items", nargs="+")
    ap.add_argument("--docs", required=True)
    ap.add_argument("--out", default="docs-coverage")
    ap.add_argument("--page-glob", action="append", default=[], help="KIND=GLOB, e.g. command=commands/*.md")
    ap.add_argument("--ignore-glob", action="append", default=[], help="orphan pages whose source wasn't extracted")
    ap.add_argument("--mention-glob", action="append", default=[], help="pages searched for mentions, e.g. topics/*.md")
    ap.add_argument("--exclude-glob", action="append", default=[], help="pages never searched, e.g. generated references")
    a = ap.parse_args(argv)
    rows, orphans = run(read_items(a.items), a.docs, a.out, a.page_glob, a.ignore_glob, a.mention_glob, a.exclude_glob)
    c = Counter(r["status"] for r in rows)
    sys.stderr.write(f"{len(rows)} items: {dict(c)}; orphan pages: {len(orphans)}\nwrote {a.out}/\n")


if __name__ == "__main__":
    main()
