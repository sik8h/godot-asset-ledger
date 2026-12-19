"""Tests for asset_ledger. Run: python -m unittest discover -s tests -v"""

import contextlib
import io
import json
import os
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
            "assets/hero.png,texture,self-made,,,Own work,,,false,\n"
            "assets/new.glb,model,ai-generated,GenTool,v2,Commercial,,,"
            "yes,\n"
            "assets/new.glb,model,ai-generated,GenTool,v2,Commercial,,,"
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
            "assets/ok.png,texture,self-made,,,Own work,,,false,\n"
            "assets/bad.png,texture,ai,,,Own work,,,false,\n")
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
                ("assets/a.png,sprite,self-made,,,Own,,,false,",
                 "invalid kind"),
                ("assets/a.png,texture,self-made,,,Own,,,maybe,",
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
                (self.HEADER + "\n,texture,self-made,,,Own,,,false,\n",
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
        if len(list((self.project / "assets").iterdir())) != 1:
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
                       license="Commercial use (tool terms)"),
            self.entry("assets/rock.glb", kind="model",
                       origin="ai-assisted", tool="Meshy", model="v1",
                       license="CC-BY-SA-4.0"),
            self.entry("assets/theme.ogg", kind="audio",
                       origin="third-party", license="CC-BY-4.0"),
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
            self.assertIn(f"project: {self.project}\n", out)

    def test_show_path_config_and_cli_override(self):
        self.make_glob_project()
        (self.project / al.CONFIG_NAME).write_text(
            json.dumps({"show_path": True}), encoding="utf-8")
        code, out, _err = self.run_cmd("scan", self.project)
        self.assertEqual(code, 0)
        self.assertIn(f"project: {self.project}\n", out)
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
