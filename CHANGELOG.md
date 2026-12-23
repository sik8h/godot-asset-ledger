# Changelog

All notable changes to godot-asset-ledger are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- `report`, `export-csv`, and `scan --write-baseline` refuse to
  replace an existing file that is not their own earlier output (for
  example a hand-made `CREDITS.md`): exit 2, nothing written. The new
  `--force` option replaces it anyway. Regenerating files written by
  any earlier version works as before.

### Fixed

- Glob patterns with many wildcards (such as `*a*a*a*a*a*b`) no longer
  take minutes to hours to match, and neither does importing an
  attribution table with malformed links or very long cells. Matching
  results are unchanged.

### Added

- CI runs the tests on Linux and Windows with Python 3.9 and 3.13.

### Documentation

- `docs/demo.md` was recorded again with 1.2.0.

## [1.2.0] - 2026-12-21

### Added

- `list` gained evidence filters matching the new entry fields:
  `--missing-credit` (empty credit line),
  `--attribution-required yes/no/unknown` (unknown = obligation
  not decided yet), and `--missing-license-checked-on` (no
  recorded license check date). They combine with the existing
  filters with AND, so
  `list --attribution-required yes --missing-credit` shows exactly
  the entries `scan` fails on.

- Ledger entries gained two optional evidence / display-obligation
  fields, additive so old ledgers and old CSV headers keep working:
  `license_checked_on` (the YYYY-MM-DD date the license/source was
  checked, empty when not recorded) and `attribution_required`
  (true/false, or null = not decided yet, never guessed). Set them
  with `add`/`update --license-checked-on` and
  `--attribution-required yes/no/unknown`, or through CSV columns
  of the same names. Invalid dates and non-boolean obligations are
  rejected at load/add/update/CSV import (exit 2). `scan` now
  fails on entries that require attribution but have an empty
  credit line (`attribution_missing_credit`, also in the GitHub
  annotation format, baselines, AUDIT.md, and the JSON report).
  The Steam and itch.io disclosure drafts and CREDITS.md gained an
  "Evidence and attribution" section (AI entries with a source URL
  / license check date, entries that must display attribution,
  undecided count), and the JSON report carries the same counts as
  `evidence` inside both `ai_disclosure` and `itch_disclosure`
  (`schema_version` stays 1).

- `report` (Markdown format) now also writes
  `ITCH_AI_DISCLOSURE.md` next to the Steam draft: the same
  ledger mapped onto itch.io's generative AI disclosure answers
  (yes/no plus Graphics / Sound / Text & Dialog / Code areas and
  a paste-ready project-page description). Kinds that do not map
  cleanly (font, other, mixed without a known kind breakdown)
  are listed as needing a manual category instead of being
  guessed. Code is not recorded in the ledger, so it is answered
  with the new `--itch-code yes/no` option (or the `itch_code`
  config key, independent of the Steam confirmed answers);
  without an answer it stays a confirm item and no blanket
  no-AI claim is made. The JSON report carries the same answers
  in a new `itch_disclosure` object (`uses_ai`, `categories`,
  `unmapped_paths`; unconfirmed values are `null`), additive so
  `schema_version` stays 1. The draft states it is not legal
  advice and points at the current itch.io requirements.
  The paste-ready block is withheld while the Code answer is
  missing or manual-category items could still add an area, so
  it never asserts a complete area list early; in the JSON
  report, undecided asset categories are `null` (not `false`)
  while `unmapped_paths` is non-empty. `--format html` now
  carries the same itch.io summary, including the
  `--itch-code` answer, instead of dropping it.
- `report` can now write a confirmed Steam AI disclosure,
  `ai-disclosure.md`, next to the worksheet draft: answer
  `--live-generated yes/no` and `--store-ai yes/no` (plus
  `--guardrails TEXT` when live-generated is yes and
  `--store-ai-details TEXT` when store-ai is yes), or set the
  matching `live_generated` / `store_ai` / `guardrails` /
  `store_ai_details` config keys. The confirmed file answers every
  checklist question with exactly one declaration and contains no
  placeholders or unchosen options, so it can be handed to a
  checker such as steam-release-doctor's `--ai-disclosure` as-is
  (verified locally: no SRD033–SRD038 findings in all eight
  AI/live/store combinations). With no answers only the worksheet
  is written; partial or inconsistent answers are an error
  (exit 2) and write nothing.
