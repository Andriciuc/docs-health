"""Tests for scripts/report_issue.py. Run: python -m unittest discover -s tests"""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import report_issue as ri

KEY = "coverage a/docs@main a/code@latest-tag p"
REPORT = "Docs: a/docs@main · Code: a/code@9.2.0 · [Run](https://x/runs/1)\n\n| kind | count |\n|---|---|\n| command | 3 |\n"
CHANGED = REPORT.replace("| 3 |", "| 4 |")


def issue(number, state, report=REPORT, key=KEY, extra=""):
    body = f"{report}\n\n{ri.marker(ri.digest(key), ri.findings_hash(report))}\n{extra}"
    return {"number": number, "state": state, "body": body}


def run(report, issues):
    d = Path(tempfile.mkdtemp())
    (d / "report.md").write_text(report, encoding="utf-8")
    (d / "issues.json").write_text(json.dumps(issues), encoding="utf-8")
    out = StringIO()
    with redirect_stdout(out):
        ri.main(["--key", KEY, "--body", str(d / "report.md"), "--issues", str(d / "issues.json"), "--out-dir", str(d / "out")])
    result = dict(line.split("=", 1) for line in out.getvalue().split())
    return result, d / "out"


class ReportIssueTest(unittest.TestCase):
    def test_first_run_creates_with_marker(self):
        result, out = run(REPORT, [])
        self.assertEqual(result, {"action": "create"})
        self.assertIn(ri.marker(ri.digest(KEY), ri.findings_hash(REPORT)), (out / "body.md").read_text(encoding="utf-8"))

    def test_same_findings_in_open_issue_skip(self):
        result, _ = run(REPORT.replace("runs/1", "runs/2"), [issue(5, "open")])
        self.assertEqual(result, {"action": "skip", "number": "5"})

    def test_changed_findings_update_open_issue_and_keep_human_edits(self):
        result, out = run(CHANGED, [issue(5, "open", extra="- [x] triaged by a person")])
        self.assertEqual(result, {"action": "update", "number": "5"})
        body = (out / "body.md").read_text(encoding="utf-8")
        self.assertTrue(body.startswith(CHANGED.rstrip()))
        self.assertTrue(body.rstrip().endswith("- [x] triaged by a person"))
        self.assertIn(ri.findings_hash(CHANGED), body)
        comment = (out / "comment.md").read_text(encoding="utf-8")
        self.assertTrue(comment.startswith(ri.SUPERSEDED))
        self.assertIn(REPORT.rstrip(), comment)
        self.assertNotIn("docs-health key=", comment)

    def test_same_findings_as_closed_issue_skip(self):
        result, _ = run(REPORT, [issue(13, "closed")])
        self.assertEqual(result, {"action": "skip", "number": "13"})

    def test_new_findings_after_closed_issue_create(self):
        result, _ = run(CHANGED, [issue(13, "closed")])
        self.assertEqual(result, {"action": "create"})

    def test_other_pairs_prs_and_unmarked_issues_ignored(self):
        others = [
            issue(1, "open", key="another pair"),
            {"number": 2, "state": "open", "body": "no marker"},
            {**issue(3, "open"), "pull_request": {}},
        ]
        result, _ = run(REPORT, others)
        self.assertEqual(result, {"action": "create"})

    def test_newest_issue_wins(self):
        result, _ = run(CHANGED, [issue(13, "closed", report=CHANGED), issue(20, "closed")])
        self.assertEqual(result, {"action": "create"})


if __name__ == "__main__":
    unittest.main()


class TickedBoxTest(unittest.TestCase):
    def test_ticks_survive_an_update(self):
        old = REPORT + "\n- [x] port abc123\n- [ ] port def456\n"
        new = CHANGED + "\n- [ ] port abc123\n- [ ] port def456\n- [ ] port 789abc\n"
        result, out = run(new, [issue(3, "open", report=old)])
        self.assertEqual(result["action"], "update")
        body = (out / "body.md").read_text(encoding="utf-8")
        self.assertIn("- [x] port abc123\n- [ ] port def456\n- [ ] port 789abc", body)

    def test_ticks_follow_the_id_when_the_text_changes(self):
        old = REPORT + "\n- [x] page a.md: under Use <!-- dh:0123456789ab -->\n"
        new = (
            CHANGED
            + "\n- [ ] page a.md: under Use > Query <!-- dh:0123456789ab -->\n- [ ] page a.md: under Use <!-- dh:ffffffffffff -->\n"
        )
        _, out = run(new, [issue(3, "open", report=old)])
        body = (out / "body.md").read_text(encoding="utf-8")
        self.assertIn("- [x] page a.md: under Use > Query <!-- dh:0123456789ab -->", body)
        self.assertIn("- [ ] page a.md: under Use <!-- dh:ffffffffffff -->", body)


class LinkTargetTest(unittest.TestCase):
    def test_links_do_not_change_findings(self):
        a = "run 1\n- `X` · code: [a.go](https://github.com/o/r/blob/aaa/a.go#L10)\n"
        b = "run 2\n- `X` · code: [a.go](https://github.com/o/r/blob/bbb/a.go#L12)\n"
        c = "run 3\n- `Y` · code: [a.go](https://github.com/o/r/blob/bbb/a.go#L12)\n"
        self.assertEqual(ri.findings_hash(a), ri.findings_hash(b))
        self.assertNotEqual(ri.findings_hash(b), ri.findings_hash(c))
