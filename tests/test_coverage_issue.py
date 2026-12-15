"""Tests for scripts/coverage_issue.py on the pmm and valkey coverage fixtures.
Run: python -m unittest discover -s tests"""

import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
import tmp_root  # noqa: F401 - temp dirs go under one folder that is removed at exit
import coverage_issue
import profile_coverage as pc
import report_issue

PMM = {"code_url": "https://github.com/percona/pmm/blob/abc", "docs_url": "https://github.com/percona/pmm/blob/main"}
VALKEY = {
    "code_url": "https://github.com/valkey-io/valkey/blob/abc",
    "docs_url": "https://github.com/valkey-io/valkey-doc/blob/main",
}
ENV_PAGE = "install-pmm/install-pmm-server/deployment-options/docker/env_var.md"


def coverage(profile, code, docs, urls):
    out = Path(tempfile.mkdtemp())
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        pc.run(profile, code, docs, out, **urls)
    return out


def build(cov, profile, docs, urls, run_url="https://example.com/run/1"):
    return coverage_issue.build(cov, profile, docs, None, "docs@main", "code@v1", run_url=run_url, **urls)


def steps(text):
    return [ln for ln in text.splitlines() if ln.startswith("## ")]


class PmmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cov = coverage("pmm", FIX / "pmm", FIX / "pmm", PMM)
        cls.text = build(cls.cov, "pmm", FIX / "pmm", PMM)

    def test_steps(self):
        self.assertEqual(
            steps(self.text),
            [
                "## 1. Add missing items to their reference pages (4)",
                "## 2. Check names the docs use that the code doesn't have (1)",
                "## For information (no action needed)",
            ],
        )

    def test_grouped_by_reference_page(self):
        step = self.text.split("## 1.", 1)[1].split("## 2.", 1)[0]
        visible, folded = step.split("<details><summary>What this means and why it matters</summary>", 1)
        for part in ("**What to do:**", "**When to skip:**"):
            self.assertIn(part, visible)
        for part in ("**What it means:**", "**Why it matters:**"):
            self.assertIn(part, folded.split("</details>", 1)[0])
        self.assertIn(
            f"[{ENV_PAGE}](https://github.com/percona/pmm/blob/main/documentation/docs/{ENV_PAGE}) doesn't mention these 3 items:",
            step,
        )
        self.assertLess(step.index(ENV_PAGE), step.index("PMM_ENABLE_OM"))
        self.assertLess(step.index("PMM_ENABLE_OM"), step.index("use/commands/pmm-agent.md"))

    def test_existing_mentions_link_to_the_line(self):
        line = next(ln for ln in self.text.splitlines() if "`PMM_CLICKHOUSE_ADDR`" in ln)
        self.assertIn(
            "appears on [install.md](https://github.com/percona/pmm/blob/main/documentation/docs/install.md?plain=1#L3) (line 3)",
            line,
        )
        self.assertIn("[found in the code](https://github.com/percona/pmm/blob/abc/managed/utils/envvars/parser.go#L8)", line)

    def test_every_box_has_a_unique_id(self):
        boxes = [ln for ln in self.text.splitlines() if ln.startswith("- [ ]")]
        self.assertEqual(len(boxes), 5)
        ids = [re.search(r"<!-- dh:([0-9a-f]{12}) -->$", ln).group(1) for ln in boxes]
        self.assertEqual(len(set(ids)), len(ids))

    def test_intro_for_a_new_writer(self):
        intro = self.text.split("## 1.", 1)[0]
        self.assertIn("cover the items in the code in `code@v1`: `agent-env`, `server-env`. The profile (`pmm`)", intro)
        self.assertIn("Every item is a candidate", intro)
        self.assertLess(len(intro.split()), 110)

    def test_profile_link(self):
        text = coverage_issue.build(
            self.cov, "pmm", FIX / "pmm", None, "d", "c", profile_url="https://github.com/o/r/blob/x/profiles/pmm.yml", **PMM
        )
        self.assertIn("The [profile](https://github.com/o/r/blob/x/profiles/pmm.yml) says", text)

    def test_counts_table(self):
        self.assertIn("| `server-env` | 6 | 1 | 3 | 2 |", self.text)

    def test_run_url_only_on_first_line(self):
        self.assertNotIn("example.com/run", self.text.split("\n", 1)[1])
        other = build(self.cov, "pmm", FIX / "pmm", PMM, run_url="https://example.com/run/2")
        self.assertEqual(report_issue.findings_hash(self.text), report_issue.findings_hash(other))

    def test_same_input_same_output(self):
        self.assertEqual(self.text, build(self.cov, "pmm", FIX / "pmm", PMM))

    def test_missing_csv_names_the_file(self):
        empty = Path(tempfile.mkdtemp())
        with self.assertRaises(SystemExit) as e:
            build(empty, "pmm", FIX / "pmm", PMM)
        self.assertIn("coverage.csv", str(e.exception))


class ValkeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cov = coverage("valkey", FIX / "valkey", FIX / "docs", VALKEY)
        cls.text = build(cov, "valkey", FIX / "docs", VALKEY)

    def test_steps(self):
        self.assertEqual(
            steps(self.text)[:5],
            [
                "## 1. Create missing pages (1)",
                "## 2. Add missing headings (1)",
                "## 3. Document items no page mentions (1)",
                "## 4. Replace deprecated names (1)",
                "## 5. Check pages with no matching item in the code (1)",
            ],
        )

    def test_replacement_shown_as_code(self):
        self.assertIn("replaced by `NEWPRIMARY`:", self.text)

    def test_menu_coverage_in_information(self):
        info = self.text.split("## For information", 1)[1]
        self.assertIn("<details><summary>Menu coverage</summary>", info)


class CappedTest(unittest.TestCase):
    def test_keeps_headings_and_points_to_the_csv(self):
        lines = ["**page**", "", *[f"- [ ] item {i}" for i in range(5)], ""]
        self.assertEqual(
            coverage_issue.capped(lines, 2),
            ["**page**", "", "- [ ] item 0", "- [ ] item 1", "", "- …and 3 more in `coverage.csv`", ""],
        )


class NothingToDoTest(unittest.TestCase):
    def test_nothing_to_do(self):
        cov = Path(tempfile.mkdtemp())
        (cov / "coverage.csv").write_text("kind,id,name,status,detail,mentions,pages\nenv,A,A,documented,,0,\n", encoding="utf-8")
        (cov / "orphans.csv").write_text("kind,page,reason\n", encoding="utf-8")
        text = build(cov, "pmm", FIX / "pmm", PMM)
        self.assertIn("**Nothing to do.**", text)
        self.assertNotIn("## 1.", text)


if __name__ == "__main__":
    unittest.main()
