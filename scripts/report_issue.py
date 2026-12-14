"""Decide whether a report run opens, updates or skips its GitHub issue.

Each report issue carries a hidden marker line:
    <!-- docs-health key=<pair hash> findings=<findings hash> -->

usage:
  python report_issue.py --key "coverage valkey-io/valkey-doc@main valkey-io/valkey@latest-tag valkey" \
      --body report.md --issues issues.json --out-dir out/

issues.json is the REST list of the repo's issues (open and closed).
Prints `action=create`, `action=update` with `number=N`, or `action=skip` with `number=N`,
in GITHUB_OUTPUT format, and writes the files the workflow posts:
  create: out/body.md (report plus marker)
  update: out/body.md (this run's report, the marker, then everything that followed the old marker)
          and out/comment.md (the report it replaces)

The report sits above the marker and is replaced on update; notes a person adds below the
marker stay in the body, and a box ticked in the old report stays ticked when the new one has the same item
(same hidden dh: id, or the same text when there is no id).
"""

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

Issue = dict[str, Any]

SUPERSEDED = "Findings changed: the issue body now holds the latest report. This is the report it replaced."
MARKER = re.compile(r"<!-- docs-health key=([0-9a-f]{16}) findings=([0-9a-f]{16}) -->")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


LINK_TARGET = re.compile(r"\]\(https?://[^)\s]*\)")


def findings_hash(report: str) -> str:
    """Hash of the report without its first line (run link and resolved refs) and without link
    targets, so a new commit or a moved line doesn't count as a change in findings."""
    body = report.split("\n", 1)[1] if "\n" in report else ""
    return digest(LINK_TARGET.sub("]", body))


TICKED = re.compile(r"^(\s*)- \[[xX]\] (.*)$")
UNTICKED = re.compile(r"^(\s*)- \[ \] (.*)$")
ITEM_ID = re.compile(r"<!-- dh:([0-9a-f]{12}) -->\s*$")


def carry_ticks(old_report: str, new_report: str) -> str:
    """Tick each "- [ ]" line of new_report that was ticked in old_report: matched by its hidden
    dh: id when it has one, otherwise by its whole text."""
    ticked = [m.group(2) for m in map(TICKED.match, old_report.splitlines()) if m]
    ticked_ids = {i.group(1) for i in map(ITEM_ID.search, ticked) if i}
    ticked_texts = set(ticked)
    lines = []
    for line in new_report.split("\n"):
        m = UNTICKED.match(line)
        item_id = ITEM_ID.search(m.group(2)) if m else None
        keep = m and (item_id.group(1) in ticked_ids if item_id else m.group(2) in ticked_texts)
        lines.append(f"{m.group(1)}- [x] {m.group(2)}" if m and keep else line)
    return "\n".join(lines)


def marker(key_hash: str, findings: str) -> str:
    return f"<!-- docs-health key={key_hash} findings={findings} -->"


def matching(issues: list[Issue], key_hash: str) -> list[tuple[Issue, str]]:
    """Issues (not PRs) whose marker has this key, newest first."""
    found = []
    for issue in issues:
        if "pull_request" in issue:
            continue
        m = MARKER.search(issue.get("body") or "")
        if m and m.group(1) == key_hash:
            found.append((issue, m.group(2)))
    return sorted(found, key=lambda pair: pair[0]["number"], reverse=True)


def decide(issues: list[Issue], key_hash: str, findings: str) -> tuple[str, Issue | None]:
    """Return (action, issue or None)."""
    found = matching(issues, key_hash)
    open_issues = [(i, f) for i, f in found if i.get("state") == "open"]
    if open_issues:
        issue, old = open_issues[0]
        return ("skip" if old == findings else "update"), issue
    if found and found[0][1] == findings:
        return "skip", found[0][0]
    return "create", None


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True, help="identifies the pair across runs")
    ap.add_argument("--body", required=True, help="report Markdown for this run")
    ap.add_argument("--issues", required=True, help="JSON list of the repo's issues")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args(argv)

    report = Path(a.body).read_text(encoding="utf-8")
    issues = json.loads(Path(a.issues).read_text(encoding="utf-8"))
    key_hash, findings = digest(a.key), findings_hash(report)
    action, issue = decide(issues, key_hash, findings)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    new_marker = marker(key_hash, findings)
    if action == "create":
        (out / "body.md").write_text(f"{report.rstrip()}\n\n{new_marker}\n", encoding="utf-8")
    elif action == "update" and issue is not None:
        old = issue["body"] or ""
        m = MARKER.search(old)
        if m is None:
            raise SystemExit(f"issue #{issue['number']}: docs-health marker not found in the body")
        previous, notes = old[: m.start()].rstrip(), old[m.end() :].strip("\n")
        (out / "comment.md").write_text(f"{SUPERSEDED}\n\n{previous}\n", encoding="utf-8")
        body = f"{carry_ticks(previous, report).rstrip()}\n\n{new_marker}\n" + (f"{notes}\n" if notes else "")
        (out / "body.md").write_text(body, encoding="utf-8")

    print(f"action={action}")
    if issue:
        print(f"number={issue['number']}")


if __name__ == "__main__":
    main()
