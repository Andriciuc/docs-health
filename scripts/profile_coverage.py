#!/usr/bin/env python3
"""Docs-vs-code coverage for any project, driven by a YAML profile.

Usage:
  python profile_coverage.py PROFILE --code CODE_DIR --docs DOCS_DIR [--out DIR]
  python profile_coverage.py PROFILE --print-sparse        # code paths the profile reads

PROFILE is a built-in name (a file in profiles/, e.g. "valkey") or a path to a
.yml/.yaml file. The profile says where the documentable items are in the code
(JSON/YAML fields or a regex), what each item needs in the docs (its own page, a
heading on that page, or a mention), and when to skip one. This script turns the
code into items, then runs docs_coverage.py's matcher on the docs.

Writes to --out (default ./docs-coverage):
  items.csv             every extracted item (common items format)
  coverage.csv, orphans.csv, coverage_summary.md   from docs_coverage.py
  unknown_names.csv     names in the docs that look like an item but aren't in the code
                        (only for items with docs_names; also listed in coverage_summary.md)
  plus the output of any checks the profile lists (e.g. valkey_nav)

Profile reference: docs/checks/write-a-profile.md. Example: profiles/valkey.yml.

Safety: globs must be relative and stay inside the code/docs folders; templates
only substitute {field} values (no expressions); checks come from a fixed list.
Stdlib + PyYAML.
"""

import argparse
import bisect
import fnmatch
import json
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
# profiles/ sits next to scripts/ in a checkout, and inside the package (docs_health/profiles) when installed.
PROFILES = next((d for d in (HERE.parent / "profiles", HERE / "profiles") if d.is_dir()), HERE.parent / "profiles")
sys.path[:0] = [str(HERE), str(HERE / "checks")]
import docs_coverage  # noqa: E402
import safeio  # noqa: E402

Profile = dict[str, Any]
Row = dict[str, Any]

FIELDS = [
    "kind",
    "id",
    "name",
    "aliases",
    "expected_page",
    "require_heading",
    "require_mention",
    "skip_reason",
    "source_path",
    "source_line",
    "group",
    "container",
    "since",
    "deprecated_since",
    "replaced_by",
]
SOURCES = ("json", "yaml", "regex")
REGEX_FLAGS = {"MULTILINE": re.M, "DOTALL": re.S, "IGNORECASE": re.I}
TEMPLATE = re.compile(r"\{(\w+)(?::(\w+))?\}")
# Template filters: {field:filter}. A fixed list; anything else is a profile error.
TEMPLATE_FILTERS: dict[str, Callable[[str], str]] = {"dash": lambda s: s.replace("_", "-")}


class ProfileError(ValueError):
    pass


# ---------- profile loading ----------


def resolve_profile(spec: str) -> Path:
    p = Path(spec)
    if p.suffix in (".yml", ".yaml") or "/" in spec or "\\" in spec:
        if not p.is_file():
            raise ProfileError(f"profile not found: {spec}")
        return p
    built_in = PROFILES / f"{spec}.yml"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", spec) or not built_in.is_file():
        names = sorted(x.stem for x in PROFILES.glob("*.yml"))
        raise ProfileError(f"unknown built-in profile {spec!r} (available: {', '.join(names) or 'none'})")
    return built_in


def safe_glob(g: object) -> str:
    if not isinstance(g, str) or not g or g.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", g) or ".." in Path(g).parts:
        raise ProfileError(f"glob must be relative and stay inside the folder: {g!r}")
    return g


def safe_root(root: object) -> str:
    """A docs root: "" or "." for the --docs folder itself, otherwise a relative path inside it."""
    if root in ("", "."):
        return ""
    try:
        return safe_glob(root)
    except ProfileError:
        raise ProfileError(f"docs root must be a relative folder inside --docs: {root!r}") from None


LINK_BASE = re.compile(r"^https://[A-Za-z0-9.-]+(/[A-Za-z0-9._~%/+-]*)?$")


def safe_link_base(base: str) -> str:
    """An https URL prefix for report links, or "" for none."""
    if not base:
        return ""
    if not LINK_BASE.match(base):
        raise ProfileError(f"link base must be an https URL without spaces, quotes or brackets: {base!r}")
    return base.rstrip("/")


def check_regex(pattern: object, where: str) -> None:
    if not isinstance(pattern, str):
        raise ProfileError(f"{where}: pattern must be a string")
    try:
        re.compile(pattern)
    except re.error as e:
        raise ProfileError(f"{where}: invalid regex {pattern!r}: {e}") from e