- The JSON report's `ai_disclosure` now also carries the confirmed
  answers as `live_generated` / `store_ai` / `guardrails` /
  `store_ai_details` (null when unconfirmed), so a checker can read
  them from JSON instead of parsing the disclosure text; when both
  answers are confirmed, `confirm_before_submitting` is empty.
  `schema_version` stays 1: fields were only added, none removed or
  changed in meaning.
- The Godot editor plugin panel gained a **List** button next to
  Stats; it runs the CLI `list` command and shows every ledger
  entry (path, kind, origin, tool, license) in the panel output.

### Fixed

- Invalid glob character classes no longer crash with a
  traceback: a reversed range such as `[z-a].png` in an entry
  path or a config `exclude` pattern is now rejected with a
  clear error naming the pattern and exit code 2 (checked at
  ledger load and at `add`/`update`/CSV import, so the bad
  pattern never gets recorded). Odd but valid classes (`[[]`,
  `[]]`, `[a-]`, unclosed `[`) keep their previous meaning.
  Found by fuzz audit re-run (8,000 cases, 27 crashes of this
  one kind, 2026-12-20); no data was lost, it was a read path.
- **Data-loss fix (fast-reflect candidate):** a ledger containing a
  lone surrogate character (for example a `"\ud800"` escape in JSON)
  is now rejected at load with a clear error and exit code 2,
  instead of crashing file-writing commands with a traceback. All
  file writes (ledger, reports, CSV, baseline) are now atomic: text
  is encoded first, written to a temporary file in the same
  directory, and moved into place, so a failed or interrupted write
  can no longer truncate the existing ledger to zero bytes. Found
  by fuzz audit (8,000 cases, 2026-12-19). The config file and
  the scan baseline get the same load-time rejection, with the
  offending location named (for example `config.exclude[0]`,
  `baseline.problems[0].path`) and exit code 2.
- HTML report tables no longer crush short columns: the
  ten-column ledger-entries table uses fixed layout with
  per-column width shares and a minimum width, headers never
  wrap mid-word (`model`, `human_edited` stay whole), and wide
  tables scroll sideways inside their container on narrow
  screens instead of squeezing or overflowing the page.

### Changed

- License-spelling warnings now recognize 109 common SPDX
  identifiers (up from 36), covering font, data, older Creative
  Commons, and source-available licenses met on game assets, plus
  19 common `WITH` exception identifiers (for example
  `GPL-2.0-only WITH Classpath-exception-2.0`). Near-miss
  suggestions also cover deprecated bare GNU identifiers
  (`GPL-3.0` → `GPL-3.0-only`), `+` or-later spellings
  (`GPL-3.0+` → `GPL-3.0-or-later`), and shorthands such as
  `CDDL`, `SSPL`, and `BSD 4`. Identifiers are from the official
  SPDX License List; free-form license wording still never warns.
- Packaging metadata prepared for a future PyPI release (not yet
  published): `pyproject.toml` gained project URLs (homepage,
  repository, issues, changelog) and fuller classifiers, README
  links to sibling files are now absolute GitHub URLs so they also
  work in the PyPI project description, and a `MANIFEST.in` makes
  the source distribution include the changelog, translated
  READMEs, the editor plugin, docs, the example project, and the
  tests.
- Project walking computes each directory's relative path once by
  string prefix instead of calling `Path.relative_to` for every
  file and directory (the walk hotspot at 10,000 files); scan,
  report, and stats output is unchanged.
- Glob matching narrows candidates by each pattern's literal
  prefix (exact and casefolded prefix ranges over the sorted file
  list) instead of matching every asset file against every glob
  entry; scan, report, and stats output is unchanged, including
  case-insensitive Windows spellings.
- `report --format json` no longer audits the project twice: the
  statistics section reuses the report's own audit result instead
  of walking and glob-matching the whole project a second time
  (about 1.9x faster at 10,000 files / 1,000 entries; output is
  unchanged).
- `docs/demo.md` re-recorded against 1.1.0: twelve commands,
  a mixed-kind glob entry showing file-count and estimated kind
  breakdown in `stats` and the Steam disclosure draft, and the
  plugin panel's List button.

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
