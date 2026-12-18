---
name: Bug report
about: Something the tool did is wrong, or a check passed when it should not have
title: "[Bug] "
labels: bug
assignees: ""
---

## What happened

<!-- What did the tool do, and what did you expect instead?
     A scan/report that silently passes a real problem is a serious bug —
     please say so plainly if that is what happened. -->

## Steps to reproduce

1.
2.
3.

## Exact command and full output

```sh
python asset_ledger.py ...
```

```text
(paste the full output here, including the exit code if you know it)
```

## Minimal ledger

<!-- The smallest asset-ledger.json that reproduces the problem.
     Remove anything private (real names, unreleased asset paths) first. -->

```json
{
  "schema_version": 1,
  "project": "example",
  "entries": []
}
```

## Environment

- godot-asset-ledger version (`python asset_ledger.py --version`):
- Python version (`python --version`):
- Operating system:
- Godot version (if relevant):
