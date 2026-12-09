"""Tests for the profile engine (scripts/profile_coverage.py). Run: python -m unittest discover -s tests"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures" / "generic"
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "checks")]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tmp_root  # noqa: F401 - temp dirs go under one folder that is removed at exit
import profile_coverage as pc


def write_profile(text):
    p = Path(tempfile.mkdtemp()) / "p.yml"
    p.write_text(text, encoding="utf-8")
    return p


class GenericProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp())
        _, cls.items, rows, cls.orphans = pc.run(str(FIX / "profile.yml"), FIX / "code", FIX / "docs", cls.out)
        cls.r = {(r["kind"], r["id"]): r for r in rows}

    def test_yaml_list_source(self):
        self.assertEqual(self.r[("setting", "cache.size")]["status"], "mentioned")
        self.assertEqual(self.r[("setting", "cache.ttl")]["status"], "skipped")
        self.assertEqual(self.r[("setting", "cache.ttl")]["skip_reason"], "internal")

    def test_deprecated_still_taught(self):
        row = self.r[("setting", "cache.mode")]
        self.assertEqual(row["deprecated_in_use"], "guides/config.md")  # replacement cache.policy not mentioned

    def test_regex_source_and_also_in(self):
        self.assertEqual(self.r[("flag", "--verbose")]["status"], "mentioned")
        self.assertEqual(self.r[("flag", "--dry-run")]["status"], "not_mentioned")
        self.assertEqual(self.r[("flag", "--dry-run")]["in_usage"], "yes")
        self.assertEqual(self.r[("flag", "--legacy")]["in_usage"], "no")

    def test_json_list_pages_and_headings(self):
        self.assertEqual(self.r[("endpoint", "list-users")]["status"], "documented")
        self.assertEqual(self.r[("endpoint", "list-users")]["name"], "GET list-users")
        self.assertEqual(self.r[("endpoint", "delete-user")]["status"], "undocumented")

    def test_orphans(self):
        self.assertEqual([o["page"] for o in self.orphans], ["reference/removed-endpoint.md"])

    def test_outputs(self):
        for f in ("items.csv", "coverage.csv", "orphans.csv", "coverage_summary.md"):
            self.assertTrue((self.out / f).exists(), f)


class HeadingTemplateTest(unittest.TestCase):
    """heading.text is a template, so one reference page can hold a heading per item."""

    def test_heading_per_item_on_shared_page(self):
        base = Path(tempfile.mkdtemp())
        (base / "code").mkdir()
        (base / "code" / "api.sql").write_text(
            "CREATE FUNCTION ext_add(x int);\nCREATE FUNCTION ext_add_file(x int);\nCREATE FUNCTION ext_drop(x int);\n",
            encoding="utf-8",
        )
        (base / "docs").mkdir()
        (base / "docs" / "functions.md").write_text(
            "# Functions\n\n## ext_add_file\n\nText.\n\n## ext_drop\n\nText.\n", encoding="utf-8"
        )
        profile = write_profile(
            "name: t\nitems:\n  - kind: function\n    source: regex\n    files: ['*.sql']\n"
            "    pattern: 'CREATE FUNCTION (?P<name>ext_\\w+)\\('\n"
            "    expect: { page: functions.md, heading: { text: '{name}' } }\n"
        )
        _, _, rows, _ = pc.run(str(profile), base / "code", base / "docs", base / "out")
        r = {row["id"]: row for row in rows}
        self.assertEqual(r["ext_add_file"]["require_heading"], "ext_add_file")
        self.assertEqual(r["ext_add_file"]["status"], "documented")
        self.assertEqual(r["ext_drop"]["status"], "documented")
        self.assertEqual(r["ext_add"]["status"], "missing_heading")  # "## ext_add_file" is not a heading for ext_add


class ProfileSafetyTest(unittest.TestCase):
    def bad(self, text, msg):
        with self.assertRaises(pc.ProfileError) as cm:
            pc.load_profile(write_profile(text))
        self.assertIn(msg, str(cm.exception))

    def test_validation(self):
        item = "  - {kind: x, source: regex, files: [a.c], pattern: 'x'}\n"
        self.bad("items: []\n", "non-empty")
        self.bad("items:\n  - {kind: x, source: shell, files: [a]}\n", "source must be")
        self.bad("items:\n  - {kind: x, source: regex, files: [../etc/passwd], pattern: 'x'}\n", "relative")
        self.bad("items:\n  - {kind: x, source: regex, files: [/etc/passwd], pattern: 'x'}\n", "relative")
        self.bad("checks: [os.system]\nitems:\n" + item, "unknown checks")
        self.bad("docs: {mention_globs: ['../*']}\nitems:\n" + item, "relative")
        self.bad("items:\n  - {kind: x, source: regex, files: [a.c], pattern: 'x', flags: [VERBOSEX]}\n", "flags")
        self.bad("items:\n  - {kind: x, source: regex, files: [a.c], pattern: 'x', docs_names: {}}\n", "docs_names")
        self.bad(
            "items:\n  - {kind: x, source: regex, files: [a.c], pattern: 'x', docs_names: {pattern: '('}}\n", "invalid regex"
        )
        self.bad(
            "items:\n  - {kind: x, source: regex, files: [a.c], pattern: 'x', docs_names: {pattern: 'x', exclude: ['../*']}}\n",
            "relative",
        )

    def test_templates_only_substitute_fields(self):
        self.assertEqual(pc.render("{name.__class__} {name}", {"name": "a"}), "{name.__class__} a")
        self.assertEqual(pc.render("{container} {key}", {"key": "GET"}), "GET")

    def test_template_filters(self):
        self.assertEqual(pc.render("tools/{name:dash}.md", {"name": "pg_tde_waldump"}), "tools/pg-tde-waldump.md")
        with self.assertRaisesRegex(pc.ProfileError, "unknown template filter 'upper'"):
            pc.render("{name:upper}", {"name": "a"})

    def test_builtin_resolution(self):
        self.assertEqual(pc.resolve_profile("valkey").name, "valkey.yml")
        self.assertEqual(pc.load_profile(pc.resolve_profile("pg_tde"))["name"], "pg_tde")
        self.assertEqual(pc.load_profile(pc.resolve_profile("pmm"))["name"], "pmm")
        with self.assertRaises(pc.ProfileError):
            pc.resolve_profile("../valkey")
        with self.assertRaises(pc.ProfileError):
            pc.resolve_profile("nope")


ENV_PAGE = "install-pmm/install-pmm-server/deployment-options/docker/env_var.md"


class PmmProfileTest(unittest.TestCase):
    """Built-in pmm profile against a small fixture shaped like percona/pmm."""

    @classmethod
    def setUpClass(cls):
        fix = FIX.parent / "pmm"
        cls.out = Path(tempfile.mkdtemp())
        _profile, _items, rows, _orphans = pc.run("pmm", fix, fix, cls.out)
        cls.status = {(r["kind"], r["id"]): (r["status"], r["detail"]) for r in rows}
        with open(cls.out / "unknown_names.csv", newline="", encoding="utf-8") as f:
            cls.unknown = sorted(r["name"] for r in csv.DictReader(f))

    def test_items(self):
        self.assertEqual(
            self.status,
            {
                ("server-env", "PMM_DATA_RETENTION"): ("documented", ""),
                ("server-env", "PMM_ENABLE_OM"): ("not_on_page", f"not on {ENV_PAGE}"),
                ("server-env", "PMM_CLICKHOUSE_ADDR"): ("not_on_page", f"not on {ENV_PAGE}; mentioned on install.md"),
                ("server-env", "PMM_INSTALL_METHOD"): ("skipped", "internal"),
                ("server-env", "PMM_DEV_"): ("skipped", "prefix"),
                ("server-env", "PMM_PROMSCRAPE_MAX_SCRAPE_SIZE"): ("not_on_page", f"not on {ENV_PAGE}"),
                ("agent-env", "PMM_AGENT_LISTEN_PORT"): ("documented", ""),
                ("agent-env", "PMM_AGENT_SETUP_AZ"): ("not_on_page", "not on use/commands/pmm-agent.md"),
            },
        )

    def test_unknown_names(self):
        self.assertEqual(self.unknown, ["PMM_GONE_SETTING"])

    def test_source_line(self):
        with open(self.out / "items.csv", newline="", encoding="utf-8") as f:
            lines = {r["id"]: (r["source_path"], r["source_line"]) for r in csv.DictReader(f)}
        self.assertEqual(lines["PMM_DATA_RETENTION"], ("managed/utils/envvars/parser.go", "6"))
        self.assertEqual(lines["PMM_AGENT_LISTEN_PORT"], ("agent/config/config.go", "5"))


class PgTdeProfileTest(unittest.TestCase):
    """Built-in pg_tde profile against a small fixture shaped like percona/pg_tde."""

    @classmethod
    def setUpClass(cls):
        fix = FIX.parent / "pg_tde"
        cls.out = Path(tempfile.mkdtemp())
        _profile, _items, rows, _orphans = pc.run("pg_tde", fix, fix, cls.out)
        cls.status = {(r["kind"], r["id"]): (r["status"], r["detail"]) for r in rows}
        with open(cls.out / "unknown_names.csv", newline="", encoding="utf-8") as f:
            cls.unknown = sorted(r["name"] for r in csv.DictReader(f))

    def test_items(self):
        self.assertEqual(
            self.status,
            {
                ("setting", "pg_tde.wal_encrypt"): ("documented", ""),
                ("function", "pg_tde_is_encrypted"): ("documented", ""),
                ("function", "pg_tde_version"): ("not_on_page", "not on functions.md; mentioned on how-to/upgrade.md"),
                ("function", "pg_tde_key_info"): ("not_on_page", "not on functions.md"),
                ("function", "pg_tdeam_handler"): ("skipped", "internal"),
                ("function", "pg_tde_add_global_key_provider"): ("skipped", "generic"),
                ("tool", "pg_tde_waldump"): ("documented", ""),
                ("tool", "pg_tde_rewind"): (
                    "no_page_mentioned",
                    "no command-line-tools/pg-tde-rewind.md; covered only in other pages",
                ),
            },
        )

    def test_unknown_names_skip_release_notes(self):
        self.assertEqual(self.unknown, ["pg_tde_gone"])


class EmptyMatchTest(unittest.TestCase):
    """A run whose globs find nothing fails instead of reporting every item as a gap."""

    def test_docs_root_without_pages(self):
        fix = FIX.parent / "pmm"
        with self.assertRaisesRegex(pc.ProfileError, "no docs pages match"):
            pc.run("pmm", fix, fix / "documentation", tempfile.mkdtemp())

    def test_item_files_without_matches(self):
        prof = write_profile("items:\n  - {kind: x, source: regex, files: [missing/*.c], pattern: 'x'}\n")
        with self.assertRaisesRegex(pc.ProfileError, "kind x: no files match"):
            pc.run(prof, FIX / "code", FIX / "docs", tempfile.mkdtemp())


class DocsRootTest(unittest.TestCase):
    """docs.root and --docs-root: docs globs start from a folder under --docs."""

    PROFILE = (
        "name: rooted\n"
        "docs:\n  root: {root}\n  mention_globs: ['{glob}']\n"
        "items:\n  - {{kind: server-env, source: regex, files: ['managed/**/*.go'], "
        "pattern: '\"(?P<name>PMM_DATA_RETENTION)\"', expect: {{mention: true}}}}\n"
    )

    def status(self, root, glob, docs_root=None):
        prof = write_profile(self.PROFILE.format(root=root, glob=glob))
        fix = FIX.parent / "pmm"
        _p, _i, rows, _o = pc.run(prof, fix, fix, tempfile.mkdtemp(), docs_root)
        return {r["id"]: r["status"] for r in rows}

    def test_profile_root(self):
        self.assertEqual(self.status("documentation/docs", "*.md"), {"PMM_DATA_RETENTION": "mentioned"})

    def test_override_replaces_profile_root(self):
        self.assertEqual(self.status("elsewhere", "documentation/docs/*.md", docs_root="."), {"PMM_DATA_RETENTION": "mentioned"})

    def test_unsafe_root(self):
        with self.assertRaisesRegex(pc.ProfileError, "docs root"):
            pc.load_profile(write_profile("docs: {root: ../up}\nitems:\n  - {kind: x, source: regex, files: [a], pattern: x}\n"))
        with self.assertRaisesRegex(pc.ProfileError, "docs root"):
            self.status("documentation/docs", "*.md", docs_root="/etc")


class TargetPageTest(unittest.TestCase):
    """expect: {page, mention: true}: the item must be mentioned on that one page."""

    def test_statuses(self):
        prof = write_profile(
            "docs:\n  mention_globs: ['documentation/docs/**/*.md']\n  exclude_globs: ['documentation/docs/release-notes/**']\n"
            "items:\n  - {kind: env, source: regex, files: ['managed/**/parser.go'], "
            "pattern: '\"(?P<name>PMM_(DATA_RETENTION|ENABLE_OM|CLICKHOUSE_ADDR))\"', "
            "expect: {page: documentation/docs/env.md, mention: true}}\n"
        )
        fix = FIX.parent / "pmm"
        _p, _i, rows, _o = pc.run(prof, fix, fix, tempfile.mkdtemp())
        got = {r["id"]: (r["status"], r["detail"]) for r in rows}
        self.assertEqual(
            got,
            {
                "PMM_DATA_RETENTION": ("documented", ""),
                "PMM_ENABLE_OM": ("not_on_page", "not on documentation/docs/env.md"),
                "PMM_CLICKHOUSE_ADDR": (
                    "not_on_page",
                    "not on documentation/docs/env.md; mentioned on documentation/docs/install.md",
                ),
            },
        )


class ReportLinksTest(unittest.TestCase):
    """--code-url / --docs-url: gaps and unknown names link to the code line and the docs page."""

    CODE = "https://github.com/o/code/blob/abc123"
    DOCS = "https://github.com/o/docs/blob/main"

    def test_summary_links(self):
        prof = write_profile(
            "docs:\n  root: documentation/docs\n  mention_globs: ['**/*.md']\n  exclude_globs: ['release-notes/**']\n"
            "items:\n  - {kind: env, source: regex, files: ['managed/**/parser.go'], "
            "pattern: '\"(?P<name>PMM_ENABLE_OM)\"', expect: {page: env.md, mention: true}, "
            "docs_names: {pattern: 'PMM_GONE_\\w+'}}\n"
        )
        fix = FIX.parent / "pmm"
        out = Path(tempfile.mkdtemp())
        pc.run(prof, fix, fix, out, code_url=self.CODE + "/", docs_url=self.DOCS)
        summary = (out / "coverage_summary.md").read_text(encoding="utf-8")
        self.assertIn(
            "- env `PMM_ENABLE_OM`"
            f" · code: [managed/utils/envvars/parser.go]({self.CODE}/managed/utils/envvars/parser.go#L7)"
            f" · docs: [env.md]({self.DOCS}/documentation/docs/env.md)",
            summary,
        )
        self.assertIn(f"[env.md:7]({self.DOCS}/documentation/docs/env.md?plain=1#L7)", summary)

    def test_no_links_without_bases(self):
        fix = FIX.parent / "pmm"
        out = Path(tempfile.mkdtemp())
        pc.run("pmm", fix, fix, out)
        self.assertNotIn("](", (out / "coverage_summary.md").read_text(encoding="utf-8"))

    def test_unsafe_link_base(self):
        for bad in ("http://x.org/a", "javascript:alert(1)", "https://x.org/a)b", "https://x.org/a b"):
            with self.assertRaisesRegex(pc.ProfileError, "link base"):
                pc.safe_link_base(bad)


class MentionListsTest(unittest.TestCase):
    """The summary lists each exact place a gap or an unknown name is mentioned, and what was searched."""

    DOCS = "https://github.com/o/docs/blob/main"

    def summary(self, prof, fix):
        out = Path(tempfile.mkdtemp())
        pc.run(prof, fix, fix, out, code_url="https://github.com/o/code/blob/abc", docs_url=self.DOCS)
        return (out / "coverage_summary.md").read_text(encoding="utf-8")

    def test_gap_mentions_and_searched(self):
        text = self.summary("pmm", FIX.parent / "pmm")
        base = f"{self.DOCS}/documentation/docs"
        self.assertIn("<summary>Mentioned in 1 place</summary>", text)
        self.assertIn(f"- [install.md:3]({base}/install.md?plain=1#L3)", text)
        self.assertIn("## Searched", text)
        self.assertIn("pages matching `**/*.md` excluding `release-notes/**`", text)
        self.assertIn("- [use/](https://github.com/o/docs/tree/main/documentation/docs/use): 1 page", text)

    def test_unknown_name_lists_every_place(self):
        root = Path(tempfile.mkdtemp())
        (root / "src").mkdir()
        (root / "src" / "a.c").write_text('"KNOWN_ONE"\n', encoding="utf-8")
        (root / "docs").mkdir()
        (root / "docs" / "p.md").write_text("".join(f"Line `GONE_NAME` {i}.\n" for i in range(7)), encoding="utf-8")
        prof = write_profile(
            "items:\n  - {kind: k, source: regex, files: [src/a.c], pattern: '\"(?P<name>[A-Z_]+)\"', "
            "docs_names: {pattern: '[A-Z]+_[A-Z_]+'}}\n"
        )
        text = self.summary(prof, root)
        tail = text.split("## Names in the docs")[1]
        inline, rest = tail.split("<details>")
        self.assertIn(f"[docs/p.md:5]({self.DOCS}/docs/p.md?plain=1#L5)", inline)
        self.assertNotIn("docs/p.md:6", inline)
        self.assertIn("<summary>2 more places</summary>", rest)
        self.assertIn(f"- [docs/p.md:7]({self.DOCS}/docs/p.md?plain=1#L7)", rest)


class UnknownNamesTest(unittest.TestCase):
    """docs_names: names in the docs that look like an item but aren't in the code."""

    @classmethod
    def setUpClass(cls):
        base = Path(tempfile.mkdtemp())
        (base / "code").mkdir()
        (base / "code" / "guc.c").write_text('Define("ext.mode");\nDefine("ext.cipher");\n', encoding="utf-8")
        (base / "code" / "api.sql").write_text(
            "CREATE FUNCTION ext_set_key_using_global(x int);\nCREATE FUNCTION ext_verify(x int);\n", encoding="utf-8"
        )
        docs = base / "docs"
        (docs / "notes").mkdir(parents=True)
        (docs / "guide.md").write_text(
            "Set `ext.mode` or the old `ext.modes`.\n\n"
            "```sql\nSELECT ext_verify();\nSELECT ext_verify_all();\nSELECT ext_set_key_using_(global/database)(1);\n```\n\n"
            "Call `ext_set_key_using_<scope>()`. Also `ext.mode` and `ext.cipher_x`, and ext_verify_all( again.\n",
            encoding="utf-8",
        )
        (docs / "notes" / "v1.md").write_text("Removed `ext.legacy` and ext_old_fn().\n", encoding="utf-8")
        profile = write_profile(r"""
name: t
items:
  - kind: setting
    source: regex
    files: ['*.c']
    pattern: 'Define\("(?P<name>ext\.\w+)"'
    docs_names: { pattern: '(?<![\w.])ext\.[a-z_]+', exclude: ['notes/**'] }
  - kind: function
    source: regex
    files: ['*.sql']
    pattern: 'CREATE FUNCTION (?P<name>ext_\w+)\('
    docs_names: { pattern: '(?<![\w.])(ext_\w+)\s*\(', ignore: [ext_old_fn] }
""")
        cls.out = base / "out"
        pc.run(str(profile), base / "code", docs, cls.out)
        with open(cls.out / "unknown_names.csv", encoding="utf-8") as f:
            cls.rows = {r["name"]: r for r in csv.DictReader(f)}

    def test_finds_names_not_in_code(self):
        self.assertEqual(sorted(self.rows), ["ext.cipher_x", "ext.modes", "ext_verify_all"])
        self.assertEqual(self.rows["ext.modes"]["kind"], "setting")
        self.assertEqual(self.rows["ext_verify_all"]["refs"], "guide.md:5; guide.md:9")
        self.assertEqual(self.rows["ext_verify_all"]["count"], "2")

    def test_placeholders_ignore_and_exclude(self):
        self.assertNotIn("ext_set_key_using_", self.rows)  # cut off by (global/database) and <scope>
        self.assertNotIn("ext_old_fn", self.rows)  # ignore list
        self.assertNotIn("ext.legacy", self.rows)  # notes/** excluded for settings

    def test_summary_section(self):
        summary = (self.out / "coverage_summary.md").read_text(encoding="utf-8")
        self.assertIn("## Names in the docs that aren't in the code (3)", summary)
        self.assertIn("- setting `ext.modes`: guide.md:1", summary)


if __name__ == "__main__":
    unittest.main()
