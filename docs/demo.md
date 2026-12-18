# Demo session

Recorded 2026-12-18 from a real run of godot-asset-ledger 0.3.0 against
a three-asset project (`assets/textures/hero.png`,
`assets/models/crate.glb`, `assets/audio/theme.ogg`) with an existing
`ATTRIBUTION.md`:

```markdown
| File | Source | Author | License |
| --- | --- | --- | --- |
| assets/models/crate.glb | https://example.com/crate | Example Artist | CC-BY 4.0 |
| assets/audio/theme.ogg | https://example.com/theme | Example Composer | CC0 1.0 |
```

Outputs are verbatim; only the project path was shortened to `.`.

```console
$ python asset_ledger.py --version
godot-asset-ledger 0.3.0
# exit code 0

$ python asset_ledger.py init .
created ./asset-ledger.json
next: add assets, e.g. `add assets --origin ai-generated --tool <tool> --model <model> --license <license>`
# exit code 0

$ python asset_ledger.py add assets/textures --origin ai-generated --tool ExampleGen --model v1 --license "Commercial use (tool terms)"
added 1 entry, skipped 0 already recorded; ledger now has 1 entry
# exit code 0

$ python asset_ledger.py scan .
project: .
asset files found: 3
ledger entries: 1
unrecorded asset files: 2
  - assets/audio/theme.ogg
  - assets/models/crate.glb
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
result: FAIL, 2 problem(s)
# exit code 1

$ python asset_ledger.py add --from-attribution ATTRIBUTION.md
added 2 entries from attribution table, skipped 0 already recorded, 0 row(s) not imported; ledger now has 3 entries
# exit code 0

$ python asset_ledger.py scan .
project: .
asset files found: 3
ledger entries: 3
unrecorded asset files: 0
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
result: OK, no problems
# exit code 0

$ python asset_ledger.py report .
wrote ./STEAM_AI_DISCLOSURE.md
wrote ./CREDITS.md
wrote ./AUDIT.md
audit: PASS (see AUDIT.md)
# exit code 0

$ python asset_ledger.py export-csv . --out -
path,kind,origin,tool,model,license,credit,source_url,human_edited,notes
assets/audio/theme.ogg,audio,third-party,,,CC0 1.0,Example Composer,https://example.com/theme,false,
assets/models/crate.glb,model,third-party,,,CC-BY 4.0,Example Artist,https://example.com/crate,false,
assets/textures/hero.png,texture,ai-generated,ExampleGen,v1,Commercial use (tool terms),,,false,
# exit code 0
```

The Godot editor plugin prototype (`addons/godot_asset_ledger/`) runs
the same `scan` and `report` commands from an **Asset Ledger** bottom
panel and shows this output and the exit code in the editor. See the
README for setup.