def load_profile(path: str | Path) -> Profile:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig")) or {}
    except (OSError, yaml.YAMLError) as e:
        raise ProfileError(f"cannot read profile {path}: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
        raise ProfileError("profile needs a non-empty 'items' list")
    for i, it in enumerate(data["items"]):
        where = f"items[{i}]"
        if not isinstance(it, dict):
            raise ProfileError(f"{where}: must be a mapping")
        if not isinstance(it.get("files"), list):
            raise ProfileError(f"{where}: files must be a list of globs")
        if it.get("source") not in SOURCES:
            raise ProfileError(f"{where}: source must be one of {SOURCES}")
        if not it.get("kind") or not re.fullmatch(r"[A-Za-z0-9_-]+", str(it["kind"])):
            raise ProfileError(f"{where}: kind must be a simple word")
        if not it.get("files"):
            raise ProfileError(f"{where}: files is required")
        for g in it["files"]:
            safe_glob(g)
        if it["source"] == "regex":
            if not it.get("pattern"):
                raise ProfileError(f"{where}: regex source needs 'pattern'")
            check_regex(it["pattern"], where)
            bad = [f for f in it.get("flags", []) if f not in REGEX_FLAGS]
            if bad:
                raise ProfileError(f"{where}: unknown regex flags {bad} (use {list(REGEX_FLAGS)})")
        also = it.get("also_in")
        if also:
            if not isinstance(also, dict) or not also.get("pattern"):
                raise ProfileError(f"{where}.also_in: needs 'files' and 'pattern'")
            check_regex(also["pattern"], f"{where}.also_in")
            for g in also.get("files", []):
                safe_glob(g)
        for j, rule in enumerate(it.get("skip_when") or []):
            if not isinstance(rule, dict):
                raise ProfileError(f"{where}.skip_when[{j}]: must be a mapping")
            if "matches" in rule:
                check_regex(rule["matches"], f"{where}.skip_when[{j}]")
        names = it.get("docs_names")
        if names is not None:
            if not isinstance(names, dict) or not names.get("pattern"):
                raise ProfileError(f"{where}.docs_names: needs 'pattern'")
            check_regex(names["pattern"], f"{where}.docs_names")
            if not isinstance(names.get("ignore", []), list):
                raise ProfileError(f"{where}.docs_names: ignore must be a list of names")
            for g in names.get("exclude", []) or []:
                safe_glob(g)
    docs = data.get("docs") or {}
    if "root" in docs:
        safe_root(docs["root"])
    for key in ("mention_globs", "exclude_globs", "ignore_globs"):
        for g in docs.get(key, []) or []:
            safe_glob(g)
    for g in (docs.get("page_globs") or {}).values():
        safe_glob(g)
    allowed = set(CHECKS)
    unknown = [c for c in data.get("checks", []) or [] if c not in allowed]
    if unknown:
        raise ProfileError(f"unknown checks {unknown} (available: {sorted(allowed)})")
    return data


# ---------- extraction ----------


def text_of(v: Any) -> str:
    if v is None or isinstance(v, (dict,)):
        return ""
    if isinstance(v, (list, tuple)):
        return ";".join(text_of(x) for x in v if not isinstance(x, (dict, list)))
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def render(template: Any, values: dict[str, Any]) -> str:
    if template is None:
        return ""

    def sub(m: re.Match[str]) -> str:
        text = text_of(values.get(m.group(1)))
        if m.group(2) is None:
            return text
        if m.group(2) not in TEMPLATE_FILTERS:
            raise ProfileError(f"unknown template filter {m.group(2)!r} in {template!r} (available: dash)")
        return TEMPLATE_FILTERS[m.group(2)](text)

    out = TEMPLATE.sub(sub, str(template))
    return " ".join(out.split())


def walk(obj: Any, dotted: Any) -> Any:
    for part in str(dotted).split("."):
        if not part:
            continue
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def skip_reason(rules: list[dict[str, Any]] | None, values: dict[Any, Any]) -> str:
    for r in rules or []:
        v = values.get(r.get("field"))
        if "contains" in r:
            hit = (r["contains"] in v) if isinstance(v, (list, tuple)) else (str(r["contains"]) in text_of(v))
            if hit:
                return render(r.get("reason"), values) or str(r["contains"])
        if "equals" in r and text_of(v) == str(r["equals"]):
            return render(r.get("reason"), values) or str(r["equals"])
        if "matches" in r:
            m = re.search(r["matches"], text_of(v))
            if m:
                return render(r.get("reason"), values) or m.group(0)
    return ""


def records(spec: dict[str, Any], code: Path) -> Iterator[tuple[dict[str, Any], str]]:
    """Yield (values, source_path) for one items entry."""
    files: list[Path] = []
    for g in spec["files"]:
        files += safeio.files(code, g)
    if not files:
        raise ProfileError(
            f"kind {spec['kind']}: no files match {spec['files']} under {code}; check --code and the profile's files"
        )
    seen: set[Path] = set()
    for f in files:
        if f in seen:
            continue
        seen.add(f)
        rel = f.relative_to(code).as_posix()
        base = {"stem": f.stem, "path": rel, "file": f.name}
        text = safeio.read_text(f)
        if spec["source"] == "regex":
            flags = 0
            for name in spec.get("flags", ["MULTILINE"]):
                flags |= REGEX_FLAGS[name]
            starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]
            for m in re.finditer(spec["pattern"], text, flags):
                vals = dict(base)
                at = m.start("name") if "name" in m.groupdict() else m.start(1 if m.groups() else 0)
                vals["line"] = str(bisect.bisect_right(starts, at))
                vals.update({k: (v or "") for k, v in m.groupdict().items()})
                vals.setdefault("name", m.group(1) if m.groups() else m.group(0))
                yield vals, rel
            continue
        try:
            data = json.loads(text) if spec["source"] == "json" else yaml.safe_load(text)
        except ValueError as e:
            sys.stderr.write(f"skip {rel}: {e}\n")
            continue
        if spec.get("each"):
            data = walk(data, spec["each"])
            rows = data if isinstance(data, list) else (list(data.values()) if isinstance(data, dict) else [])
        else:
            rows = data if isinstance(data, list) else [data]  # a top-level list is one item per entry
        for row in rows:
            vals = dict(base)
            item = row
            if spec.get("unwrap") == "single-key" and isinstance(row, dict) and len(row) == 1:
                ((key, item),) = row.items()
                vals["key"] = key
            if isinstance(item, dict):
                for k, v in item.items():
                    vals.setdefault(k, v)
            yield vals, rel


