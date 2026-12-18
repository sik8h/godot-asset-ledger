# Changelog

All notable changes to godot-asset-ledger are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
