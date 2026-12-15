"""Tests for scripts/compare_issue.py on CSVs shaped like a PMM release-vs-main run.
Run: python -m unittest discover -s tests"""

import csv
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
import tmp_root  # noqa: F401 - temp dirs go under one folder that is removed at exit
import compare_issue
import report_issue

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "compare_issue"
A, B = "percona/pmm@pmm-3.11.0", "percona/pmm@main"


def build(cmp=FIXTURE, run_url="https://example.com/run/1"):
    return compare_issue.build(cmp, A, B, run_url)


def section(text, heading):
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


class CompareIssueTest(unittest.TestCase):
    def setUp(self):
        self.text = build()

    def test_steps_in_order(self):
        headings = [ln for ln in self.text.splitlines() if ln.startswith("## ")]
        self.assertEqual(
            headings,
            [
                "## 1. Bring over changes that B doesn't have (2)",
                "## 2. Check new, renamed and moved pages (2)",
                "## 3. Check that the release notes cover B's changes (2)",
                "## For information (no action needed)",
            ],
        )

    def test_each_step_explains_itself(self):
        self.assertIn("Every item is a candidate", self.text.split("## 1.", 1)[0])
        step = section(self.text, "## 1. ")
        visible, folded = step.split("<details><summary>What this means and why it matters</summary>", 1)
        for part in ("**What to do:**", "**When to skip:**"):
            self.assertIn(part, visible)
        for part in ("**What it means:**", "**Why it matters:**"):
            self.assertIn(part, folded.split("</details>", 1)[0])

    def test_cherry_picks_and_reverts_are_not_steps(self):
        steps = self.text.split("## For information", 1)[0]
        self.assertNotIn("Redis logo", steps)
        self.assertNotIn("#6350", steps)
        self.assertIn("Redis logo", section(self.text, "## For information"))

    def test_links_go_to_the_compared_repo(self):
        self.assertIn("[35b506460](https://github.com/percona/pmm/commit/35b506460)", self.text)
        self.assertIn("([#6432](https://github.com/percona/pmm/pull/6432))", self.text)

    def test_untrusted_text_is_literal(self):
        line = next(ln for ln in self.text.splitlines() if "d939c2331" in ln)
        self.assertIn(r"\<version\>", line)
        self.assertIn(r"\@someone", line)

    def test_new_page_shows_its_nav_place_once(self):
        new = [ln for ln in self.text.splitlines() if "QAN-realtime-analytics-mysql.md" in ln]
        self.assertEqual(len(new), 1)
        self.assertIn("added to the navigation under Use", new[0])

    def test_plain_metric_labels(self):
        info = section(self.text, "## For information")
        self.assertIn("| Paragraphs repeated on more than one page | 43 | 47 | 4 |", info)
        self.assertNotIn("orphans", info.lower().replace("not in the navigation", ""))

    def test_run_url_only_on_first_line(self):
        rest = self.text.split("\n", 1)[1]
        self.assertNotIn("example.com/run", rest)
        self.assertEqual(
            report_issue.findings_hash(self.text), report_issue.findings_hash(build(run_url="https://example.com/run/2"))
        )

    def test_same_input_same_output(self):
        self.assertEqual(self.text, build())

    def test_nothing_to_do(self):
        tmp = Path(tempfile.mkdtemp())
        for f in FIXTURE.glob("*.csv"):
            with open(f, encoding="utf-8", newline="") as src:
                header = next(csv.reader(src))
            with open(tmp / f.name, "w", encoding="utf-8", newline="") as dst:
                csv.writer(dst).writerow(header)
        text = build(tmp)
        self.assertIn("**Nothing to do.**", text)
        self.assertNotIn("## 1.", text)

    def test_missing_csv_names_the_file(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(FIXTURE, tmp, dirs_exist_ok=True)
        (tmp / "nav_compare.csv").unlink()
        with self.assertRaises(SystemExit) as e:
            build(tmp)
        self.assertIn("nav_compare.csv", str(e.exception))

    def test_no_release_notes_step_without_release_notes(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(FIXTURE, tmp, dirs_exist_ok=True)
        with open(tmp / "pages_compare.csv", encoding="utf-8", newline="") as f:
            pages = list(csv.DictReader(f))
        for r in pages:
            r["type_a"] = r["type_b"] = ""
        with open(tmp / "pages_compare.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(pages[0]))
            w.writeheader()
            w.writerows(pages)
        text = build(tmp)
        self.assertIn("## 3. Review B's changes (2)", text)
        self.assertNotIn("release notes", text.split("## For information")[0])

    def test_each_checkbox_has_a_stable_id(self):
        boxes = [ln for ln in self.text.splitlines() if ln.startswith("- [ ]")]
        self.assertTrue(boxes)
        self.assertTrue(all(re.search(r" <!-- dh:[0-9a-f]{12} -->$", ln) for ln in boxes))
        ids = [ln.rsplit("dh:", 1)[1] for ln in boxes]
        self.assertEqual(len(ids), len(set(ids)))

    def test_cut_at_a_line_boundary(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(FIXTURE, tmp, dirs_exist_ok=True)
        with open(tmp / "commits_compare.csv", "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            for i in range(3000):
                w.writerow(["only_b", f"{i:09x}", "2026-12-01", "x", "Long subject " * 20 + f"(#{i})", ""])
        old = compare_issue.MAX_ITEMS
        compare_issue.MAX_ITEMS = 5000
        try:
            text = build(tmp)
        finally:
            compare_issue.MAX_ITEMS = old
        self.assertLessEqual(len(text), compare_issue.MAX_CHARS)
        self.assertTrue(text.endswith("See the full report in the run.\n"))


if __name__ == "__main__":
    unittest.main()
