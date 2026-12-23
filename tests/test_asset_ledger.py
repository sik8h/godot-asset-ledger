"""Tests for asset_ledger. Run: python -m unittest discover -s tests -v"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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
        self.assertIn("texture assets (1 recorded item(s): "
                      "1 AI-generated), created with the help of "
                      "GenTool", text)
        self.assertIn("model assets (1 recorded item(s): "
                      "1 AI-generated), created with the help of "
                      "GenTool", text)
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


class TestCsv(LedgerTestCase):
    HEADER = ",".join(al.CSV_FIELDS)

    def write_csv(self, text, name="import.csv"):
        path = self.project / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_quiet(self, argv):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = al.main(argv)
        return code, err.getvalue()

    def seed(self):
        self.init()
        self.write_asset("assets/hero.png")
        self.write_asset("assets/theme.ogg")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--origin", "ai-generated", "--tool", "GenTool",
                 "--model", "v1", "--license", "Commercial, full",
                 "--human-edited", "--notes", '=SUM(A1) "quoted"\nline2'])
        al.main(["add", "assets/theme.ogg", "--project", str(self.project),
                 "--origin", "third-party", "--license", "CC-BY 4.0",
                 "--credit", "Music by Example"])

    def test_export_csv_writes_bom_header_and_rows(self):
        self.seed()
        self.assertEqual(al.main(["export-csv", str(self.project)]), 0)
        raw = (self.project / "asset-ledger.csv").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # Excel BOM
        text = raw.decode("utf-8-sig")
        self.assertTrue(text.startswith(self.HEADER))
        self.assertIn("assets/hero.png,texture,ai-generated,GenTool,v1",
                      text)
        self.assertIn(",true,", text)
        self.assertIn(",false,", text)
        # Formula-looking notes are neutralized for spreadsheets.
        self.assertIn("'=SUM(A1)", text)

    def test_csv_roundtrip_into_fresh_ledger(self):
        self.seed()
        original = self.ledger()["entries"]
        al.main(["export-csv", str(self.project)])
        csv_path = self.project / "asset-ledger.csv"
        # Fresh ledger, then import the exported file.
        al.main(["init", str(self.project), "--force"])
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertEqual(self.ledger()["entries"], original)

    def test_import_skips_duplicates_existing_and_within_file(self):
        self.seed()
        csv_path = self.write_csv(
            self.HEADER + "\n"
            "assets/hero.png,texture,self-made,,,Own work,,,,,false,\n"
            "assets/new.glb,model,ai-generated,GenTool,v2,Commercial,,,,,"
            "yes,\n"
            "assets/new.glb,model,ai-generated,GenTool,v2,Commercial,,,,,"
            "yes,\n")
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project)])
        self.assertEqual(code, 0)
        paths = [e["path"] for e in self.ledger()["entries"]]
        self.assertEqual(paths, ["assets/hero.png", "assets/new.glb",
                                 "assets/theme.ogg"])
        new = self.ledger()["entries"][1]
        self.assertTrue(new["human_edited"])

    def test_import_blank_cells_fall_back_to_add_options(self):
        self.init()
        csv_path = self.write_csv(
            "path,origin\nassets/a.png,\nassets/b.ogg,third-party\n")
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project),
                        "--origin", "ai-assisted", "--tool", "GenTool",
                        "--model", "v9", "--license", "Commercial"])
        self.assertEqual(code, 0)
        entries = {e["path"]: e for e in self.ledger()["entries"]}
        self.assertEqual(entries["assets/a.png"]["origin"], "ai-assisted")
        self.assertEqual(entries["assets/a.png"]["kind"], "texture")
        self.assertEqual(entries["assets/b.ogg"]["origin"], "third-party")
        self.assertEqual(entries["assets/b.ogg"]["license"], "Commercial")

    def test_import_invalid_origin_reports_row_and_writes_nothing(self):
        self.init()
        csv_path = self.write_csv(
            self.HEADER + "\n"
            "assets/ok.png,texture,self-made,,,Own work,,,,,false,\n"
            "assets/bad.png,texture,ai,,,Own work,,,,,false,\n")
        code, err = self.run_quiet(
            ["add", "--from-csv", str(csv_path),
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("CSV row 3", err)
        self.assertIn("invalid origin", err)
        self.assertEqual(self.ledger()["entries"], [])

    def test_import_invalid_kind_and_bool_report_row(self):
        self.init()
        for row, needle in (
                ("assets/a.png,sprite,self-made,,,Own,,,,,false,",
                 "invalid kind"),
                ("assets/a.png,texture,self-made,,,Own,,,,,maybe,",
                 "invalid human_edited")):
            csv_path = self.write_csv(self.HEADER + "\n" + row + "\n")
            code, err = self.run_quiet(
                ["add", "--from-csv", str(csv_path),
                 "--project", str(self.project)])
            self.assertEqual(code, 2, row)
            self.assertIn("CSV row 2", err)
            self.assertIn(needle, err)
        self.assertEqual(self.ledger()["entries"], [])

    def test_import_rejects_bad_header_and_empty_path(self):
        self.init()
        for text, needle in (
                ("origin,kind\nself-made,texture\n", "no 'path' column"),
                ("path,bogus\nassets/a.png,x\n", "unknown column"),
                ("", "empty"),
                (self.HEADER + "\n,texture,self-made,,,Own,,,,,false,\n",
                 "'path' is empty")):
            csv_path = self.write_csv(text)
            code, err = self.run_quiet(
                ["add", "--from-csv", str(csv_path),
                 "--project", str(self.project)])
            self.assertEqual(code, 2, text)
            self.assertIn(needle, err)
        self.assertEqual(self.ledger()["entries"], [])

    def test_import_missing_file_and_argument_conflicts(self):
        self.init()
        code, err = self.run_quiet(
            ["add", "--from-csv", str(self.project / "nope.csv"),
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("cannot read CSV", err)
        code, err = self.run_quiet(
            ["add", "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("exactly one", err)
        csv_path = self.write_csv("path\nassets/a.png\n")
        code, err = self.run_quiet(
            ["add", "assets/a.png", "--from-csv", str(csv_path),
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("exactly one", err)


class TestAttribution(LedgerTestCase):
    def write_attr(self, text, name="ATTRIBUTION.md"):
        path = self.project / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_quiet(self, argv):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = al.main(argv)
        return code, err.getvalue()

    def test_import_common_table(self):
        self.init()
        attr = self.write_attr(
            "# Attribution\n\n"
            "| File(s) | Source | Author | License | Fetched |\n"
            "|---|---|---|---|---|\n"
            "| assets/sprites/player/* | https://kenney.nl/assets/x "
            "| Kenney | CC0 | 2026-06-10 |\n"
            "| `assets/music/theme.ogg` | [Kevin MacLeod]"
            "(https://incompetech.com/x) | Kevin MacLeod | CC-BY 4.0 | |\n"
            "| assets/art/capsule.png | (AI-generated) | GenTool "
            "| AI-generated — disclosure required | |\n")
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        entries = {e["path"]: e for e in self.ledger()["entries"]}
        kenney = entries["assets/sprites/player/*"]
        self.assertEqual(kenney["origin"], "third-party")
        self.assertEqual(kenney["license"], "CC0")
        self.assertEqual(kenney["credit"], "Kenney")
        self.assertEqual(kenney["source_url"], "https://kenney.nl/assets/x")
        self.assertEqual(kenney["kind"], "mixed")
        theme = entries["assets/music/theme.ogg"]
        self.assertEqual(theme["kind"], "audio")
        self.assertEqual(theme["source_url"], "https://incompetech.com/x")
        capsule = entries["assets/art/capsule.png"]
        self.assertEqual(capsule["origin"], "ai-generated")
        self.assertEqual(capsule["kind"], "texture")

    def test_import_header_variants_and_defaults(self):
        self.init()
        attr = self.write_attr(
            "| Asset | Creator | Licence | Notes |\n"
            "| --- | --- | --- | --- |\n"
            "| assets/hero.png | Jane \\| Doe | MIT | repainted |\n")
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project), "--tool", "FallbackTool"])
        self.assertEqual(code, 0, err)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["credit"], "Jane | Doe")
        self.assertEqual(entry["license"], "MIT")
        self.assertEqual(entry["tool"], "FallbackTool")
        self.assertIn("repainted", entry["notes"])

    def test_unparsed_rows_report_line_numbers_others_import(self):
        self.init()
        attr = self.write_attr(
            "| File | License |\n"          # line 1
            "|---|---|\n"                    # line 2
            "| assets/ok.png | CC0 |\n"      # line 3
            "| ../escape.png | CC0 |\n"      # line 4: bad path
            "| assets/short.png |\n"         # line 5: cell count
            "|  | CC0 |\n")                  # line 6: empty path
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("line 4", err)
        self.assertIn("line 5", err)
        self.assertIn("line 6", err)
        paths = [e["path"] for e in self.ledger()["entries"]]
        self.assertEqual(paths, ["assets/ok.png"])

    def test_duplicates_skipped_existing_and_within_file(self):
        self.init()
        self.write_asset("assets/hero.png")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--license", "Own work"])
        attr = self.write_attr(
            "| File | License |\n|---|---|\n"
            "| assets/hero.png | CC0 |\n"
            "| assets/new.glb | CC0 |\n"
            "| assets/new.glb | CC0 |\n")
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        entries = {e["path"]: e for e in self.ledger()["entries"]}
        self.assertEqual(sorted(entries),
                         ["assets/hero.png", "assets/new.glb"])
        # Existing entry is not overwritten by the table row.
        self.assertEqual(entries["assets/hero.png"]["license"], "Own work")

    def test_no_table_and_missing_file_are_errors(self):
        self.init()
        attr = self.write_attr("# Credits\n\nThanks to everyone.\n")
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("no Markdown table", err)
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(self.project / "nope.md"),
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("cannot read attribution", err)
        self.assertEqual(self.ledger()["entries"], [])

    def test_explicit_origin_option_overrides_inference(self):
        self.init()
        attr = self.write_attr(
            "| File | Author | License |\n|---|---|---|\n"
            "| assets/a.png | Someone | CC0 |\n")
        code, err = self.run_quiet(
            ["add", "--from-attribution", str(attr),
             "--project", str(self.project), "--origin", "self-made"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ledger()["entries"][0]["origin"], "self-made")


class TestTextLocalizationKinds(LedgerTestCase):
    def test_detect_kind_text_and_localization(self):
        self.assertEqual(al.detect_kind("loc/ko.po"), "localization")
        self.assertEqual(al.detect_kind("loc/ko.translation"),
                         "localization")
        self.assertEqual(al.detect_kind("story/intro.txt"), "text")
        self.assertEqual(al.detect_kind("story/intro.md"), "text")
        # Ambiguous data formats are not auto-classified.
        self.assertEqual(al.detect_kind("data/table.csv"), "other")
        self.assertEqual(al.detect_kind("data/table.json"), "other")

    def test_scan_extensions_conservative(self):
        # .po/.translation are scanned assets; .txt/.md/.csv/.json are
        # not, so notes and data files do not flood the audit.
        self.init()
        for rel in ("loc/ko.po", "loc/en.translation", "notes.txt",
                    "README.md", "data/table.csv", "data/table.json"):
            self.write_asset(rel)
        assets, _ = al.walk_project(self.project)
        self.assertEqual(assets, ["loc/en.translation", "loc/ko.po"])
        self.assertEqual(al.main(["scan", str(self.project)]), 1)

    def test_add_text_and_localization_kinds(self):
        self.init()
        self.write_asset("story/intro.txt")
        self.write_asset("loc/ko.po")
        self.assertEqual(al.main(
            ["add", "story/intro.txt", "--project", str(self.project),
             "--origin", "ai-assisted", "--tool", "GenTool",
             "--model", "v1", "--license", "Commercial"]), 0)
        self.assertEqual(al.main(
            ["add", "loc/ko.po", "--project", str(self.project),
             "--kind", "localization", "--origin", "ai-assisted",
             "--tool", "GenTool", "--model", "v1",
             "--license", "Commercial"]), 0)
        kinds = {e["path"]: e["kind"]
                 for e in self.ledger()["entries"]}
        self.assertEqual(kinds, {"story/intro.txt": "text",
                                 "loc/ko.po": "localization"})
        self.assertEqual(al.main(["scan", str(self.project)]), 0)


class TestDisclosureWording(LedgerTestCase):
    def ledger_with(self, entries):
        return {"schema_version": al.SCHEMA_VERSION,
                "project": "test", "entries": entries}

    def test_wording_date_source_and_optional_promise(self):
        from datetime import date
        entry = al.new_entry("assets/hero.png", origin="ai-assisted",
                             tool="GenTool", model="v1",
                             license_="Commercial")
        text = al.render_steam_disclosure(
            self.ledger_with([entry]), generated_on=date(2026, 12, 18))
        self.assertIn("Generated: 2026-12-18", text)
        self.assertIn(al.STEAM_CONTENT_SURVEY_URL, text)
        self.assertIn("content created with the help of AI tools",
                      text)
        self.assertIn("1 AI-assisted", text)
        self.assertNotIn("contains AI-generated content", text)
        # Optional no-illegal/infringing promise, marked deletable.
        self.assertIn("no illegal or infringing content", text)
        self.assertIn("optional", text)
        # Store/marketing confirmation section.
        self.assertIn("Store page and marketing materials", text)
        self.assertIn("capsule", text)

    def test_no_ai_wording_and_store_section_still_present(self):
        text = al.render_steam_disclosure(self.ledger_with([]))
        self.assertIn("no content created with the help of AI tools",
                      text)
        self.assertIn("Store page and marketing materials", text)
        self.assertIn("Generated:", text)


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

    # Invalid character classes (fuzz audit 2026-12-20b): a reversed
    # range such as [z-a] used to crash re.compile with a traceback
    # and exit 1 instead of the friendly exit 2.
    INVALID_GLOBS = [
        "[z-a].png", "[b-a]", "[9-0]", "[!z-a]", "[^z-a]",
        "**/[z-a].png", "x[z-a]y/*.png", "[z-a][y-b]",
        "[a-\\]", "[a-\\-z]", "[\\w-\\d]", "[\\d-\\w]",
    ]

    def test_invalid_globs_raise_ledger_error(self):
        for pattern in self.INVALID_GLOBS:
            for ignore_case in (False, True):
                with self.assertRaises(al.LedgerError,
                                       msg=pattern) as ctx:
                    al.glob_to_regex(pattern, ignore_case=ignore_case)
                self.assertIn(repr(pattern), str(ctx.exception))

    def test_odd_but_valid_globs_still_compile(self):
        cases = [
            ("[z-a", "[z-a", True),      # unclosed bracket is literal
            ("[[]", "[", True),
            ("[[]x[]].png", "[x].png", True),
            ("[]]", "]", True),
            ("[!]a", "[!]a", True),      # no closing bracket: literal
            ("[a-].png", "-.png", True),
            ("[-a].png", "a.png", True),
            ("[--0].png", "-.png", True),
            ("[\\-a].png", "\\.png", True),  # range from backslash to a
            ("[[:alpha:]].png", "a].png", True),
        ]
        for pattern, path, expected in cases:
            self.assertEqual(al.entry_matches(pattern, path), expected,
                             f"{pattern} vs {path}")


class TestInvalidGlobCli(LedgerTestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(argv)
        return code, out.getvalue(), err.getvalue()

    def write_ledger(self, path_value):
        ledger_path = self.project / al.LEDGER_NAME
        ledger_path.write_text(json.dumps({
            "schema_version": al.SCHEMA_VERSION,
            "project": "test",
            "entries": [{
                "path": path_value, "kind": "texture",
                "origin": "self-made", "tool": "", "model": "",
                "license": "MIT", "credit": "", "source_url": "",
                "human_edited": False, "notes": "",
            }],
        }), encoding="utf-8")
        return ledger_path

    def test_scan_invalid_glob_exit_2_no_traceback(self):
        ledger_path = self.write_ledger("[z-a].png")
        before = ledger_path.read_bytes()
        code, _out, err = self.run_cli(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertIn("[z-a].png", err)
        self.assertEqual(ledger_path.read_bytes(), before)

    def test_report_invalid_glob_exit_2(self):
        self.write_ledger("[9-0].png")
        code, _out, err = self.run_cli(["report", str(self.project)])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_add_invalid_glob_rejected(self):
        self.init()
        code, _out, err = self.run_cli([
            "add", str(self.project), "[z-a].png",
            "--kind", "texture", "--origin", "self-made",
            "--license", "MIT"])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.ledger()["entries"], [])

    def test_config_exclude_invalid_glob_exit_2(self):
        self.write_ledger("assets/a.png")
        (self.project / al.CONFIG_NAME).write_text(json.dumps(
            {"exclude": ["[z-a]"]}), encoding="utf-8")
        code, _out, err = self.run_cli(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertIn("exclude", err)


class TestSecurityFixes(LedgerTestCase):
    def write_ledger(self, entries):
        (self.project / al.LEDGER_NAME).write_text(json.dumps({
            "schema_version": al.SCHEMA_VERSION,
            "project": "test",
            "entries": entries,
        }), encoding="utf-8")

    def entry(self, path, **overrides):
        base = {"path": path, "kind": "texture", "origin": "self-made",
                "tool": "", "model": "", "license": "own",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(overrides)
        return base

    def test_report_refuses_symlink_output(self):
        self.write_asset("assets/hero.png")
        self.init()
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--license", "own"])
        victim = self.project / "victim.txt"
        victim.write_text("SECRET", encoding="utf-8")
        os.symlink(victim, self.project / "CREDITS.md")
        code = al.main(["report", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(victim.read_text(encoding="utf-8"), "SECRET")
        # Nothing else was written either (pre-check before any write).
        self.assertFalse((self.project / "AUDIT.md").exists())

    def test_export_csv_and_ledger_save_refuse_symlink(self):
        self.write_asset("assets/hero.png")
        ledger_path = self.init()
        victim = self.project / "victim.txt"
        victim.write_text("SECRET", encoding="utf-8")
        os.symlink(victim, self.project / "asset-ledger.csv")
        code = al.main(["export-csv", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(victim.read_text(encoding="utf-8"), "SECRET")
        # Ledger itself replaced by a symlink to a valid ledger:
        # loading works, but saving through the link must be refused.
        valid = json.dumps({"schema_version": al.SCHEMA_VERSION,
                            "project": "test", "entries": []})
        victim.write_text(valid, encoding="utf-8")
        ledger_path.unlink()
        os.symlink(victim, ledger_path)
        code = al.main(["add", "assets/hero.png",
                        "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(victim.read_text(encoding="utf-8"), valid)

    def test_glob_starstar_cap_and_cache(self):
        self.assertIs(al.glob_to_regex("assets/**"),
                      al.glob_to_regex("assets/**"))
        with self.assertRaises(al.LedgerError):
            al.glob_to_regex("**/**/**/**/x.png")
        self.init()
        code = al.main(["add", "**/**/**/**/x.png",
                        "--project", str(self.project)])
        self.assertEqual(code, 2)
        code = al.main(["scan", str(self.project),
                        "--exclude", "**/**/**/**"])
        self.assertEqual(code, 2)

    def test_entry_path_escape_rejected_everywhere(self):
        for bad in ("../outside.png", "assets/../../x.png",
                    "/etc/hostname", "C:/windows/x.png",
                    "..\\outside.png"):
            self.write_ledger([self.entry(bad)])
            self.assertEqual(al.main(["scan", str(self.project)]), 2, bad)
            self.assertEqual(al.main(["report", str(self.project)]), 2, bad)
        self.write_ledger([])
        code = al.main(["add", "../../etc/**",
                        "--project", str(self.project)])
        self.assertEqual(code, 2)
        csv_path = self.project / "import.csv"
        csv_path.write_text(
            "path,kind,origin,license\n../x.png,texture,self-made,own\n",
            encoding="utf-8")
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(self.ledger()["entries"], [])

    def test_entry_path_backslashes_normalized(self):
        self.write_asset("assets/hero.png")
        self.write_ledger([self.entry("assets\\hero.png")])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_csv_formula_escape_leading_whitespace(self):
        for raw in (" =2+5", "\t=2+5", "  +cmd", "\t@sum", " -1+1"):
            cell = al._csv_cell(raw)
            self.assertTrue(cell.startswith("'"), raw)
            self.assertEqual(al._uncsv_cell(cell), raw)
        self.assertEqual(al._csv_cell(" plain text"), " plain text")


class TestWindowsFixes(LedgerTestCase):
    """Regressions for Windows conditions reproduced on Linux."""

    def write_ledger(self, entries):
        (self.project / al.LEDGER_NAME).write_text(json.dumps({
            "schema_version": al.SCHEMA_VERSION,
            "project": "test",
            "entries": entries,
        }), encoding="utf-8")

    def entry(self, path, **overrides):
        base = {"path": path, "kind": "model", "origin": "self-made",
                "tool": "", "model": "", "license": "own",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(overrides)
        return base

    def test_case_only_path_difference_is_not_a_failure(self):
        # NTFS: ASSETS/crate.glb and assets/Crate.GLB are one file.
        self.write_asset("assets/Crate.GLB")
        self.write_ledger([self.entry("ASSETS/crate.glb")])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_case_only_glob_difference_is_not_a_failure(self):
        self.write_asset("assets/Crate.GLB")
        self.write_ledger([self.entry("ASSETS/*.glb")])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_entry_matches_exact_first_then_case_insensitive(self):
        self.assertTrue(al.entry_matches("assets/a.png", "assets/a.png"))
        self.assertTrue(al.entry_matches("ASSETS/A.PNG", "assets/a.png"))
        self.assertTrue(al.entry_matches("Assets/**", "assets/sub/b.glb"))
        self.assertFalse(al.entry_matches("assets/a.png", "assets/b.png"))
        self.assertFalse(al.entry_matches("assets/*.png", "assets/b.glb"))

    def test_case_variant_entries_are_duplicates(self):
        self.write_asset("assets/Crate.GLB")
        self.write_ledger([self.entry("assets/Crate.GLB"),
                           self.entry("ASSETS/crate.glb")])
        ledger = al.load_ledger(self.project / al.LEDGER_NAME)
        result = al.audit(self.project, ledger)
        self.assertEqual(result["duplicate_entries"],
                         ["ASSETS/crate.glb", "assets/Crate.GLB"])
        self.assertEqual(result["unrecorded_files"], [])
        self.assertEqual(result["dangling_entries"], [])

    def test_case_variants_with_distinct_files_are_not_duplicates(self):
        # On a case-sensitive filesystem both spellings can be real,
        # distinct files; exact matches win and nothing is flagged.
        self.write_asset("assets/Crate.GLB")
        self.write_asset("ASSETS/crate.glb")
        if (self.project / "assets" / "crate.glb").exists():
            self.skipTest("filesystem is case-insensitive")
        self.write_ledger([self.entry("assets/Crate.GLB"),
                           self.entry("ASSETS/crate.glb")])
        self.assertEqual(al.main(["scan", str(self.project)]), 0)

    def test_csv_header_whitespace_keeps_columns(self):
        self.init()
        csv_path = self.project / "spaced.csv"
        csv_path.write_text(
            "path, kind, origin, license\n"
            "assets/Crate.GLB, model, self-made, MIT\n",
            encoding="utf-8")
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project)])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["kind"], "model")
        self.assertEqual(entry["license"], "MIT")

    def test_csv_duplicate_header_after_stripping_is_an_error(self):
        self.init()
        csv_path = self.project / "dup.csv"
        csv_path.write_text("path, path\nassets/a.png, assets/b.png\n",
                            encoding="utf-8")
        code = al.main(["add", "--from-csv", str(csv_path),
                        "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertEqual(self.ledger()["entries"], [])

    def test_legacy_codepage_stdout_does_not_crash_on_emoji_path(self):
        # A cp949 Windows console cannot encode the emoji in this
        # path; main() must switch output to UTF-8 instead of dying
        # with UnicodeEncodeError mid-scan.
        self.write_asset("assets/🎮게임/hero.png")
        self.init()
        raw = io.BytesIO()
        console = io.TextIOWrapper(raw, encoding="cp949")
        with contextlib.redirect_stdout(console):
            code = al.main(["scan", str(self.project)])
        console.flush()
        self.assertEqual(code, 1)  # unrecorded file, not a crash
        self.assertIn("🎮게임", raw.getvalue().decode("utf-8"))


class TestHtmlReport(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.write_asset("assets/hero.png")
        self.write_asset("assets/theme.ogg")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--origin", "ai-generated", "--tool", "GenTool",
                 "--model", "v1", "--license", "Commercial",
                 "--human-edited",
                 "--source-url", "https://example.com/hero?a=1&b=2"])
        al.main(["add", "assets/theme.ogg", "--project", str(self.project),
                 "--origin", "third-party", "--license", "CC-BY 4.0",
                 "--credit", "Music by Example"])

    def html_text(self):
        return (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")

    def test_html_single_file_with_all_sections(self):
        code = al.main(["report", str(self.project), "--format", "html"])
        self.assertEqual(code, 0)
        text = self.html_text()
        self.assertTrue(text.startswith("<!DOCTYPE html>"))
        for needle in ("Not legal advice", "Audit result", "PASS",
                       "AI disclosure summary", "GenTool",
                       "Ledger entries: 2", "assets/hero.png",
                       "Music by Example", "CC-BY 4.0",
                       "prefers-color-scheme: dark"):
            self.assertIn(needle, text)
        # Markdown outputs are not written in html mode.
        for name in ("STEAM_AI_DISCLOSURE.md", "CREDITS.md", "AUDIT.md"):
            self.assertFalse((self.project / name).exists(), name)

    def test_html_entries_table_headers_not_crushed(self):
        # Regression: the ten-column entries table squeezed short
        # columns so headers wrapped mid-word (model -> mod/el,
        # human_edited -> human_e/dited) even at desktop width.
        al.main(["report", str(self.project), "--format", "html"])
        text = self.html_text()
        self.assertIn('<div class="table-wrap">'
                      '<table class="entries"><colgroup>', text)
        self.assertIn("table.entries { min-width: 68rem; "
                      "table-layout: fixed; }", text)
        self.assertIn("white-space: nowrap", text)
        self.assertIn(".table-wrap { overflow-x: auto;", text)
        for field in al.ENTRY_FIELDS:
            self.assertIn(f"<th>{field}</th>", text)
        # Column shares cover the full table width.
        shares = [float(s) for s in
                  re.findall(r'<col style="width:([\d.]+)%">', text)]
        self.assertEqual(len(shares), len(al.ENTRY_FIELDS))
        self.assertAlmostEqual(sum(shares), 100.0, delta=0.5)

    def test_html_no_external_resources_or_scripts(self):
        al.main(["report", str(self.project), "--format", "html"])
        text = self.html_text()
        self.assertNotIn("<script", text)
        self.assertNotIn("<link", text)
        self.assertNotIn("<img", text)
        self.assertNotIn("src=", text)
        self.assertIn("<style>", text)

    def test_html_escapes_ledger_values(self):
        data = self.ledger()
        data["project"] = '<script>alert("x")</script>'
        data["entries"][0]["notes"] = '<img src=x onerror="pwn"> & "q"'
        data["entries"][0]["license"] = "<b>Bold</b>"
        data["entries"][0]["source_url"] = "javascript:alert(1)"
        (self.project / al.LEDGER_NAME).write_text(
            json.dumps(data), encoding="utf-8")
        self.assertEqual(
            al.main(["report", str(self.project), "--format", "html"]), 0)
        text = self.html_text()
        self.assertNotIn("<script>alert", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<img src=x", text)
        self.assertIn("&lt;img", text)
        self.assertNotIn("<b>Bold</b>", text)
        # Non-http(s) source URLs are plain text, never a link target.
        self.assertNotIn('href="javascript:', text)
        self.assertIn("javascript:alert(1)", text)

    def test_html_http_source_url_linked_and_escaped(self):
        al.main(["report", str(self.project), "--format", "html"])
        text = self.html_text()
        self.assertIn(
            'href="https://example.com/hero?a=1&amp;b=2"', text)

    def test_html_fail_writes_file_and_exits_1(self):
        self.write_asset("assets/unrecorded.png")
        code = al.main(["report", str(self.project), "--format", "html"])
        self.assertEqual(code, 1)
        text = self.html_text()
        self.assertIn("FAIL", text)
        self.assertIn("assets/unrecorded.png", text)

    def test_html_no_ai_entries(self):
        data = self.ledger()
        data["entries"] = [e for e in data["entries"]
                           if e["origin"] not in al.AI_ORIGINS]
        (self.project / al.LEDGER_NAME).write_text(
            json.dumps(data), encoding="utf-8")
        (self.project / "assets/hero.png").unlink()
        self.assertEqual(
            al.main(["report", str(self.project), "--format", "html"]), 0)
        self.assertIn("No AI-generated or AI-assisted assets",
                      self.html_text())

    def test_default_format_still_markdown(self):
        self.assertEqual(al.main(["report", str(self.project)]), 0)
        self.assertTrue((self.project / "AUDIT.md").exists())
        self.assertFalse((self.project / al.HTML_REPORT_NAME).exists())

    def test_html_out_dir_and_symlink_refusal(self):
        out = self.project / "out"
        code = al.main(["report", str(self.project), "--format", "html",
                        "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertTrue((out / al.HTML_REPORT_NAME).exists())
        target = self.project / "elsewhere.html"
        target.write_text("keep me", encoding="utf-8")
        link = self.project / al.HTML_REPORT_NAME
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not available")
        code = al.main(["report", str(self.project), "--format", "html"])
        self.assertEqual(code, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me")

    def test_invalid_format_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                al.main(["report", str(self.project),
                         "--format", "pdf"])
        self.assertEqual(ctx.exception.code, 2)


class TestJsonReport(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.write_asset("assets/hero.png")
        self.write_asset("assets/theme.ogg")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--origin", "ai-generated", "--tool", "GenTool",
                 "--model", "v1", "--license", "Commercial",
                 "--human-edited"])
        al.main(["add", "assets/theme.ogg", "--project", str(self.project),
                 "--origin", "third-party", "--license", "CC-BY-4.0",
                 "--credit", "Music by Example"])

    def json_report(self):
        return json.loads(
            (self.project / al.JSON_REPORT_NAME).read_text(
                encoding="utf-8"))

    def test_json_single_file_with_all_sections(self):
        code = al.main(["report", str(self.project), "--format", "json"])
        self.assertEqual(code, 0)
        data = self.json_report()
        self.assertEqual(data["schema_version"],
                         al.JSON_REPORT_SCHEMA_VERSION)
        self.assertEqual(data["tool"],
                         {"name": "godot-asset-ledger",
                          "version": al.VERSION})
        self.assertIn("generated_on", data)
        self.assertIn("Not legal advice", data["disclaimer"])
        audit = data["audit"]
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["problem_count"], 0)
        self.assertEqual(audit["assets_found"], 2)
        self.assertEqual(audit["entries"], 2)
        self.assertEqual(audit["unrecorded_files"], [])
        stats = data["statistics"]
        self.assertEqual(stats["entries"], 2)
        self.assertEqual(stats["ai_entries"], 1)
        self.assertEqual(stats["coverage"], 1.0)
        ai = data["ai_disclosure"]
        self.assertTrue(ai["has_ai_content"])
        self.assertEqual(ai["total_ai_entries"], 1)
        self.assertEqual(len(ai["groups"]), 1)
        group = ai["groups"][0]
        self.assertEqual(group["kind"], "texture")
        self.assertEqual(group["tool"], "GenTool")
        self.assertEqual(group["models"], ["v1"])
        self.assertEqual(group["ai_generated"], 1)
        self.assertEqual(group["ai_assisted"], 0)
        self.assertEqual(group["human_edited"], 1)
        self.assertEqual(group["paths"], ["assets/hero.png"])
        self.assertIn("contentsurvey", ai["steam_content_survey_url"])
        entries = data["entries"]
        self.assertEqual([e["path"] for e in entries],
                         ["assets/hero.png", "assets/theme.ogg"])
        for entry in entries:
            self.assertEqual(tuple(entry), al.ENTRY_FIELDS)
        self.assertTrue(entries[0]["human_edited"])
        self.assertFalse(entries[1]["human_edited"])
        # Markdown/HTML outputs are not written in json mode.
        for name in ("STEAM_AI_DISCLOSURE.md", "CREDITS.md", "AUDIT.md",
                     al.HTML_REPORT_NAME):
            self.assertFalse((self.project / name).exists(), name)

    def test_json_fail_writes_file_and_exits_1(self):
        self.write_asset("assets/unrecorded.png")
        code = al.main(["report", str(self.project), "--format", "json"])
        self.assertEqual(code, 1)
        data = self.json_report()
        self.assertFalse(data["audit"]["passed"])
        self.assertEqual(data["audit"]["problem_count"], 1)
        self.assertEqual(data["audit"]["unrecorded_files"],
                         ["assets/unrecorded.png"])
        self.assertEqual(data["statistics"]["unrecorded_asset_files"], 1)

    def test_json_no_ai_entries(self):
        data = self.ledger()
        data["entries"] = [e for e in data["entries"]
                           if e["origin"] not in al.AI_ORIGINS]
        (self.project / al.LEDGER_NAME).write_text(
            json.dumps(data), encoding="utf-8")
        (self.project / "assets/hero.png").unlink()
        self.assertEqual(
            al.main(["report", str(self.project), "--format", "json"]), 0)
        ai = self.json_report()["ai_disclosure"]
        self.assertFalse(ai["has_ai_content"])
        self.assertEqual(ai["total_ai_entries"], 0)
        self.assertEqual(ai["groups"], [])

    def test_json_report_audits_once_and_stats_identical(self):
        # Regression: cmd_report ran audit(), then compute_stats ran
        # audit() again for the JSON statistics (double project walk).
        ledger = al.load_ledger(self.project / al.LEDGER_NAME)
        expected = al.compute_stats(self.project, ledger)
        result = al.audit(self.project, ledger)
        self.assertEqual(
            al.compute_stats(self.project, ledger,
                             audit_result=result),
            expected)
        calls = []
        real_audit = al.audit

        def counting_audit(*args, **kwargs):
            calls.append(args)
            return real_audit(*args, **kwargs)

        al.audit = counting_audit
        try:
            code = al.main(["report", str(self.project),
                            "--format", "json"])
        finally:
            al.audit = real_audit
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.json_report()["statistics"], expected)

    def test_json_out_dir_and_symlink_refusal(self):
        out = self.project / "out"
        code = al.main(["report", str(self.project), "--format", "json",
                        "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertTrue((out / al.JSON_REPORT_NAME).exists())
        target = self.project / "elsewhere.json"
        target.write_text("keep me", encoding="utf-8")
        link = self.project / al.JSON_REPORT_NAME
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not available")
        code = al.main(["report", str(self.project), "--format", "json"])
        self.assertEqual(code, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me")


class TestScanGithubFormat(LedgerTestCase):
    def run_scan(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = al.main(["scan", str(self.project), *extra])
        return code, out.getvalue()

    def test_github_format_error_annotations(self):
        self.init()
        self.write_asset("assets/recorded.png")
        self.write_asset("assets/unrecorded.ogg")
        al.main(["add", "assets/recorded.png", "--project",
                 str(self.project), "--origin", "ai-generated"])
        data = self.ledger()
        data["entries"].append(al.new_entry(
            "assets/gone.glb", origin="third-party", license_="CC0"))
        data["entries"].append(al.new_entry(
            "assets/gone.glb", origin="third-party", license_="CC0"))
        al.save_ledger(self.project / al.LEDGER_NAME, data)

        code, out = self.run_scan("--format", "github")
        self.assertEqual(code, 1)
        lines = out.strip().splitlines()
        # Problems are ::error; the two "CC0" entries also draw a
        # license-spelling ::warning (suggesting CC0-1.0).
        self.assertTrue(all(line.startswith(("::error ", "::warning "))
                            for line in lines))
        self.assertIn(
            "::warning file=assets/gone.glb,"
            "title=License spelling::ledger entry assets/gone.glb "
            "license 'CC0' looks like a misspelling of 'CC0-1.0'",
            lines)
        self.assertIn(
            "::error file=assets/unrecorded.ogg,"
            "title=Unrecorded asset file::"
            "assets/unrecorded.ogg is not recorded in the asset ledger",
            lines)
        self.assertIn(
            "::error file=assets/recorded.png,"
            "title=Ledger entry with empty license::"
            "ledger entry assets/recorded.png has an empty license",
            lines)
        self.assertIn(
            "::error file=assets/recorded.png,"
            "title=AI entry missing tool or model::"
            "AI ledger entry assets/recorded.png is missing its "
            "tool or model",
            lines)
        self.assertIn(
            "::error file=assets/gone.glb,"
            "title=Ledger entry pointing at a missing file::"
            "ledger entry assets/gone.glb points at a missing file",
            lines)
        self.assertIn(
            "::error file=assets/gone.glb,"
            "title=Duplicate ledger entry::"
            "ledger entry assets/gone.glb is recorded more than once",
            lines)

    def test_github_format_clean_scan_notice(self):
        self.init()
        self.write_asset("assets/hero.png")
        al.main(["add", "assets/hero.png", "--project", str(self.project),
                 "--license", "Own work"])
        code, out = self.run_scan("--format", "github")
        self.assertEqual(code, 0)
        self.assertEqual(
            out.strip(),
            "::notice title=Asset ledger scan::OK, no problems "
            "(1 asset file(s), 1 ledger entry)")

    @unittest.skipIf(os.name == "nt", "Windows cannot create these names")
    def test_github_format_escapes_special_chars(self):
        self.init()
        # Comma/colon/percent in a file name must not break the
        # workflow-command property parsing.
        self.write_asset("assets/a,b:c%d.png")
        code, out = self.run_scan("--format", "github")
        self.assertEqual(code, 1)
        self.assertIn("file=assets/a%2Cb%3Ac%25d.png", out)
        self.assertIn("assets/a,b:c%25d.png is not recorded", out)

    def test_github_format_glob_entry_has_no_file_property(self):
        self.init()
        al.main(["add", "assets/textures/**", "--project",
                 str(self.project), "--origin", "third-party"])
        code, out = self.run_scan("--format", "github")
        self.assertEqual(code, 1)
        self.assertIn(
            "::error title=Ledger entry with empty license::"
            "ledger entry assets/textures/** has an empty license",
            out)
        self.assertNotIn("file=assets/textures/**", out)

    def test_json_flag_and_format_json_still_work(self):
        self.init()
        self.write_asset("assets/unrecorded.ogg")
        for extra in (["--json"], ["--format", "json"]):
            code, out = self.run_scan(*extra)
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertEqual(result["unrecorded_files"],
                             ["assets/unrecorded.ogg"])

    def test_json_flag_conflicts_with_format_github(self):
        self.init()
        code, _ = self.run_scan("--json", "--format", "github")
        self.assertEqual(code, 2)

    def test_invalid_scan_format_rejected(self):
        self.init()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                al.main(["scan", str(self.project),
                         "--format", "sarif"])
        self.assertEqual(ctx.exception.code, 2)


class TestMergeDiff(LedgerTestCase):
    def entry(self, path, **kw):
        base = {"path": path, "kind": "texture", "origin": "self-made",
                "tool": "", "model": "", "license": "CC0-1.0",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(kw)
        return base

    def write_ledger(self, name, entries):
        path = self.project / name
        path.write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")
        return path

    def setUp(self):
        super().setUp()
        self.init()
        self.write_ledger(al.LEDGER_NAME, [
            self.entry("assets/hero.png"),
            self.entry("assets/old.png"),
        ])

    def run_cmd(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = al.main(argv)
        return code, out.getvalue()

    def test_merge_adds_skips_and_keeps_conflicts(self):
        other = self.write_ledger("other.json", [
            self.entry("assets/hero.png"),                      # identical
            self.entry("assets/old.png", license="MIT"),        # conflict
            self.entry("assets/new.png", origin="third-party"),  # added
        ])
        code, out = self.run_cmd(
            ["merge", str(other), "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("assets/new.png", out)
        self.assertIn("license: 'CC0-1.0' (kept) != 'MIT' (other)", out)
        entries = {e["path"]: e for e in self.ledger()["entries"]}
        self.assertEqual(sorted(entries), ["assets/hero.png",
                                           "assets/new.png",
                                           "assets/old.png"])
        self.assertEqual(entries["assets/old.png"]["license"], "CC0-1.0")

    def test_merge_dry_run_writes_nothing(self):
        other = self.write_ledger("other.json",
                                  [self.entry("assets/new.png")])
        before = (self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8")
        code, out = self.run_cmd(
            ["merge", str(other), "--project", str(self.project),
             "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertEqual((self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8"), before)

    def test_merge_case_only_difference_is_identical(self):
        other = self.write_ledger("other.json",
                                  [self.entry("ASSETS/Hero.PNG")])
        code, _out = self.run_cmd(
            ["merge", str(other), "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertEqual(len(self.ledger()["entries"]), 2)

    def test_merge_duplicate_inside_other_ledger(self):
        other = self.write_ledger("other.json", [
            self.entry("assets/new.png"),
            self.entry("assets/new.png", license="MIT"),
        ])
        code, out = self.run_cmd(
            ["merge", str(other), "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("duplicate path inside the other ledger", out)
        entries = [e for e in self.ledger()["entries"]
                   if e["path"] == "assets/new.png"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["license"], "CC0-1.0")

    def test_merge_json_and_self_merge_rejected(self):
        other = self.write_ledger("other.json",
                                  [self.entry("assets/new.png")])
        code, out = self.run_cmd(
            ["merge", str(other), "--project", str(self.project),
             "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["added"], ["assets/new.png"])
        code, _out = self.run_cmd(
            ["merge", str(self.project / al.LEDGER_NAME),
             "--project", str(self.project)])
        self.assertEqual(code, 2)

    def test_diff_reports_added_removed_changed(self):
        other = self.write_ledger("other.json", [
            self.entry("assets/hero.png", notes="repainted"),
            self.entry("assets/new.png"),
        ])
        code, out = self.run_cmd(
            ["diff", str(other), "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("added (only in the other ledger): 1", out)
        self.assertIn("removed (only in this ledger): 1", out)
        self.assertIn("notes: '' -> 'repainted'", out)
        code, out = self.run_cmd(
            ["diff", str(other), "--project", str(self.project),
             "--json"])
        data = json.loads(out)
        self.assertEqual(data["added"], ["assets/new.png"])
        self.assertEqual(data["removed"], ["assets/old.png"])
        self.assertEqual(data["changed"][0]["fields"],
                         {"notes": ["", "repainted"]})

    def test_diff_identical_exit_0_and_missing_file_exit_2(self):
        other = self.write_ledger("other.json", [
            self.entry("assets/old.png"),
            self.entry("assets/hero.png"),
        ])
        code, out = self.run_cmd(
            ["diff", str(other), "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("ledgers are identical", out)
        code, _out = self.run_cmd(
            ["diff", str(self.project / "nope.json"),
             "--project", str(self.project)])
        self.assertEqual(code, 2)


class TestStats(LedgerTestCase):
    def entry(self, path, **kw):
        base = {"path": path, "kind": "texture", "origin": "self-made",
                "tool": "", "model": "", "license": "CC0-1.0",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(kw)
        return base

    def setUp(self):
        super().setUp()
        self.init()
        # 4 asset files on disk; 3 recorded (one via glob), 1 not.
        for rel in ("assets/hero.png", "assets/rock.png",
                    "assets/tree.png", "assets/unrecorded.png",
                    "assets/theme.ogg"):
            self.write_asset(rel)
        entries = [
            self.entry("assets/hero.png", origin="ai-generated",
                       tool="Tripo", model="v2", human_edited=True),
            self.entry("assets/rock.png", origin="ai-assisted",
                       tool="Tripo", model="v2"),
            self.entry("assets/theme.ogg", kind="audio",
                       origin="third-party", license="CC-BY 4.0"),
            self.entry("assets/tree.png", license=""),
        ]
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")

    def run_cmd(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = al.main(argv)
        return code, out.getvalue()

    def test_stats_json_distributions_and_shares(self):
        code, out = self.run_cmd(
            ["stats", str(self.project), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["entries"], 4)
        self.assertEqual(data["glob_entries"], 0)
        self.assertEqual(data["by_origin"], {
            "ai-generated": 1, "ai-assisted": 1,
            "self-made": 1, "third-party": 1})
        self.assertEqual(data["by_kind"]["texture"], 3)
        self.assertEqual(data["by_kind"]["audio"], 1)
        self.assertEqual(data["by_kind"]["model"], 0)
        self.assertEqual(data["by_tool"],
                         {"Tripo": 2, "(not recorded)": 2})
        self.assertEqual(data["by_license"],
                         {"CC0-1.0": 2, "CC-BY 4.0": 1, "(empty)": 1})
        self.assertEqual(data["ai_entries"], 2)
        self.assertEqual(data["ai_share"], 0.5)
        self.assertEqual(data["human_edited"], 1)
        self.assertEqual(data["human_edited_share"], 0.25)
        self.assertEqual(data["ai_human_edited"], 1)
        self.assertEqual(data["ai_human_edited_share"], 0.5)

    def test_stats_coverage_counts_recorded_files(self):
        code, out = self.run_cmd(
            ["stats", str(self.project), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["asset_files_found"], 5)
        self.assertEqual(data["recorded_asset_files"], 4)
        self.assertEqual(data["unrecorded_asset_files"], 1)
        self.assertEqual(data["coverage"], 0.8)

    def test_stats_text_output(self):
        code, out = self.run_cmd(["stats", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("ledger entries: 4 (0 glob)", out)
        self.assertIn("ai-generated: 1 (25.0%)", out)
        self.assertIn("AI entries: 2 (50.0% of entries; "
                      "by files: 2, 40.0% of asset files)", out)
        self.assertIn("80.0% coverage, 1 unrecorded", out)

    def test_stats_glob_entry_covers_files(self):
        entries = [self.entry("assets/**", origin="third-party")]
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")
        code, out = self.run_cmd(
            ["stats", str(self.project), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["glob_entries"], 1)
        self.assertEqual(data["coverage"], 1.0)

    def test_stats_empty_ledger_no_division_by_zero(self):
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": []}), encoding="utf-8")
        code, out = self.run_cmd(
            ["stats", str(self.project), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["entries"], 0)
        self.assertEqual(data["ai_share"], 0.0)
        self.assertEqual(data["human_edited_share"], 0.0)
        self.assertEqual(data["ai_human_edited_share"], 0.0)
        self.assertEqual(data["by_tool"], {})
        self.assertEqual(data["coverage"], 0.0)
        code, out = self.run_cmd(["stats", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("AI entries: 0 (0.0% of entries; "
                      "by files: 0, 0.0% of asset files)", out)

    def test_stats_missing_ledger_exit_2(self):
        (self.project / al.LEDGER_NAME).unlink()
        code, _out = self.run_cmd(["stats", str(self.project)])
        self.assertEqual(code, 2)


class TestEntryCountWording(unittest.TestCase):
    def test_singular_and_plural(self):
        self.assertEqual(al._entry_count(0), "0 entries")
        self.assertEqual(al._entry_count(1), "1 entry")
        self.assertEqual(al._entry_count(2), "2 entries")

if __name__ == "__main__":
    unittest.main()


class TestLicenseWarnings(LedgerTestCase):
    def run_scan(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = al.main(["scan", str(self.project), *extra])
        return code, out.getvalue()

    def add_with_license(self, rel, license_):
        self.write_asset(rel)
        code = al.main(["add", rel, "--project", str(self.project),
                        "--origin", "third-party",
                        "--license", license_])
        self.assertEqual(code, 0)

    def test_near_miss_spellings_warn_but_pass(self):
        self.init()
        self.add_with_license("assets/a.png", "MIT License")
        self.add_with_license("assets/b.png", "CC BY")
        self.add_with_license("assets/c.png", "CC-BY 4.0")
        code, out = self.run_scan()
        self.assertEqual(code, 0)
        self.assertIn("license spelling warnings", out)
        self.assertIn("did you mean 'MIT'?", out)
        self.assertIn("did you mean 'CC-BY-4.0'?", out)
        self.assertIn("result: OK, no problems "
                      "(3 license warning(s))", out)

    def test_strict_license_fails_on_warnings(self):
        self.init()
        self.add_with_license("assets/a.png", "mit")
        code, out = self.run_scan("--strict-license")
        self.assertEqual(code, 1)
        self.assertIn("result: FAIL, 1 problem(s)", out)

    def test_exact_ids_expressions_and_free_form_do_not_warn(self):
        self.init()
        for i, license_ in enumerate([
                "MIT", "Apache-2.0", "CC0-1.0",
                "MIT OR Apache-2.0", "LicenseRef-Proprietary",
                "Commercial use (tool terms)",
                "All rights reserved (own work)",
                "Used with permission from the author",
                "Free asset from Kenney"]):
            self.add_with_license(f"assets/a{i}.png", license_)
        code, out = self.run_scan("--strict-license")
        self.assertEqual(code, 0)
        self.assertIn("license spelling warnings", out)
        self.assertIn("result: OK, no problems", out)
        self.assertNotIn("did you mean", out)

    def test_json_includes_license_warnings(self):
        self.init()
        self.add_with_license("assets/a.png", "SIL OFL 1.1")
        code, out = self.run_scan("--format", "json")
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result["license_warnings"], [{
            "path": "assets/a.png",
            "license": "SIL OFL 1.1",
            "suggestion": "OFL-1.1",
        }])

    def test_github_format_warning_and_strict_error(self):
        self.init()
        self.add_with_license("assets/a.png", "CC0")
        code, out = self.run_scan("--format", "github")
        self.assertEqual(code, 0)
        self.assertIn("::warning file=assets/a.png,"
                      "title=License spelling::", out)
        self.assertIn("1 license warning(s)", out)
        code, out = self.run_scan("--format", "github",
                                  "--strict-license")
        self.assertEqual(code, 1)
        self.assertIn("::error file=assets/a.png,"
                      "title=License spelling::", out)

    def test_suggestion_unit_cases(self):
        self.assertEqual(al.license_suggestion("Apache 2.0"),
                         "Apache-2.0")
        self.assertEqual(al.license_suggestion("GPLv3"),
                         "GPL-3.0-only")
        self.assertIsNone(al.license_suggestion(""))
        self.assertIsNone(al.license_suggestion("BSD-3-Clause"))

    def test_expanded_spdx_ids_do_not_warn(self):
        # Identifiers beyond the original short list (fonts, data,
        # older CC versions, source-available) are exact spellings.
        self.assertGreaterEqual(len(al.SPDX_LICENSE_IDS), 80)
        for license_ in [
                "WTFPL", "Artistic-2.0", "BSD-1-Clause",
                "BSD-4-Clause", "BlueOak-1.0.0", "curl", "FTL",
                "Libpng", "PostgreSQL", "Python-2.0", "X11",
                "CDDL-1.0", "MS-PL", "OSL-3.0", "SSPL-1.0",
                "Elastic-2.0", "BUSL-1.1",
                "CC-BY-2.5", "CC-BY-SA-2.5", "CC-BY-NC-3.0",
                "CC-PDM-1.0", "ODbL-1.0", "PDDL-1.0",
                "OFL-1.0", "Ubuntu-font-1.0", "IPA",
                "GPL-1.0-or-later", "LGPL-2.0-only",
                "AGPL-1.0-only", "GFDL-1.3-or-later"]:
            self.assertIsNone(al.license_suggestion(license_),
                              license_)

    def test_with_exception_expressions_do_not_warn(self):
        for license_ in [
                "GPL-2.0-only WITH Classpath-exception-2.0",
                "Apache-2.0 WITH LLVM-exception",
                "GPL-3.0-or-later WITH Font-exception-2.0",
                "(MIT OR GPL-2.0-only) AND "
                "GPL-2.0-only WITH Classpath-exception-2.0"]:
            self.assertIsNone(al.license_suggestion(license_),
                              license_)

    def test_new_near_miss_aliases_suggest(self):
        cases = {
            "GPL-3.0": "GPL-3.0-only",
            "GPL-3.0+": "GPL-3.0-or-later",
            "LGPL-2.1+": "LGPL-2.1-or-later",
            "AGPL-3.0": "AGPL-3.0-only",
            "BSD 4": "BSD-4-Clause",
            "CDDL": "CDDL-1.0",
            "SSPL": "SSPL-1.0",
            "Python": "Python-2.0",
            "CC PDM": "CC-PDM-1.0",
            "GFDL 1.3": "GFDL-1.3-or-later",
            "wtfpl": "WTFPL",
            "artistic 2.0": "Artistic-2.0",
        }
        for given, expected in cases.items():
            self.assertEqual(al.license_suggestion(given), expected,
                             given)


class TestRemoveUpdate(LedgerTestCase):
    def entry(self, path, **kw):
        base = {"path": path, "kind": "texture", "origin": "ai-generated",
                "tool": "GenTool", "model": "v1", "license": "MIT License",
                "credit": "Me", "source_url": "https://example.com",
                "human_edited": False, "notes": "note"}
        base.update(kw)
        return base

    def setUp(self):
        super().setUp()
        self.init()
        path = self.project / al.LEDGER_NAME
        path.write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": [self.entry("assets/hero.png"),
                         self.entry("assets/old.png"),
                         self.entry("assets/ui/**", kind="mixed")]}),
            encoding="utf-8")

    def run_cmd(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(argv)
        return code, out.getvalue(), err.getvalue()

    def paths(self):
        return [e["path"] for e in self.ledger()["entries"]]

    def test_remove_recorded_paths(self):
        code, out, _err = self.run_cmd(
            ["remove", "assets/old.png", "assets/ui/**",
             "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("removed assets/old.png", out)
        self.assertIn("removed 2 entries, 0 not found", out)
        self.assertEqual(self.paths(), ["assets/hero.png"])

    def test_remove_missing_warns_exit_1_others_still_removed(self):
        code, out, err = self.run_cmd(
            ["remove", "assets/old.png", "assets/nope.png",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("warning: not in ledger", err)
        self.assertIn("assets/nope.png", err)
        self.assertEqual(self.paths(), ["assets/hero.png", "assets/ui/**"])

    def test_remove_dry_run_writes_nothing(self):
        before = (self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8")
        code, out, _err = self.run_cmd(
            ["remove", "assets/old.png", "--dry-run",
             "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("would remove assets/old.png", out)
        self.assertIn("dry run, ledger unchanged", out)
        self.assertEqual((self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8"), before)

    def test_remove_case_insensitive_and_backslash(self):
        code, _out, _err = self.run_cmd(
            ["remove", "ASSETS\\HERO.PNG", "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertNotIn("assets/hero.png", self.paths())

    def test_remove_invalid_path_exit_2_writes_nothing(self):
        before = (self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8")
        code, _out, err = self.run_cmd(
            ["remove", "assets/old.png", "../outside.png",
             "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        self.assertEqual((self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8"), before)

    def test_update_fields_and_clear_with_empty_string(self):
        code, out, _err = self.run_cmd(
            ["update", "assets/hero.png", "--project", str(self.project),
             "--license", "MIT", "--origin", "ai-assisted",
             "--tool", "", "--credit", "", "--notes", "repainted",
             "--human-edited"])
        self.assertEqual(code, 0)
        self.assertIn("license: 'MIT License' -> 'MIT'", out)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["license"], "MIT")
        self.assertEqual(entry["origin"], "ai-assisted")
        self.assertEqual(entry["tool"], "")
        self.assertEqual(entry["credit"], "")
        self.assertEqual(entry["notes"], "repainted")
        self.assertTrue(entry["human_edited"])
        # Untouched fields keep their values.
        self.assertEqual(entry["model"], "v1")
        self.assertEqual(entry["source_url"], "https://example.com")

    def test_update_no_human_edited_and_no_change(self):
        code, out, _err = self.run_cmd(
            ["update", "assets/hero.png", "--project", str(self.project),
             "--license", "MIT License", "--no-human-edited"])
        self.assertEqual(code, 0)
        self.assertIn("no changes for assets/hero.png", out)

    def test_update_missing_path_exit_1(self):
        code, _out, err = self.run_cmd(
            ["update", "assets/nope.png", "--project", str(self.project),
             "--license", "MIT"])
        self.assertEqual(code, 1)
        self.assertIn("warning: not in ledger", err)

    def test_update_without_field_option_exit_2(self):
        code, _out, err = self.run_cmd(
            ["update", "assets/hero.png", "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("nothing to update", err)

    def test_update_rename_and_collision(self):
        code, out, _err = self.run_cmd(
            ["update", "assets/hero.png", "--project", str(self.project),
             "--new-path", "assets/hero2.png"])
        self.assertEqual(code, 0)
        self.assertIn("path: 'assets/hero.png' -> 'assets/hero2.png'", out)
        self.assertIn("assets/hero2.png", self.paths())
        code, _out, err = self.run_cmd(
            ["update", "assets/hero2.png", "--project", str(self.project),
             "--new-path", "ASSETS/OLD.PNG"])
        self.assertEqual(code, 2)
        self.assertIn("already recorded", err)
        self.assertIn("assets/hero2.png", self.paths())

    def test_update_dry_run_writes_nothing(self):
        before = (self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8")
        code, out, _err = self.run_cmd(
            ["update", "assets/hero.png", "--project", str(self.project),
             "--license", "MIT", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("would update assets/hero.png", out)
        self.assertEqual((self.project / al.LEDGER_NAME).read_text(
            encoding="utf-8"), before)

    def test_update_case_insensitive_match(self):
        code, _out, _err = self.run_cmd(
            ["update", "Assets/Hero.PNG", "--project", str(self.project),
             "--kind", "other"])
        self.assertEqual(code, 0)
        entry = [e for e in self.ledger()["entries"]
                 if e["path"] == "assets/hero.png"][0]
        self.assertEqual(entry["kind"], "other")


class TestInitScan(LedgerTestCase):
    def run_cmd(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_scan_groups_by_folder(self):
        self.write_asset("assets/textures/hero.png")
        self.write_asset("assets/textures/ground.jpg")
        self.write_asset("assets/models/crate.glb")
        self.write_asset("logo.svg")
        self.write_asset("icon.png")
        code, out, _err = self.run_cmd(
            ["init", str(self.project), "--scan"])
        self.assertEqual(code, 0)
        entries = {e["path"]: e for e in self.ledger()["entries"]}
        self.assertEqual(set(entries), {
            "assets/textures/**", "assets/models/**",
            "logo.svg", "icon.png"})
        tex = entries["assets/textures/**"]
        self.assertEqual(tex["kind"], "texture")
        self.assertEqual(tex["origin"], "third-party")
        self.assertEqual(tex["license"], "")
        self.assertIn("TODO", tex["notes"])
        self.assertIn("2 asset file(s)", tex["notes"])
        self.assertIn("covering 5 asset file(s)", out)

    def test_scan_mixed_kind_and_exclude(self):
        self.write_asset("assets/hero.png")
        self.write_asset("assets/theme.ogg")
        self.write_asset("vendor/skip.png")
        code, _out, _err = self.run_cmd(
            ["init", str(self.project), "--scan",
             "--exclude", "vendor"])
        self.assertEqual(code, 0)
        entries = self.ledger()["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["path"], "assets/**")
        self.assertEqual(entries[0]["kind"], "mixed")

    def test_scan_refuses_existing_and_force_warns(self):
        self.write_asset("assets/hero.png")
        self.init()
        code, _out, err = self.run_cmd(
            ["init", str(self.project), "--scan"])
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        code, _out, err = self.run_cmd(
            ["init", str(self.project), "--scan", "--force"])
        self.assertEqual(code, 0)
        self.assertIn("without a backup", err)
        self.assertEqual(len(self.ledger()["entries"]), 1)

    def test_scan_empty_project(self):
        code, out, _err = self.run_cmd(
            ["init", str(self.project), "--scan"])
        self.assertEqual(code, 0)
        self.assertEqual(self.ledger()["entries"], [])
        self.assertIn("covering 0 asset file(s)", out)


class TestList(LedgerTestCase):
    def entry(self, path, **kw):
        base = {"path": path, "kind": "texture", "origin": "self-made",
                "tool": "", "model": "", "license": "CC0-1.0",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(kw)
        return base

    def setUp(self):
        super().setUp()
        self.init()
        entries = [
            self.entry("assets/hero.png", origin="ai-generated",
                       tool="Tripo", model="v2",
                       license="Commercial use (tool terms)",
                       credit="Hero by Tripo",
                       attribution_required=False,
                       license_checked_on="2026-12-20"),
            self.entry("assets/rock.glb", kind="model",
                       origin="ai-assisted", tool="Meshy", model="v1",
                       license="CC-BY-SA-4.0",
                       attribution_required=True),
            self.entry("assets/theme.ogg", kind="audio",
                       origin="third-party", license="CC-BY-4.0",
                       credit="Theme by Someone",
                       attribution_required=True,
                       license_checked_on="2026-12-19"),
            self.entry("assets/tree.png", license=""),
            self.entry("assets/ui/**", kind="mixed", license="  "),
        ]
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")

    def run_cmd(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(argv)
        return code, out.getvalue(), err.getvalue()

    def list_json(self, *extra):
        code, out, _err = self.run_cmd(
            ["list", str(self.project), "--json", *extra])
        self.assertEqual(code, 0)
        return json.loads(out)

    def paths(self, data):
        return [e["path"] for e in data["entries"]]

    def test_list_all_table_and_count(self):
        code, out, _err = self.run_cmd(["list", str(self.project)])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("path"))
        self.assertIn("license", lines[0])
        self.assertIn("assets/hero.png", out)
        self.assertIn("Tripo", out)
        self.assertIn("(empty)", out)
        self.assertEqual(lines[-1], "5 entries of 5 entries shown")

    def test_list_json_count_total_entries(self):
        data = self.list_json()
        self.assertEqual(data["count"], 5)
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["entries"][0]["tool"], "Tripo")

    def test_list_origin_and_kind_filters(self):
        self.assertEqual(
            self.paths(self.list_json("--origin", "third-party")),
            ["assets/theme.ogg"])
        self.assertEqual(
            self.paths(self.list_json("--kind", "texture")),
            ["assets/hero.png", "assets/tree.png"])

    def test_list_ai_filter(self):
        data = self.list_json("--ai")
        self.assertEqual(self.paths(data),
                         ["assets/hero.png", "assets/rock.glb"])
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["total"], 5)

    def test_list_tool_and_license_substring_case_insensitive(self):
        self.assertEqual(self.paths(self.list_json("--tool", "trip")),
                         ["assets/hero.png"])
        self.assertEqual(
            self.paths(self.list_json("--license", "cc-by")),
            ["assets/rock.glb", "assets/theme.ogg"])

    def test_list_missing_license_includes_whitespace(self):
        self.assertEqual(
            self.paths(self.list_json("--missing-license")),
            ["assets/tree.png", "assets/ui/**"])

    def test_list_filters_combine_with_and(self):
        self.assertEqual(
            self.paths(self.list_json("--ai", "--kind", "model")),
            ["assets/rock.glb"])
        data = self.list_json("--ai", "--kind", "audio")
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["entries"], [])

    def test_list_no_match_table_exit_0(self):
        code, out, _err = self.run_cmd(
            ["list", str(self.project), "--tool", "NoSuchTool"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-1],
                         "0 entries of 5 entries shown")

    def test_list_contradictory_filters_exit_2(self):
        code, _out, err = self.run_cmd(
            ["list", str(self.project), "--ai",
             "--origin", "self-made"])
        self.assertEqual(code, 2)
        self.assertIn("--ai cannot be combined", err)
        code, _out, err = self.run_cmd(
            ["list", str(self.project), "--missing-license",
             "--license", "MIT"])
        self.assertEqual(code, 2)
        self.assertIn("--missing-license cannot be combined", err)

    def test_list_missing_credit_filter(self):
        self.assertEqual(
            self.paths(self.list_json("--missing-credit")),
            ["assets/rock.glb", "assets/tree.png", "assets/ui/**"])

    def test_list_attribution_required_filters(self):
        self.assertEqual(
            self.paths(self.list_json(
                "--attribution-required", "yes")),
            ["assets/rock.glb", "assets/theme.ogg"])
        self.assertEqual(
            self.paths(self.list_json(
                "--attribution-required", "no")),
            ["assets/hero.png"])
        self.assertEqual(
            self.paths(self.list_json(
                "--attribution-required", "unknown")),
            ["assets/tree.png", "assets/ui/**"])

    def test_list_missing_license_checked_on_filter(self):
        self.assertEqual(
            self.paths(self.list_json(
                "--missing-license-checked-on")),
            ["assets/rock.glb", "assets/tree.png", "assets/ui/**"])

    def test_list_evidence_filters_combine_with_and(self):
        # The scan failure set: attribution required but no credit.
        self.assertEqual(
            self.paths(self.list_json(
                "--attribution-required", "yes",
                "--missing-credit")),
            ["assets/rock.glb"])

    def test_list_missing_ledger_exit_2(self):
        code, _out, err = self.run_cmd(
            ["list", str(self.project / "nope")])
        self.assertEqual(code, 2)


class TestScanBaseline(LedgerTestCase):
    def run_scan(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(["scan", str(self.project), *extra])
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        super().setUp()
        self.baseline = self.project / "baseline.json"
        self.init()
        self.write_asset("assets/known.png")  # unrecorded problem

    def write_baseline(self, *extra):
        code, out, _err = self.run_scan(
            "--write-baseline", str(self.baseline), *extra)
        self.assertEqual(code, 0)
        return out

    def test_write_baseline_records_problems_and_exits_0(self):
        out = self.write_baseline()
        self.assertIn("wrote baseline with 1 known problem(s)", out)
        data = json.loads(self.baseline.read_text(encoding="utf-8"))
        self.assertEqual(data["problems"], [
            {"kind": "unrecorded_files", "path": "assets/known.png"}])

    def test_known_problems_do_not_fail(self):
        self.write_baseline()
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline))
        self.assertEqual(code, 0)
        self.assertIn("known problems (in baseline): 1", out)
        self.assertIn("result: OK, no new problems", out)

    def test_new_problem_fails(self):
        self.write_baseline()
        self.write_asset("assets/new.ogg")
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline))
        self.assertEqual(code, 1)
        self.assertIn("new problems (not in baseline): 1", out)
        self.assertIn("unrecorded_files: assets/new.ogg", out)
        self.assertIn("FAIL, 1 new problem(s)", out)

    def test_resolved_problem_reported(self):
        self.write_baseline()
        al.main(["add", "assets/known.png", "--project",
                 str(self.project), "--license", "MIT"])
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline))
        self.assertEqual(code, 0)
        self.assertIn("resolved problems", out)
        self.assertIn("unrecorded_files: assets/known.png", out)
        self.assertIn("1 resolved", out)

    def test_baseline_json_structure(self):
        self.write_baseline()
        self.write_asset("assets/new.ogg")
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline), "--format", "json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(
            [p["path"] for p in data["baseline"]["new_problems"]],
            ["assets/new.ogg"])
        self.assertEqual(
            [p["path"] for p in data["baseline"]["known_problems"]],
            ["assets/known.png"])
        self.assertEqual(data["baseline"]["resolved_problems"], [])

    def test_baseline_github_only_new_errors(self):
        self.write_baseline()
        self.write_asset("assets/new.ogg")
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline), "--format", "github")
        self.assertEqual(code, 1)
        errors = [ln for ln in out.splitlines()
                  if ln.startswith("::error ")]
        self.assertEqual(len(errors), 1)
        self.assertIn("assets/new.ogg", errors[0])
        self.assertIn("1 known problem(s) in baseline", out)

    def test_invalid_baseline_exit_2(self):
        code, _out, err = self.run_scan(
            "--baseline", str(self.project / "nope.json"))
        self.assertEqual(code, 2)
        self.assertIn("baseline file not found", err)
        self.baseline.write_text('{"problems": [{"kind": "x"}]}',
                                 encoding="utf-8")
        code, _out, err = self.run_scan(
            "--baseline", str(self.baseline))
        self.assertEqual(code, 2)
        self.assertIn("invalid baseline file", err)

    def test_write_and_use_baseline_conflict_exit_2(self):
        code, _out, err = self.run_scan(
            "--write-baseline", str(self.baseline),
            "--baseline", str(self.baseline))
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", err)

    def test_license_warning_baseline_and_strict(self):
        al.main(["add", "assets/known.png", "--project",
                 str(self.project), "--license", "MIT License"])
        self.write_baseline()
        data = json.loads(self.baseline.read_text(encoding="utf-8"))
        self.assertEqual(data["problems"][0]["kind"],
                         "license_warning")
        # Known warning: OK even under --strict-license.
        code, _out, _err = self.run_scan(
            "--baseline", str(self.baseline), "--strict-license")
        self.assertEqual(code, 0)
        # A changed misspelling is a new problem under strict.
        al.main(["update", "assets/known.png", "--project",
                 str(self.project), "--license", "CC BY"])
        code, out, _err = self.run_scan(
            "--baseline", str(self.baseline), "--strict-license")
        self.assertEqual(code, 1)
        self.assertIn("license_warning: assets/known.png", out)
        # Without strict the new warning alone does not fail.
        code, _out, _err = self.run_scan(
            "--baseline", str(self.baseline))
        self.assertEqual(code, 0)


class TestCompletion(LedgerTestCase):
    def run_completion(self, shell):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = al.main(["completion", shell])
        return code, out.getvalue()

    def test_bash_completion(self):
        code, out = self.run_completion("bash")
        self.assertEqual(code, 0)
        self.assertIn("complete -F _godot_asset_ledger", out)
        self.assertIn("Install:", out)
        for command in ("init", "add", "scan", "report", "list",
                        "completion"):
            self.assertIn(command, out)
        # Choice values are per command: --format differs.
        self.assertIn('scan:--format) COMPREPLY=( $(compgen -W '
                      '"text json github"', out)
        self.assertIn('report:--format) COMPREPLY=( $(compgen -W '
                      '"md html json"', out)
        self.assertIn("--strict-license", out)
        self.assertNotIn("--no-no-", out)

    def test_zsh_completion(self):
        code, out = self.run_completion("zsh")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("#compdef godot-asset-ledger"))
        self.assertIn("Install:", out)
        self.assertIn("'scan:", out)
        self.assertIn("--origin", out)
        self.assertIn("(ai-generated ai-assisted self-made "
                      "third-party)", out)
        self.assertNotIn("--no-no-", out)

    def test_powershell_completion(self):
        code, out = self.run_completion("powershell")
        self.assertEqual(code, 0)
        self.assertIn("Register-ArgumentCompleter", out)
        self.assertIn("Install:", out)
        self.assertIn("'scan|--format' = @('text', 'json', 'github')",
                      out)
        self.assertIn("'report|--format' = @('md', 'html', 'json')",
                      out)
        self.assertNotIn("--no-no-", out)

    def test_completion_unknown_shell_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                al.main(["completion", "fish"])
        self.assertEqual(ctx.exception.code, 2)


class TestConfigFile(LedgerTestCase):
    def write_config(self, data):
        path = self.project / al.CONFIG_NAME
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def add_asset(self, rel, license_="MIT"):
        self.write_asset(rel)
        code = al.main(["add", rel, "--project", str(self.project),
                        "--origin", "third-party",
                        "--license", license_])
        self.assertEqual(code, 0)

    def test_scan_config_exclude_and_strict_license(self):
        self.init()
        self.add_asset("assets/hero.png", "MIT License")
        self.write_asset("vendor/pack/unrecorded.png")
        self.write_config({"exclude": ["vendor/**"],
                           "strict_license": True})
        code, out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 1)
        self.assertNotIn("vendor/pack/unrecorded.png", out)
        self.assertIn("result: FAIL, 1 problem(s)", out)
        # The CLI switch overrides the config default.
        code, out, _err = self.run_cmd(
            "scan", self.project, "--no-strict-license")
        self.assertEqual(code, 0)
        self.assertIn("1 license warning(s)", out)

    def test_cli_strict_license_overrides_config_false(self):
        self.init()
        self.add_asset("assets/hero.png", "mit")
        self.write_config({"strict_license": False})
        code, _out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 0)
        code, _out, _err = self.run_cmd(
            "scan", self.project, "--strict-license")
        self.assertEqual(code, 1)

    def test_cli_exclude_extends_config_exclude(self):
        self.init()
        self.write_asset("vendor/a.png")
        self.write_asset("generated/b.png")
        self.write_config({"exclude": ["vendor"]})
        code, out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 1)
        self.assertNotIn("vendor/a.png", out)
        self.assertIn("generated/b.png", out)
        code, _out, _err = self.run_cmd(
            "scan", self.project, "--exclude", "generated")
        self.assertEqual(code, 0)

    def test_report_config_format_and_cli_override(self):
        self.init()
        self.add_asset("assets/hero.png")
        self.write_asset("vendor/unrecorded.png")
        self.write_config({"exclude": ["vendor/**"],
                           "report_format": "html"})
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        self.assertTrue(
            (self.project / "ASSET_LEDGER_REPORT.html").is_file())
        self.assertFalse((self.project / "AUDIT.md").exists())
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        self.assertTrue(
            (self.project / "ASSET_LEDGER_REPORT.json").is_file())

    def test_stats_and_init_scan_use_config_exclude(self):
        self.write_asset("assets/hero.png")
        self.write_asset("vendor/pack/a.png")
        self.write_config({"exclude": ["vendor/**"]})
        code, _out, _err = self.run_cmd(
            "init", self.project, "--scan")
        self.assertEqual(code, 0)
        self.assertEqual([e["path"] for e in self.ledger()["entries"]],
                         ["assets/**"])
        code, out, _err = self.run_cmd(
            "stats", self.project, "--json")
        self.assertEqual(code, 0)
        stats = json.loads(out)
        self.assertEqual(stats["asset_files_found"], 1)
        self.assertEqual(stats["coverage"], 1.0)

    def test_invalid_config_exit_2_with_clear_error(self):
        self.init()
        cases = [
            ("{not json", "not valid JSON"),
            ("[]", "top level must be a JSON object"),
            ({"excludes": []}, "unknown key(s): excludes"),
            ({"exclude": "vendor"}, "'exclude' must be a list"),
            ({"exclude": [""]}, "'exclude' entries must be non-empty"),
            ({"exclude": [123]}, "'exclude' entries must be non-empty"),
            ({"exclude": ["a/**/**/**/**"]},
             "invalid 'exclude' pattern"),
            ({"strict_license": "yes"},
             "'strict_license' must be true or false"),
            ({"report_format": "pdf"},
             "'report_format' must be one of: md, html, json"),
        ]
        for data, message in cases:
            with self.subTest(data=data):
                self.write_config(data)
                code, _out, err = self.run_cmd("scan", self.project)
                self.assertEqual(code, 2)
                self.assertIn("invalid config file", err)
                self.assertIn(al.CONFIG_NAME, err)
                self.assertIn(message, err)


class TestGlobFileCountsAndNoNotes(LedgerTestCase):
    """Improvement items 1-2: glob file counts, report --no-notes."""

    def make_glob_ledger(self, notes="internal memo"):
        self.init()
        for name in ("a", "b", "c"):
            self.write_asset(f"assets/gen/{name}.glb")
        code = al.main(["add", "assets/gen", "--as-glob", "--project",
                        str(self.project), "--origin", "ai-generated",
                        "--tool", "GenTool", "--model", "v1",
                        "--license", "Commercial", "--notes", notes])
        self.assertEqual(code, 0)

    def run_report(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(["report", str(self.project), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_audit_counts_glob_files(self):
        self.make_glob_ledger()
        result = al.audit(self.project, self.ledger())
        self.assertEqual(
            result["entry_file_counts"], {"assets/gen/**": 3})

    def test_disclosure_shows_covering_file_count(self):
        self.make_glob_ledger()
        code, _out, _err = self.run_report()
        self.assertEqual(code, 0)
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("1 recorded item(s), covering 3 file(s)", text)
        self.assertIn("internal memo", text)

    def test_single_file_keeps_existing_wording(self):
        self.init()
        self.write_asset("assets/hero.glb")
        self.assertEqual(al.main(
            ["add", "assets/hero.glb", "--project", str(self.project),
             "--origin", "ai-generated", "--tool", "GenTool",
             "--model", "v1", "--license", "Commercial"]), 0)
        code, _out, _err = self.run_report()
        self.assertEqual(code, 0)
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("1 recorded item(s):", text)
        self.assertNotIn("covering", text)

    def test_no_counts_keeps_existing_wording(self):
        self.make_glob_ledger()
        text = al.render_steam_disclosure(self.ledger())
        self.assertIn("1 recorded item(s):", text)
        self.assertNotIn("covering", text)

    def test_html_and_json_file_count(self):
        self.make_glob_ledger()
        code, _out, _err = self.run_report("--format", "html")
        self.assertEqual(code, 0)
        html_text = (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")
        self.assertIn("<th>Files</th>", html_text)
        self.assertIn("<td>1</td><td>3</td>", html_text)
        code, _out, _err = self.run_report("--format", "json")
        self.assertEqual(code, 0)
        data = json.loads((self.project / al.JSON_REPORT_NAME).read_text(
            encoding="utf-8"))
        group = data["ai_disclosure"]["groups"][0]
        self.assertEqual(group["items"], 1)
        self.assertEqual(group["file_count"], 3)

    def test_no_notes_omits_notes_everywhere(self):
        self.make_glob_ledger(notes="secret internal memo")
        code, _out, _err = self.run_report("--no-notes")
        self.assertEqual(code, 0)
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertNotIn("secret internal memo", text)
        code, _out, _err = self.run_report("--format", "html",
                                            "--no-notes")
        self.assertEqual(code, 0)
        html_text = (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")
        self.assertNotIn("secret internal memo", html_text)
        self.assertNotIn("<th>notes</th>", html_text)
        code, _out, _err = self.run_report("--format", "json",
                                            "--no-notes")
        self.assertEqual(code, 0)
        data = json.loads((self.project / al.JSON_REPORT_NAME).read_text(
            encoding="utf-8"))
        self.assertNotIn("notes", data["entries"][0])

    def test_todo_notes_warn_on_stderr(self):
        self.make_glob_ledger(notes="TODO: verify license 확인 필요")
        code, _out, err = self.run_report()
        self.assertEqual(code, 0)
        self.assertIn("warning:", err)
        self.assertIn("--no-notes", err)
        # With --no-notes the marker never reaches the report: no warning.
        code, _out, err = self.run_report("--no-notes")
        self.assertEqual(code, 0)
        self.assertNotIn("warning:", err)

    def test_plain_notes_no_warning(self):
        self.make_glob_ledger(notes="reviewed and approved")
        code, _out, err = self.run_report()
        self.assertEqual(code, 0)
        self.assertNotIn("warning:", err)


class TestStatsByFileEmptyGlobShowPath(LedgerTestCase):
    """Improvement items 4 (stats by files), 5 (empty glob warning),
    6 (project path display)."""

    def entry(self, path, **kw):
        base = {"path": path, "kind": "texture", "origin": "self-made",
                "tool": "", "model": "", "license": "CC0-1.0",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(kw)
        return base

    def write_ledger(self, entries):
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def make_glob_project(self):
        self.init()
        for rel in ("assets/ai/a.png", "assets/ai/b.png",
                    "assets/ai/c.png", "assets/own.png"):
            self.write_asset(rel)
        self.write_ledger([
            self.entry("assets/ai/**", origin="ai-generated",
                       tool="Tripo", model="v2"),
            self.entry("assets/own.png"),
        ])

    def test_stats_by_file_json_and_text(self):
        self.make_glob_project()
        code, out, _err = self.run_cmd("stats", self.project, "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        # Entry basis: 1 of 2 entries is AI (50%); file basis: 3 of
        # 4 asset files (75%).
        self.assertEqual(data["ai_share"], 0.5)
        self.assertEqual(data["by_file"]["ai-generated"], 3)
        self.assertEqual(data["by_file"]["self-made"], 1)
        self.assertEqual(data["by_file"]["third-party"], 0)
        self.assertEqual(data["ai_files"], 3)
        self.assertEqual(data["ai_file_share"], 0.75)
        code, out, _err = self.run_cmd("stats", self.project)
        self.assertEqual(code, 0)
        self.assertIn("ai-generated: 1 (50.0%) (by files: 3, 75.0%)",
                      out)
        self.assertIn("AI entries: 1 (50.0% of entries; "
                      "by files: 3, 75.0% of asset files)", out)

    def test_stats_by_file_no_glob_matches_entry_basis(self):
        self.init()
        self.write_asset("assets/hero.png")
        self.write_ledger([self.entry(
            "assets/hero.png", origin="ai-generated",
            tool="Tripo", model="v2")])
        code, out, _err = self.run_cmd("stats", self.project, "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["ai_files"], 1)
        self.assertEqual(data["ai_file_share"], data["ai_share"])

    def make_empty_glob_project(self):
        self.init()
        self.write_asset("assets/hero.png")
        self.write_asset("downloads/readme.txt")  # not an asset file
        self.write_ledger([
            self.entry("assets/hero.png"),
            self.entry("downloads/**", kind="mixed",
                       origin="third-party"),
        ])

    def test_empty_glob_warns_but_exits_0(self):
        self.make_empty_glob_project()
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["empty_entries"], ["downloads/**"])
        self.assertEqual(result["dangling_entries"], [])
        code, out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 0)
        self.assertIn("entries matching no asset files", out)
        self.assertIn("downloads/**", out)
        self.assertIn("result: OK, no problems "
                      "(1 entry matching no asset files)", out)
        code, out, _err = self.run_cmd(
            "scan", self.project, "--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["empty_entries"],
                         ["downloads/**"])
        code, out, _err = self.run_cmd(
            "scan", self.project, "--format", "github")
        self.assertEqual(code, 0)
        self.assertIn("::warning title=Empty ledger entry::", out)
        self.assertIn("1 empty entry", out)

    def test_empty_glob_baseline_known_and_resolved(self):
        self.make_empty_glob_project()
        baseline = self.project / "baseline.json"
        code, _out, _err = self.run_cmd(
            "scan", self.project, "--write-baseline", baseline)
        self.assertEqual(code, 0)
        items = json.loads(baseline.read_text(
            encoding="utf-8"))["problems"]
        self.assertIn({"kind": "empty_entries",
                       "path": "downloads/**"}, items)
        code, out, _err = self.run_cmd(
            "scan", self.project, "--baseline", baseline)
        self.assertEqual(code, 0)
        self.assertIn("known problems", out)
        # A new empty glob is a warning, not a new failing problem.
        self.write_asset("extras/note.txt")
        entries = self.ledger()["entries"] + [
            self.entry("extras/**", kind="mixed",
                       origin="third-party")]
        self.write_ledger(entries)
        code, _out, _err = self.run_cmd(
            "scan", self.project, "--baseline", baseline)
        self.assertEqual(code, 0)
        # Removing the empty entries resolves them.
        self.write_ledger([self.entry("assets/hero.png")])
        code, out, _err = self.run_cmd(
            "scan", self.project, "--baseline", baseline)
        self.assertEqual(code, 0)
        self.assertIn("resolved problems", out)

    def test_missing_single_file_still_dangling_only(self):
        self.init()
        self.write_ledger([self.entry("assets/gone.png")])
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["dangling_entries"],
                         ["assets/gone.png"])
        self.assertEqual(result["empty_entries"], [])
        code, _out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 1)

    def test_text_glob_not_empty_warning(self):
        self.init()
        self.write_asset("docs/story.txt")
        self.write_ledger([self.entry("docs/**", kind="text")])
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["empty_entries"], [])

    def test_show_path_default_folder_name_only(self):
        self.make_glob_project()
        for cmd in ("scan", "stats"):
            code, out, _err = self.run_cmd(cmd, self.project)
            self.assertEqual(code, 0)
            self.assertIn(f"project: {self.project.name}\n", out)
            self.assertNotIn(str(self.project), out)
            code, out, _err = self.run_cmd(
                cmd, self.project, "--show-path")
            self.assertEqual(code, 0)
            self.assertIn(f"project: {self.project.resolve()}\n", out)

    def test_show_path_config_and_cli_override(self):
        self.make_glob_project()
        (self.project / al.CONFIG_NAME).write_text(
            json.dumps({"show_path": True}), encoding="utf-8")
        code, out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 0)
        self.assertIn(f"project: {self.project.resolve()}\n", out)
        code, out, _err = self.run_cmd(
            "scan", self.project, "--no-show-path")
        self.assertEqual(code, 0)
        self.assertNotIn(str(self.project), out)
        (self.project / al.CONFIG_NAME).write_text(
            json.dumps({"show_path": "yes"}), encoding="utf-8")
        code, _out, err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 2)
        self.assertIn("'show_path' must be true or false", err)


class TestMixedKindBreakdown(LedgerTestCase):
    """Improvement item 3: estimated kind breakdown for mixed entries."""

    def entry(self, path, **kw):
        base = {"path": path, "kind": "mixed", "origin": "ai-generated",
                "tool": "GenTool", "model": "v1", "license": "Commercial",
                "credit": "", "source_url": "", "human_edited": False,
                "notes": ""}
        base.update(kw)
        return base

    def write_ledger(self, entries):
        (self.project / al.LEDGER_NAME).write_text(json.dumps(
            {"schema_version": al.SCHEMA_VERSION, "project": "x",
             "entries": entries}), encoding="utf-8")

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def make_mixed_project(self):
        self.init()
        for rel in ("assets/gen/a.glb", "assets/gen/b.glb",
                    "assets/gen/c.png", "assets/gen/d.png",
                    "assets/gen/e.png", "assets/gen/f.wav",
                    "assets/own.png"):
            self.write_asset(rel)
        self.write_ledger([
            self.entry("assets/gen/**"),
            self.entry("assets/own.png", kind="texture",
                       origin="self-made", tool="", model="",
                       license="CC0-1.0"),
        ])

    def test_audit_estimates_breakdown(self):
        self.make_mixed_project()
        result = al.audit(self.project, self.ledger())
        self.assertEqual(
            result["entry_kind_breakdowns"],
            {"assets/gen/**": {"texture": 3, "model": 2, "audio": 1}})
        self.assertEqual(result["entry_file_counts"]["assets/gen/**"], 6)

    def test_disclosure_html_json_show_breakdown(self):
        self.make_mixed_project()
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("mixed assets (1 recorded item(s), "
                      "covering 6 file(s): 1 AI-generated; estimated "
                      "kind breakdown by file extension: "
                      "texture 3, model 2, audio 1)", text)
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "html")
        self.assertEqual(code, 0)
        html_text = (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")
        self.assertIn("mixed (estimated: texture 3, model 2, audio 1)",
                      html_text)
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        data = json.loads((self.project / al.JSON_REPORT_NAME).read_text(
            encoding="utf-8"))
        group = data["ai_disclosure"]["groups"][0]
        self.assertEqual(group["kind"], "mixed")
        self.assertEqual(group["kind_breakdown"],
                         {"texture": 3, "model": 2, "audio": 1})
        self.assertEqual(data["schema_version"], 1)

    def test_stats_by_kind_files_splits_mixed(self):
        self.make_mixed_project()
        code, out, _err = self.run_cmd("stats", self.project, "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        # Entry basis keeps one mixed item; file basis splits it and
        # adds the self-made texture file (3 + 1).
        self.assertEqual(data["by_kind"]["mixed"], 1)
        self.assertEqual(data["by_kind_files"]["texture"], 4)
        self.assertEqual(data["by_kind_files"]["model"], 2)
        self.assertEqual(data["by_kind_files"]["audio"], 1)
        self.assertEqual(data["by_kind_files"]["mixed"], 0)
        code, out, _err = self.run_cmd("stats", self.project)
        self.assertEqual(code, 0)
        self.assertIn("texture: 1 (50.0%) (by files: 4, 57.1%)", out)
        self.assertIn("mixed: 1 (50.0%) (by files: 0, 0.0%)", out)

    def test_single_kind_unchanged(self):
        self.init()
        self.write_asset("assets/hero.glb")
        self.write_ledger([self.entry("assets/hero.glb", kind="model")])
        result = al.audit(self.project, self.ledger())
        self.assertEqual(result["entry_kind_breakdowns"], {})
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        text = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("model assets (1 recorded item(s):", text)
        self.assertNotIn("estimated kind breakdown", text)
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        data = json.loads((self.project / al.JSON_REPORT_NAME).read_text(
            encoding="utf-8"))
        self.assertEqual(
            data["ai_disclosure"]["groups"][0]["kind_breakdown"], {})
        # Without audit data the disclosure keeps the old wording.
        text = al.render_steam_disclosure(self.ledger())
        self.assertNotIn("estimated kind breakdown", text)


class TestPluginListButton(unittest.TestCase):
    """Static wiring check for the editor plugin's List button.

    The button itself is exercised headlessly in Godot; this guards
    against the wiring being dropped in an edit.
    """

    def test_list_button_wiring(self):
        plugin = (Path(__file__).resolve().parent.parent
                  / "addons" / "godot_asset_ledger" / "plugin.gd")
        text = plugin.read_text(encoding="utf-8")
        self.assertIn('_list_button.text = "List"', text)
        self.assertIn(
            "_list_button.pressed.connect(_on_list_pressed)", text)
        self.assertIn('func _on_list_pressed() -> void:\n'
                      '\t_run_command("list")', text)
        self.assertIn("_list_button.disabled = disabled", text)

class TestSurrogateAndAtomicWrites(LedgerTestCase):
    """Fuzz-audit 2026-12-19: lone surrogates must not crash or
    destroy the existing ledger file."""

    def write_raw_ledger(self, text):
        path = self.project / al.LEDGER_NAME
        path.write_text(text, encoding="utf-8")
        return path

    def run_cmd(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_lone_surrogate_in_entry_path_rejected_exit_2(self):
        path = self.write_raw_ledger(
            '{"schema_version":1,"project":"repro","entries":['
            '{"path":"\\ud800.png","kind":"texture",'
            '"origin":"self-made","license":"MIT"}]}')
        before = path.read_bytes()
        for argv in (["scan", str(self.project)],
                     ["export-csv", str(self.project)],
                     ["report", str(self.project)]):
            code, _out, err = self.run_cmd(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("surrogate", err.lower(), argv)
            self.assertNotIn("Traceback", err, argv)
        self.assertEqual(path.read_bytes(), before)

    def test_lone_surrogate_in_notes_rejected_and_ledger_kept(self):
        path = self.write_raw_ledger(
            '{"schema_version":1,"project":"repro","entries":['
            '{"path":"assets/hero.png","kind":"texture",'
            '"origin":"self-made","license":"MIT",'
            '"notes":"bad \\udfff"},'
            '{"path":"assets/old.png","kind":"texture",'
            '"origin":"self-made","license":"MIT"}]}')
        before = path.read_bytes()
        self.assertGreater(len(before), 0)
        code, _out, err = self.run_cmd(
            ["remove", "assets/old.png", "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("surrogate", err.lower())
        # The data-loss bug: the ledger must not be truncated.
        self.assertEqual(path.read_bytes(), before)

    def test_lone_surrogate_in_project_name_rejected(self):
        self.write_raw_ledger(
            '{"schema_version":1,"project":"bad \\ud800","entries":[]}')
        code, _out, err = self.run_cmd(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("surrogate", err.lower())

    def test_lone_surrogate_in_config_rejected_exit_2(self):
        self.init()
        config = self.project / al.CONFIG_NAME
        config.write_text(
            '{"exclude": ["bad \\ud800/**"]}', encoding="utf-8")
        before = config.read_bytes()
        code, _out, err = self.run_cmd(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("surrogate", err.lower())
        self.assertIn("config.exclude[0]", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(config.read_bytes(), before)

    def test_lone_surrogate_in_config_key_rejected_exit_2(self):
        self.init()
        (self.project / al.CONFIG_NAME).write_text(
            '{"bad \\udfff": true}', encoding="utf-8")
        code, _out, err = self.run_cmd(["scan", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("surrogate", err.lower())
        self.assertIn("config key", err)

    def test_lone_surrogate_in_baseline_rejected_exit_2(self):
        self.init()
        baseline = self.project / "baseline.json"
        baseline.write_text(
            '{"schema_version":1,"problems":['
            '{"kind":"unrecorded_files","path":"bad \\ud800.png"}]}',
            encoding="utf-8")
        before = baseline.read_bytes()
        code, _out, err = self.run_cmd(
            ["scan", str(self.project), "--baseline", str(baseline)])
        self.assertEqual(code, 2)
        self.assertIn("surrogate", err.lower())
        self.assertIn("baseline.problems[0].path", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(baseline.read_bytes(), before)

    def test_valid_surrogate_pair_in_config_and_baseline_accepted(self):
        self.init()
        (self.project / al.CONFIG_NAME).write_text(
            '{"exclude": ["ok \\ud83d\\ude00/**"]}', encoding="utf-8")
        baseline = self.project / "baseline.json"
        baseline.write_text(
            '{"schema_version":1,"problems":['
            '{"kind":"unrecorded_files",'
            '"path":"ok \\ud83d\\ude00.png"}]}', encoding="utf-8")
        code, _out, _err = self.run_cmd(
            ["scan", str(self.project), "--baseline", str(baseline)])
        self.assertEqual(code, 0)

    def test_valid_surrogate_pair_still_accepted(self):
        # A proper pair in JSON is one astral character, not lone.
        self.write_asset("assets/hero.png")
        self.write_raw_ledger(
            '{"schema_version":1,"project":"ok \\ud83d\\ude00",'
            '"entries":[{"path":"assets/hero.png","kind":"texture",'
            '"origin":"self-made","license":"MIT",'
            '"notes":"\\ud83d\\ude00"}]}')
        code, _out, _err = self.run_cmd(["scan", str(self.project)])
        self.assertEqual(code, 0)

    def test_write_encode_failure_keeps_existing_file(self):
        target = self.project / "out.txt"
        target.write_text("ORIGINAL", encoding="utf-8")
        with self.assertRaises(al.LedgerError):
            al.write_text_no_symlink(target, "bad \ud800 text")
        self.assertEqual(target.read_text(encoding="utf-8"), "ORIGINAL")
        # No temporary files left behind.
        self.assertEqual(
            [p.name for p in self.project.iterdir()], ["out.txt"])

    def test_atomic_write_replaces_and_preserves_mode(self):
        target = self.project / "out.txt"
        target.write_text("old", encoding="utf-8")
        os.chmod(target, 0o640)
        al.write_text_no_symlink(target, "new\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "new\n")
        if os.name != "nt":  # Windows only has a read-only bit
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o640)
        self.assertEqual(
            [p.name for p in self.project.iterdir()], ["out.txt"])

    def test_atomic_write_new_file_and_csv_newline(self):
        target = self.project / "sub" / "out.csv"
        target.parent.mkdir()
        al.write_text_no_symlink(target, "a,b\r\n1,2\r\n", newline="")
        self.assertEqual(target.read_bytes(), b"a,b\r\n1,2\r\n")


class TestWalkProjectPaths(LedgerTestCase):
    """walk_project relative paths (string-prefix computation).

    Output must stay identical to the old Path.relative_to version:
    POSIX-style, sorted, default dirs excluded, extra excludes
    applied to files and directories alike.
    """

    def setUp(self):
        super().setUp()
        for rel in ("top.png", "assets/hero.png", "assets/deep/bgm.ogg",
                    "assets/deep/notes.txt", "vendor/lib.png",
                    "a/vendor/nested.png", ".godot/cache.png",
                    ".git/objects/blob.png"):
            self.write_asset(rel)

    def test_walk_output_identity(self):
        assets, all_files = al.walk_project(self.project)
        self.assertEqual(assets, [
            "a/vendor/nested.png", "assets/deep/bgm.ogg",
            "assets/hero.png", "top.png", "vendor/lib.png"])
        self.assertEqual(all_files, [
            "a/vendor/nested.png", "assets/deep/bgm.ogg",
            "assets/deep/notes.txt", "assets/hero.png", "top.png",
            "vendor/lib.png"])

    def test_walk_excludes_plain_name_any_depth(self):
        assets, all_files = al.walk_project(self.project, ["vendor"])
        self.assertEqual(assets, ["assets/deep/bgm.ogg",
                                  "assets/hero.png", "top.png"])
        self.assertNotIn("a/vendor/nested.png", all_files)

    def test_walk_excludes_glob(self):
        assets, _all = al.walk_project(self.project, ["assets/deep/**"])
        self.assertNotIn("assets/deep/bgm.ogg", assets)
        self.assertIn("assets/hero.png", assets)

    def test_walk_trailing_slash_and_dot_roots(self):
        expected = al.walk_project(self.project)
        self.assertEqual(
            al.walk_project(Path(str(self.project) + os.sep)), expected)
        cwd = os.getcwd()
        try:
            os.chdir(self.project)
            self.assertEqual(al.walk_project(Path(".")), expected)
            self.assertEqual(al.walk_project(Path("./assets")),
                             (["deep/bgm.ogg", "hero.png"],
                              ["deep/bgm.ogg", "deep/notes.txt",
                               "hero.png"]))
        finally:
            os.chdir(cwd)


class TestGlobCandidateNarrowing(LedgerTestCase):
    """Glob literal-prefix candidate narrowing (bottleneck 2b).

    Narrowed matching must return exactly what matching every path
    against every glob returned before, including case-insensitive
    (Windows) spellings and the exotic-i fallback.
    """

    PATHS = sorted([
        "Assets/Hero.PNG",
        "assets/cat0/pack000/file000.png",
        "assets/cat0/pack000/file001.glb",
        "assets/cat0/pack001/file000.png",
        "assets/cat1/pack000/file000.png",
        "assets/hero.png",
        "assets/notes/readme.txt",
        "images/icon.png",
        "images/İstanbul.png",
        "images/ıspanak.png",
        "sounds/bgm.ogg",
        "자산/그림.png",
    ])

    PATTERNS = [
        "assets/cat0/**",
        "ASSETS/**",
        "assets/cat*/**",
        "assets/*.png",
        "assets/her?.png",
        "assets/[h]ero.png",
        "**/*.png",
        "images/**",
        "images/İ*",
        "자산/**",
        "nomatch/**",
        "assets/notes/**",
    ]

    def test_narrowed_matches_equal_brute_force(self):
        index = al._GlobCandidates(self.PATHS)
        for pattern in self.PATTERNS:
            brute = [p for p in self.PATHS
                     if al.entry_matches(pattern, p)]
            exact = al.glob_to_regex(pattern)
            folded = al.glob_to_regex(pattern, ignore_case=True)
            narrowed = [p for p in index.candidates(pattern)
                        if exact.match(p) or folded.match(p)]
            self.assertEqual(narrowed, brute, pattern)

    def test_candidates_actually_narrow_and_fall_back(self):
        index = al._GlobCandidates(self.PATHS)
        narrowed = index.candidates("assets/cat0/**")
        self.assertLess(len(narrowed), len(self.PATHS))
        self.assertIn("assets/cat0/pack000/file000.png", narrowed)
        # No literal prefix: nothing to narrow by.
        self.assertEqual(index.candidates("**/*.png"), self.PATHS)
        # Exotic-i paths present + i in prefix: full-list fallback so
        # the case-insensitive match cannot be missed.
        self.assertEqual(index.candidates("images/**"), self.PATHS)
        self.assertEqual(al._glob_literal_prefix("assets/cat*/**"),
                         "assets/cat")
        self.assertEqual(al._glob_literal_prefix("**/*.png"), "")

    def test_audit_output_identity(self):
        for rel in ("assets/gen/a.glb", "assets/gen/b.png",
                    "assets/gen/sub/c.ogg", "Assets/Hero.PNG",
                    "docs/readme.txt", "loose.png"):
            self.write_asset(rel)
        ledger = {"entries": [
            al.new_entry("assets/gen/**", kind="mixed",
                         origin="third-party", license_="MIT"),
            al.new_entry("ASSETS/hero.png", origin="third-party",
                         license_="MIT"),
            al.new_entry("docs/**", kind="mixed",
                         origin="third-party", license_="MIT"),
            al.new_entry("missing/**", origin="third-party",
                         license_="MIT"),
        ]}
        result = al.audit(self.project, ledger)
        self.assertEqual(result["unrecorded_files"], ["loose.png"])
        self.assertEqual(result["dangling_entries"], ["missing/**"])
        self.assertEqual(result["empty_entries"], ["docs/**"])
        self.assertEqual(result["entry_file_counts"], {
            "assets/gen/**": 3,
            "ASSETS/hero.png": 1,
            "docs/**": 0,
            "missing/**": 0,
        })
        self.assertEqual(result["entry_kind_breakdowns"], {
            "assets/gen/**": {"texture": 1, "model": 1, "audio": 1},
        })


class TestFinalDisclosure(LedgerTestCase):
    """Confirmed ai-disclosure.md (ecosystem link stage 1)."""

    def setUp(self):
        super().setUp()
        self.init()
        self.write_asset("assets/hero.png")
        code = al.main(["add", "assets/hero.png", "--project",
                        str(self.project), "--origin", "ai-generated",
                        "--tool", "GenTool", "--model", "v1",
                        "--license", "Commercial",
                        "--notes", "TODO internal note"])
        self.assertEqual(code, 0)

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def final_text(self):
        return (self.project / al.FINAL_DISCLOSURE_NAME).read_text(
            encoding="utf-8")

    def test_no_answers_no_final_file(self):
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        self.assertFalse(
            (self.project / al.FINAL_DISCLOSURE_NAME).exists())
        worksheet = (self.project / "STEAM_AI_DISCLOSURE.md").read_text(
            encoding="utf-8")
        self.assertIn("- [ ]", worksheet)

    def test_confirmed_answers_write_final_without_placeholders(self):
        code, out, _err = self.run_cmd(
            "report", self.project,
            "--live-generated", "no", "--store-ai", "no")
        self.assertEqual(code, 0)
        self.assertIn(al.FINAL_DISCLOSURE_NAME, out)
        text = self.final_text()
        self.assertIn("Pre-generated AI content ships", text)
        self.assertIn("Live-generated: none.", text)
        self.assertIn("created by the developer by hand", text)
        # No worksheet leftovers, no internal notes, no paths.
        for marker in ("- [ ]", "____", "TODO", "assets/hero.png",
                       "confirm before submitting"):
            self.assertNotIn(marker, text)

    def test_live_and_store_yes_include_confirmed_text(self):
        code, _out, _err = self.run_cmd(
            "report", self.project,
            "--live-generated", "yes",
            "--guardrails", "A blocklist filter screens every "
                            "generated line before it is shown.",
            "--store-ai", "yes",
            "--store-ai-details", "Capsule background made with "
                                  "GenTool v1, edited by hand.")
        self.assertEqual(code, 0)
        text = self.final_text()
        self.assertIn("generates content with AI while it runs "
                      "(live-generated)", text)
        self.assertIn("Guardrails: A blocklist filter", text)
        self.assertIn("AI tools were used for store or marketing "
                      "materials.", text)
        self.assertIn("Capsule background made with GenTool v1", text)
        self.assertNotIn("Live-generated: none", text)

    def test_partial_or_inconsistent_answers_exit_2_no_files(self):
        cases = [
            ["--live-generated", "no"],
            ["--store-ai", "yes",
             "--store-ai-details", "Capsule made with GenTool."],
            ["--live-generated", "yes", "--store-ai", "no"],
            ["--live-generated", "no", "--store-ai", "yes"],
            ["--live-generated", "no", "--store-ai", "no",
             "--guardrails", "A filter."],
            ["--live-generated", "yes", "--store-ai", "no",
             "--guardrails", "TODO write this"],
        ]
        for extra in cases:
            code, _out, err = self.run_cmd(
                "report", self.project, *extra)
            self.assertEqual(code, 2, extra)
            self.assertTrue(err.strip(), extra)
            self.assertFalse(
                (self.project / al.FINAL_DISCLOSURE_NAME).exists(),
                extra)
            self.assertFalse(
                (self.project / "STEAM_AI_DISCLOSURE.md").exists(),
                extra)

    def test_config_answers_and_cli_override(self):
        (self.project / al.CONFIG_NAME).write_text(json.dumps({
            "live_generated": True,
            "guardrails": "A blocklist filter screens output.",
            "store_ai": False,
        }), encoding="utf-8")
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        self.assertIn("Guardrails: A blocklist filter",
                      self.final_text())
        # CLI answers override the config, including dropping the
        # config guardrails requirement with live-generated no...
        # except the config guardrails text then conflicts, which
        # is an error rather than a silent mix.
        code, _out, err = self.run_cmd(
            "report", self.project, "--live-generated", "no")
        self.assertEqual(code, 2)
        self.assertIn("guardrails", err)

    def test_invalid_config_answer_types_exit_2(self):
        for data in ({"live_generated": "yes"},
                     {"store_ai": 1},
                     {"guardrails": ["filter"]},
                     {"store_ai_details": True}):
            (self.project / al.CONFIG_NAME).write_text(
                json.dumps(data), encoding="utf-8")
            code, _out, _err = self.run_cmd("report", self.project)
            self.assertEqual(code, 2, data)

    def test_final_also_written_with_json_format(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json",
            "--live-generated", "no", "--store-ai", "no")
        self.assertEqual(code, 0)
        self.assertTrue((self.project / "ASSET_LEDGER_REPORT.json")
                        .exists())
        self.assertIn("Pre-generated AI content ships",
                      self.final_text())

    def json_disclosure(self):
        data = json.loads(
            (self.project / "ASSET_LEDGER_REPORT.json").read_text(
                encoding="utf-8"))
        return data, data["ai_disclosure"]

    def test_json_unconfirmed_answers_are_null(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        data, disclosure = self.json_disclosure()
        # Adding fields keeps schema_version at 1.
        self.assertEqual(data["schema_version"], 1)
        self.assertIsNone(disclosure["live_generated"])
        self.assertIsNone(disclosure["store_ai"])
        self.assertIsNone(disclosure["guardrails"])
        self.assertIsNone(disclosure["store_ai_details"])
        self.assertEqual(
            len(disclosure["confirm_before_submitting"]), 2)

    def test_json_confirmed_answers_carried_and_checklist_empty(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json",
            "--live-generated", "yes",
            "--guardrails", "A blocklist filter screens output.",
            "--store-ai", "yes",
            "--store-ai-details", "Capsule made with GenTool v1.")
        self.assertEqual(code, 0)
        data, disclosure = self.json_disclosure()
        self.assertEqual(data["schema_version"], 1)
        self.assertIs(disclosure["live_generated"], True)
        self.assertIs(disclosure["store_ai"], True)
        self.assertEqual(disclosure["guardrails"],
                         "A blocklist filter screens output.")
        self.assertEqual(disclosure["store_ai_details"],
                         "Capsule made with GenTool v1.")
        self.assertEqual(disclosure["confirm_before_submitting"], [])
        # Confirmed no answers are false, not null, and the text
        # fields stay null.
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json",
            "--live-generated", "no", "--store-ai", "no")
        self.assertEqual(code, 0)
        _data, disclosure = self.json_disclosure()
        self.assertIs(disclosure["live_generated"], False)
        self.assertIs(disclosure["store_ai"], False)
        self.assertIsNone(disclosure["guardrails"])
        self.assertIsNone(disclosure["store_ai_details"])
        self.assertEqual(disclosure["confirm_before_submitting"], [])

    def test_json_config_answers_carried(self):
        (self.project / al.CONFIG_NAME).write_text(json.dumps({
            "live_generated": False, "store_ai": True,
            "store_ai_details": "Trailer frames made with GenTool.",
        }), encoding="utf-8")
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        _data, disclosure = self.json_disclosure()
        self.assertIs(disclosure["live_generated"], False)
        self.assertIs(disclosure["store_ai"], True)
        self.assertEqual(disclosure["store_ai_details"],
                         "Trailer frames made with GenTool.")
        self.assertEqual(disclosure["confirm_before_submitting"], [])

    def test_no_ai_ledger_final_wording(self):
        data = self.ledger()
        data["entries"] = []
        al.save_ledger(self.project / al.LEDGER_NAME, data)
        (self.project / "assets" / "hero.png").unlink()
        code, _out, _err = self.run_cmd(
            "report", self.project,
            "--live-generated", "no", "--store-ai", "no")
        self.assertEqual(code, 0)
        text = self.final_text()
        self.assertIn("No AI-generated or AI-assisted content "
                      "ships with the game.", text)
        self.assertNotIn("Pre-generated", text)
        self.assertNotIn("Live-generated", text)
        # Live yes with no pre-generated AI must not carry a
        # blanket no-AI sentence next to the live declaration.
        code, _out, _err = self.run_cmd(
            "report", self.project,
            "--live-generated", "yes",
            "--guardrails", "A blocklist filter screens output.",
            "--store-ai", "no")
        self.assertEqual(code, 0)
        text = self.final_text()
        self.assertIn("Pre-generated: none recorded", text)
        self.assertNotIn("No AI-generated", text)


class TestItchDisclosure(LedgerTestCase):
    """ITCH_AI_DISCLOSURE.md from the same report flow as Steam."""

    def setUp(self):
        super().setUp()
        self.init()
        for rel in ("assets/hero.png", "assets/theme.ogg",
                    "assets/dialog.txt"):
            self.write_asset(rel)
        data = self.ledger()
        data["entries"] = [
            al.new_entry("assets/hero.png", origin="ai-generated",
                         tool="GenTool", model="v1",
                         license_="Commercial",
                         notes="TODO internal note"),
            al.new_entry("assets/theme.ogg", origin="ai-assisted",
                         tool="MusicTool", model="m2",
                         license_="Commercial"),
            al.new_entry("assets/dialog.txt", kind="text",
                         origin="ai-assisted", tool="TextTool",
                         model="t3", license_="Commercial"),
        ]
        al.save_ledger(self.project / al.LEDGER_NAME, data)

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def itch_text(self):
        return (self.project / al.ITCH_DISCLOSURE_NAME).read_text(
            encoding="utf-8")

    def test_report_writes_itch_file_with_mapped_categories(self):
        code, out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        self.assertIn(al.ITCH_DISCLOSURE_NAME, out)
        text = self.itch_text()
        self.assertIn("Generative AI was used: **yes**", text)
        self.assertIn("- [x] Graphics", text)
        self.assertIn("- [x] Sound", text)
        self.assertIn("- [x] Text & Dialog", text)
        self.assertIn("GenTool", text)
        self.assertIn("MusicTool", text)
        self.assertIn("TextTool", text)
        # Code cannot be derived from the ledger: confirm item,
        # not a guessed answer.
        self.assertIn("- [ ] Code — confirm", text)
        self.assertIn("--itch-code yes/no", text)
        # Not legal advice + re-check current itch.io wording.
        self.assertIn("Not legal advice", text)
        self.assertIn(al.ITCH_DISCLOSURE_URL, text)
        self.assertIn("current itch.io", text)

    def test_itch_code_yes_and_no(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--itch-code", "yes")
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("- [x] Code", text)
        self.assertIn("Graphics, Sound, Text & Dialog, Code", text)
        # Answering only --itch-code must not demand the Steam
        # confirmed answers or write the Steam final file.
        self.assertFalse(
            (self.project / al.FINAL_DISCLOSURE_NAME).exists())
        code, _out, _err = self.run_cmd(
            "report", self.project, "--itch-code", "no")
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("- [ ] Code — confirmed no", text)
        self.assertNotIn("Text & Dialog, Code", text)

    def test_no_ai_entries_code_answer_decides(self):
        data = self.ledger()
        data["entries"] = []
        al.save_ledger(self.project / al.LEDGER_NAME, data)
        for rel in ("assets/hero.png", "assets/theme.ogg",
                    "assets/dialog.txt"):
            (self.project / rel).unlink()
        # Unanswered code: no blanket no-AI claim.
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("**confirm before submitting**", text)
        self.assertNotIn("No generative AI tools were used", text)
        # Confirmed no code + no AI entries: answer no, with the
        # recorded basis stated.
        code, _out, _err = self.run_cmd(
            "report", self.project, "--itch-code", "no")
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("Generative AI was used: **no**", text)
        self.assertIn("No generative AI tools were used", text)
        # Code yes alone still means yes.
        code, _out, _err = self.run_cmd(
            "report", self.project, "--itch-code", "yes")
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("Generative AI was used: **yes**", text)
        self.assertIn("- [x] Code", text)
        self.assertIn("following areas: Code.", text)

    def test_unmapped_kinds_need_manual_category(self):
        ledger = {"schema_version": al.SCHEMA_VERSION,
                  "project": "test", "entries": [
                      al.new_entry("assets/ui.ttf", kind="font",
                                   origin="ai-generated",
                                   tool="FontTool", model="f1",
                                   license_="Commercial"),
                      al.new_entry("assets/blob.bin", kind="other",
                                   origin="ai-assisted",
                                   tool="GenTool", model="v1",
                                   license_="Commercial"),
                  ]}
        text = al.render_itch_disclosure(ledger, itch_code=False)
        self.assertIn("Generative AI was used: **yes**", text)
        self.assertIn("needing a manual category", text)
        self.assertIn("assets/ui.ttf", text)
        self.assertIn("assets/blob.bin", text)
        self.assertNotIn("- [x] Graphics", text)

    def test_mixed_entry_maps_through_kind_breakdown(self):
        ledger = {"schema_version": al.SCHEMA_VERSION,
                  "project": "test", "entries": [
                      al.new_entry("assets/gen/**", kind="mixed",
                                   origin="ai-generated",
                                   tool="GenTool", model="v1",
                                   license_="Commercial"),
                  ]}
        text = al.render_itch_disclosure(
            ledger, itch_code=False,
            entry_kind_breakdowns={
                "assets/gen/**": {"texture": 2, "audio": 1}})
        self.assertIn("- [x] Graphics", text)
        self.assertIn("- [x] Sound", text)
        self.assertNotIn("needing a manual category", text)
        # Without a breakdown the same entry is unmapped, and a
        # breakdown containing an unmapped kind stays manual.
        text = al.render_itch_disclosure(ledger, itch_code=False)
        self.assertIn("needing a manual category", text)
        text = al.render_itch_disclosure(
            ledger, itch_code=False,
            entry_kind_breakdowns={
                "assets/gen/**": {"texture": 2, "font": 1}})
        self.assertIn("- [x] Graphics", text)
        self.assertIn("needing a manual category", text)

    def test_config_itch_code_and_cli_override(self):
        (self.project / al.CONFIG_NAME).write_text(
            json.dumps({"itch_code": True}), encoding="utf-8")
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        self.assertIn("- [x] Code", self.itch_text())
        code, _out, _err = self.run_cmd(
            "report", self.project, "--itch-code", "no")
        self.assertEqual(code, 0)
        self.assertIn("- [ ] Code — confirmed no", self.itch_text())
        # Wrong config type is an error, like the Steam answers.
        (self.project / al.CONFIG_NAME).write_text(
            json.dumps({"itch_code": "yes"}), encoding="utf-8")
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 2)

    def test_json_carries_itch_disclosure(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json")
        self.assertEqual(code, 0)
        data = json.loads(
            (self.project / "ASSET_LEDGER_REPORT.json").read_text(
                encoding="utf-8"))
        self.assertEqual(data["schema_version"], 1)
        itch = data["itch_disclosure"]
        self.assertIs(itch["uses_ai"], True)
        self.assertEqual(itch["categories"], {
            "graphics": True, "sound": True,
            "text_and_dialog": True, "code": None})
        self.assertEqual(itch["ai_entries"], 3)
        self.assertEqual(itch["unmapped_paths"], [])
        self.assertEqual(itch["official_source_url"],
                         al.ITCH_DISCLOSURE_URL)
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json",
            "--itch-code", "no")
        self.assertEqual(code, 0)
        data = json.loads(
            (self.project / "ASSET_LEDGER_REPORT.json").read_text(
                encoding="utf-8"))
        self.assertIs(
            data["itch_disclosure"]["categories"]["code"], False)

    def test_paste_block_withheld_until_code_answered(self):
        # AI entries exist but Code is unanswered: a paste-ready
        # block listing "the following areas" would assert a
        # complete list that may still gain Code.
        code, _out, _err = self.run_cmd("report", self.project)
        self.assertEqual(code, 0)
        text = self.itch_text()
        self.assertIn("No paste-ready text yet", text)
        self.assertNotIn("```text", text)
        self.assertNotIn("in the following areas", text)
        # Answered (either way) with nothing unmapped: emitted.
        for answer in ("yes", "no"):
            code, _out, _err = self.run_cmd(
                "report", self.project, "--itch-code", answer)
            self.assertEqual(code, 0)
            text = self.itch_text()
            self.assertIn("```text", text)
            self.assertIn("in the following areas", text)

    def test_paste_block_withheld_while_unmapped(self):
        ledger = {"schema_version": al.SCHEMA_VERSION,
                  "project": "test", "entries": [
                      al.new_entry("assets/hero.png",
                                   origin="ai-generated",
                                   tool="GenTool", model="v1",
                                   license_="Commercial"),
                      al.new_entry("assets/ui.ttf", kind="font",
                                   origin="ai-generated",
                                   tool="FontTool", model="f1",
                                   license_="Commercial"),
                  ]}
        # Code answered, but the font item may add an area.
        text = al.render_itch_disclosure(ledger, itch_code=False)
        self.assertIn("- [x] Graphics", text)
        self.assertIn("No paste-ready text yet", text)
        self.assertNotIn("```text", text)
        self.assertNotIn("in the following areas", text)
        # Undecided areas say confirm, not a bare unchecked box.
        self.assertIn("- [ ] Sound — confirm", text)
        self.assertIn("- [ ] Text & Dialog — confirm", text)

    def test_json_unmapped_categories_null_not_false(self):
        data = self.ledger()
        data["entries"] = [
            al.new_entry("assets/hero.png", origin="ai-generated",
                         tool="GenTool", model="v1",
                         license_="Commercial"),
            al.new_entry("assets/ui.ttf", kind="font",
                         origin="ai-generated", tool="FontTool",
                         model="f1", license_="Commercial"),
        ]
        self.write_asset("assets/ui.ttf")
        for rel in ("assets/theme.ogg", "assets/dialog.txt"):
            (self.project / rel).unlink()
        al.save_ledger(self.project / al.LEDGER_NAME, data)
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "json",
            "--itch-code", "no")
        self.assertEqual(code, 0)
        itch = json.loads(
            (self.project / "ASSET_LEDGER_REPORT.json").read_text(
                encoding="utf-8"))["itch_disclosure"]
        # Graphics is decided true; Sound / Text & Dialog are
        # undecided (null) while an unmapped item exists, never
        # a guessed false. Code keeps its confirmed false.
        self.assertEqual(itch["categories"], {
            "graphics": True, "sound": None,
            "text_and_dialog": None, "code": False})
        self.assertEqual(itch["unmapped_paths"], ["assets/ui.ttf"])

    def test_html_carries_itch_summary_and_code_answer(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "html",
            "--itch-code", "yes")
        self.assertEqual(code, 0)
        text = (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")
        self.assertIn("itch.io AI disclosure summary", text)
        self.assertIn("Generative AI was used:", text)
        self.assertIn("<li>Graphics: yes</li>", text)
        self.assertIn("<li>Code: yes</li>", text)
        self.assertIn(al.ITCH_DISCLOSURE_URL, text)
        # Unanswered code is a confirm item in HTML too, with
        # the paste-ready withholding explained.
        code, _out, _err = self.run_cmd(
            "report", self.project, "--format", "html")
        self.assertEqual(code, 0)
        text = (self.project / al.HTML_REPORT_NAME).read_text(
            encoding="utf-8")
        self.assertIn("<li>Code: confirm (not decided yet)</li>",
                      text)
        self.assertIn("--itch-code yes/no", text)
        self.assertIn("withholds its paste-ready block", text)

    def test_invalid_itch_code_value_rejected(self):
        import types
        for bad in ("maybe", "true", 1, 0, [], {}):
            with self.assertRaises(al.LedgerError):
                al._resolve_itch_code(
                    types.SimpleNamespace(itch_code=bad), {})
            with self.assertRaises(al.LedgerError):
                al._resolve_itch_code(
                    types.SimpleNamespace(itch_code=None),
                    {"itch_code": bad})
            with self.assertRaises(al.LedgerError):
                al.render_itch_disclosure(
                    {"entries": []}, itch_code=bad)
        # The valid spellings still normalize.
        for value, expected in (("yes", True), ("no", False),
                                (True, True), (False, False),
                                (None, None)):
            self.assertIs(
                al._resolve_itch_code(
                    types.SimpleNamespace(itch_code=value), {}),
                expected)

    def test_no_notes_omits_notes_from_itch_file(self):
        code, _out, _err = self.run_cmd(
            "report", self.project, "--no-notes")
        self.assertEqual(code, 0)
        self.assertNotIn("TODO internal note", self.itch_text())


class TestEvidenceAttribution(LedgerTestCase):
    def run_quiet(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(args)
        return code, out.getvalue(), err.getvalue()

    def seed(self, **kw):
        self.init()
        self.write_asset("assets/hero.png")
        args = ["add", "assets/hero.png", "--project",
                str(self.project), "--origin", "ai-generated",
                "--tool", "GenTool", "--model", "v1",
                "--license", "CC-BY-4.0",
                "--source-url", "https://example.com/hero"]
        for key, value in kw.items():
            args += [key, value]
        return self.run_quiet(args)

    def test_add_records_evidence_and_obligation(self):
        code, _o, _e = self.seed(**{
            "--license-checked-on": "2026-12-20",
            "--attribution-required": "yes",
            "--credit": "Hero by Example"})
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["license_checked_on"], "2026-12-20")
        self.assertIs(entry["attribution_required"], True)

    def test_defaults_unknown_and_empty(self):
        code, _o, _e = self.seed()
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["license_checked_on"], "")
        self.assertIsNone(entry["attribution_required"])

    def test_invalid_date_and_obligation_rejected(self):
        code, _o, err = self.seed(**{"--license-checked-on":
                                     "2026-02-30"})
        self.assertEqual(code, 2)
        self.assertIn("license_checked_on", err)
        self.assertEqual(self.ledger()["entries"], [])
        with self.assertRaises(al.LedgerError):
            al.validate_attribution_required("yes")

    def test_old_ledger_without_fields_loads(self):
        path = self.init()
        data = self.ledger()
        data["entries"] = [{
            "path": "assets/old.png", "kind": "texture",
            "origin": "self-made", "license": "Own work"}]
        path.write_text(json.dumps(data), encoding="utf-8")
        loaded = al.load_ledger(path)
        ev = al._evidence_summary(loaded["entries"])
        self.assertEqual(ev["attribution_unknown"], 1)

    def test_bad_field_in_ledger_rejected(self):
        path = self.init()
        data = self.ledger()
        data["entries"] = [{
            "path": "assets/old.png", "kind": "texture",
            "origin": "self-made", "license": "Own work",
            "attribution_required": "yes"}]
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(al.LedgerError):
            al.load_ledger(path)

    def test_scan_fails_when_obligation_has_no_credit(self):
        code, _o, _e = self.seed(**{"--attribution-required": "yes"})
        self.assertEqual(code, 0)
        code, out, _e = self.run_quiet(
            ["scan", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("requiring attribution", out)
        code, _o, _e = self.run_quiet(
            ["update", "assets/hero.png", "--project",
             str(self.project), "--credit", "Hero by Example"])
        self.assertEqual(code, 0)
        code, _o, _e = self.run_quiet(
            ["scan", str(self.project)])
        self.assertEqual(code, 0)

    def test_update_clears_fields(self):
        self.seed(**{"--license-checked-on": "2026-12-20",
                     "--attribution-required": "no"})
        code, _o, _e = self.run_quiet(
            ["update", "assets/hero.png", "--project",
             str(self.project), "--license-checked-on", "",
             "--attribution-required", "unknown"])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertEqual(entry["license_checked_on"], "")
        self.assertIsNone(entry["attribution_required"])

    def test_reports_carry_evidence(self):
        self.seed(**{"--license-checked-on": "2026-12-20",
                     "--attribution-required": "yes",
                     "--credit": "Hero by Example"})
        code, _o, _e = self.run_quiet(
            ["report", str(self.project),
             "--format", "json"])
        self.assertEqual(code, 0)
        report = json.loads(
            (self.project / al.JSON_REPORT_NAME).read_text(
                encoding="utf-8"))
        for key in ("ai_disclosure", "itch_disclosure"):
            ev = report[key]["evidence"]
            self.assertEqual(ev["ai_with_source_url"], 1)
            self.assertEqual(ev["ai_with_license_checked_on"], 1)
            self.assertEqual(ev["attribution_required_paths"],
                             ["assets/hero.png"])
        self.assertIs(
            report["entries"][0]["attribution_required"], True)
        code, _o, _e = self.run_quiet(
            ["report", str(self.project)])
        self.assertEqual(code, 0)
        for name in ("STEAM_AI_DISCLOSURE.md",
                     "ITCH_AI_DISCLOSURE.md", "CREDITS.md"):
            text = (self.project / name).read_text(encoding="utf-8")
            self.assertIn("Evidence and attribution", text, name)

    def test_csv_old_header_and_roundtrip(self):
        self.init()
        csv_path = self.project / "old.csv"
        csv_path.write_text(
            "path,kind,origin,tool,model,license,credit,"
            "source_url,human_edited,notes\n"
            "assets/a.png,texture,self-made,,,Own work,,,false,\n",
            encoding="utf-8")
        code, _o, _e = self.run_quiet(
            ["add", "--from-csv", str(csv_path),
             "--project", str(self.project)])
        self.assertEqual(code, 0)
        entry = self.ledger()["entries"][0]
        self.assertIsNone(entry["attribution_required"])
        text = al.render_csv(self.ledger())
        self.assertIn("license_checked_on", text.splitlines()[0])
        parsed = al.parse_csv_entries(text, {})
        self.assertEqual(parsed[0]["attribution_required"], None)


class TestOverwriteGuard(LedgerTestCase):
    MINE = "# Credits\n\nThanks to my family.\n"

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = al.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        super().setUp()
        self.write_asset("assets/a.png")
        self.run_cli("init", str(self.project))
        self.run_cli("add", "assets/a.png", "--project", str(self.project),
                     "--origin", "self-made", "--license", "Own work")

    def test_report_keeps_hand_made_credits(self):
        credits_file = self.project / "CREDITS.md"
        credits_file.write_text(self.MINE, encoding="utf-8")
        code, _, err = self.run_cli("report", str(self.project))
        self.assertEqual(code, 2)
        self.assertIn("CREDITS.md", err)
        self.assertIn("--force", err)
        self.assertEqual(credits_file.read_text(encoding="utf-8"), self.MINE)
        # Nothing else was written either.
        self.assertFalse((self.project / "AUDIT.md").exists())
        self.assertEqual(
            self.run_cli("report", str(self.project), "--force")[0], 0)
        self.assertIn("Not legal advice",
                      credits_file.read_text(encoding="utf-8"))

    def test_same_heading_alone_is_not_our_file(self):
        (self.project / "CREDITS.md").write_text(
            "# Credits and licenses\n\nMusic: me\n", encoding="utf-8")
        self.assertEqual(self.run_cli("report", str(self.project))[0], 2)

    def test_every_output_can_be_regenerated(self):
        project = str(self.project)
        baseline = str(self.project / "known.json")
        for argv in (
                ("report", project),
                ("report", project, "--live-generated", "no",
                 "--store-ai", "no"),
                ("report", project, "--format", "html"),
                ("report", project, "--format", "json"),
                ("export-csv", project),
                ("scan", project, "--write-baseline", baseline)):
            with self.subTest(argv=argv[2:] or argv[0]):
                self.assertEqual(self.run_cli(*argv)[0], 0)
                code, _, err = self.run_cli(*argv)
                self.assertEqual(code, 0, err)

    def test_generated_report_with_crlf_is_still_ours(self):
        # git with core.autocrlf checks the file out with CRLF.
        self.run_cli("report", str(self.project))
        path = self.project / "CREDITS.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.run_cli("report", str(self.project))[0], 0)

    def test_foreign_targets_refused_for_all_formats(self):
        project = str(self.project)
        for argv, name in (
                (("report", project, "--format", "html"),
                 al.HTML_REPORT_NAME),
                (("report", project, "--format", "json"),
                 al.JSON_REPORT_NAME),
                (("export-csv", project), "asset-ledger.csv"),
                (("export-csv", project, "--out",
                  str(self.project / "sales.csv")), "sales.csv"),
                (("scan", project, "--write-baseline",
                  str(self.project / "package.json")), "package.json")):
            for content in (b'{"name": "mine"}', b"\xff\xfe\x00binary"):
                with self.subTest(name=name, content=content):
                    target = self.project / name
                    target.write_bytes(content)
                    self.assertEqual(self.run_cli(*argv)[0], 2)
                    self.assertEqual(target.read_bytes(), content)
                    self.assertEqual(self.run_cli(*argv, "--force")[0], 0)
                    target.unlink()

    def test_empty_file_is_not_protected(self):
        (self.project / "CREDITS.md").write_bytes(b"")
        self.assertEqual(self.run_cli("report", str(self.project))[0], 0)


class TestLinearTimeMatching(unittest.TestCase):
    def test_many_wildcards_do_not_backtrack(self):
        start = time.monotonic()
        self.assertFalse(al.entry_matches("*a" * 30 + "b", "a" * 200))
        self.assertTrue(al.entry_matches("*a" * 30, "a" * 200))
        self.assertLess(time.monotonic() - start, 10)

    def test_linear_matcher_agrees_with_regex(self):
        patterns = [
            "**/*_*_*.png", "a/**/b/**/*.*", "*?*?*", "**/a**/*b*",
            "*[ab]*[!c]*", "**/**/**/x", "*.*.*", "/**/*/*", "***a*b",
        ]
        paths = [
            "", "a", "x", "a/x", "a/b/c.png", "a/q/b/r/s.t", "A_b_c.PNG",
            "d/a_b_c.png", "/a", "//", "/x/y/z", "ab/cb", "a.b.c", "abab",
            "a/b/x.y", "aab", "x/a/yb",
        ]
        with mock.patch.object(al, "MAX_REGEX_WILDCARDS", 99):
            al.glob_to_regex.cache_clear()
            regexes = {(p, ic): al.glob_to_regex(p, ic)
                       for p in patterns for ic in (False, True)}
        with mock.patch.object(al, "MAX_REGEX_WILDCARDS", 0):
            al.glob_to_regex.cache_clear()
            linear = {key: al.glob_to_regex(*key) for key in regexes}
        al.glob_to_regex.cache_clear()
        for key, regex in regexes.items():
            self.assertIsInstance(linear[key], al._LinearGlob)
            for path in paths:
                self.assertEqual(linear[key].match(path) is not None,
                                 regex.match(path) is not None,
                                 (key, path))

    def test_malformed_attribution_cells(self):
        start = time.monotonic()
        for cell in ("[" * 100000, "[a](b" + " " * 100000,
                     " " * 100000 + "x", '[a](b "' * 15000):
            al._clean_cell(cell)
            al._cell_url(cell)
            with contextlib.suppress(al.LedgerError):
                al._attribution_entry({"path": "x" + cell + "x"}, {})
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(al._clean_cell("[Rock](https://e.example/r)"), "Rock")
        self.assertEqual(al._cell_url('[R](https://e.example/r "t")'),
                         "https://e.example/r")

