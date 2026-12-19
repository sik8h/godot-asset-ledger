# Changelog

All notable changes to godot-asset-ledger are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-19

### Added

- AI disclosure reports now show how many real files a glob entry
  covers ("1 recorded item(s), covering 174 file(s)") in the
  Markdown draft, as a Files column in the HTML summary, and as
  `file_count` in the JSON report's AI groups.
- `report --no-notes` omits ledger notes from all report formats.
  Without it, notes containing TODO/확인 필요 markers print a
  warning to stderr so internal working notes do not leak into a
  shared report unnoticed.
- `stats` now also reports file-basis shares next to the
  entry-basis ones: the by-origin distribution gains
  "(by files: N, P%)" and the AI line gains the AI file count and
  share of asset files. `--json` adds `by_file`, `ai_files`, and
  `ai_file_share`.
- `scan` warns about glob entries that match files but no asset
  files (`empty_entries` in JSON, `::warning` in GitHub format,
  recorded in baselines as known/resolved). Warnings never fail
  the scan; a glob matching nothing at all is still a dangling
  entry, and `kind: text` globs are exempt.
- `kind: mixed` entries now carry an estimated kind breakdown
  (by matched file extension) in reports and statistics: the
  Markdown disclosure adds "estimated kind breakdown by file
  extension: texture 3, model 2, audio 1", the HTML summary
  labels the kind cell the same way, the JSON report's AI groups
  gain `kind_breakdown`, and `stats` gains a file-basis by-kind
  distribution (`by_kind_files` in `--json`) that splits mixed
  entries into their estimated areas. The ledger data itself is
  unchanged; single-kind entries render exactly as before.
- `scan`/`stats` headers now print only the project folder name
  instead of the absolute path, so output pasted into CI logs or
  posts does not leak local paths. `--show-path` (or the new
  config key `show_path`) restores the full path;
  `--no-show-path` overrides the config.

### Changed

- The example project's license strings now use exact SPDX
  spellings (`CC-BY-4.0`, `OFL-1.1`), so its `scan` passes with
  zero license warnings. All five READMEs gained an example-output
  section with real `scan` (pass and fail), `stats`, and
  `list --ai` output from the example project, plus the
  paste-ready disclosure block `report` generates for it.

## [1.0.0] - 2026-12-19

First stable release. The ledger format (schema version 1), command
set, and exit-code conventions are now considered stable; breaking
changes will bump the major version.

### Added

- Optional `asset-ledger.config.json` in the project root for
  defaults: `exclude` patterns, `strict_license`, and
  `report_format`. Command-line options take precedence (`--exclude`
  adds to the config list); unknown keys or wrong types are an
  error (exit 2).
- `completion bash|zsh|powershell` prints a shell completion script
  generated from the command definitions, with install instructions
  in its header comment.

### Summary of the 1.0 feature set

- Ledger commands: `init` (including `--scan` bootstrap), `add`
  (files, folders, globs, `--from-csv`, `--from-attribution`),
  `export-csv`, `remove`, `update`, `merge`, `diff`, `list`,
  `stats`.
- `scan` audit with text/JSON/GitHub Actions output, SPDX license
  notation warnings (`--strict-license`), and known-problem
  baselines (`--write-baseline` / `--baseline`).
- `report` in Markdown (Steam AI-disclosure draft, credits, audit),
  single-file HTML, or JSON.
- Godot editor plugin (prototype) with Scan, Report, HTML Report,
  Stats, and Add from the bottom panel.
- Documentation in English, Korean, Japanese, Simplified Chinese,
  and Spanish. Python standard library only; no account, cloud, or
  telemetry.

## [0.9.0] - 2026-12-18

### Added

- `scan --write-baseline FILE` records the current problems as known
  in a JSON baseline and exits 0. Later, `scan --baseline FILE`
  reports known problems without failing, fails only on new problems
  (exit 1), and reports disappeared problems as resolved. This works
  with the text, JSON, and GitHub Actions output formats.
- `report --format json` writes one `ASSET_LEDGER_REPORT.json` for
  scripts and CI instead of the three Markdown files. It contains a
  schema-versioned audit result, statistics, AI disclosure summary,
  and the ledger entries.

## [0.8.0] - 2026-12-18

### Added

- `list [project]` lists recorded entries as a table with a
  shown/total count. Filters combine: `--origin`, `--kind`,
  `--tool TEXT` and `--license TEXT` (case-insensitive substring),
  `--missing-license`, and `--ai` (AI origins only). `--json` prints
  `{count, total, entries}`.
- `init --scan` pre-fills a new ledger from the project's asset
  files, grouped by folder as glob entries (origin `third-party`,
  license blank, TODO notes to review), so an existing project gets
  a reviewable starting ledger in one command. `--exclude PATTERN`
  works as in `scan`.

## [0.7.0] - 2026-12-18

### Added

- `remove <path>...` removes recorded entries by path or glob (exact
  match, else case-insensitive). Paths not in the ledger are warned
  about (exit 1), but recorded ones are still removed. `--dry-run`
  reports without writing.
- `update <path>` changes fields of a recorded entry (`--new-path`,
  `--kind`, `--origin`, `--tool`, `--model`, `--license`, `--credit`,
  `--source-url`, `--human-edited`/`--no-human-edited`, `--notes`).
  Only the options given change; an empty string clears a text field.
  `--dry-run` reports without writing.