def extract(profile: Profile, code: str | Path) -> list[Row]:
    code = Path(code)
    items: list[Row] = []
    seen: set[tuple[str, str]] = set()
    for spec in profile["items"]:
        expect = spec.get("expect") or {"mention": True}
        heading = expect.get("heading") or {}
        also = spec.get("also_in")
        also_names: set[str] = set()
        if also:
            for g in also.get("files", []):
                for f in safeio.files(code, g):
                    t = safeio.read_text(f)
                    also_names.update(m.group(1) for m in re.finditer(also["pattern"], t, re.M))
        for vals, rel in records(spec, code):
            item_id = render(spec.get("id", "{name}"), vals)
            if not item_id or (spec["kind"], item_id) in seen:
                continue
            seen.add((spec["kind"], item_id))
            vals["id"] = item_id
            row = dict.fromkeys(FIELDS, "")
            row.update(
                kind=spec["kind"],
                id=item_id,
                name=render(spec.get("name", "{id}"), vals) or item_id,
                aliases=render(spec.get("aliases", ""), vals),
                source_path=rel,
                source_line=vals.get("line", ""),
                skip_reason=skip_reason(spec.get("skip_when"), vals),
            )
            for col, tmpl in (spec.get("fields") or {}).items():
                if re.fullmatch(r"[A-Za-z0-9_]+", str(col)):
                    row[col] = render(tmpl, vals)
            if expect.get("page"):
                row["expected_page"] = render(expect["page"], vals)
                if expect.get("mention"):
                    row["require_mention"] = "yes"
                when = heading.get("when_field")
                if heading.get("text") and (not when or vals.get(when) not in (None, "", [], {})):
                    row["require_heading"] = render(heading["text"], vals)
            if also:
                col = also.get("column", "also_in")
                aliases = [a for a in row["aliases"].split(";") if a]
                row[col] = "yes" if item_id in also_names else ("alias" if any(a in also_names for a in aliases) else "no")
            items.append(row)
    return items


def write_items(items: list[Row], path: Path) -> None:
    cols = list(FIELDS)
    for r in items:
        cols += [c for c in r if c not in cols]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = safeio.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(items)


# ---------- names in the docs that aren't in the code ----------

PLACEHOLDER_NEXT = "<{[*("


def is_placeholder(name: str, next_char: str, known: set[str]) -> bool:
    """`ext_set_<type>` or `ext_set_(a/b)`: the start of a known name, cut off by a placeholder."""
    cut = name.endswith(("_", ".", "-")) or (next_char != "" and next_char in PLACEHOLDER_NEXT)
    return cut and any(k.startswith(name) for k in known)


