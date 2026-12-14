"""Tests for scripts/compare.py on two local trees that share git history.
Run: python -m unittest discover -s tests"""

import csv
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
import tmp_root  # noqa: F401 - temp dirs go under one folder that is removed at exit
import compare
import fixture_repo


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class CompareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = fixture_repo.make_a()
        b = fixture_repo.make_b(a)
        cls.out = Path(tempfile.mkdtemp())
        with redirect_stdout(StringIO()):
            compare.main([str(a), str(b), "--out", str(cls.out), "--work", tempfile.mkdtemp()])

    def test_page_status(self):
        status = {(r["path_a"] or r["path_b"]): r["status"] for r in rows(self.out / "pages_compare.csv")}
        self.assertEqual(
            status,
            {
                "guide/install.md": "changed",
                "index.md": "same",
                "snippets/note.md": "same",
                "orphan.md": "only_a",
                "new.md": "only_b",
            },
        )

    def test_nav(self):
        nav = {(r["status"], r["path"]) for r in rows(self.out / "nav_compare.csv")}
        self.assertEqual(nav, {("only_a", "guide/missing.md"), ("only_b", "new.md")})

    def test_issues_track_fixes(self):
        issues = {(r["issue"], r["where"], r["status"]) for r in rows(self.out / "issues_compare.csv")}
        self.assertIn(("broken_link", "index.md", "both"), issues)
        self.assertIn(("orphan", "orphan.md", "fixed_in_b"), issues)
        self.assertIn(("nav_missing_file", "mkdocs.yml", "fixed_in_b"), issues)

    def test_metrics(self):
        m = {r["metric"]: r for r in rows(self.out / "metrics_compare.csv")}
        self.assertEqual((m["orphans"]["a"], m["orphans"]["b"], m["orphans"]["delta"]), ("1", "0", "-1"))

    def test_commits_only_on_one_side(self):
        commits = rows(self.out / "commits_compare.csv")
        self.assertEqual([(c["side"], c["subject"]) for c in commits], [("only_b", "change")])

    def test_report_written(self):
        self.assertIn("new.md", (self.out / "compare.md").read_text(encoding="utf-8"))
        self.assertTrue((self.out / "a" / "pages.csv").exists() and (self.out / "b" / "pages.csv").exists())

    def test_unsafe_ref_refused(self):
        with self.assertRaises(SystemExit):
            compare.parse("owner/repo@-x")


class RenameSameTitleTest(unittest.TestCase):
    def test_same_title_picks_closest_text(self):
        base = Path(tempfile.mkdtemp())
        body = "Install the package, then start the service and check the logs for errors.\n" * 5
        fixture_repo.write(base / "a", {"docs/old/setup.md": "# Setup\n\n" + body})
        fixture_repo.write(
            base / "b", {"docs/a/setup.md": "# Setup\n\nSomething else entirely.\n", "docs/z/setup.md": "# Setup\n\n" + body}
        )
        out = base / "out"
        with redirect_stdout(StringIO()):
            compare.main(
                [str(base / "a"), str(base / "b"), "--out", str(out), "--work", str(base / "work"), "--", "--docs-dir", "docs"]
            )
        renamed = [(r["path_a"], r["path_b"]) for r in rows(out / "pages_compare.csv") if r["status"] == "renamed"]
        self.assertEqual(renamed, [("old/setup.md", "z/setup.md")])


class CherryPickTest(unittest.TestCase):
    """The same pull request or the same diff on both sides, and a revert pair, are not reported as one-sided changes."""

    @classmethod
    def setUpClass(cls):
        a = fixture_repo.make_a()
        b = a.parent / "b"
        fixture_repo.git(a.parent, "clone", "-q", str(a), str(b))
        cls.sha = {}

        def commit(repo, files, subject):
            fixture_repo.write(repo, files)
            fixture_repo.git(repo, "add", "-A")
            fixture_repo.git(repo, "commit", "-qm", subject)
            r = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
            )
            cls.sha[(repo.name, subject)] = r.stdout.strip()

        commit(b, {"docs/fix.md": "# Fix\n\nFixed.\n"}, "Fix typo (#5)")
        commit(a, {"docs/fix.md": "# Fix\n\nFixed here.\n"}, "Fix typo (#5)")
        commit(a, {"docs/pin.md": "# Pin\n\nVersion 1.\n"}, "Pin version (#9)")
        commit(b, {"docs/index.md": "# Home\n\nRewritten.\n"}, "Rewrite home")
        commit(a, {"docs/index.md": "# Home\n\nRewritten.\n"}, "Backport home rewrite")
        commit(b, {"docs/extra.md": "# Extra\n"}, "Add page (#7)")
        (b / "docs/extra.md").unlink()
        commit(b, {}, 'Revert "Add page (#7)" (#8)')
        fixture_repo.git(b, "fetch", "-q", str(a))
        cls.out = Path(tempfile.mkdtemp())
        with redirect_stdout(StringIO()):
            compare.main([str(a), str(b), "--out", str(cls.out), "--work", tempfile.mkdtemp()])

    def test_notes(self):
        notes = {(r["side"], r["subject"]): r["note"] for r in rows(self.out / "commits_compare.csv")}
        s = self.sha
        revert = s[("b", 'Revert "Add page (#7)" (#8)')]
        self.assertEqual(
            notes,
            {
                ("only_a", "Fix typo (#5)"): f"also in B as {s[('b', 'Fix typo (#5)')]}",
                ("only_a", "Pin version (#9)"): "",
                ("only_a", "Backport home rewrite"): f"also in B as {s[('b', 'Rewrite home')]}",
                ("only_b", "Rewrite home"): f"also in A as {s[('a', 'Backport home rewrite')]}",
                ("only_b", "Fix typo (#5)"): f"also in A as {s[('a', 'Fix typo (#5)')]}",
                ("only_b", "Add page (#7)"): f"reverted in B by {revert}",
                ("only_b", 'Revert "Add page (#7)" (#8)'): f"reverts {s[('b', 'Add page (#7)')]}",
            },
        )

    def test_only_unmatched_are_port_candidates(self):
        md = (self.out / "compare.md").read_text(encoding="utf-8")
        candidates = md.split("## Docs commits only in A (candidates to port to B) (1)")[1].split("##")[0]
        self.assertIn("Pin version (#9)", candidates)
        self.assertNotIn("Fix typo", candidates)


class PrNumbersTest(unittest.TestCase):
    def test_trailing_numbers_only(self):
        self.assertEqual(compare.pr_numbers("Fix x (#12) (#15)"), {"12", "15"})
        self.assertEqual(compare.pr_numbers('Revert "Fix x (#12)" (#15)'), {"15"})
        self.assertEqual(compare.pr_numbers("Fix #12 in text"), set())


if __name__ == "__main__":
    unittest.main()
