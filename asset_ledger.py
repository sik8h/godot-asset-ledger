#!/usr/bin/env python3
"""godot-asset-ledger: track where every game asset came from.

A single-file, standard-library-only CLI. It keeps a plain JSON ledger
(``asset-ledger.json``) inside your Godot project recording, for each asset
or asset glob: what it is, whether AI made it, which tool/model, its
license, and the credit line. From that ledger it audits the project for
unrecorded or undocumented assets and generates a Steam AI-disclosure
draft, a credits list, and an audit report.

It never connects to Steamworks, holds no credentials, and submits
nothing. It reports what your records say; it does not verify that a
recorded license is genuine, and it is not legal advice.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

VERSION = "0.1.0"
SCHEMA_VERSION = 1
LEDGER_NAME = "asset-ledger.json"

ASSET_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".tga", ".bmp",  # textures / images
    ".hdr", ".exr",                                            # HDR images
    ".glb", ".gltf", ".obj", ".fbx", ".stl", ".dae",           # 3D models
    ".wav", ".ogg", ".mp3", ".flac", ".opus",                  # audio
    ".ttf", ".otf",                                            # fonts
}

KIND_BY_EXTENSION = {}
for _ext in (".png", ".jpg", ".jpeg", ".webp", ".svg", ".tga", ".bmp",
             ".hdr", ".exr"):
    KIND_BY_EXTENSION[_ext] = "texture"
for _ext in (".glb", ".gltf", ".obj", ".fbx", ".stl", ".dae"):
    KIND_BY_EXTENSION[_ext] = "model"
for _ext in (".wav", ".ogg", ".mp3", ".flac", ".opus"):
    KIND_BY_EXTENSION[_ext] = "audio"
for _ext in (".ttf", ".otf"):
    KIND_BY_EXTENSION[_ext] = "font"

KINDS = ("texture", "model", "audio", "font", "other", "mixed")
ORIGINS = ("ai-generated", "ai-assisted", "self-made", "third-party")
AI_ORIGINS = ("ai-generated", "ai-assisted")
DEFAULT_EXCLUDE_DIRS = (".godot", ".git")

ENTRY_FIELDS = (
    "path", "kind", "origin", "tool", "model", "license",
    "credit", "source_url", "human_edited", "notes",
)

DISCLAIMER = (
    "> **Not legal advice.** This document was generated from the records in "
    "`asset-ledger.json`; it reports what those records say and does not "
    "verify that any recorded license is genuine. Steam's rules change: "
    "always check the current Steamworks Content Survey documentation "
    "before submitting, and edit this draft yourself before pasting it "
    "into Steamworks."
)


class LedgerError(Exception):
    """User-facing error; printed to stderr, exit code 2."""


# --------------------------------------------------------------------------
# Paths and glob matching
# --------------------------------------------------------------------------

def is_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in "*?[")


def glob_to_regex(pattern: str) -> "re.Pattern[str]":
    """Translate a path glob (with ``**``) to a regex over POSIX paths."""
    i, n = 0, len(pattern)
    out = []
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if pattern.startswith("**/", i):
                out.append("(?:.*/)?")
                i += 3
            elif pattern.startswith("**", i):
                out.append(".*")
                i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in "!^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(ch))
                i += 1
            else:
                stuff = pattern[i + 1:j].replace("\\", "\\\\")
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                out.append(f"[{stuff}]")
                i = j + 1
        else:
            out.append(re.escape(ch))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def entry_matches(entry_path: str, rel_path: str) -> bool:
    if is_glob(entry_path):
        return glob_to_regex(entry_path).match(rel_path) is not None
    return entry_path == rel_path


def detect_kind(path_str: str) -> str:
    ext = os.path.splitext(path_str)[1].lower()
    return KIND_BY_EXTENSION.get(ext, "other")


def walk_project(project: Path, extra_excludes=()):
    """Return (asset_rel_paths, all_rel_paths), POSIX-style, sorted.

    ``.godot`` and ``.git`` directories are always excluded. Each entry in
    ``extra_excludes`` is a directory name or a glob matched against the
    relative path of files and directories.
    """
    exclude_res = [glob_to_regex(p) for p in extra_excludes]

    def excluded(rel: str) -> bool:
        if any(r.match(rel) or r.match(rel + "/") for r in exclude_res):
            return True
        # A pattern without a slash (e.g. ``vendor``) matches that name at
        # any depth, so ``--exclude vendor`` also excludes ``a/vendor``.
        parts = rel.split("/")
        for pattern in extra_excludes:
            if "/" in pattern:
                continue
            regex = glob_to_regex(pattern)
            if any(regex.match(part) for part in parts):
                return True
        return False

    assets, all_files = [], []
    for root, dirs, files in os.walk(project):
        root_path = Path(root)
        kept_dirs = []
        for d in dirs:
            rel = (root_path / d).relative_to(project).as_posix()
            if d in DEFAULT_EXCLUDE_DIRS:
                continue
            if excluded(rel):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in files:
            rel = (root_path / name).relative_to(project).as_posix()
            if excluded(rel):
                continue
            all_files.append(rel)
            if os.path.splitext(name)[1].lower() in ASSET_EXTENSIONS:
                assets.append(rel)
    return sorted(assets), sorted(all_files)


# --------------------------------------------------------------------------
# Ledger load / save
# --------------------------------------------------------------------------

def ledger_path(project: Path, override=None) -> Path:
    return Path(override) if override else project / LEDGER_NAME


def load_ledger(path: Path) -> dict:
    if not path.is_file():
        raise LedgerError(
            f"ledger not found: {path}\n"
            f"Run `init` in the project directory first."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise LedgerError(
            f"ledger is not valid UTF-8 text: {path} ({exc}); "
            f"re-save the file as UTF-8"
        )
    except json.JSONDecodeError as exc:
        raise LedgerError(f"ledger is not valid JSON: {path} ({exc})")
    except OSError as exc:
        raise LedgerError(f"cannot read ledger: {path} ({exc})")
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise LedgerError(f"ledger has no 'entries' list: {path}")
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise LedgerError(
            f"unsupported ledger schema_version {version!r} "
            f"(this tool understands {SCHEMA_VERSION}): {path}"
        )
    for entry in data["entries"]:
        if not isinstance(entry, dict):
            raise LedgerError(f"ledger entry is not an object: {entry!r}")
        entry_path = entry.get("path")
        if not isinstance(entry_path, str) or not entry_path.strip():
            raise LedgerError(
                f"ledger entry 'path' must be a non-empty string, "
                f"got {entry_path!r}: {entry!r}"
            )
        origin = entry.get("origin")
        if origin not in ORIGINS:
            raise LedgerError(
                f"ledger entry {entry_path!r} has invalid origin "
                f"{origin!r}; choose one of: {', '.join(ORIGINS)}"
            )
        kind = entry.get("kind")
        if kind not in KINDS:
            raise LedgerError(
                f"ledger entry {entry_path!r} has invalid kind "
                f"{kind!r}; choose one of: {', '.join(KINDS)}"
            )
    return data


def save_ledger(path: Path, data: dict) -> None:
    try:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise LedgerError(
            f"cannot write ledger: {path} ({exc}); "
            f"check that the directory exists and is writable"
        )


def new_entry(path_str, kind=None, origin="self-made", tool="", model="",
              license_="", credit="", source_url="", human_edited=False,
              notes="") -> dict:
    if origin not in ORIGINS:
        raise LedgerError(
            f"invalid origin {origin!r}; choose one of: {', '.join(ORIGINS)}"
        )
    if kind is not None and kind not in KINDS:
        raise LedgerError(
            f"invalid kind {kind!r}; choose one of: {', '.join(KINDS)}"
        )
    return {
        "path": path_str,
        "kind": kind or detect_kind(path_str),
        "origin": origin,
        "tool": tool,
        "model": model,
        "license": license_,
        "credit": credit,
        "source_url": source_url,
        "human_edited": bool(human_edited),
        "notes": notes,
    }


# --------------------------------------------------------------------------
# Audit
# --------------------------------------------------------------------------

def audit(project: Path, ledger: dict, extra_excludes=()) -> dict:
    """Run the checks. Returns a dict of problem lists."""
    assets, all_files = walk_project(project, extra_excludes)
    entries = ledger["entries"]

    unrecorded = [
        a for a in assets
        if not any(entry_matches(e["path"], a) for e in entries)
    ]
    missing_license = [
        e["path"] for e in entries if not str(e.get("license", "")).strip()
    ]
    missing_ai_info = [
        e["path"] for e in entries
        if e.get("origin") in AI_ORIGINS
        and (not str(e.get("tool", "")).strip()
             or not str(e.get("model", "")).strip())
    ]
    dangling = []
    for e in entries:
        p = e["path"]
        if is_glob(p):
            if not any(entry_matches(p, f) for f in all_files):
                dangling.append(p)
        elif p not in all_files and not (project / p).exists():
            dangling.append(p)

    path_counts = defaultdict(int)
    for e in entries:
        path_counts[e["path"]] += 1
    duplicate_entries = sorted(
        p for p, count in path_counts.items() if count > 1
    )

    return {
        "assets_found": len(assets),
        "entries": len(entries),
        "unrecorded_files": unrecorded,
        "missing_license": missing_license,
        "missing_ai_info": missing_ai_info,
        "dangling_entries": dangling,
        "duplicate_entries": duplicate_entries,
    }


def problem_count(result: dict) -> int:
    return sum(
        len(result[k])
        for k in ("unrecorded_files", "missing_license",
                  "missing_ai_info", "dangling_entries",
                  "duplicate_entries")
    )


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def resolve_project(value) -> Path:
    project = Path(value or ".").resolve()
    if not project.is_dir():
        raise LedgerError(f"project directory not found: {project}")
    return project


def cmd_init(args) -> int:
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    if path.exists() and not args.force:
        raise LedgerError(
            f"ledger already exists: {path} (use --force to overwrite)"
        )
    data = {
        "schema_version": SCHEMA_VERSION,
        "project": args.project_name or project.name,
        "entries": [],
    }
    save_ledger(path, data)
    print(f"created {path}")
    print("next: add assets, e.g. "
          "`add assets --origin ai-generated --tool <tool> --model <model> "
          "--license <license>`")
    return 0


def _rel_to_project(project: Path, target: Path) -> str:
    try:
        return target.resolve().relative_to(project).as_posix()
    except ValueError:
        raise LedgerError(f"path is outside the project directory: {target}")


def cmd_add(args) -> int:
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    ledger = load_ledger(path)
    existing = {e["path"] for e in ledger["entries"]}

    # Validate every target before writing anything.
    planned = []  # list of entry path strings
    for raw in args.targets:
        if is_glob(raw):
            planned.append(raw.replace(os.sep, "/"))
            continue
        target = Path(raw)
        if not target.is_absolute():
            target = project / target
        if not target.exists():
            raise LedgerError(f"target not found: {raw}")
        rel = _rel_to_project(project, target)
        if target.is_dir():
            if args.as_glob:
                planned.append(f"{rel}/**" if rel != "." else "**")
            else:
                assets, _ = walk_project(target)
                if not assets:
                    raise LedgerError(
                        f"no asset files found under directory: {raw} "
                        f"(supported: {', '.join(sorted(ASSET_EXTENSIONS))})"
                    )
                prefix = "" if rel == "." else rel + "/"
                planned.extend(prefix + a for a in assets)
        else:
            planned.append(rel)

    added, skipped = 0, 0
    for path_str in planned:
        if path_str in existing:
            skipped += 1
            continue
        kind = args.kind
        if kind is None and is_glob(path_str):
            kind = detect_kind(path_str)
            if kind == "other":
                kind = "mixed"
        ledger["entries"].append(new_entry(
            path_str, kind=kind, origin=args.origin, tool=args.tool,
            model=args.model, license_=args.license, credit=args.credit,
            source_url=args.source_url, human_edited=args.human_edited,
            notes=args.notes,
        ))
        existing.add(path_str)
        added += 1

    ledger["entries"].sort(key=lambda e: e["path"])
    save_ledger(path, ledger)
    print(f"added {added} entr{'y' if added == 1 else 'ies'}, "
          f"skipped {skipped} already recorded; "
          f"ledger now has {len(ledger['entries'])} entries")
    return 0


def _print_section(title, items):
    print(f"{title}: {len(items)}")
    for item in items:
        print(f"  - {item}")


def cmd_scan(args) -> int:
    project = resolve_project(args.project)
    ledger = load_ledger(ledger_path(project, args.ledger))
    result = audit(project, ledger, args.exclude)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"project: {project}")
        print(f"asset files found: {result['assets_found']}")
        print(f"ledger entries: {result['entries']}")
        _print_section("unrecorded asset files", result["unrecorded_files"])
        _print_section("entries with empty license",
                       result["missing_license"])
        _print_section("AI entries missing tool or model",
                       result["missing_ai_info"])
        _print_section("entries pointing at missing files",
                       result["dangling_entries"])
        _print_section("duplicate entries (same path recorded more "
                       "than once)", result["duplicate_entries"])
        total = problem_count(result)
        print("result: " + ("OK, no problems" if total == 0
                            else f"FAIL, {total} problem(s)"))
    return 1 if problem_count(result) else 0


# --------------------------------------------------------------------------
# Report generation
# --------------------------------------------------------------------------

def _group_ai_entries(entries):
    groups = defaultdict(list)
    for e in entries:
        if e.get("origin") in AI_ORIGINS:
            groups[(e.get("kind", "other"),
                    str(e.get("tool", "")).strip() or "(tool not recorded)")
                   ].append(e)
    return dict(sorted(groups.items()))


def render_steam_disclosure(ledger: dict) -> str:
    entries = ledger["entries"]
    groups = _group_ai_entries(entries)
    lines = [
        "# Steam AI Disclosure — draft",
        "",
        DISCLAIMER,
        "",
        "## Pre-generated AI content (paste-ready draft)",
        "",
    ]
    if not groups:
        lines += [
            "No AI-generated or AI-assisted assets are recorded in the "
            "ledger. If that is accurate, the pre-generated section of the "
            "Content Survey can state that no AI-generated content ships "
            "with the game.",
            "",
        ]
    else:
        draft = [
            "This game contains AI-generated content that ships with the "
            "game and is consumed by players, in the following areas:",
            "",
        ]
        for (kind, tool), items in groups.items():
            models = sorted({str(e.get("model", "")).strip()
                             for e in items if str(e.get("model", "")).strip()})
            edited = sum(1 for e in items if e.get("human_edited"))
            line = (f"- {kind} assets ({len(items)} recorded item(s)), "
                    f"generated with {tool}")
            if models:
                line += f" (model(s): {', '.join(models)})"
            if edited:
                line += (f"; {edited} item(s) were further edited by a "
                         f"human before shipping")
            draft.append(line + ".")
        draft += [
            "",
            "All AI-generated content was reviewed by the developer before "
            "release and follows the same content rules as the rest of "
            "the game.",
        ]
        lines += ["```text", *draft, "```", ""]
        lines += ["### Recorded items behind this draft", ""]
        for (kind, tool), items in groups.items():
            lines.append(f"#### {kind} — {tool}")
            lines.append("")
            for e in items:
                note = f" — {e['notes']}" if e.get("notes") else ""
                lines.append(f"- `{e['path']}` ({e.get('origin')}){note}")
            lines.append("")
    lines += [
        "## Live-generated AI content (confirm before submitting)",
        "",
        "- [ ] The game does **not** generate content with AI while it "
        "runs. (If true, say so in the Content Survey and skip the rest "
        "of this section.)",
        "- [ ] The game **does** generate content with AI while it runs. "
        "Describe the guardrails that prevent illegal content below:",
        "",
        "  Guardrails: ______________________________________________",
        "",
        "## Not covered by this draft",
        "",
        "Self-made and third-party assets, and AI tools used only to work "
        "faster during development (whose output does not ship), are "
        "recorded in the ledger and in `CREDITS.md` but are not part of "
        "the pre-generated disclosure above. Check the current Steamworks "
        "wording for where each category belongs.",
        "",
    ]
    return "\n".join(lines)


def _md_cell(value) -> str:
    """Escape a value for a Markdown table cell."""
    return (str(value).replace("\r\n", " ").replace("\n", " ")
            .replace("\r", " ").replace("|", "\\|"))


def render_credits(ledger: dict) -> str:
    entries = ledger["entries"]
    lines = ["# Credits and licenses", "", DISCLAIMER, ""]
    credited = [e for e in entries
                if str(e.get("credit", "")).strip()
                or str(e.get("license", "")).strip()]
    if not credited:
        lines += ["No credit or license information is recorded yet.", ""]
    else:
        lines += [
            "| Asset | Credit | License | Source |",
            "|---|---|---|---|",
        ]
        for e in sorted(credited, key=lambda x: x["path"]):
            source = str(e.get("source_url", "")).strip()
            lines.append(
                f"| `{_md_cell(e['path'])}` | {_md_cell(e.get('credit', ''))} | "
                f"{_md_cell(e.get('license', ''))} | {_md_cell(source)} |"
            )
        lines.append("")
    no_credit = [e["path"] for e in entries
                 if not str(e.get("credit", "")).strip()]
    lines += [f"Entries without a credit line: {len(no_credit)}", ""]
    lines += [f"- `{p}`" for p in no_credit]
    if no_credit:
        lines.append("")
    return "\n".join(lines)


def render_audit(project: Path, ledger: dict, result: dict) -> str:
    total = problem_count(result)
    lines = [
        "# Asset ledger audit",
        "",
        DISCLAIMER,
        "",
        f"- Project: `{project.name or project}`",
        f"- Asset files found: {result['assets_found']}",
        f"- Ledger entries: {result['entries']}",
        f"- Result: {'PASS, no problems' if total == 0 else f'FAIL, {total} problem(s)'}",
        "",
    ]
    sections = [
        ("Unrecorded asset files", result["unrecorded_files"],
         "Add each file (or a glob covering it) to the ledger."),
        ("Entries with empty license", result["missing_license"],
         "Record the license, or remove the asset."),
        ("AI entries missing tool or model", result["missing_ai_info"],
         "Record which tool and model generated the asset."),
        ("Entries pointing at missing files", result["dangling_entries"],
         "Fix the path, or remove the stale entry."),
        ("Duplicate entries (same path recorded more than once)",
         result["duplicate_entries"],
         "Merge the duplicates into one entry and delete the rest."),
    ]
    for title, items, hint in sections:
        lines += [f"## {title}: {len(items)}", ""]
        if items:
            lines += [f"- `{p}`" for p in items]
            lines += ["", f"Fix: {hint}", ""]
    return "\n".join(lines)


def cmd_report(args) -> int:
    project = resolve_project(args.project)
    ledger = load_ledger(ledger_path(project, args.ledger))
    result = audit(project, ledger, args.exclude)
    out_dir = Path(args.out).resolve() if args.out else project
    outputs = {
        "STEAM_AI_DISCLOSURE.md": render_steam_disclosure(ledger),
        "CREDITS.md": render_credits(ledger),
        "AUDIT.md": render_audit(project, ledger, result),
    }
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, text in outputs.items():
            (out_dir / name).write_text(text, encoding="utf-8")
            print(f"wrote {out_dir / name}")
    except OSError as exc:
        raise LedgerError(
            f"cannot write report files to {out_dir} ({exc}); "
            f"check that the directory is writable"
        )
    total = problem_count(result)
    print(f"audit: {'PASS' if total == 0 else f'FAIL, {total} problem(s)'} "
          f"(see AUDIT.md)")
    # Files are written either way; a failing audit still exits 1 so CI
    # and scripts notice the problems.
    return 1 if total else 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="godot-asset-ledger",
        description="Track where every Godot game asset came from; audit "
                    "the ledger and generate a Steam AI-disclosure draft, "
                    "credits, and an audit report.",
    )
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command", metavar="command")

    def common(p):
        p.add_argument("project", nargs="?", default=".",
                       help="project directory (default: current directory)")
        p.add_argument("--ledger", default=None,
                       help=f"ledger file (default: <project>/{LEDGER_NAME})")

    p_init = sub.add_parser("init", help="create an empty asset-ledger.json")
    common(p_init)
    p_init.add_argument("--project-name", default=None,
                        help="project name stored in the ledger")
    p_init.add_argument("--force", action="store_true",
                        help="overwrite an existing ledger")
    p_init.set_defaults(func=cmd_init)

    p_add = sub.add_parser(
        "add", help="add a file, a folder (bulk), or a glob pattern")
    p_add.add_argument("targets", nargs="+",
                       help="file, folder, or glob (e.g. 'assets/textures/**')")
    p_add.add_argument("--project", default=".",
                       help="project directory (default: current directory)")
    p_add.add_argument("--ledger", default=None,
                       help=f"ledger file (default: <project>/{LEDGER_NAME})")
    p_add.add_argument("--kind", choices=KINDS, default=None,
                       help="asset kind (default: detected from extension)")
    p_add.add_argument("--origin", choices=ORIGINS, default="self-made",
                       help="where the asset came from (default: self-made)")
    p_add.add_argument("--tool", default="", help="generation tool, if AI")
    p_add.add_argument("--model", default="", help="generation model, if AI")
    p_add.add_argument("--license", default="", help="license name")
    p_add.add_argument("--credit", default="", help="credit line")
    p_add.add_argument("--source-url", default="", help="where it came from")
    p_add.add_argument("--human-edited", action="store_true",
                       help="a human edited the asset after generation")
    p_add.add_argument("--notes", default="", help="free-form notes")
    p_add.add_argument("--as-glob", action="store_true",
                       help="record a folder as one 'folder/**' glob entry "
                            "instead of one entry per file")
    p_add.set_defaults(func=cmd_add)

    p_scan = sub.add_parser(
        "scan", help="audit the project against the ledger (exit 1 on "
                     "problems)")
    common(p_scan)
    p_scan.add_argument("--exclude", action="append", default=[],
                        metavar="PATTERN",
                        help="extra directory name or glob to exclude "
                             "(repeatable; .godot/.git are always excluded)")
    p_scan.add_argument("--json", action="store_true",
                        help="print the audit result as JSON")
    p_scan.set_defaults(func=cmd_scan)

    p_report = sub.add_parser(
        "report", help="generate STEAM_AI_DISCLOSURE.md, CREDITS.md, "
                       "AUDIT.md (files are written even when the audit "
                       "fails; exit 1 if problems are found)")
    common(p_report)
    p_report.add_argument("--out", default=None,
                          help="output directory (default: project directory)")
    p_report.add_argument("--exclude", action="append", default=[],
                          metavar="PATTERN",
                          help="extra directory name or glob to exclude "
                               "(repeatable)")
    p_report.set_defaults(func=cmd_report)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except LedgerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