- The editor plugin panel gained a **Stats** button that runs the CLI
  `stats` command and shows the output in the panel.

## [0.6.0] - 2026-12-18

### Added

- `stats [project]` shows ledger statistics: entry count, distribution
  by origin/kind/tool/license, AI share, human-edited share, and file
  coverage. Informational only (exit 0 even when coverage is
  incomplete); `--json` and `--exclude` supported.
- `scan` now warns about license strings close to a known SPDX
  identifier but not exact (e.g. `MIT License` -> `MIT`,
  `CC BY` -> `CC-BY-4.0`), suggesting the standard spelling. Warnings
  do not fail the scan by default; `--strict-license` counts them as
  problems (exit 1). Reflected in text, JSON (`license_warnings`),
  and GitHub (`::warning` / `::error`) output.

## [0.5.0] - 2026-12-18

### Added

- `merge OTHER_LEDGER` merges another ledger into the project's: new
  paths are added, identical entries are skipped, and same-path
  conflicts are reported with the existing entry kept (exit 1 when any
  conflict). `--dry-run` reports without writing; `--json` prints the
  result as JSON.
- `diff OTHER_LEDGER` compares another ledger against the project's
  without writing (entries only on either side and field-by-field
  changes; exit 0 when identical, 1 when different).
- `scan --format github` prints GitHub Actions `::error` annotations,
  one per problem, for CI. `--format text` (default) and
  `--format json` (same as `--json`) are also available.
- Godot editor plugin: **HTML Report** button generates
  `ASSET_LEDGER_REPORT.html` in the project root and **Open HTML**
  opens it in the browser.

## [0.4.0] - 2026-12-18

### Added

- `report --format html` writes one self-contained
  `ASSET_LEDGER_REPORT.html` (audit result, entry list, and AI disclosure
  summary; inline CSS with dark-mode support, no scripts or external
  resources) instead of the three Markdown files. The Markdown format
  remains the default.
- Godot editor plugin: **Add** controls in the Asset Ledger bottom panel
  (path, **Origin**, and **License** fields) record an asset through the
  CLI without leaving the editor.

### Changed

- `docs/demo.md` refreshed with a measured 0.3.0 session, including
  `add --from-attribution`.

## [0.3.0] - 2026-12-18

### Added

- Godot editor plugin prototype in `addons/godot_asset_ledger/`: an
  **Asset Ledger** bottom panel with **Scan** and **Report** buttons that
  runs the CLI and shows its output and exit code. The CLI remains the
  canonical interface; Python 3.9+ must be installed.
- `add --from-attribution FILE` imports entries from an existing Markdown
  attribution table (such as `ATTRIBUTION.md`, `File|Source|Author|License`
  and common column variants). Duplicates are skipped; rows that cannot be
  parsed are reported by line number and the exit code is 1.

### Fixed

- Windows: ledger paths that differ from real files only by letter case no
  longer fail `scan` as both unrecorded and dangling (exact matches still
  win).
- CSV import: header names with surrounding whitespace
  (`path, kind, license`) no longer silently drop their columns.
- Legacy-codepage consoles (such as cp949): paths with characters outside
  the console encoding no longer abort output with `UnicodeEncodeError`.

## [0.2.0] - 2026-12-18

### Added

- CSV export and import for spreadsheet editing: `export-csv` writes the
  ledger to a CSV file, and `add --from-csv` reads edited rows back in.
- `text` and `localization` asset kinds, so narrative text and translation
  files can be recorded and disclosed like other shipped content.
- Japanese, Chinese, and Spanish READMEs (`README.ja.md`, `README.zh.md`,
  `README.es.md`), alongside the existing English and Korean ones.
- FAQ and limitations sections in all five READMEs.
- A recorded demo session (`docs/demo.md`) showing the full
  init → add → scan → report flow.
- Continuous integration on Ubuntu and Windows with Python 3.9 and 3.12.
- Contributing guide and issue/pull-request templates.

### Changed

- Steam disclosure draft wording aligned with the current Steamworks
  Content Survey phrasing for pre-generated and live-generated AI content.

## [0.1.0] - 2026-12-18

Initial public release.

### Added

- `init` — create an empty `asset-ledger.json` in a Godot project.
- `add` — record assets by file, by folder in bulk, or as a glob pattern,
  with origin (`ai-generated`, `ai-assisted`, `self-made`, `third-party`),
  tool, model, license, credit line, source URL, and human-edited flag.
- `scan` — audit the project against the ledger: unrecorded asset files,
  entries with an empty license, AI entries missing tool or model, entries
  pointing at missing files, and duplicate entries. Exit code 1 on
  problems, `--json` for machine-readable output, `--exclude` for extra
  exclusions (`.godot/` and `.git/` are always excluded).
- `report` — generate `STEAM_AI_DISCLOSURE.md` (paste-ready pre-generated
  AI disclosure draft grouped by kind and tool, plus a live-generated
  confirmation section), `CREDITS.md`, and `AUDIT.md`. Files are written
  even when the audit fails; the exit code is 1 in that case.
- Asset detection by extension for textures (including HDR), 3D models
  (including STL and DAE), audio, and fonts.
- Bundled `example-project/` with a sample ledger, English and Korean
  READMEs, and an MIT license.
- Single-file Python 3.9+ tool, standard library only: no dependencies, no
  account, no cloud, no telemetry.
