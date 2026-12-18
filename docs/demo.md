# Demo session

Recorded 2026-12-18 from a real run against a two-asset project
(`assets/textures/hero.png`, `assets/models/crate.glb`). Outputs are
verbatim; only the project path was shortened to `.`.

```console
$ python asset_ledger.py init .
created ./asset-ledger.json
next: add assets, e.g. `add assets --origin ai-generated --tool <tool> --model <model> --license <license>`

$ python asset_ledger.py add assets/textures --origin ai-generated --tool ExampleGen --model v1 --license "Commercial use (tool terms)"
added 1 entry, skipped 0 already recorded; ledger now has 1 entries

$ python asset_ledger.py scan .
project: .
asset files found: 2
ledger entries: 1
unrecorded asset files: 1
  - assets/models/crate.glb
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
result: FAIL, 1 problem(s)
# exit code 1

$ python asset_ledger.py add assets/models/crate.glb --origin self-made --license "All rights reserved (own work)"
added 1 entry, skipped 0 already recorded; ledger now has 2 entries

$ python asset_ledger.py scan .
asset files found: 2
ledger entries: 2
unrecorded asset files: 0
result: OK, no problems

$ python asset_ledger.py report .
wrote ./STEAM_AI_DISCLOSURE.md
wrote ./CREDITS.md
wrote ./AUDIT.md
audit: PASS (see AUDIT.md)

$ python asset_ledger.py export-csv . --out -
path,kind,origin,tool,model,license,credit,source_url,human_edited,notes
assets/models/crate.glb,model,self-made,,,All rights reserved (own work),,,false,
assets/textures/hero.png,texture,ai-generated,ExampleGen,v1,Commercial use (tool terms),,,false,
```
