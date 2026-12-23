# Demo session

Recorded 2026-12-23 from a real run of godot-asset-ledger 1.2.0
against a six-asset project: four AI-generated files under
`assets/ai/` (two textures, one model, one audio file, recorded as
one mixed-kind glob entry), plus `assets/models/rock.glb` and
`assets/audio/rain.ogg` with an existing `ATTRIBUTION.md`:

```markdown
| File | Source | Author | License |
| --- | --- | --- | --- |
| assets/models/rock.glb | https://example.com/rock | Example Artist | CC-BY-4.0 |
| assets/audio/rain.ogg | https://example.com/rain | Example Composer | CC0-1.0 |
```

Outputs are verbatim; only the project path was shortened to `.`
(the tool prints the project folder name, not the full path, unless
`--show-path` is given).

The CLI has twelve commands: `init`, `add`, `export-csv`, `scan`,
`report`, `merge`, `diff`, `remove`, `update`, `stats`, `list`,
and `completion`. This session uses seven of them.

```console
$ python asset_ledger.py --version
godot-asset-ledger 1.2.0
# exit code 0

$ python asset_ledger.py init .
created ./asset-ledger.json
next: add assets, e.g. `add assets --origin ai-generated --tool <tool> --model <model> --license <license>`
# exit code 0

$ python asset_ledger.py add 'assets/ai/**' --origin ai-generated --tool ExampleGen --model v1 --license 'Commercial use (tool terms)'
added 1 entry, skipped 0 already recorded; ledger now has 1 entry
# exit code 0

$ python asset_ledger.py scan .
project: ledger-demo
asset files found: 6
ledger entries: 1
unrecorded asset files: 2
  - assets/audio/rain.ogg
  - assets/models/rock.glb
entries with empty license: 0
AI entries missing tool or model: 0
entries requiring attribution but with no credit line: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: FAIL, 2 problem(s)
# exit code 1

$ python asset_ledger.py add --from-attribution ATTRIBUTION.md
added 2 entries from attribution table, skipped 0 already recorded, 0 row(s) not imported; ledger now has 3 entries
# exit code 0

$ python asset_ledger.py scan .
project: ledger-demo
asset files found: 6
ledger entries: 3
unrecorded asset files: 0
entries with empty license: 0
AI entries missing tool or model: 0
entries requiring attribution but with no credit line: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: OK, no problems
# exit code 0

$ python asset_ledger.py list .
path                    kind   origin        tool        model  license
----------------------  -----  ------------  ----------  -----  ---------------------------
assets/ai/**            mixed  ai-generated  ExampleGen  v1     Commercial use (tool terms)
assets/audio/rain.ogg   audio  third-party   -           -      CC0-1.0
assets/models/rock.glb  model  third-party   -           -      CC-BY-4.0
3 entries of 3 entries shown
# exit code 0

$ python asset_ledger.py stats .
project: ledger-demo
ledger entries: 3 (1 glob)
by origin:
  ai-generated: 1 (33.3%) (by files: 4, 66.7%)
  ai-assisted: 0 (0.0%) (by files: 0, 0.0%)
  self-made: 0 (0.0%) (by files: 0, 0.0%)
  third-party: 2 (66.7%) (by files: 2, 33.3%)
by kind:
  texture: 0 (0.0%) (by files: 2, 33.3%)
  model: 1 (33.3%) (by files: 2, 33.3%)
  audio: 1 (33.3%) (by files: 2, 33.3%)
  font: 0 (0.0%) (by files: 0, 0.0%)
  text: 0 (0.0%) (by files: 0, 0.0%)
  localization: 0 (0.0%) (by files: 0, 0.0%)
  other: 0 (0.0%) (by files: 0, 0.0%)
  mixed: 1 (33.3%) (by files: 0, 0.0%)
by tool:
  (not recorded): 2 (66.7%)
  ExampleGen: 1 (33.3%)
by license:
  CC-BY-4.0: 1 (33.3%)
  CC0-1.0: 1 (33.3%)
  Commercial use (tool terms): 1 (33.3%)
AI entries: 1 (33.3% of entries; by files: 4, 66.7% of asset files)
human-edited entries: 0 (0.0% of entries; 0 of 1 AI entries, 0.0%)
asset files found: 6
recorded asset files: 6 (100.0% coverage, 0 unrecorded)
# exit code 0

$ python asset_ledger.py report .
wrote ./STEAM_AI_DISCLOSURE.md
wrote ./ITCH_AI_DISCLOSURE.md
wrote ./CREDITS.md
wrote ./AUDIT.md
audit: PASS (see AUDIT.md)
# exit code 0
```

Note how the single glob entry is counted both ways: `stats` shows
AI entries as 33.3% of entries but 66.7% of asset files, and the
mixed-kind entry is split by file extension in the by-files kind
distribution (texture 2, model 1, audio 1). The generated
`STEAM_AI_DISCLOSURE.md` paste-ready draft says the same:

```text
- mixed assets (1 recorded item(s), covering 4 file(s): 1 AI-generated; estimated kind breakdown by file extension: texture 2, model 1, audio 1), created with the help of ExampleGen (model(s): v1).
```

The Godot editor plugin (`addons/godot_asset_ledger/`) runs the
same CLI from an **Asset Ledger** bottom panel. Its buttons are
**Add**, **Scan**, **Report**, **HTML Report**, **Open HTML**,
**Stats**, and **List**; the List button runs the `list` command
above and shows the entry table in the panel output. See the
README for setup.