def unknown_names(profile: Profile, items: list[Row], docs: str | Path, globs: list[str], exclude: list[str]) -> list[Row]:
    """Find names in the docs that look like an item (docs_names.pattern) but match no item from the code.

    Returns rows: kind, name (as first spelled in the docs), refs (every page:line, "; "-separated), count. Known names are every
    item's id, name and aliases of any kind. A name is reported once, under the first kind whose pattern finds it.
    """
    specs = [
        (
            s["kind"],
            re.compile(s["docs_names"]["pattern"]),
            {str(x).lower() for x in s["docs_names"].get("ignore", [])},
            s["docs_names"].get("exclude") or [],
        )
        for s in profile["items"]
        if s.get("docs_names")
    ]
    if not specs:
        return []
    known: set[str] = set()
    for it in items:
        known |= {it["id"].lower(), it["name"].lower()} | {a.lower() for a in it["aliases"].split(";") if a}
    docs = Path(docs)
    found: dict[str, list[str]] = {}
    kind_of: dict[str, str] = {}
    spelled: dict[str, str] = {}
    seen_pages: set[str] = set()
    for g in globs:
        for f in safeio.files(docs, g):
            rel = f.relative_to(docs).as_posix()
            if rel in seen_pages or any(fnmatch.fnmatch(rel, x) for x in exclude):
                continue
            seen_pages.add(rel)
            for n, line in enumerate(safeio.read_text(f).splitlines(), 1):
                for kind, pat, ignore, skip_pages in specs:
                    if any(fnmatch.fnmatch(rel, x) for x in skip_pages):
                        continue
                    for m in pat.finditer(line):
                        group = 1 if m.groups() else 0
                        raw = m.group(group)
                        name = raw.lower()
                        if not name or name in known or name in ignore:
                            continue
                        if is_placeholder(name, line[m.end(group) : m.end(group) + 1], known):
                            continue
                        kind_of.setdefault(name, kind)
                        spelled.setdefault(name, raw)
                        if kind_of[name] == kind:
                            refs = found.setdefault(name, [])
                            if f"{rel}:{n}" not in refs:
                                refs.append(f"{rel}:{n}")
    return [
        {"kind": kind_of[name], "name": spelled[name], "refs": "; ".join(refs), "count": len(refs)}
        for name, refs in sorted(found.items(), key=lambda x: (kind_of[x[0]], x[0]))
    ]


def linked_refs(refs: str, docs_url: str) -> str:
    """'page:line; page:line' as Markdown links when docs_url is set."""
    if not docs_url:
        return refs
    out = []
    for ref in refs.split("; "):
        page, _, line = ref.rpartition(":")
        out.append(docs_coverage.md_link(ref, docs_coverage.url(docs_url, page, line)) if page and line.isdigit() else ref)
    return "; ".join(out)


INLINE_REFS = 5


