"""Tests for asset_ledger. Run: python -m unittest discover -s tests -v"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asset_ledger as al


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_asset(self, rel, content=b"dummy"):
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def init(self):
        code = al.main(["init", str(self.project)])
        self.assertEqual(code, 0)
        return self.project / al.LEDGER_NAME

    def ledger(self):
        return json.loads(
            (self.project / al.LEDGER_NAME).read_text(encoding="utf-8"))


class TestInit(LedgerTestCase):
    def test_init_creates_empty_ledger(self):
        path = self.init()
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], al.SCHEMA_VERSION)
        self.assertEqual(data["entries"], [])

    def test_init_refuses_overwrite_without_force(self):
        self.init()
        self.assertEqual(al.main(["init", str(self.project)]), 2)
        self.assertEqual(al.main(["init", str(self.project), "--force"]), 0)


class TestAdd(LedgerTestCase):
    def test_add_single_file_detects_kind(self):
        self.init()
        self.write_asset("assets/hero.png")
        code = al.main(["add", "assets/hero.png", "--project",
                        str(self.project), "--origin", "ai-generated",
                        "--tool", "GenTool", "--model", "v1",
                        "--license", "Commercial"])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["path"], "assets/hero.png")
        self.assertEqual(entry["kind"], "texture")
        self.assertEqual(entry["origin"], "ai-generated")
        self.assertFalse(entry["human_edited"])

    def test_add_folder_bulk_and_dedup(self):
        self.init()
        self.write_asset("assets/a.png")
        self.write_asset("assets/sub/b.glb")
        self.write_asset("assets/readme.txt")  # not an asset extension
        args = ["add", "assets", "--project", str(self.project),
                "--license", "Own work"]
        self.assertEqual(al.main(args), 0)
        paths = [e["path"] for e in self.ledger()["entries"]]
        self.assertEqual(paths, ["assets/a.png", "assets/sub/b.glb"])
        # Second run adds nothing new.
        self.assertEqual(al.main(args), 0)
        self.assertEqual(len(self.ledger()["entries"]), 2)

    def test_add_folder_as_glob(self):
        self.init()
        self.write_asset("assets/a.png")
        code = al.main(["add", "assets", "--project", str(self.project),
                        "--as-glob", "--origin", "third-party",
                        "--license", "CC0"])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["path"], "assets/**")
        self.assertEqual(entry["kind"], "mixed")

    def test_add_glob_pattern(self):
        self.init()
        code = al.main(["add", "assets/textures/*.png", "--project",
                        str(self.project), "--license", "CC0"])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["path"], "assets/textures/*.png")
        self.assertEqual(entry["kind"], "texture")

    def test_add_missing_target_fails_without_writing(self):
        self.init()
        code = al.main(["add", "nope.png", "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(self.ledger()["entries"], [])


class TestScan(LedgerTestCase):
    def test_scan_clean_project_exits_0(self):
        self.init()
        self.write_asset("assets/hero.png")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--license", "Own work"])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_scan_finds_all_four_problem_kinds(self):
        self.init()
        self.write_asset("assets/recorded.png")
        self.write_asset("assets/unrecorded.ogg")
        al.main(["add", "assets/recorded.png", "--project",
                 str(self.project), "--origin", "ai-generated"])
        # recorded.png: empty license + AI without tool/model.
        # Add a dangling entry by hand.
        data = self.ledger()
        data["entries"].append(al.new_entry(
            "assets/gone.glb", origin="third-party", license_="CC0"))
        al.save_ledger(self.project / al.LEDGER_NAME, data)

        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["unrecorded_files"], ["assets/unrecorded.ogg"])
        self.assertEqual(result["missing_license"], ["assets/recorded.png"])
        self.assertEqual(result["missing_ai_info"], ["assets/recorded.png"])
        self.assertEqual(result["dangling_entries"], ["assets/gone.glb"])
        self.assertEqual(al.main(["scan", str(self.project)]), 1)

    def test_scan_excludes_godot_and_git_dirs(self):
        self.init()
        self.write_asset(".godot/imported/hero.png")
        self.write_asset(".git/hooks/x.png")
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_scan_extra_exclude(self):
        self.init()
        self.write_asset("vendor/pack/a.png")
        self.assertEqual(al.main(["scan", str(self.project)]), 1)
        self.assertEqual(
            al.main(["scan", str(self.project), "--exclude", "vendor/**"]),
            0)

    def test_glob_entry_covers_files(self):
        self.init()
        self.write_asset("assets/textures/a.png")
        self.write_asset("assets/textures/deep/b.jpg")
        al.main(["add", "assets/textures/**", "--project",
                 str(self.project), "--license", "CC0"])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_dangling_glob_entry(self):
        self.init()
        al.main(["add", "assets/nothing/**", "--project",
                 str(self.project), "--license", "CC0"])
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["dangling_entries"], ["assets/nothing/**"])


class TestReport(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.write_asset("assets/hero.png")
        self.write_asset("assets/crate.glb")
        self.write_asset("assets/theme.ogg")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--origin", "ai-generated", "--tool", "GenTool",
                 "--model", "v1", "--license", "Commercial",
                 "--human-edited"])
        al.main(["add", "assets/crate.glb", "--project", str(self.project),
                 "--origin", "ai-generated", "--tool", "GenTool",
                 "--model", "v2", "--license", "Commercial"])
        al.main(["add", "assets/theme.ogg", "--project", str(self.project),
                 "--origin", "third-party", "--license", "CC-BY 4.0",
                 "--credit", "Music by Example"])

    def test_report_generates_three_documents(self):
        self.assertEqual(al.main(["report", str(self.project)]), 0)
        for name in ("STEAM_AI_DISCLOSURE.md", "CREDITS.md", "AUDIT.md"):
            text = (self.project / name).read_text(encoding="utf-8")
            self.assertIn("Not legal advice", text, name)
            self.assertIn("Steamworks", text, name)

    def test_disclosure_groups_by_kind_and_tool(self):
        al.main(["report", str(self.project)])
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("texture assets (1 recorded item(s)), "
                      "generated with GenTool", text)
        self.assertIn("model assets (1 recorded item(s)), "
                      "generated with GenTool", text)
        self.assertIn("edited by a human", text)
        self.assertIn("Live-generated", text)
        self.assertIn("- [ ]", text)
        # Third-party music is not part of the AI disclosure draft.
        self.assertNotIn("theme.ogg", text.split("Recorded items")[0])

    def test_credits_lists_credit_and_license(self):
        al.main(["report", str(self.project)])
        text = (self.project / "CREDITS.md").read_text(encoding="utf-8")
        self.assertIn("Music by Example", text)
        self.assertIn("CC-BY 4.0", text)

    def test_audit_report_pass(self):
        al.main(["report", str(self.project)])
        text = (self.project / "AUDIT.md").read_text(encoding="utf-8")
        self.assertIn("PASS", text)


class TestValidation(LedgerTestCase):
    def write_raw_ledger(self, entries):
        data = {"schema_version": al.SCHEMA_VERSION,
                "project": "test", "entries": entries}
        (self.project / al.LEDGER_NAME).write_text(
            json.dumps(data), encoding="utf-8")

    def entry(self, **overrides):
        entry = al.new_entry("assets/hero.png", license_="Own work")
        entry.update(overrides)
        return entry

    def run_quiet(self, argv):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = al.main(argv)
        return code, err.getvalue()

    def test_invalid_origin_rejected_by_scan_report_add(self):
        self.write_asset("assets/hero.png")
        self.write_asset("assets/other.png")
        self.write_raw_ledger([self.entry(origin="ai")])
        for argv in (["scan", str(self.project)],
                     ["report", str(self.project)],
                     ["add", "assets/other.png", "--project",
                      str(self.project), "--license", "Own work"]):
            code, err = self.run_quiet(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("invalid origin", err)
            self.assertNotIn("Traceback", err)
        # add must not have written anything.
        self.assertEqual(len(self.ledger()["entries"]), 1)

    def test_invalid_kind_rejected_by_scan_report_add(self):
        self.write_asset("assets/hero.png")
        self.write_asset("assets/other.png")
        self.write_raw_ledger([self.entry(kind="sprite")])
        for argv in (["scan", str(self.project)],
                     ["report", str(self.project)],
                     ["add", "assets/other.png", "--project",
                      str(self.project), "--license", "Own work"]):
            code, err = self.run_quiet(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("invalid kind", err)
        self.assertEqual(len(self.ledger()["entries"]), 1)

    def test_numeric_path_is_friendly_error(self):
        self.write_raw_ledger([self.entry(path=123)])
        code, err = self.run_quiet(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("'path' must be a non-empty string", err)
        self.assertNotIn("Traceback", err)

    def test_broken_utf8_ledger_is_friendly_error(self):
        (self.project / al.LEDGER_NAME).write_bytes(b'{"entries": "\xff"}')
        code, err = self.run_quiet(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("not valid UTF-8", err)
        self.assertNotIn("Traceback", err)

    def test_ledger_in_missing_directory_is_friendly_error(self):
        missing = self.project / "no" / "such" / "dir" / "ledger.json"
        code, err = self.run_quiet(
            ["init", str(self.project), "--ledger", str(missing)])
        self.assertEqual(code, 2)
        self.assertIn("cannot write ledger", err)
        self.assertNotIn("Traceback", err)
        code, err = self.run_quiet(
            ["scan", str(self.project), "--ledger", str(missing)])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class TestAuditFixes(LedgerTestCase):
    def test_duplicate_entries_are_problems(self):
        self.init()
        self.write_asset("assets/hero.png")
        data = self.ledger()
        data["entries"] = [
            al.new_entry("assets/hero.png", license_="Own work"),
            # Same path, conflicting record: still a duplicate problem.
            al.new_entry("assets/hero.png", origin="third-party",
                         license_="CC0"),
        ]
        al.save_ledger(self.project / al.LEDGER_NAME, data)
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["duplicate_entries"], ["assets/hero.png"])
        self.assertEqual(al.problem_count(result), 1)
        self.assertEqual(al.main(["scan", str(self.project)]), 1)

    def test_identical_duplicate_entries_are_problems(self):
        self.init()
        self.write_asset("assets/hero.png")
        entry = al.new_entry("assets/hero.png", license_="Own work")
        data = self.ledger()
        data["entries"] = [entry, dict(entry)]
        al.save_ledger(self.project / al.LEDGER_NAME, data)
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["duplicate_entries"], ["assets/hero.png"])

    def test_exclude_plain_name_matches_at_any_depth(self):
        self.init()
        self.write_asset("a/vendor/pack.png")
        self.write_asset("vendor/top.png")
        self.assertEqual(al.main(["scan", str(self.project)]), 1)
        self.assertEqual(
            al.main(["scan", str(self.project), "--exclude", "vendor"]), 0)

    def test_all_documented_extensions_are_assets(self):
        for ext in ("tga", "bmp", "hdr", "exr", "stl", "dae",
                    "flac", "opus"):
            self.write_asset(f"assets/file.{ext}")
        assets, _ = al.walk_project(self.project)
        self.assertEqual(len(assets), 8)


class TestReportFixes(LedgerTestCase):
    def test_report_fail_writes_files_and_exits_1(self):
        self.init()
        self.write_asset("assets/unrecorded.png")
        self.assertEqual(al.main(["report", str(self.project)]), 1)
        for name in ("STEAM_AI_DISCLOSURE.md", "CREDITS.md", "AUDIT.md"):
            self.assertTrue((self.project / name).is_file(), name)
        text = (self.project / "AUDIT.md").read_text(encoding="utf-8")
        self.assertIn("FAIL", text)

    def test_audit_md_records_folder_name_not_absolute_path(self):
        self.init()
        self.assertEqual(al.main(["report", str(self.project)]), 0)
        text = (self.project / "AUDIT.md").read_text(encoding="utf-8")
        self.assertIn(f"- Project: `{self.project.name}`", text)
        self.assertNotIn(str(self.project), text)

    def test_credits_escapes_pipes_in_credit_and_license(self):
        self.init()
        self.write_asset("assets/theme.ogg")
        al.main(["add", "assets/theme.ogg", "--project", str(self.project),
                 "--origin", "third-party", "--license", "CC-BY | NC",
                 "--credit", "A | B"])
        self.assertEqual(al.main(["report", str(self.project)]), 0)
        text = (self.project / "CREDITS.md").read_text(encoding="utf-8")
        self.assertIn("A \\| B", text)
        self.assertIn("CC-BY \\| NC", text)


class TestGlobMatching(unittest.TestCase):
    def test_patterns(self):
        cases = [
            ("assets/**", "assets/a.png", True),
            ("assets/**", "assets/deep/b.png", True),
            ("assets/*.png", "assets/a.png", True),
            ("assets/*.png", "assets/deep/a.png", False),
            ("**/*.png", "a.png", True),
            ("**/*.png", "x/y/a.png", True),
            ("assets/?.png", "assets/a.png", True),
            ("assets/?.png", "assets/ab.png", False),
            ("assets/[ab].png", "assets/b.png", True),
            ("assets/[ab].png", "assets/c.png", False),
        ]
        for pattern, path, expected in cases:
            self.assertEqual(al.entry_matches(pattern, path), expected,
                             f"{pattern} vs {path}")


if __name__ == "__main__":
    unittest.main()
