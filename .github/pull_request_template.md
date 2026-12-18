## What this changes

<!-- One fix or one feature. Link the issue it addresses, if any. -->

## Why

<!-- The problem this solves, in the user's terms. -->

## How it was verified

<!-- Quote the actual output, not just "tests pass". -->

```text
$ python -m unittest discover -s tests
(paste the result line here)
```

- [ ] Full test suite passes
- [ ] Example project still works: `scan` and `report` in `example-project/`
- [ ] New or changed behavior has a test

## Checklist

- [ ] Standard library only; no new dependencies
- [ ] Still a single file (`asset_ledger.py`); Python 3.9 compatible
- [ ] No network, telemetry, or Steamworks access added
- [ ] Existing `asset-ledger.json` files keep working (or the schema change
      and migration are explained above)
- [ ] Exit codes stay honest: 1 on audit problems, 2 on input errors
- [ ] README command table updated if commands or flags changed
- [ ] `CHANGELOG.md` `Unreleased` section updated
- [ ] Translations updated, or the ones that now lag are named here:
