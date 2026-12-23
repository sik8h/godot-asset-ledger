# godot-asset-ledger

[English](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md) · [한국어](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md) · [日本語](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ja.md) · [简体中文](https://github.com/sik8h/godot-asset-ledger/blob/main/README.zh.md) · [Español](https://github.com/sik8h/godot-asset-ledger/blob/main/README.es.md)

Track where every asset in your Godot game came from — and turn that record
into Steam and itch.io AI-disclosure drafts, a credits list, and an
audit report.

Steam and itch.io ask every releasing game what AI-generated content it
ships — with different categories. Answering
that from memory at submission time is how disclosures end up wrong. This
tool keeps a plain JSON ledger (`asset-ledger.json`) inside your project:
for each asset (or glob of assets) you record what it is, whether AI made
it, which tool and model, its license, and its credit line. At release time
the ledger generates the documents submission week demands.

- **Single file, Python standard library only.** No dependencies, no
  account, no cloud, no telemetry.
- **Never touches Steamworks.** It holds no credentials and submits
  nothing. You read the draft, edit it, and paste it yourself.
- **Reports your records, nothing more.** It does not verify that a
  recorded license is genuine, and it is not legal advice.

## Quickstart (3 minutes)

Requires Python 3.9+. Clone or download this repository, then from your
Godot project directory:

```sh
# 1. Create the ledger
python /path/to/asset_ledger.py init .

# 2. Record assets (file, folder in bulk, or a glob)
python /path/to/asset_ledger.py add assets/textures --origin ai-generated \
    --tool Tripo --model v2.5 --license "Commercial use (tool terms)"
python /path/to/asset_ledger.py add assets/music/theme.ogg \
    --origin third-party --license "CC-BY-4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. Audit: unrecorded files, empty licenses, AI entries missing
#    tool/model, entries pointing at missing files, duplicate entries.
#    Exit code 1 on problems, so it drops straight into CI.
python /path/to/asset_ledger.py scan .

# 4. Generate STEAM_AI_DISCLOSURE.md, ITCH_AI_DISCLOSURE.md,
#    CREDITS.md, AUDIT.md.
#    The files are written even when the audit fails, but the exit code
#    is 1 in that case (0 when the audit passes).
python /path/to/asset_ledger.py report .
```

Try it on the bundled example first (its asset files are text placeholders;
the tool tracks paths and provenance records and never reads asset content):

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## Commands

| Command | What it does |
|---|---|
| `init [project]` | Create an empty `asset-ledger.json` (`--force` to overwrite). `--scan` pre-fills it from the project's asset files, grouped by folder as glob entries (origin `third-party`, license blank, TODO notes to review); `--exclude PATTERN` as in `scan`. |
| `add <file\|folder\|glob>...` | Record assets. A folder adds every asset file under it; `--as-glob` records the folder as one `folder/**` entry. Duplicates are skipped. `--from-csv FILE` imports rows from a CSV written by `export-csv` (blank cells fall back to the other `add` options). `--from-attribution FILE` imports rows from an existing Markdown credits table (ATTRIBUTION.md style). |
| `export-csv [project]` | Export the ledger to CSV for spreadsheet editing (`--out FILE`, default `asset-ledger.csv`; `-` for stdout). Re-import with `add --from-csv`. The file starts with a UTF-8 BOM so Excel opens non-ASCII text correctly; `add --from-csv` accepts it with or without the BOM. |
| `scan [project]` | Audit the project against the ledger. Exit 1 if problems are found. `--json` for machine-readable output, `--exclude PATTERN` (repeatable) for extra exclusions. `--format github` prints GitHub Actions `::error` annotations (one per problem) for CI. License strings close to one of the 109 recognized SPDX identifiers (plus 19 `WITH` exception identifiers) but not exact (e.g. `MIT License`, `CC BY`, `GPL-3.0`) produce a warning with a suggested spelling; `--strict-license` counts those warnings as problems (exit 1). `--write-baseline FILE` records the current problems as known in JSON and exits 0; later, `--baseline FILE` reports known problems without failing, fails only on new problems (exit 1), and reports disappeared problems as resolved. Glob entries matching files but no asset files produce a warning (never a failure; `empty_entries` in `--json`, `::warning` in GitHub format, tracked in baselines). The header prints only the project folder name; `--show-path` prints the full path and `--no-show-path` overrides the config. |
| `report [project]` | Write `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, and `AUDIT.md` (`--out DIR` to choose where). Files are written even when the audit fails; exit 1 if problems are found, 0 if the audit passes. `--format html` writes one self-contained `ASSET_LEDGER_REPORT.html` (audit, entry list, and AI disclosure summary; no external resources) instead of the four Markdown files. `--format json` writes one `ASSET_LEDGER_REPORT.json` (schema-versioned audit, statistics, AI disclosure summary, and entries) for scripts and CI instead of the four Markdown files. `--no-notes` omits ledger notes from every format; without it, notes with TODO markers print a stderr warning. Glob entries show how many real files they cover, and `kind: mixed` entries show an estimated kind breakdown by file extension. With both confirmed answers `--live-generated yes|no` and `--store-ai yes|no` (plus `--guardrails TEXT` when live-generated is `yes` and `--store-ai-details TEXT` when store AI is `yes`), it also writes the confirmed `ai-disclosure.md` with no checklist placeholders; without both answers, only the worksheet draft is written. In `--format json`, `ai_disclosure` also carries the confirmed-answer fields `live_generated`, `store_ai`, `guardrails`, and `store_ai_details` (`null` when unconfirmed). `ITCH_AI_DISCLOSURE.md` maps recorded AI entries onto itch.io's Graphics / Sound / Text & Dialog areas (font/other and mixed entries without a known kind breakdown are listed as needing a manual category, never guessed); Code is not recorded in the ledger, so answer it with `--itch-code yes|no` (or the `itch_code` config key), otherwise it stays a confirm item and no blanket no-AI claim is made. The JSON report carries the same answers in `itch_disclosure` (`uses_ai`, `categories`, `unmapped_paths`; `code`/`uses_ai` are `null` while unconfirmed). The paste-ready block is withheld until Code is answered and every manual-category item is assigned, so it never asserts a complete area list early; while `unmapped_paths` is non-empty, undecided asset categories are `null`, not `false`. `--format html` carries the same itch.io summary, including the `--itch-code` answer. |
| `merge OTHER_LEDGER` | Merge another ledger into this project's: new paths are added, identical entries skipped, and same-path conflicts are reported with the existing entry kept (exit 1 if any conflict). `--dry-run` reports without writing; `--json` for machine-readable output. |
| `diff OTHER_LEDGER` | Compare another ledger against this project's without writing: entries only in the other ledger, only in this one, and field-by-field changes. Exit 0 when identical, 1 when different; `--json` for machine-readable output. |
| `remove <path>...` | Remove recorded entries by path or glob (exact match, else case-insensitive). Paths not in the ledger are warned about (exit 1), but recorded ones are still removed. `--dry-run` reports without writing. |
| `update <path>` | Change fields of a recorded entry: `--new-path`, `--kind`, `--origin`, `--tool`, `--model`, `--license`, `--credit`, `--source-url`, `--human-edited`/`--no-human-edited`, `--notes`. Only the options given change; an empty string (`''`) clears a text field. `--dry-run` reports without writing. |
| `list [project]` | List recorded entries as a table, with a shown/total count. Filters combine: `--origin`, `--kind`, `--tool TEXT` and `--license TEXT` (case-insensitive substring), `--missing-license`, `--ai` (AI origins only), and the evidence filters `--missing-credit` (empty credit), `--attribution-required yes|no|unknown` (`unknown` = undecided), and `--missing-license-checked-on` (no license check date recorded). `--json` prints `{count, total, entries}`. |
| `stats [project]` | Show ledger statistics: entry count, distribution by origin/kind/tool/license, AI share, human-edited share, and file coverage. Informational only (exit 0 even when coverage is incomplete); `--json` for machine-readable output, `--exclude PATTERN` as in `scan`. Shares are shown on both an entry basis and a file basis (`by_file`, `ai_files`, `ai_file_share` in `--json`), and the by-kind distribution also has a file-basis version (`by_kind_files`) that splits `mixed` entries by estimated kind. |
| `completion bash\|zsh\|powershell` | Print a shell completion script for the chosen shell (commands, options, and choice values). Install instructions are in the script's header comment. |

`--help` works on every command; `--version` prints the version.

Optional defaults can live in `asset-ledger.config.json` in the project root: `exclude` (a list of directory names/globs), `strict_license` (`true`/`false`, the `scan` default), and `report_format` (`md`, `html`, or `json`, the `report` default). Command-line options take precedence, except `--exclude`, which adds to the config list. Unknown keys or wrong types are an error (exit 2) rather than being silently ignored. `show_path` (`true`/`false`) sets whether `scan`/`stats` headers print the full project path instead of just the folder name. `live_generated`/`store_ai` (`true`/`false`) and `guardrails`/`store_ai_details` (strings) provide the confirmed Steam disclosure answers, and `itch_code` (`true`/`false`) the confirmed itch.io code answer; command-line options override them.

All file writes are atomic and a malformed ledger is rejected before anything is written, so a failed command never truncates your existing ledger.

Asset files are detected by extension: `png jpg jpeg webp svg tga bmp hdr
exr` (texture), `glb gltf obj fbx stl dae` (model), `wav ogg mp3 flac opus`
(audio), `ttf otf` (font), `po translation` (localization). `txt`/`md` are not scanned (notes would flood every scan) but are detected as `text` when added explicitly; record shipped `csv`/`json` narrative or localization data explicitly with `--kind text` or `--kind localization`. `.godot/` and `.git/` are always excluded from
scans. An `--exclude` pattern without a slash (e.g. `--exclude vendor`)
matches that name at any depth, so it also excludes `a/vendor/`.

`report`, `export-csv`, and `scan --write-baseline` never replace a file they did not write themselves, such as a hand-made `CREDITS.md`: they stop with exit code 2 and leave every file untouched. Regenerating earlier output works as usual; pass `--force` to replace the file anyway.

### Example output

Real output from the bundled `example-project/` (6 entries, 6 asset files). A clean audit exits 0; the same project with one unrecorded file added exits 1, so CI fails until the file is recorded.

```console
$ godot-asset-ledger scan example-project
project: example-project
asset files found: 6
ledger entries: 6
unrecorded asset files: 0
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: OK, no problems
```

```console
$ godot-asset-ledger scan example-fail
project: example-fail
asset files found: 7
ledger entries: 6
unrecorded asset files: 1
  - assets/textures/unrecorded.png
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: FAIL, 1 problem(s)
```

```console
$ godot-asset-ledger stats example-project
project: example-project
ledger entries: 6 (0 glob)
by origin:
  ai-generated: 2 (33.3%) (by files: 2, 33.3%)
  ai-assisted: 1 (16.7%) (by files: 1, 16.7%)
  self-made: 1 (16.7%) (by files: 1, 16.7%)
  third-party: 2 (33.3%) (by files: 2, 33.3%)
by kind:
  texture: 3 (50.0%)
  model: 1 (16.7%)
  audio: 1 (16.7%)
  font: 1 (16.7%)
  text: 0 (0.0%)
  localization: 0 (0.0%)
  other: 0 (0.0%)
  mixed: 0 (0.0%)
by tool:
  (not recorded): 3 (50.0%)
  ExampleGen: 2 (33.3%)
  ExampleGen3D: 1 (16.7%)
by license:
  Commercial use (tool terms): 3 (50.0%)
  All rights reserved (own work): 1 (16.7%)
  CC-BY-4.0: 1 (16.7%)
  OFL-1.1: 1 (16.7%)
AI entries: 3 (50.0% of entries; by files: 3, 50.0% of asset files)
human-edited entries: 1 (16.7% of entries; 1 of 3 AI entries, 33.3%)
asset files found: 6
recorded asset files: 6 (100.0% coverage, 0 unrecorded)
```

```console
$ godot-asset-ledger list --ai example-project
path                        kind     origin        tool          model  license
--------------------------  -------  ------------  ------------  -----  ---------------------------
assets/models/crate.glb     model    ai-generated  ExampleGen3D  v2.5   Commercial use (tool terms)
assets/textures/ground.jpg  texture  ai-assisted   ExampleGen    v1     Commercial use (tool terms)
assets/textures/hero.png    texture  ai-generated  ExampleGen    v1     Commercial use (tool terms)
3 entries of 6 entries shown
```

`report` writes `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, and `AUDIT.md`; the paste-ready block in the disclosure draft reads:

```text
This game contains content created with the help of AI tools that ships with the game and is consumed by players, in the following areas:

- model assets (1 recorded item(s): 1 AI-generated), created with the help of ExampleGen3D (model(s): v2.5).
- texture assets (2 recorded item(s): 1 AI-generated, 1 AI-assisted), created with the help of ExampleGen (model(s): v1); 1 item(s) were further edited by a human before shipping.

All content created with the help of AI tools was reviewed by the developer before release and follows the same content rules as the rest of the game.

The game contains no illegal or infringing content, and its store page and marketing materials accurately represent the game.
```

## Ledger format

`asset-ledger.json` is meant to be committed to version control:

```json
{
  "schema_version": 1,
  "project": "my-game",
  "entries": [
    {
      "path": "assets/textures/hero.png",
      "kind": "texture",
      "origin": "ai-generated",
      "tool": "Tripo",
      "model": "v2.5",
      "license": "Commercial use (tool terms)",
      "credit": "",
      "source_url": "",
      "human_edited": true,
      "notes": "Repainted the face by hand."
    }
  ]
}
```

- `path` — a project-relative file path or a glob (`*`, `?`, `[...]`,
  `**` for any depth).
- `kind` — `texture`, `model`, `audio`, `font`, `text`, `localization`, `other`, or `mixed`
  (auto-detected from the extension when adding).
- `origin` — `ai-generated`, `ai-assisted`, `self-made`, or `third-party`.
- `tool` / `model` — required by `scan` for AI origins.
- `license` — required by `scan` for every entry.
- `credit`, `source_url`, `human_edited`, `notes` — as applicable.
- `license_checked_on` / `attribution_required` — optional evidence fields:
  the date (`YYYY-MM-DD`) you last checked the license (empty = unrecorded),
  and whether credit must be shown (`true`/`false`, `null` = undecided).
  If attribution is required but `credit` is empty, `scan` reports a problem.
  Set them with `add`/`update --license-checked-on` and
  `--attribution-required yes/no/unknown`, or via the same-named CSV columns.

## What the disclosure draft covers

`STEAM_AI_DISCLOSURE.md` groups pre-generated AI content (assets that ship
with the game and that players see or hear) by kind and tool, and produces
a paste-ready draft plus the recorded items behind it. A separate
live-generated section asks you to confirm whether the game generates
content with AI while it runs, and to describe the guardrails if it does.

Once both answers are confirmed, `ai-disclosure.md` is the final disclosure to review and submit from; it can also be passed as-is to [steam-release-doctor](https://github.com/sik8h/steam-release-doctor) with `--ai-disclosure` for a pre-release check.

`ITCH_AI_DISCLOSURE.md` answers itch.io's disclosure field from the same
ledger: yes/no plus the Graphics / Sound / Text & Dialog / Code areas and a
paste-ready project-page description. The two stores' categories differ
(Steam focuses on content players consume; itch.io also asks about Code), so
answer each store from its own draft.

Both stores' rules change. Always check the current Steamworks Content
Survey and itch.io disclosure documentation before submitting, and edit the
drafts yourself. This tool is not legal advice.

## Godot editor plugin (prototype)

An optional editor wrapper lives in
[`addons/godot_asset_ledger/`](https://github.com/sik8h/godot-asset-ledger/tree/main/addons/godot_asset_ledger). It adds an
**Asset Ledger** bottom panel with **Add**, **Scan**, **Report**, **HTML Report**, **Stats**, and **List** controls and shows
the CLI output and exit code in the panel. The command-line tool above
remains the canonical interface; the plugin only calls it.

To try it in a Godot 4 project:

1. Copy `addons/godot_asset_ledger/` into your project's `addons/` folder.
2. Copy `asset_ledger.py` to the project root
   (`res://asset_ledger.py`) or into
   `res://addons/godot_asset_ledger/asset_ledger.py`.
3. Enable **Godot Asset Ledger** under
   **Project → Project Settings → Plugins**.
4. Open the **Asset Ledger** bottom panel. Leave **Python** empty to use
   `python` on Windows or `python3` elsewhere, or enter an executable name
   or absolute path. Leave **Script** empty to auto-detect
   `asset_ledger.py`, or enter its `res://` or absolute path. Both values
   are stored in Editor Settings.
5. To record an asset, enter its project-relative path, folder, or glob
   (a `res://` prefix is accepted), choose an **Origin**, enter a
   **License**, and click **Add** (or press Enter in the Path or License
   field). The result appears in the panel output.
6. Click **Scan** to audit the project, or **Report** to generate
   `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, and
   `AUDIT.md` in the project
   root. **HTML Report** generates a single self-contained
   `ASSET_LEDGER_REPORT.html` in the project root instead, shows its path
   in the panel, and enables **Open HTML** to open it in your browser.
   **Stats** shows the ledger statistics (entry counts,
   origin/kind/tool/license breakdown, AI share, and file coverage) in
   the panel output. **List** shows every ledger entry (path, kind,
   origin, tool, license) in the panel output.

Python 3.9+ must be installed. This is a prototype: commands run through
`OS.execute`, so the editor waits until the CLI finishes. Create and edit
the ledger with the CLI (`init`, `export-csv`, and `add` options the
panel does not expose, such as `--tool`/`--model`) for now.

## FAQ

**Is this legal advice?**
No. The tool turns your own records into draft documents. It does not
interpret Steam's rules or any license for you, and it cannot tell you
whether a particular asset may be shipped. For borderline cases, check the
current Steamworks documentation and, if needed, a lawyer.

**Does it submit anything to Steamworks automatically?**
No. It never connects to Steamworks, holds no credentials, and submits
nothing. `report` only writes local Markdown files; you read the draft,
edit it, and paste it into the Content Survey yourself.

**Does it verify that a recorded license is genuine?**
No. `scan` checks that the license field is filled in, not that the claim
is true. Keeping the evidence behind each record (receipts, license texts,
tool terms) is still your job.

**Is it a Godot editor plugin?**
The core tool is a standalone command-line program that reads your project
folder from outside the editor. An optional prototype editor wrapper is
included under `addons/godot_asset_ledger/`; it only runs the CLI's
`add`, `scan`, and `report` commands from a bottom panel.

**How do I adopt it in an existing project?**
Run `init`, then run `scan`: every asset file without a record is listed,
which gives you the full backlog in one pass. Record assets folder by
folder with `add` (use `--as-glob` for large uniform folders), re-run
`scan` until it passes, and commit `asset-ledger.json` with the project.
From then on, add a record whenever a new asset enters the project, and
run `scan` in CI so unrecorded assets fail the build.

## Limitations

- Detection is by file extension and path only. The tool never reads asset
  content, so it cannot tell whether a file was actually made by AI, and
  assets with unusual extensions are missed unless recorded by hand.
- The ledger is only as complete as your records. A passing `scan` means
  every detected file has a filled-in record — not that the records are
  correct, and not that your disclosure is complete.
- The disclosure draft follows the pre-generated / live-generated split as
  understood when the template was written. Steam's wording changes over
  time and some cases are not clearly settled in public documentation, so
  treat the draft as a starting point and verify it against the current
  Steamworks Content Survey before submitting.
- Store-page and marketing assets that live outside the project folder are
  only covered if you record them in the ledger yourself.

## Development

```sh
python -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](https://github.com/sik8h/godot-asset-ledger/blob/main/LICENSE). 한국어 설명은 [README.ko.md](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md)를
보세요.
