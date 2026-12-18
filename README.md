# godot-asset-ledger

Track where every asset in your Godot game came from — and turn that record
into a Steam AI-disclosure draft, a credits list, and an audit report.

Steam asks every releasing game what AI-generated content it ships. Answering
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
    --origin third-party --license "CC-BY 4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. Audit: unrecorded files, empty licenses, AI entries missing
#    tool/model, entries pointing at missing files, duplicate entries.
#    Exit code 1 on problems, so it drops straight into CI.
python /path/to/asset_ledger.py scan .

# 4. Generate STEAM_AI_DISCLOSURE.md, CREDITS.md, AUDIT.md.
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
| `init [project]` | Create an empty `asset-ledger.json` (`--force` to overwrite). |
| `add <file\|folder\|glob>...` | Record assets. A folder adds every asset file under it; `--as-glob` records the folder as one `folder/**` entry. Duplicates are skipped. |
| `scan [project]` | Audit the project against the ledger. Exit 1 if problems are found. `--json` for machine-readable output, `--exclude PATTERN` (repeatable) for extra exclusions. |
| `report [project]` | Write `STEAM_AI_DISCLOSURE.md`, `CREDITS.md`, and `AUDIT.md` (`--out DIR` to choose where). Files are written even when the audit fails; exit 1 if problems are found, 0 if the audit passes. |

`--help` works on every command; `--version` prints the version.

Asset files are detected by extension: `png jpg jpeg webp svg tga bmp hdr
exr` (texture), `glb gltf obj fbx stl dae` (model), `wav ogg mp3 flac opus`
(audio), `ttf otf` (font). `.godot/` and `.git/` are always excluded from
scans. An `--exclude` pattern without a slash (e.g. `--exclude vendor`)
matches that name at any depth, so it also excludes `a/vendor/`.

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
- `kind` — `texture`, `model`, `audio`, `font`, `other`, or `mixed`
  (auto-detected from the extension when adding).
- `origin` — `ai-generated`, `ai-assisted`, `self-made`, or `third-party`.
- `tool` / `model` — required by `scan` for AI origins.
- `license` — required by `scan` for every entry.
- `credit`, `source_url`, `human_edited`, `notes` — as applicable.

## What the disclosure draft covers

`STEAM_AI_DISCLOSURE.md` groups pre-generated AI content (assets that ship
with the game and that players see or hear) by kind and tool, and produces
a paste-ready draft plus the recorded items behind it. A separate
live-generated section asks you to confirm whether the game generates
content with AI while it runs, and to describe the guardrails if it does.

Steam's rules change. Always check the current Steamworks Content Survey
documentation before submitting, and edit the draft yourself. This tool is
not legal advice.

## Development

```sh
python -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE). 한국어 설명은 [README.ko.md](README.ko.md)를
보세요.