def write_unknown(rows: list[Row], out: Path, docs_url: str = "") -> None:
    with open(out / "unknown_names.csv", "w", newline="", encoding="utf-8") as f:
        w = safeio.DictWriter(f, fieldnames=["kind", "name", "refs", "count"])
        w.writeheader()
        w.writerows(rows)
    if rows:
        lines = [
            f"\n## Names in the docs that aren't in the code ({len(rows)})\n",
            "Each looks like an item but matches none in the code: a typo, a renamed item, or one that was removed.\n",
        ]
        for r in rows:
            refs = r["refs"].split("; ")
            lines.append(f"- {r['kind']} `{r['name']}`: {linked_refs('; '.join(refs[:INLINE_REFS]), docs_url)}")
            if len(refs) > INLINE_REFS:
                rest = [(p, n) for p, _, n in (ref.rpartition(":") for ref in refs[INLINE_REFS:])]
                lines += docs_coverage.details(
                    f"{len(rest)} more place" + ("s" if len(rest) != 1 else ""), rest, docs_url, "unknown_names.csv"
                )
        with open(out / "coverage_summary.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


# ---------- checks (fixed list; profiles can only name these) ----------


def _valkey_nav(docs: Path, items_csv: Path, out: Path) -> None:
    import valkey_nav

    valkey_nav.main(docs, items_csv, out)


CHECKS: dict[str, Callable[[Path, Path, Path], None]] = {"valkey_nav": _valkey_nav}


def has_pages(docs: Path, globs: list[str], exclude: list[str]) -> bool:
    """True when at least one file under docs matches globs and none of exclude."""
    for g in globs:
        for f in safeio.files(docs, g):
            if not any(fnmatch.fnmatch(f.relative_to(docs).as_posix(), x) for x in exclude):
                return True
    return False


def docs_location(profile: Profile, docs: str | Path, docs_root: str | None, docs_url: str) -> tuple[Path, str]:
    """The docs folder and docs link base after the docs root (docs_root, or the profile's docs.root)."""
    d = profile.get("docs") or {}
    root = safe_root(d.get("root", "") if docs_root is None else docs_root)
    docs_url = safe_link_base(docs_url)
    if docs_url and root:
        docs_url = f"{docs_url}/{root.strip('/')}"
    return (Path(docs) / root if root else Path(docs)), docs_url


def run(
    profile_spec: str,
    code: str | Path,
    docs: str | Path,
    out: str | Path,
    docs_root: str | None = None,
    code_url: str = "",
    docs_url: str = "",
) -> tuple[Profile, list[Row], list[Row], list[Row]]:
    """docs_root, when given, replaces the profile's docs.root; docs globs are relative to docs/root.
    code_url and docs_url are https prefixes for links in the summary, at the top of each checkout."""
    profile = load_profile(resolve_profile(profile_spec))
    d = profile.get("docs") or {}
    docs, docs_url = docs_location(profile, docs, docs_root, docs_url)
    code_url = safe_link_base(code_url)
    mention_globs = d.get("mention_globs") or ["**/*.md"]
    if not has_pages(Path(docs), mention_globs, d.get("exclude_globs") or []):
        raise ProfileError(
            f"no docs pages match {mention_globs} under {docs}; check --docs, the docs root and the profile's mention_globs"
        )
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    items = extract(profile, code)
    write_items(items, out / "items.csv")
    page_globs = [f"{k}={v}" for k, v in (d.get("page_globs") or {}).items()]
    # also_in with counts_as_documented: an item the docs don't mention but the code-side
    # reference file does (e.g. valkey.conf) is documented_elsewhere, not a gap.
    elsewhere: dict[str, tuple[str, str]] = {}
    for spec in profile["items"]:
        also = spec.get("also_in") or {}
        if also.get("counts_as_documented"):
            elsewhere[spec["kind"]] = (also.get("column", "also_in"), ", ".join(also.get("files", [])))

    def adjust(r: Row) -> Row:
        rule = elsewhere.get(r["kind"])
        if rule and r["status"] == "not_mentioned" and r.get(rule[0]) in ("yes", "alias"):
            r["status"], r["detail"] = "documented_elsewhere", f"in {rule[1]}"
        return r

    rows, orphans = docs_coverage.run(
        docs_coverage.read_items([out / "items.csv"]),
        docs,
        out,
        page_globs,
        d.get("ignore_globs") or [],
        mention_globs,
        d.get("exclude_globs") or [],
        adjust=adjust,
        code_url=code_url,
        docs_url=docs_url,
    )
    unknown = unknown_names(profile, items, docs, mention_globs, d.get("exclude_globs") or [])
    write_unknown(unknown, out, docs_url)
    for name in profile.get("checks") or []:
        CHECKS[name](Path(docs), out / "items.csv", out)
    return profile, items, rows, orphans


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile")
    ap.add_argument("--code")
    ap.add_argument("--docs")
    ap.add_argument(
        "--code-url", default="", help="https prefix of the code checkout for links, e.g. https://github.com/o/r/blob/SHA"
    )
    ap.add_argument(
        "--docs-url", default="", help="https prefix of the docs checkout for links, e.g. https://github.com/o/r/blob/main"
    )
    ap.add_argument("--docs-root", help="folder under --docs that docs globs start from; replaces the profile's docs.root")
    ap.add_argument("--out", default="docs-coverage")
    ap.add_argument("--print-sparse", action="store_true", help="print the code paths to check out, one per line")
    a = ap.parse_args(argv)
    try:
        if a.print_sparse:
            prof = load_profile(resolve_profile(a.profile))
            paths = (prof.get("code") or {}).get("sparse") or []
            for p in paths:
                safe_glob(p)
                print(p)
            sys.exit(0)
        if not (a.code and a.docs):
            ap.error("--code and --docs are required")
        prof, items, rows, orphans = run(a.profile, a.code, a.docs, a.out, a.docs_root, a.code_url, a.docs_url)
    except ProfileError as e:
        sys.exit(f"profile error: {e}")
    from collections import Counter

    sys.stderr.write(
        f"profile {prof.get('name', a.profile)}: {len(items)} items "
        f"{dict(Counter(r['status'] for r in rows))}; orphan pages: {len(orphans)}; "
        f"unknown names: {count_rows(Path(a.out) / 'unknown_names.csv')}; wrote {a.out}/\n"
    )


def count_rows(path: Path) -> int:
    with open(path, encoding="utf-8") as f:
        return max(sum(1 for _ in f) - 1, 0)


if __name__ == "__main__":
    main()
