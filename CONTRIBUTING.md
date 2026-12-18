# Contributing

Thanks for helping improve godot-asset-ledger. Bug reports, feature ideas,
documentation fixes, and translations are all welcome.

## Ground rules

These are the design constraints that keep the tool trustworthy. A change
that breaks one of them needs a very good reason, discussed in an issue first:

- **Python standard library only.** No third-party dependencies, ever.
- **Single file.** The tool ships as `asset_ledger.py`; users must be able to
  copy one file into their project and run it.
- **No network, no telemetry, no accounts.** The tool never phones home and
  never touches Steamworks. It reports what your records say; it does not
  verify licenses and it is not legal advice.
- **Python 3.9+.** Do not use syntax or standard-library APIs newer than 3.9.
- **Ledger compatibility.** `asset-ledger.json` files written by older
  versions must keep working. Schema changes need a `schema_version` bump
  and a migration path, discussed in an issue first.
- **Honest exit codes.** `scan` and `report` exit 1 when the audit finds
  problems, 2 on usage/input errors, 0 only on a clean pass. A check that
  silently passes is worse than no check.

## Development setup

No installation is needed. Clone the repository and run the tool directly:

```sh
git clone https://github.com/sik8h/godot-asset-ledger
cd godot-asset-ledger
python asset_ledger.py --help
```

Try it on the bundled example before changing anything:

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## Running the tests

```sh
python -m unittest discover -s tests -v
```

Every behavior change needs a test. Tests use temporary directories and must
not touch the network or files outside the temp dir. CI runs the suite on
Ubuntu and Windows with Python 3.9 and 3.12; a change is not done until it
would pass there too (mind path separators and line endings).

## Making a change

1. For anything beyond a small fix, open an issue first so the approach can
   be agreed before code is written.
2. Keep the change focused: one fix or one feature per pull request.
3. Update the README command table when you add or change a command or flag,
   and add a line to the `Unreleased` section of `CHANGELOG.md`.
4. Run the full test suite and the example-project scan/report above.
5. Describe in the pull request what changed, why, and how you verified it,
   quoting the actual test output rather than saying "tests pass".

## Translations

`README.md` (English) is the reference. `README.ko.md`, `README.ja.md`,
`README.zh.md`, and `README.es.md` are translations of it. When you change
the English README, updating the translations in the same pull request is
appreciated but not required — note in the pull request which translations
now lag behind. New translations are welcome; name the file
`README.<language-code>.md` and link it from the English README.

## Reporting bugs

Use the bug report template. The most useful reports include the exact
command, the full output, your Python version, and a minimal
`asset-ledger.json` that reproduces the problem. Please remove anything
private from your ledger before posting it.

## License

By contributing, you agree that your contributions are licensed under the
MIT License, the same license as the project.
