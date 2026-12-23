#!/usr/bin/env python3
"""godot-asset-ledger: track where every game asset came from.

A single-file, standard-library-only CLI. It keeps a plain JSON ledger
(``asset-ledger.json``) inside your Godot project recording, for each asset
or asset glob: what it is, whether AI made it, which tool/model, its
license, and the credit line. From that ledger it audits the project for
unrecorded or undocumented assets and generates Steam and itch.io AI-disclosure
drafts, a credits list, and an audit report.

It never connects to Steamworks, holds no credentials, and submits
nothing. It reports what your records say; it does not verify that a
recorded license is genuine, and it is not legal advice.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import difflib
import html
import io
import json
import os
import re
import stat
import sys
import tempfile
import warnings
from collections import defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path

VERSION = "1.2.0"
SCHEMA_VERSION = 1
LEDGER_NAME = "asset-ledger.json"
CONFIG_NAME = "asset-ledger.config.json"
REPORT_FORMATS = ("md", "html", "json")
CONFIG_KEYS = ("exclude", "strict_license", "report_format",
               "show_path", "live_generated", "store_ai",
               "guardrails", "store_ai_details", "itch_code")
FINAL_DISCLOSURE_NAME = "ai-disclosure.md"
ITCH_DISCLOSURE_NAME = "ITCH_AI_DISCLOSURE.md"

ASSET_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".tga", ".bmp",  # textures / images
    ".hdr", ".exr",                                            # HDR images
    ".glb", ".gltf", ".obj", ".fbx", ".stl", ".dae",           # 3D models
    ".wav", ".ogg", ".mp3", ".flac", ".opus",                  # audio
    ".ttf", ".otf",                                            # fonts
    ".po", ".translation",                                     # localization
}
# Deliberately NOT asset extensions: .txt/.md (notes and docs would flood
# every scan), .csv/.json (ambiguous data; record with --kind localization
# or text explicitly when they ship as narrative/localization content).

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
for _ext in (".po", ".translation"):
    KIND_BY_EXTENSION[_ext] = "localization"
# Detected when a file is added explicitly, but not scanned as assets
# (see ASSET_EXTENSIONS note above).
for _ext in (".txt", ".md"):
    KIND_BY_EXTENSION[_ext] = "text"

KINDS = ("texture", "model", "audio", "font", "text", "localization",
         "other", "mixed")
ORIGINS = ("ai-generated", "ai-assisted", "self-made", "third-party")
AI_ORIGINS = ("ai-generated", "ai-assisted")
DEFAULT_EXCLUDE_DIRS = (".godot", ".git")

ENTRY_FIELDS = (
    "path", "kind", "origin", "tool", "model", "license",
    "credit", "source_url", "license_checked_on",
    "attribution_required", "human_edited", "notes",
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


# Each ``**/`` becomes ``(?:.*/)?``; repeated ones backtrack
# exponentially on non-matching paths, so cap them well below the
# blow-up point. Real ledger patterns need at most one or two.
MAX_GLOB_STARSTAR = 3


def validate_entry_path(path_str: str) -> str:
    """Normalize and validate a ledger entry path; return POSIX form.

    Entry paths must stay inside the project: absolute paths, drive
    letters, and ``..`` segments are rejected, backslashes are
    normalized to slashes, and ``**`` is capped (see above).
    """
    normalized = path_str.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if not normalized:
        raise LedgerError("entry 'path' must be a non-empty string")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise LedgerError(
            f"entry path must be relative to the project directory, "
            f"not absolute: {path_str!r}"
        )
    if ".." in normalized.split("/"):
        raise LedgerError(
            f"entry path must not contain '..' segments: {path_str!r}"
        )
    if normalized.count("**") > MAX_GLOB_STARSTAR:
        raise LedgerError(
            f"entry path has too many '**' (max {MAX_GLOB_STARSTAR}): "
            f"{path_str!r}"
        )
    if is_glob(normalized):
        glob_to_regex(normalized)  # reject invalid classes, e.g. [z-a]
    return normalized


# A backtracking regex tries every way to split the path between its
# wildcards, which grows with the power of their number; above this
# many, matching switches to _LinearGlob.
MAX_REGEX_WILDCARDS = 2


class _LinearGlob:
    """Matches a many-wildcard glob in one pass over the path.

    Tracks the set of pattern positions reachable after each character
    as bits of an int instead of backtracking. ``tokens`` is a list of
    (kind, regex): ``one`` consumes one character, ``any`` any number
    of them, and ``opt`` none, making the next two tokens optional.
    """

    def __init__(self, tokens, flags: int):
        self._chars = [re.compile(rx, flags) for _kind, rx in tokens]
        self._any = sum(1 << i for i, (kind, _rx) in enumerate(tokens)
                        if kind == "any")
        self._opt = sum(1 << i for i, (kind, _rx) in enumerate(tokens)
                        if kind == "opt")
        self._accept = 1 << len(tokens)
        self._masks = {}

    def _closure(self, states: int) -> int:
        while True:
            optional = states & self._opt
            grown = (states | (states & self._any) << 1
                     | optional << 1 | optional << 3)
            if grown == states:
                return states
            states = grown

    def match(self, text: str):
        states = self._closure(1)
        for ch in text:
            mask = self._masks.get(ch)
            if mask is None:
                mask = self._masks[ch] = sum(
                    1 << i for i, rx in enumerate(self._chars)
                    if rx.match(ch))
            states &= mask
            states = self._closure(
                states & self._any | (states & ~self._any) << 1)
            if not states:
                return None
        return True if states & self._accept else None


@lru_cache(maxsize=512)
def glob_to_regex(pattern: str, ignore_case: bool = False):
    """Compile a path glob (with ``**``) for matching POSIX paths.

    Returns an object whose ``match(path)`` is not None when the glob
    covers the whole path: a regex, or a _LinearGlob for patterns with
    many wildcards, where a regex could take minutes to hours.

    ``ignore_case`` is the Windows fallback: NTFS preserves case but
    matches case-insensitively, so a ledger written as
    ``ASSETS/crate.glb`` refers to the same file as ``assets/Crate.GLB``.
    """
    if pattern.count("**") > MAX_GLOB_STARSTAR:
        raise LedgerError(
            f"glob pattern has too many '**' (max {MAX_GLOB_STARSTAR}): "
            f"{pattern!r}"
        )
    i, n = 0, len(pattern)
    last_bracket = pattern.rfind("]")
    out = []
    tokens = []

    def one(regex: str) -> None:
        out.append(regex)
        tokens.append(("one", regex))

    while i < n:
        ch = pattern[i]
        if ch == "*":
            if pattern.startswith("**/", i):
                out.append("(?:.*/)?")
                tokens += [("opt", "(?!)"), ("any", "."), ("one", "/")]
                i += 3
            elif pattern.startswith("**", i):
                out.append(".*")
                tokens.append(("any", "."))
                i += 2
            else:
                out.append("[^/]*")
                tokens.append(("any", "[^/]"))
                i += 1
        elif ch == "?":
            one("[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in "!^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            j = pattern.find("]", j) if j <= last_bracket else -1
            if j < 0:
                one(re.escape(ch))
                i += 1
            else:
                stuff = pattern[i + 1:j].replace("\\", "\\\\")
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                one(f"[{stuff}]")
                i = j + 1
        else:
            one(re.escape(ch))
            i += 1
    flags = re.IGNORECASE if ignore_case else 0
    try:
        # A literal '[' inside a class (e.g. [[]x[]]) is valid here
        # but makes re warn about possible nested sets; the glob
        # meaning is already fixed by the translation above.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            regex = re.compile("^" + "".join(out) + "$", flags)
            if (sum(kind == "any" for kind, _rx in tokens)
                    > MAX_REGEX_WILDCARDS):
                return _LinearGlob(tokens, flags)
            return regex
    except re.error as exc:
        # e.g. a reversed character range: [z-a].png
        raise LedgerError(
            f"invalid glob pattern {pattern!r}: {exc}; "
            f"check character ranges such as [a-z]"
        ) from None


def entry_matches(entry_path: str, rel_path: str) -> bool:
    """True if a ledger entry covers a project-relative path.

    Exact (case-sensitive) match first; a case-insensitive match also
    counts, because on Windows the two spellings are the same file and
    flagging both sides would be a false FAIL.
    """
    if is_glob(entry_path):
        return (glob_to_regex(entry_path).match(rel_path) is not None
                or glob_to_regex(entry_path, ignore_case=True)
                .match(rel_path) is not None)
    return (entry_path == rel_path
            or entry_path.casefold() == rel_path.casefold())


def _glob_literal_prefix(pattern: str) -> str:
    """Literal text before the first glob magic character.

    Every path the pattern can match (case-sensitively or not) starts
    with this text, so it can narrow regex candidates by prefix range
    instead of matching every file against every glob.
    """
    for i, ch in enumerate(pattern):
        if ch in "*?[":
            return pattern[:i]
    return pattern


def _prefix_bounds(sorted_strings, prefix: str):
    """[lo, hi) index range of strings starting with ``prefix``."""
    lo = bisect.bisect_left(sorted_strings, prefix)
    if not prefix:
        return lo, len(sorted_strings)
    last = ord(prefix[-1])
    if last >= 0x10FFFF:
        return lo, len(sorted_strings)
    hi = bisect.bisect_left(
        sorted_strings, prefix[:-1] + chr(last + 1), lo)
    return lo, hi


class _GlobCandidates:
    """Prefix-range candidate lookup over a sorted path list.

    ``candidates(pattern)`` returns, in the original order, a superset
    of the paths the pattern matches exactly or case-insensitively:
    the union of the literal-prefix range in the sorted paths and in
    their casefolded forms. Callers still run the real regexes on the
    candidates, so results are identical to scanning every path; only
    the number of regex matches changes (files x globs worst case
    becomes candidates x globs).

    Two casefolding corners fall back to the full list, where a
    casefolded prefix range could miss a case-insensitive match:
    a prefix containing ``İ``/``ı`` (their casefoldings do not line
    up with the ASCII ``i`` they match), and an ``i``/``I`` prefix
    when some path contains ``İ``/``ı``.
    """

    def __init__(self, paths):
        self.paths = paths
        folded = sorted((p.casefold(), i) for i, p in enumerate(paths))
        self._folded_keys = [key for key, _i in folded]
        self._folded_index = [i for _key, i in folded]
        self._has_exotic_i = any("İ" in p or "ı" in p for p in paths)

    def candidates(self, pattern: str):
        prefix = _glob_literal_prefix(pattern)
        if (not prefix or "İ" in prefix or "ı" in prefix
                or (self._has_exotic_i
                    and ("i" in prefix or "I" in prefix))):
            return self.paths
        lo, hi = _prefix_bounds(self.paths, prefix)
        indices = set(range(lo, hi))
        flo, fhi = _prefix_bounds(self._folded_keys, prefix.casefold())
        indices.update(self._folded_index[flo:fhi])
        return [self.paths[i] for i in sorted(indices)]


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
    # A pattern without a slash (e.g. ``vendor``) matches that name at
    # any depth, so ``--exclude vendor`` also excludes ``a/vendor``.
    plain_res = [glob_to_regex(p) for p in extra_excludes if "/" not in p]

    def excluded(rel: str) -> bool:
        if any(r.match(rel) or r.match(rel + "/") for r in exclude_res):
            return True
        parts = rel.split("/")
        return any(regex.match(part)
                   for regex in plain_res for part in parts)

    assets, all_files = [], []
    # Relative paths by string prefix, computed once per directory:
    # Path.relative_to per file was the walk hotspot (~10k calls).
    # os.walk yields the (normalized) project path itself, then that
    # path plus a separator plus the relative directory, so slicing
    # the prefix off is exact -- including for "." and "/" roots,
    # where the slice leaves "" or a leading separator to strip.
    project_str = os.path.normpath(os.fspath(project))
    has_excludes = bool(exclude_res)
    for root, dirs, files in os.walk(project_str):
        rel_dir = root[len(project_str):].lstrip(os.sep)
        if os.sep != "/":
            rel_dir = rel_dir.replace(os.sep, "/")
        prefix = rel_dir + "/" if rel_dir else ""
        kept_dirs = []
        for d in dirs:
            if d in DEFAULT_EXCLUDE_DIRS:
                continue
            if has_excludes and excluded(prefix + d):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in files:
            rel = prefix + name
            if has_excludes and excluded(rel):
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


def _reject_lone_surrogates(value, where: str, path: Path,
                            label: str = "ledger") -> None:
    """Reject lone surrogate characters anywhere in parsed JSON.

    ``json.loads`` accepts escapes like ``"\\ud800"``, but such text
    cannot be encoded as UTF-8, so every later file write crashed
    with a traceback -- and truncated the existing ledger first.
    A valid surrogate *pair* in JSON parses to one astral character,
    so any U+D800..U+DFFF code point left here is lone. Applied to
    the ledger, the config file, and the scan baseline alike.
    """
    if isinstance(value, str):
        for char in value:
            if 0xD800 <= ord(char) <= 0xDFFF:
                raise LedgerError(
                    f"{label} contains a lone surrogate character "
                    f"(U+{ord(char):04X}) in {where}: {path}; "
                    f"remove or replace that character and re-save "
                    f"the {label} as UTF-8"
                )
    elif isinstance(value, dict):
        for key, item in value.items():
            _reject_lone_surrogates(key, f"{where} key", path, label)
            _reject_lone_surrogates(item, f"{where}.{key}", path, label)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_lone_surrogates(
                item, f"{where}[{index}]", path, label)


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
    _reject_lone_surrogates(data, "ledger", path)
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
        entry_path = validate_entry_path(entry_path)
        entry["path"] = entry_path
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
        # Optional evidence / display-obligation fields: absent in
        # older ledgers, validated when present.
        if "license_checked_on" in entry:
            try:
                entry["license_checked_on"] = \
                    validate_license_checked_on(
                        entry["license_checked_on"])
            except LedgerError as exc:
                raise LedgerError(
                    f"ledger entry {entry_path!r}: {exc}")
        if "attribution_required" in entry:
            try:
                entry["attribution_required"] = \
                    validate_attribution_required(
                        entry["attribution_required"])
            except LedgerError as exc:
                raise LedgerError(
                    f"ledger entry {entry_path!r}: {exc}")
    return data


def _encode_text(path: Path, text: str, newline=None) -> bytes:
    """Encode output text as UTF-8 before any file is touched.

    Encoding first means unencodable text (for example a lone
    surrogate from a command-line argument) fails with a friendly
    error instead of truncating the existing file mid-write.
    ``newline`` mirrors ``Path.write_text``: ``None`` translates
    ``\\n`` to the OS line separator, ``""`` writes text unchanged.
    """
    if newline is None:
        text = text.replace("\n", os.linesep)
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise LedgerError(
            f"cannot write {path}: text contains a character that "
            f"is not valid UTF-8 ({exc}); remove or replace it"
        )


def write_text_no_symlink(path: Path, text: str, **kwargs) -> None:
    """Write text atomically, refusing to follow a symlink at ``path``.

    A project received from someone else could plant a symlink where a
    report, CSV, or ledger is written and redirect the write outside
    the project; refuse instead of following it.

    The text is encoded first, written to a temporary file in the
    same directory, then moved over ``path`` with ``os.replace``, so
    a failed or interrupted write never truncates or half-writes the
    existing file (the ledger above all).
    """
    if path.is_symlink():
        raise LedgerError(
            f"refusing to write through a symlink: {path} "
            f"(remove the link or choose a different output path)"
        )
    data = _encode_text(path, text, newline=kwargs.get("newline"))
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        mode = 0o644
    handle, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(handle, "wb") as tmp_file:
            tmp_file.write(data)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def refuse_foreign_file(path: Path, is_own, force: bool) -> None:
    """Raise unless ``path`` may be written.

    A new path, an empty file, and a file ``is_own(text)`` recognizes
    as earlier output of the same kind are fine; anything else is
    somebody's own file and needs ``--force``.
    """
    try:
        if force or not path.is_file() or path.stat().st_size == 0:
            return
        own = is_own(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        own = False
    if not own:
        raise LedgerError(
            f"refusing to overwrite {path}: it does not look like "
            f"earlier output of this command; rename it, choose a "
            f"different output path, or pass --force to replace it"
        )


def _is_own_csv(text: str) -> bool:
    return text.startswith("path,kind,origin,")


def _is_own_baseline(text: str) -> bool:
    data = json.loads(text)
    return (isinstance(data, dict)
            and data.get("tool") == "godot-asset-ledger"
            and isinstance(data.get("problems"), list))


def _is_own_report(name: str, text: str) -> bool:
    """True for a report file ``report`` wrote under ``name``."""
    if name == JSON_REPORT_NAME:
        data = json.loads(text)
        tool = data.get("tool") if isinstance(data, dict) else None
        return (isinstance(tool, dict)
                and tool.get("name") == "godot-asset-ledger")
    if name == HTML_REPORT_NAME:
        return "<h1>Asset ledger report</h1>" in text
    # A generic heading alone could be the user's own; every report also
    # names the ledger or, in the final disclosure, its Steam source.
    marker = (STEAM_CONTENT_SURVEY_URL if name == FINAL_DISCLOSURE_NAME
              else LEDGER_NAME)
    return (text.split("\n", 1)[0].strip() == _REPORT_HEADINGS[name]
            and marker in text)


def save_ledger(path: Path, data: dict) -> None:
    try:
        write_text_no_symlink(
            path,
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        )
    except OSError as exc:
        raise LedgerError(
            f"cannot write ledger: {path} ({exc}); "
            f"check that the directory exists and is writable"
        )


def validate_license_checked_on(value) -> str:
    """Evidence date the license/source was checked: '' or YYYY-MM-DD."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise LedgerError(
            f"license_checked_on must be a YYYY-MM-DD date string, "
            f"got {value!r}")
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise LedgerError(
            f"license_checked_on must be a real YYYY-MM-DD date, "
            f"got {value!r}")
    if parsed.isoformat() != value:
        raise LedgerError(
            f"license_checked_on must be written YYYY-MM-DD, "
            f"got {value!r}")
    return value


def validate_attribution_required(value):
    """Display obligation: True, False, or None when not decided."""
    if value is None or isinstance(value, bool):
        return value
    raise LedgerError(
        f"attribution_required must be true, false, or null "
        f"(not decided), got {value!r}")


def new_entry(path_str, kind=None, origin="self-made", tool="", model="",
              license_="", credit="", source_url="",
              license_checked_on="", attribution_required=None,
              human_edited=False, notes="") -> dict:
    if origin not in ORIGINS:
        raise LedgerError(
            f"invalid origin {origin!r}; choose one of: {', '.join(ORIGINS)}"
        )
    if kind is not None and kind not in KINDS:
        raise LedgerError(
            f"invalid kind {kind!r}; choose one of: {', '.join(KINDS)}"
        )
    path_str = validate_entry_path(path_str)
    return {
        "path": path_str,
        "kind": kind or detect_kind(path_str),
        "origin": origin,
        "tool": tool,
        "model": model,
        "license": license_,
        "credit": credit,
        "source_url": source_url,
        "license_checked_on": validate_license_checked_on(
            license_checked_on),
        "attribution_required": validate_attribution_required(
            attribution_required),
        "human_edited": bool(human_edited),
        "notes": notes,
    }


# --------------------------------------------------------------------------
# CSV export / import (spreadsheet editing)
# --------------------------------------------------------------------------

CSV_FIELDS = ENTRY_FIELDS
_TRUE_WORDS = {"true", "yes", "y", "1"}
_FALSE_WORDS = {"false", "no", "n", "0", ""}


_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value) -> str:
    """Format one cell; neutralize spreadsheet formula injection.

    Leading spaces/tabs are skipped when judging: some spreadsheets
    trim them and would still evaluate ``" =2+5"`` as a formula.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    text = "" if value is None else str(value)
    if text.lstrip(" \t\r\n")[:1] in _FORMULA_LEADERS:
        text = "'" + text
    return text


def _uncsv_cell(text: str) -> str:
    if (len(text) > 1 and text[0] == "'"
            and text[1:].lstrip(" \t\r\n")[:1] in _FORMULA_LEADERS):
        return text[1:]
    return text


def render_csv(ledger: dict) -> str:
    """Ledger entries as CSV text (header = ENTRY_FIELDS)."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(CSV_FIELDS)
    for entry in sorted(ledger["entries"], key=lambda e: e["path"]):
        writer.writerow([_csv_cell(entry.get(field, ""))
                         for field in CSV_FIELDS])
    return buffer.getvalue()


def _parse_bool(value: str, row_number: int) -> bool:
    word = value.strip().lower()
    if word in _TRUE_WORDS:
        return True
    if word in _FALSE_WORDS:
        return False
    raise LedgerError(
        f"CSV row {row_number}: invalid human_edited {value!r}; "
        f"use true or false"
    )


def parse_csv_entries(text: str, defaults: dict) -> list:
    """Parse CSV text into validated entries.

    ``defaults`` supplies values for blank cells (from the add options).
    Every row is validated before anything is written; the first bad row
    raises LedgerError naming its line number in the file.
    """
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise LedgerError("CSV file is empty; expected a header row with "
                          f"columns: {', '.join(CSV_FIELDS)}")
    # Strip header whitespace ("path, kind, license" from a hand-edited
    # or spreadsheet-saved file) and use the stripped names as the row
    # keys; otherwise row.get("kind") misses the " kind" column and
    # its values are silently dropped.
    header = [(name or "").strip() for name in reader.fieldnames]
    reader.fieldnames = header
    duplicates = sorted({name for name in header
                         if name and header.count(name) > 1})
    if duplicates:
        raise LedgerError(
            f"CSV header has duplicate column(s): "
            f"{', '.join(duplicates)}; expected columns: "
            f"{', '.join(CSV_FIELDS)}"
        )
    unknown = [name for name in header if name and name not in CSV_FIELDS]
    if unknown:
        raise LedgerError(
            f"CSV header has unknown column(s): {', '.join(unknown)}; "
            f"expected columns: {', '.join(CSV_FIELDS)}"
        )
    if "path" not in header:
        raise LedgerError(
            f"CSV header has no 'path' column; "
            f"expected columns: {', '.join(CSV_FIELDS)}"
        )
    entries = []
    for row in reader:
        row_number = reader.line_num
        if None in row and row[None]:
            raise LedgerError(
                f"CSV row {row_number}: more values than header columns"
            )
        cells = {}
        for field in CSV_FIELDS:
            raw = row.get(field)
            cells[field] = _uncsv_cell(raw.strip()) if raw else ""
        if not any(cells.values()):
            continue  # blank line
        path_str = cells["path"].replace("\\", "/")
        if not path_str:
            raise LedgerError(f"CSV row {row_number}: 'path' is empty")
        kind = cells["kind"] or defaults.get("kind")
        if kind is None and is_glob(path_str):
            kind = detect_kind(path_str)
            if kind == "other":
                kind = "mixed"
        human_edited = (
            _parse_bool(cells["human_edited"], row_number)
            if cells["human_edited"]
            else bool(defaults.get("human_edited"))
        )
        attribution = cells["attribution_required"].strip().lower()
        if attribution in ("", "unknown", "null"):
            attribution_required = defaults.get("attribution_required")
        elif attribution in _TRUE_WORDS:
            attribution_required = True
        elif attribution in _FALSE_WORDS:
            attribution_required = False
        else:
            raise LedgerError(
                f"CSV row {row_number}: invalid "
                f"attribution_required "
                f"{cells['attribution_required']!r}; use true, "
                f"false, or leave blank (not decided)")
        try:
            entries.append(new_entry(
                path_str, kind=kind,
                origin=cells["origin"] or defaults.get("origin")
                or "self-made",
                tool=cells["tool"] or defaults.get("tool", ""),
                model=cells["model"] or defaults.get("model", ""),
                license_=cells["license"] or defaults.get("license", ""),
                credit=cells["credit"] or defaults.get("credit", ""),
                source_url=(cells["source_url"]
                            or defaults.get("source_url", "")),
                license_checked_on=(
                    cells["license_checked_on"]
                    or defaults.get("license_checked_on", "")),
                attribution_required=attribution_required,
                human_edited=human_edited,
                notes=cells["notes"] or defaults.get("notes", ""),
            ))
        except LedgerError as exc:
            raise LedgerError(f"CSV row {row_number}: {exc}")
    return entries


# --------------------------------------------------------------------------
# ATTRIBUTION.md / CREDITS table import
# --------------------------------------------------------------------------

# Header spellings seen in real ATTRIBUTION.md / CREDITS tables, mapped
# to ledger fields. Keys are normalized: lowercase, alphanumerics only.
_ATTRIBUTION_COLUMNS = {
    "file": "path", "files": "path", "path": "path", "asset": "path",
    "assets": "path", "filename": "path", "filepath": "path",
    "assetpath": "path", "assetfile": "path",
    "kind": "kind", "type": "kind", "category": "kind",
    "origin": "origin", "source type": "origin",
    "tool": "tool", "aitool": "tool", "generator": "tool",
    "generatedwith": "tool", "generatedby": "tool",
    "model": "model", "aimodel": "model",
    "license": "license", "licence": "license", "licensetype": "license",
    "author": "author", "creator": "author", "artist": "author",
    "by": "author", "copyright": "author", "copyrightholder": "author",
    "owner": "author",
    "credit": "credit", "credits": "credit", "attribution": "credit",
    "creditline": "credit",
    "source": "source", "sourceurl": "source_url", "url": "source_url",
    "link": "source_url", "originurl": "source_url",
    "humanedited": "human_edited", "edited": "human_edited",
    "notes": "notes", "note": "notes", "comment": "notes",
    "comments": "notes", "remarks": "notes", "fetched": "notes",
    "date": "notes",
}

_ORIGIN_ALIASES = {
    "ai-generated": "ai-generated", "ai generated": "ai-generated",
    "generated": "ai-generated", "ai": "ai-generated",
    "ai-assisted": "ai-assisted", "ai assisted": "ai-assisted",
    "assisted": "ai-assisted",
    "self-made": "self-made", "self made": "self-made",
    "own": "self-made", "own work": "self-made",
    "original": "self-made", "in-house": "self-made",
    "third-party": "third-party", "third party": "third-party",
    "external": "third-party", "purchased": "third-party",
    "free": "third-party", "cc0": "third-party",
}


def _split_table_row(line: str) -> list:
    """Split a Markdown table row on unescaped pipes."""
    cells, current, i = [], [], 0
    text = line.strip()
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text) and text[i + 1] == "|":
            current.append("|")
            i += 2
        elif text[i] == "|":
            cells.append("".join(current))
            current = []
            i += 1
        else:
            current.append(text[i])
            i += 1
    cells.append("".join(current))
    if cells and not cells[0].strip():
        cells = cells[1:]
    if cells and not cells[-1].strip():
        cells = cells[:-1]
    return [c.strip() for c in cells]


def _is_separator_row(cells: list) -> bool:
    return bool(cells) and all(
        re.fullmatch(r":?-{1,}:?", c.replace(" ", "")) for c in cells)


# Lengths are bounded so a cell full of "[" cannot take quadratic time.
_MD_LINK = re.compile(r"\[([^\]]{0,500})\]\(([^)\s]{1,2000})"
                      r"(?:\s{1,20}\"[^\"]{0,500}\")?\)")
_URL = re.compile(r"https?://[^\s)>\]]+")


def _clean_cell(text: str) -> str:
    """Strip Markdown decoration: links keep their text, code/bold off."""
    text = _MD_LINK.sub(lambda m: m.group(1) or m.group(2), text)
    text = text.replace("`", "").replace("**", "").replace("__", "")
    return text.strip().strip("<>").strip()


def _cell_url(text: str) -> str:
    match = _MD_LINK.search(text) or _URL.search(text)
    if not match:
        return ""
    return match.group(2) if match.re is _MD_LINK else match.group(0)


def parse_attribution_entries(text: str, defaults: dict):
    """Parse Markdown attribution tables into (entries, unparsed).

    ``unparsed`` is a list of (line_number, reason) for table rows that
    could not be converted; the rest still import. Raises LedgerError
    only when no table with a file/path column exists at all.
    """
    lines = text.splitlines()
    entries, unparsed = [], []
    found_table = False
    i = 0
    while i < len(lines):
        if "|" not in lines[i] or i + 1 >= len(lines):
            i += 1
            continue
        header_cells = _split_table_row(lines[i])
        if not _is_separator_row(_split_table_row(lines[i + 1])):
            i += 1
            continue
        columns = []
        for cell in header_cells:
            key = re.sub(r"[^a-z0-9 ]", "", cell.lower()).strip()
            key = re.sub(r"\s+", " ", key)
            columns.append(
                _ATTRIBUTION_COLUMNS.get(key)
                or _ATTRIBUTION_COLUMNS.get(key.replace(" ", "")))
        if "path" not in columns:
            i += 2
            continue
        found_table = True
        i += 2
        while i < len(lines) and "|" in lines[i] and lines[i].strip():
            line_number = i + 1
            cells = _split_table_row(lines[i])
            i += 1
            if not any(cells):
                continue
            if len(cells) != len(columns):
                unparsed.append((line_number,
                                 f"expected {len(columns)} cells, "
                                 f"got {len(cells)}"))
                continue
            row = {}
            for field, cell in zip(columns, cells):
                if field and cell:
                    row.setdefault(field, cell)
            try:
                entries.append(_attribution_entry(row, defaults))
            except LedgerError as exc:
                unparsed.append((line_number, str(exc)))
    if not found_table:
        raise LedgerError(
            "no Markdown table with a File/Path column found; expected "
            "a table like: | File | Source | Author | License |")
    return entries, unparsed


def _attribution_entry(row: dict, defaults: dict) -> dict:
    path_str = _clean_cell(row.get("path", "")).replace("\\", "/")
    if not path_str:
        raise LedgerError("file/path cell is empty")
    # "assets/sprites/player/*" style rows stay globs; a trailing
    # " (12 files)" style annotation is dropped.
    path_str = re.sub(r"(?<!\s)\s+\(\d+ files?\)$", "", path_str)

    notes_parts = []
    source_raw = row.get("source", "")
    source_url = _cell_url(row.get("source_url", "")) or _cell_url(source_raw)
    source_text = _clean_cell(source_raw)
    if source_text and not _URL.fullmatch(source_text):
        notes_parts.append(f"Source: {source_text}")
    author = _clean_cell(row.get("author", ""))
    credit = _clean_cell(row.get("credit", "")) or author
    if author and credit != author:
        notes_parts.append(f"Author: {author}")
    if row.get("notes"):
        notes_parts.append(_clean_cell(row["notes"]))

    origin_raw = _clean_cell(row.get("origin", "")).lower()
    if origin_raw:
        origin = _ORIGIN_ALIASES.get(origin_raw)
        if origin is None:
            raise LedgerError(
                f"unrecognized origin {origin_raw!r}; use one of: "
                f"{', '.join(ORIGINS)}")
    elif defaults.get("origin"):
        origin = defaults["origin"]
    else:
        # Attribution tables list other people's work unless a row
        # says AI made it (common: "(AI-generated)" in Source/License).
        blob = " ".join(row.values()).lower()
        if "ai-assisted" in blob or "ai assisted" in blob:
            origin = "ai-assisted"
        elif "ai-generated" in blob or "ai generated" in blob:
            origin = "ai-generated"
        else:
            origin = "third-party"

    kind_raw = _clean_cell(row.get("kind", "")).lower()
    kind = kind_raw or defaults.get("kind")
    if kind is None and is_glob(path_str):
        kind = detect_kind(path_str)
        if kind == "other":
            kind = "mixed"
    human_edited = defaults.get("human_edited", False)
    if row.get("human_edited"):
        word = _clean_cell(row["human_edited"]).lower()
        if word in _TRUE_WORDS:
            human_edited = True
        elif word in _FALSE_WORDS:
            human_edited = False
        else:
            raise LedgerError(
                f"invalid human_edited {word!r}; use true or false")
    return new_entry(
        path_str, kind=kind, origin=origin,
        tool=_clean_cell(row.get("tool", "")) or defaults.get("tool", ""),
        model=_clean_cell(row.get("model", ""))
        or defaults.get("model", ""),
        license_=_clean_cell(row.get("license", ""))
        or defaults.get("license", ""),
        credit=credit or defaults.get("credit", ""),
        source_url=source_url or defaults.get("source_url", ""),
        human_edited=human_edited,
        notes="; ".join(notes_parts) or defaults.get("notes", ""),
    )



# Common SPDX license identifiers. A recorded license that is one of
# these (or an AND/OR/WITH expression of them, or a LicenseRef-*)
# needs no warning. Free-form wording ("Commercial use (tool terms)",
# "All rights reserved (own work)", "Used with permission", ...) is
# also fine: the ledger records what the terms are, and this tool
# does not judge them. Only near-miss spellings of a known identifier
# ("MIT License", "CC BY", "CC-BY 4.0", "mit") draw a warning with a
# suggested canonical spelling, because those are usually typos that
# later break license grouping in credits and disclosure drafts.
# Identifiers below are the ones commonly met on game assets and
# their tooling (code, fonts, sounds, data), taken from the official
# SPDX License List (https://spdx.org/licenses/, list 3.29.0 checked
# 2026-12-19). This is deliberately not the full list: an identifier
# missing here only means no near-miss warning is offered for it.
SPDX_LICENSE_IDS = frozenset({
    # Permissive code licenses.
    "0BSD", "MIT", "MIT-0", "MIT-Modern-Variant", "ISC", "Zlib",
    "zlib-acknowledgement", "Unlicense", "blessing", "WTFPL",
    "BSL-1.0", "BlueOak-1.0.0", "curl", "FTL", "HPND", "ICU",
    "IJG", "Libpng", "libpng-2.0", "bzip2-1.0.6", "NCSA",
    "OpenSSL", "PostgreSQL", "Python-2.0", "PSF-2.0", "Ruby",
    "Unicode-DFS-2016", "Unicode-3.0", "UPL-1.0", "W3C", "X11",
    "ZPL-2.1", "Apache-1.1", "Apache-2.0",
    "Artistic-1.0", "Artistic-2.0",
    "BSD-1-Clause", "BSD-2-Clause", "BSD-2-Clause-Patent",
    "BSD-3-Clause", "BSD-3-Clause-Clear", "BSD-4-Clause",
    "PHP-3.0", "PHP-3.01",
    # Copyleft and source-available licenses.
    "MPL-1.1", "MPL-2.0", "EPL-1.0", "EPL-2.0",
    "EUPL-1.1", "EUPL-1.2", "CDDL-1.0", "CDDL-1.1", "CPL-1.0",
    "MS-PL", "MS-RL", "OSL-3.0",
    "GPL-1.0-only", "GPL-1.0-or-later",
    "GPL-2.0-only", "GPL-2.0-or-later",
    "GPL-3.0-only", "GPL-3.0-or-later",
    "LGPL-2.0-only", "LGPL-2.0-or-later",
    "LGPL-2.1-only", "LGPL-2.1-or-later",
    "LGPL-3.0-only", "LGPL-3.0-or-later",
    "AGPL-1.0-only", "AGPL-1.0-or-later",
    "AGPL-3.0-only", "AGPL-3.0-or-later",
    "GFDL-1.3-only", "GFDL-1.3-or-later",
    "SSPL-1.0", "Elastic-2.0", "BUSL-1.1",
    "PolyForm-Noncommercial-1.0.0",
    # Creative Commons, data, and font licenses.
    "CC0-1.0", "CC-PDM-1.0",
    "CC-BY-2.0", "CC-BY-2.5", "CC-BY-3.0", "CC-BY-4.0",
    "CC-BY-SA-2.0", "CC-BY-SA-2.5",
    "CC-BY-SA-3.0", "CC-BY-SA-4.0",
    "CC-BY-NC-3.0", "CC-BY-NC-4.0",
    "CC-BY-NC-SA-3.0", "CC-BY-NC-SA-4.0",
    "CC-BY-ND-3.0", "CC-BY-ND-4.0",
    "CC-BY-NC-ND-3.0", "CC-BY-NC-ND-4.0",
    "ODbL-1.0", "ODC-By-1.0", "PDDL-1.0",
    "CDLA-Permissive-2.0", "CDLA-Sharing-1.0", "OGL-UK-3.0",
    "OFL-1.0", "OFL-1.1", "Ubuntu-font-1.0",
    "Bitstream-Vera", "IPA", "LAL-1.3",
    "LicenseRef-Proprietary",
})
# Common SPDX license exceptions, valid after WITH in an expression
# (e.g. "GPL-2.0-only WITH Classpath-exception-2.0").
SPDX_EXCEPTION_IDS = frozenset({
    "389-exception", "Autoconf-exception-2.0",
    "Autoconf-exception-3.0", "Bison-exception-2.2",
    "Classpath-exception-2.0", "CLISP-exception-2.0",
    "cryptsetup-OpenSSL-exception", "Font-exception-2.0",
    "freertos-exception-2.0", "GCC-exception-3.1",
    "GPL-CC-1.0", "KiCad-libraries-exception",
    "LGPL-3.0-linking-exception", "LLVM-exception",
    "OpenJDK-assembly-exception-1.0", "openvpn-openssl-exception",
    "Swift-exception", "Universal-FOSS-exception-1.0",
    "x11vnc-openssl-exception",
})
# Normalized spelling -> canonical identifier, for the near misses
# that punctuation/case normalization alone cannot resolve.
_LICENSE_ALIASES = {
    "cc0": "CC0-1.0",
    "cc-by": "CC-BY-4.0",
    "cc-by-sa": "CC-BY-SA-4.0",
    "cc-by-nc": "CC-BY-NC-4.0",
    "cc-by-nc-sa": "CC-BY-NC-SA-4.0",
    "cc-by-nd": "CC-BY-ND-4.0",
    "cc-by-nc-nd": "CC-BY-NC-ND-4.0",
    "apache": "Apache-2.0",
    "apache2": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "sil-ofl-1.1": "OFL-1.1",
    "ofl": "OFL-1.1",
    "bsd-2": "BSD-2-Clause",
    "bsd-3": "BSD-3-Clause",
    "mpl2": "MPL-2.0",
    "mpl-2": "MPL-2.0",
    "gpl-2": "GPL-2.0-only",
    "gpl-3": "GPL-3.0-only",
    "lgpl-2.1": "LGPL-2.1-only",
    "lgpl-3": "LGPL-3.0-only",
    "agpl-3": "AGPL-3.0-only",
    "gplv2": "GPL-2.0-only",
    "gplv3": "GPL-3.0-only",
    "lgplv3": "LGPL-3.0-only",
    # Deprecated bare GNU identifiers and "+" or-later spellings.
    "gpl-1": "GPL-1.0-only",
    "gpl-1.0": "GPL-1.0-only",
    "gpl-2.0": "GPL-2.0-only",
    "gpl-3.0": "GPL-3.0-only",
    "lgpl-2": "LGPL-2.0-only",
    "lgpl-2.0": "LGPL-2.0-only",
    "lgpl-3.0": "LGPL-3.0-only",
    "agpl-1": "AGPL-1.0-only",
    "agpl-3.0": "AGPL-3.0-only",
    "gpl-2.0+": "GPL-2.0-or-later",
    "gpl-3.0+": "GPL-3.0-or-later",
    "lgpl-2.1+": "LGPL-2.1-or-later",
    "lgpl-3.0+": "LGPL-3.0-or-later",
    "agpl-3.0+": "AGPL-3.0-or-later",
    "gfdl-1.3": "GFDL-1.3-or-later",
    "gfdl-1.3+": "GFDL-1.3-or-later",
    # Shorthands for the identifiers added above.
    "bsd-1": "BSD-1-Clause",
    "bsd-4": "BSD-4-Clause",
    "artistic-2": "Artistic-2.0",
    "blueoak": "BlueOak-1.0.0",
    "busl": "BUSL-1.1",
    "cc-pdm": "CC-PDM-1.0",
    "cddl": "CDDL-1.0",
    "cpl": "CPL-1.0",
    "elastic": "Elastic-2.0",
    "eupl": "EUPL-1.2",
    "odbl": "ODbL-1.0",
    "pddl": "PDDL-1.0",
    "php": "PHP-3.01",
    "psf": "PSF-2.0",
    "python": "Python-2.0",
    "sspl": "SSPL-1.0",
    "upl": "UPL-1.0",
    "zpl": "ZPL-2.1",
}
# Wording that marks a deliberate free-form license statement rather
# than an identifier typo; never warned about.
_FREE_FORM_LICENSE_MARKERS = (
    "all rights reserved", "proprietary", "commercial", "royalty",
    "custom", "eula", "permission", "own work", "public domain",
    "terms", "see ", "per ", "free for", "free to use",
)


def _normalize_license(value: str) -> str:
    text = value.strip().casefold()
    for suffix in (" license", " licence"):
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    text = re.sub(r"[\s_]+", "-", text)
    return re.sub(r"-+", "-", text).strip("-")


def _is_spdx_expression(value: str) -> bool:
    tokens = re.findall(r"[^\s()]+", value)
    if not tokens:
        return False
    after_with = False
    for token in tokens:
        if token in ("AND", "OR"):
            after_with = False
            continue
        if token == "WITH":
            after_with = True
            continue
        if after_with:
            # Only a known exception identifier may follow WITH.
            if token not in SPDX_EXCEPTION_IDS:
                return False
            after_with = False
            continue
        if token in SPDX_LICENSE_IDS or token.startswith("LicenseRef-"):
            continue
        return False
    return not after_with


def license_suggestion(value: str):
    """Canonical SPDX spelling for a near-miss license, else None.

    None means "no warning": an exact identifier/expression, a
    deliberate free-form statement, or wording too unlike any known
    identifier to call a typo.
    """
    text = str(value).strip()
    if not text or _is_spdx_expression(text):
        return None
    lowered = text.casefold()
    if any(marker in lowered for marker in _FREE_FORM_LICENSE_MARKERS):
        return None
    normalized = _normalize_license(text)
    if normalized in _LICENSE_ALIASES:
        return _LICENSE_ALIASES[normalized]
    by_folded = {i.casefold(): i for i in SPDX_LICENSE_IDS}
    if normalized in by_folded:
        return by_folded[normalized]
    close = difflib.get_close_matches(
        normalized, sorted(by_folded), n=1, cutoff=0.78)
    if close:
        return by_folded[close[0]]
    return None


# --------------------------------------------------------------------------
# Audit
# --------------------------------------------------------------------------

def audit(project: Path, ledger: dict, extra_excludes=()) -> dict:
    """Run the checks. Returns a dict of problem lists."""
    assets, all_files = walk_project(project, extra_excludes)
    entries = ledger["entries"]

    # Compile each glob once and look exact paths up in a set, instead
    # of re-matching (and re-compiling) every entry per asset file.
    # Case-insensitive variants are the Windows fallback (see
    # entry_matches): exact spelling wins, case-only differences still
    # count as the same file instead of failing both sides.
    exact_paths = {e["path"] for e in entries if not is_glob(e["path"])}
    folded_paths = {p.casefold() for p in exact_paths}
    glob_res = {e["path"]: glob_to_regex(e["path"])
                for e in entries if is_glob(e["path"])}
    glob_res_folded = {p: glob_to_regex(p, ignore_case=True)
                       for p in glob_res}

    # Match each glob once against only its literal-prefix candidates
    # (see _GlobCandidates) instead of every asset against every
    # glob. The matched lists feed the unrecorded check, the dangling
    # check, and the per-entry file counts below.
    glob_matched = {}
    glob_covered = set()
    if glob_res:
        asset_index = _GlobCandidates(assets)
        for pattern in glob_res:
            matched = [
                a for a in asset_index.candidates(pattern)
                if glob_res[pattern].match(a)
                or glob_res_folded[pattern].match(a)
            ]
            glob_matched[pattern] = matched
            glob_covered.update(matched)

    unrecorded = [
        a for a in assets
        if a not in exact_paths
        and a.casefold() not in folded_paths
        and a not in glob_covered
    ]
    missing_license = [
        e["path"] for e in entries if not str(e.get("license", "")).strip()
    ]
    license_warnings = []
    for e in entries:
        suggestion = license_suggestion(e.get("license", ""))
        if suggestion:
            license_warnings.append({
                "path": e["path"],
                "license": str(e.get("license", "")).strip(),
                "suggestion": suggestion,
            })
    missing_ai_info = [
        e["path"] for e in entries
        if e.get("origin") in AI_ORIGINS
        and (not str(e.get("tool", "")).strip()
             or not str(e.get("model", "")).strip())
    ]
    # Display obligation recorded but no credit line to display.
    attribution_missing_credit = [
        e["path"] for e in entries
        if e.get("attribution_required") is True
        and not str(e.get("credit", "")).strip()
    ]
    all_files_set = set(all_files)
    all_files_folded = {f.casefold() for f in all_files}
    dangling = []
    all_index = None
    for e in entries:
        p = e["path"]
        if is_glob(p):
            # A glob matching any asset file cannot be dangling; only
            # the rest need the all-files candidate check.
            if glob_matched[p]:
                continue
            if all_index is None:
                all_index = _GlobCandidates(all_files)
            if not any(glob_res[p].match(f)
                       or glob_res_folded[p].match(f)
                       for f in all_index.candidates(p)):
                dangling.append(p)
        elif (p not in all_files_set
              and p.casefold() not in all_files_folded
              and not (project / p).exists()):
            dangling.append(p)

    path_counts = defaultdict(int)
    for e in entries:
        path_counts[e["path"]] += 1
    duplicate_entries = {
        p for p, count in path_counts.items() if count > 1
    }
    # Entries differing only by case record the same file on Windows.
    # Exception: on a case-sensitive filesystem each spelling may be a
    # distinct real file; if every spelling exact-matches its own
    # file, they are not duplicates.
    by_folded = defaultdict(set)
    for p in exact_paths:
        by_folded[p.casefold()].add(p)
    for spellings in by_folded.values():
        if len(spellings) > 1 and not spellings <= all_files_set:
            duplicate_entries |= spellings
    duplicate_entries = sorted(duplicate_entries)

    # Matched asset-file count per entry path, so reports can say how
    # many real files a glob entry covers (one "recorded item" may be
    # hundreds of shipped files). Exact entries count 1 when the file
    # is a scanned asset, else 0.
    assets_set = set(assets)
    assets_folded = {a.casefold() for a in assets}
    entry_file_counts = {}
    # Estimated kind breakdown for kind=mixed entries: the ledger
    # records one "mixed" item, but the disclosure should still say
    # which areas ship (models vs textures vs audio). Estimated from
    # matched asset extensions only; the ledger itself is unchanged.
    entry_kind_breakdowns = {}
    for e in entries:
        path = e["path"]
        if path in entry_file_counts:
            continue
        if is_glob(path):
            matched = glob_matched[path]
        elif path in assets_set:
            matched = [path]
        elif path.casefold() in assets_folded:
            matched = [a for a in assets
                       if a.casefold() == path.casefold()][:1]
        else:
            matched = []
        entry_file_counts[path] = len(matched)
        if e.get("kind") == "mixed" and matched:
            breakdown = defaultdict(int)
            for a in matched:
                breakdown[detect_kind(a)] += 1
            entry_kind_breakdowns[path] = {
                k: breakdown[k] for k in KINDS if breakdown.get(k)}

    # Glob entries that match files but no asset files (e.g. a
    # downloads/ folder holding only notes): probably a placeholder
    # that records nothing shipped. Warning only, never a problem.
    # A glob matching nothing at all stays a dangling entry above,
    # and kind=text globs legitimately cover non-asset text files.
    dangling_set = set(dangling)
    empty_entries = [
        e["path"] for e in entries
        if is_glob(e["path"])
        and entry_file_counts.get(e["path"], 0) == 0
        and e["path"] not in dangling_set
        and e.get("kind") != "text"
    ]

    return {
        "assets_found": len(assets),
        "entries": len(entries),
        "unrecorded_files": unrecorded,
        "missing_license": missing_license,
        "license_warnings": license_warnings,
        "missing_ai_info": missing_ai_info,
        "attribution_missing_credit": attribution_missing_credit,
        "dangling_entries": dangling,
        "duplicate_entries": duplicate_entries,
        "empty_entries": empty_entries,
        "entry_file_counts": entry_file_counts,
        "entry_kind_breakdowns": entry_kind_breakdowns,
    }


def problem_count(result: dict, strict_license: bool = False) -> int:
    total = sum(
        len(result[k])
        for k in ("unrecorded_files", "missing_license",
                  "missing_ai_info", "attribution_missing_credit",
                  "dangling_entries", "duplicate_entries")
    )
    if strict_license:
        total += len(result.get("license_warnings", []))
    return total


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def resolve_project(value) -> Path:
    project = Path(value or ".").resolve()
    if not project.is_dir():
        raise LedgerError(f"project directory not found: {project}")
    return project


def _config_error(path: Path, detail: str) -> LedgerError:
    return LedgerError(f"invalid config file: {path}: {detail}")


def load_config(project: Path) -> dict:
    """Load optional defaults from ``asset-ledger.config.json``.

    Supported keys are ``exclude`` (a list of directory names/globs),
    ``strict_license`` (a boolean scan default),
    ``report_format`` (``md``, ``html``, or ``json``),
    ``show_path`` (a boolean: print the full project path instead of
    just the folder name in scan/stats output), and the confirmed
    Steam disclosure answers ``live_generated`` / ``store_ai``
    (booleans) with ``guardrails`` / ``store_ai_details`` (strings;
    see ``report --live-generated``), and the itch.io code answer
    ``itch_code`` (boolean; see ``report --itch-code``). Unknown keys
    and wrong types are errors rather than being silently ignored, so
    a typo cannot quietly disable a default the user meant to set.
    Command-line options take precedence over these defaults.
    """
    path = project / CONFIG_NAME
    if not path.exists():
        return {"exclude": [], "strict_license": None,
                "report_format": None, "show_path": None,
                "live_generated": None, "store_ai": None,
                "guardrails": None, "store_ai_details": None,
                "itch_code": None}
    if not path.is_file():
        raise _config_error(path, "config path is not a file")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise _config_error(
            path, f"config is not valid UTF-8 text ({exc}); "
                  f"re-save the file as UTF-8")
    except json.JSONDecodeError as exc:
        raise _config_error(path, f"config is not valid JSON ({exc})")
    except OSError as exc:
        raise _config_error(path, f"cannot read config ({exc})")
    _reject_lone_surrogates(data, "config", path, "config file")
    if not isinstance(data, dict):
        raise _config_error(
            path, "top level must be a JSON object with keys: "
                  + ", ".join(CONFIG_KEYS))
    unknown = sorted(set(data) - set(CONFIG_KEYS))
    if unknown:
        raise _config_error(
            path, f"unknown key(s): {', '.join(unknown)}; "
                  f"supported keys: {', '.join(CONFIG_KEYS)}")

    exclude = data.get("exclude", [])
    if not isinstance(exclude, list):
        raise _config_error(
            path, "'exclude' must be a list of directory names/globs")
    normalized_exclude = []
    for pattern in exclude:
        if not isinstance(pattern, str) or not pattern.strip():
            raise _config_error(
                path, "'exclude' entries must be non-empty strings")
        pattern = pattern.strip()
        try:
            glob_to_regex(pattern)
        except LedgerError as exc:
            raise _config_error(path, f"invalid 'exclude' pattern: {exc}")
        normalized_exclude.append(pattern)

    strict_license = data.get("strict_license")
    if strict_license is not None \
            and not isinstance(strict_license, bool):
        raise _config_error(
            path, "'strict_license' must be true or false")

    report_format = data.get("report_format")
    if report_format is not None and report_format not in REPORT_FORMATS:
        raise _config_error(
            path, "'report_format' must be one of: "
                  + ", ".join(REPORT_FORMATS))

    show_path = data.get("show_path")
    if show_path is not None and not isinstance(show_path, bool):
        raise _config_error(path, "'show_path' must be true or false")

    answers = {}
    for key in ("live_generated", "store_ai", "itch_code"):
        value = data.get(key)
        if value is not None and not isinstance(value, bool):
            raise _config_error(path, f"'{key}' must be true or false")
        answers[key] = value
    for key in ("guardrails", "store_ai_details"):
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            raise _config_error(path, f"'{key}' must be a string")
        answers[key] = value.strip() if isinstance(value, str) \
            and value.strip() else None

    return {"exclude": normalized_exclude,
            "strict_license": strict_license,
            "report_format": report_format,
            "show_path": show_path,
            **answers}


def _project_label(project: Path, show_path: bool) -> str:
    """Project header for text output.

    Folder name only by default, so scan/stats output pasted into CI
    logs or forum posts does not leak the local absolute path;
    ``--show-path`` (or config ``show_path``) prints the full path.
    """
    return str(project) if show_path else (project.name or str(project))


def _resolve_show_path(args, config: dict) -> bool:
    cli = getattr(args, "show_path", None)
    return cli if cli is not None else bool(config.get("show_path"))


def _configured_excludes(config: dict, cli_excludes=()) -> list:
    """Config exclude patterns plus CLI ones, de-duplicated in order.

    ``--exclude`` is repeatable, so CLI patterns extend the config
    list instead of replacing it; scalar defaults (strict license,
    report format) are overridden by their CLI options.
    """
    merged = []
    for pattern in list(config.get("exclude", [])) \
            + list(cli_excludes or ()):
        if pattern not in merged:
            merged.append(pattern)
    return merged


def cmd_init(args) -> int:
    project = resolve_project(args.project)
    config = load_config(project) if args.scan else {"exclude": []}
    path = ledger_path(project, args.ledger)
    if path.exists() and not args.force:
        raise LedgerError(
            f"ledger already exists: {path} (use --force to overwrite)"
        )
    if path.exists() and args.force:
        print(f"warning: overwriting existing ledger without a backup: "
              f"{path}", file=sys.stderr)
    entries = []
    asset_count = 0
    if args.scan:
        assets, _all = walk_project(
            project, _configured_excludes(config, args.exclude))
        asset_count = len(assets)
        groups = {}
        for rel in assets:
            parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
            groups.setdefault(parent, []).append(rel)
        for parent in sorted(groups):
            files = groups[parent]
            if not parent:
                # Root-level files get one entry each (no folder to glob).
                for rel in files:
                    entries.append(new_entry(
                        rel, kind=detect_kind(rel), origin="third-party",
                        notes=("TODO: verify origin and license "
                               "(auto-created by init --scan)"),
                    ))
                continue
            kinds = {detect_kind(f) for f in files}
            entries.append(new_entry(
                f"{parent}/**",
                kind=kinds.pop() if len(kinds) == 1 else "mixed",
                origin="third-party",
                notes=("TODO: verify origin and license "
                       f"(auto-created by init --scan, "
                       f"{len(files)} asset file(s))"),
            ))
    data = {
        "schema_version": SCHEMA_VERSION,
        "project": args.project_name or project.name,
        "entries": entries,
    }
    save_ledger(path, data)
    print(f"created {path}")
    if args.scan:
        print(f"recorded {_entry_count(len(entries))} covering "
              f"{asset_count} asset file(s); origin defaults to "
              f"third-party and licenses are blank — review each entry, "
              f"then run `scan`")
    else:
        print("next: add assets, e.g. "
              "`add assets --origin ai-generated --tool <tool> "
              "--model <model> --license <license>`")
    return 0


def _rel_to_project(project: Path, target: Path) -> str:
    try:
        return target.resolve().relative_to(project).as_posix()
    except ValueError:
        raise LedgerError(f"path is outside the project directory: {target}")


def _entry_count(count: int) -> str:
    """'1 entry' / 'N entries' for CLI output."""
    return f"{count} entr{'y' if count == 1 else 'ies'}"

def cmd_export_csv(args) -> int:
    project = resolve_project(args.project)
    ledger = load_ledger(ledger_path(project, args.ledger))
    # utf-8-sig (BOM) so Excel opens non-ASCII text correctly.
    text = "\ufeff" + render_csv(ledger)
    if args.out == "-":
        sys.stdout.write(text)
        return 0
    out_path = Path(args.out) if args.out else project / "asset-ledger.csv"
    if not out_path.is_absolute():
        out_path = Path.cwd() / out_path
    refuse_foreign_file(out_path, _is_own_csv,
                        getattr(args, "force", False))
    try:
        write_text_no_symlink(out_path, text, newline="")
    except OSError as exc:
        raise LedgerError(
            f"cannot write CSV: {out_path} ({exc}); "
            f"check that the directory exists and is writable"
        )
    print(f"wrote {out_path} ({_entry_count(len(ledger['entries']))})")
    return 0


def _add_from_csv(args, project: Path, path: Path, ledger: dict) -> int:
    csv_path = Path(args.from_csv)
    if not csv_path.is_absolute():
        csv_path = Path.cwd() / csv_path
    try:
        # utf-8-sig accepts both BOM (Excel) and plain UTF-8 files.
        with open(csv_path, encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
    except UnicodeDecodeError as exc:
        raise LedgerError(
            f"CSV file is not valid UTF-8 text: {csv_path} ({exc}); "
            f"re-save the file as UTF-8"
        )
    except OSError as exc:
        raise LedgerError(f"cannot read CSV file: {csv_path} ({exc})")
    defaults = {
        "kind": args.kind, "origin": args.origin, "tool": args.tool,
        "model": args.model, "license": args.license,
        "credit": args.credit, "source_url": args.source_url,
        "license_checked_on": args.license_checked_on,
        "attribution_required": _cli_attribution(
            args.attribution_required),
        "human_edited": args.human_edited, "notes": args.notes,
    }
    # All rows validated here, before anything is written.
    parsed = parse_csv_entries(text, defaults)
    existing = {e["path"] for e in ledger["entries"]}
    added, skipped = 0, 0
    for entry in parsed:
        if entry["path"] in existing:
            skipped += 1
            continue
        ledger["entries"].append(entry)
        existing.add(entry["path"])
        added += 1
    ledger["entries"].sort(key=lambda e: e["path"])
    save_ledger(path, ledger)
    print(f"added {added} entr{'y' if added == 1 else 'ies'} from CSV, "
          f"skipped {skipped} already recorded; "
          f"ledger now has {_entry_count(len(ledger['entries']))}")
    return 0


def _add_from_attribution(args, project: Path, path: Path,
                          ledger: dict) -> int:
    attr_path = Path(args.from_attribution)
    if not attr_path.is_absolute():
        attr_path = Path.cwd() / attr_path
    try:
        text = attr_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LedgerError(
            f"attribution file is not valid UTF-8 text: {attr_path} "
            f"({exc}); re-save the file as UTF-8")
    except OSError as exc:
        raise LedgerError(
            f"cannot read attribution file: {attr_path} ({exc})")
    defaults = {
        "kind": args.kind, "origin": args.origin, "tool": args.tool,
        "model": args.model, "license": args.license,
        "credit": args.credit, "source_url": args.source_url,
        "license_checked_on": args.license_checked_on,
        "attribution_required": _cli_attribution(
            args.attribution_required),
        "human_edited": args.human_edited, "notes": args.notes,
    }
    parsed, unparsed = parse_attribution_entries(text, defaults)
    existing = {e["path"] for e in ledger["entries"]}
    added, skipped = 0, 0
    for entry in parsed:
        if entry["path"] in existing:
            skipped += 1
            continue
        ledger["entries"].append(entry)
        existing.add(entry["path"])
        added += 1
    ledger["entries"].sort(key=lambda e: e["path"])
    save_ledger(path, ledger)
    for line_number, reason in unparsed:
        print(f"warning: line {line_number}: not imported ({reason})",
              file=sys.stderr)
    print(f"added {added} entr{'y' if added == 1 else 'ies'} from "
          f"attribution table, skipped {skipped} already recorded, "
          f"{len(unparsed)} row(s) not imported; "
          f"ledger now has {_entry_count(len(ledger['entries']))}")
    # Rows left behind are a problem the caller should notice.
    return 1 if unparsed else 0


def _cli_attribution(value):
    """--attribution-required yes/no/unknown -> True/False/None."""
    if value is None or value == "unknown":
        return None
    return value == "yes"


def cmd_add(args) -> int:
    sources = [bool(args.targets), bool(args.from_csv),
               bool(args.from_attribution)]
    if sum(sources) != 1:
        raise LedgerError(
            "give asset targets, --from-csv FILE, or "
            "--from-attribution FILE (exactly one)"
        )
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    ledger = load_ledger(path)
    if args.from_csv:
        return _add_from_csv(args, project, path, ledger)
    if args.from_attribution:
        return _add_from_attribution(args, project, path, ledger)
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
            path_str, kind=kind, origin=args.origin or "self-made",
            tool=args.tool,
            model=args.model, license_=args.license, credit=args.credit,
            source_url=args.source_url,
            license_checked_on=args.license_checked_on,
            attribution_required=_cli_attribution(
                args.attribution_required),
            human_edited=args.human_edited,
            notes=args.notes,
        ))
        existing.add(path_str)
        added += 1

    ledger["entries"].sort(key=lambda e: e["path"])
    save_ledger(path, ledger)
    print(f"added {added} entr{'y' if added == 1 else 'ies'}, "
          f"skipped {skipped} already recorded; "
          f"ledger now has {_entry_count(len(ledger['entries']))}")
    return 0


def _print_section(title, items):
    print(f"{title}: {len(items)}")
    for item in items:
        print(f"  - {item}")


# (result key, annotation title, message template) per problem kind.
_GITHUB_SCAN_PROBLEMS = (
    ("unrecorded_files", "Unrecorded asset file",
     "{path} is not recorded in the asset ledger"),
    ("missing_license", "Ledger entry with empty license",
     "ledger entry {path} has an empty license"),
    ("missing_ai_info", "AI entry missing tool or model",
     "AI ledger entry {path} is missing its tool or model"),
    ("attribution_missing_credit",
     "Attribution required but credit line empty",
     "ledger entry {path} requires attribution but has no "
     "credit line"),
    ("dangling_entries", "Ledger entry pointing at a missing file",
     "ledger entry {path} points at a missing file"),
    ("duplicate_entries", "Duplicate ledger entry",
     "ledger entry {path} is recorded more than once"),
)


def _github_escape_data(value: str) -> str:
    # Workflow-command data escaping (GitHub Actions docs).
    return (value.replace("%", "%25")
                 .replace("\r", "%0D")
                 .replace("\n", "%0A"))


def _github_escape_property(value: str) -> str:
    # Property values additionally escape ':' and ','.
    return (_github_escape_data(value)
            .replace(":", "%3A")
            .replace(",", "%2C"))


def _print_github_scan(result, strict_license: bool = False) -> None:
    """Print problems as GitHub Actions ::error workflow commands.

    One annotation per problem so failures show up inline on the
    offending file in the pull-request view. Glob entries get no
    ``file=`` property (they name no single file). A clean scan
    prints one ::notice line.
    """
    for key, title, template in _GITHUB_SCAN_PROBLEMS:
        for path in result[key]:
            props = [f"title={_github_escape_property(title)}"]
            if not is_glob(path):
                props.insert(0, f"file={_github_escape_property(path)}")
            message = _github_escape_data(template.format(path=path))
            print(f"::error {','.join(props)}::{message}")
    warnings = result.get("license_warnings", [])
    level = "error" if strict_license else "warning"
    for warning in warnings:
        props = [f"title={_github_escape_property('License spelling')}"]
        if not is_glob(warning["path"]):
            props.insert(
                0, f"file={_github_escape_property(warning['path'])}")
        message = _github_escape_data(
            f"ledger entry {warning['path']} license "
            f"{warning['license']!r} looks like a misspelling of "
            f"{warning['suggestion']!r}")
        print(f"::{level} {','.join(props)}::{message}")
    empty = result.get("empty_entries", [])
    for path in empty:
        message = _github_escape_data(
            f"ledger entry {path} matches no asset files")
        print("::warning title=Empty ledger entry::" + message)
    total = problem_count(result, strict_license)
    if total == 0:
        notes = []
        if warnings:
            notes.append(f"{len(warnings)} license warning(s)")
        if empty:
            notes.append(f"{len(empty)} empty entr"
                         f"{'y' if len(empty) == 1 else 'ies'}")
        extra = (", " + ", ".join(notes)) if notes else ""
        print("::notice title=Asset ledger scan::"
              "OK, no problems "
              f"({result['assets_found']} asset file(s), "
              f"{result['entries']} ledger entr"
              f"{'y' if result['entries'] == 1 else 'ies'}{extra})")


# --------------------------------------------------------------------------
# Merge / diff against another ledger
# --------------------------------------------------------------------------

_ENTRY_DEFAULTS = {"tool": "", "model": "", "license": "", "credit": "",
                   "source_url": "", "license_checked_on": "",
                   "attribution_required": None,
                   "human_edited": False, "notes": ""}


def _normalized_entry(entry: dict) -> dict:
    """Entry with defaults filled, for equality comparison.

    The path is case-folded so a case-only spelling difference (the
    same file on Windows) counts as identical, not a conflict. Extra
    fields beyond ENTRY_FIELDS are kept, so they take part too.
    """
    normalized = dict(entry)
    for field, default in _ENTRY_DEFAULTS.items():
        normalized.setdefault(field, default)
    normalized["path"] = entry["path"].casefold()
    return normalized


def _index_entries(entries):
    """Map case-folded path -> entry; first occurrence wins."""
    index = {}
    for entry in entries:
        index.setdefault(entry["path"].casefold(), entry)
    return index


def _changed_fields(ours: dict, theirs: dict) -> list:
    """[(field, our value, their value)] for fields that differ."""
    a, b = _normalized_entry(ours), _normalized_entry(theirs)
    return [(field, a.get(field), b.get(field))
            for field in sorted(set(a) | set(b))
            if a.get(field) != b.get(field)]


def _compare_ledgers(ours: dict, theirs: dict) -> dict:
    """Classify their entries against ours.

    Returns {"added": [entry...],            # only in theirs
             "removed": [entry...],          # only in ours
             "changed": [(ours, theirs, [(field, old, new)...])...],
             "identical": int}
    Duplicate paths inside one ledger: the first occurrence is the one
    compared (scan already reports the duplicates themselves).
    """
    our_index = _index_entries(ours["entries"])
    their_index = _index_entries(theirs["entries"])
    added = [their_index[k] for k in sorted(their_index.keys()
                                            - our_index.keys())]
    removed = [our_index[k] for k in sorted(our_index.keys()
                                            - their_index.keys())]
    changed, identical = [], 0
    for key in sorted(our_index.keys() & their_index.keys()):
        fields = _changed_fields(our_index[key], their_index[key])
        if fields:
            changed.append((our_index[key], their_index[key], fields))
        else:
            identical += 1
    return {"added": added, "removed": removed, "changed": changed,
            "identical": identical}


def _load_other_ledger(args):
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    ours = load_ledger(path)
    other_path = Path(args.other)
    if not other_path.is_absolute():
        other_path = Path.cwd() / other_path
    if other_path.resolve() == path.resolve():
        raise LedgerError(
            f"the other ledger is this project's own ledger: {other_path}")
    return project, path, ours, load_ledger(other_path)


def cmd_merge(args) -> int:
    """Merge another ledger's entries into this project's ledger.

    New paths are added, identical entries are skipped, and entries
    whose path already exists with different fields are conflicts:
    reported, and the existing entry is kept unchanged. Exit code 1
    when there are conflicts (non-conflicting entries are still merged
    unless --dry-run), 0 otherwise, 2 on errors.
    """
    _project, path, ours, theirs = _load_other_ledger(args)
    result = _compare_ledgers(ours, theirs)
    # Duplicate paths inside the other ledger never reach _compare's
    # added list; count the identical ones as skipped, differing ones
    # as conflicts against the first occurrence.
    seen, extra_skipped, extra_conflicts = {}, 0, []
    for entry in theirs["entries"]:
        key = entry["path"].casefold()
        if key not in seen:
            seen[key] = entry
        elif _changed_fields(seen[key], entry):
            extra_conflicts.append(entry)
        else:
            extra_skipped += 1
    conflicts = result["changed"]
    if args.json:
        print(json.dumps({
            "added": [e["path"] for e in result["added"]],
            "skipped_identical": result["identical"] + extra_skipped,
            "conflicts": [
                {"path": our["path"],
                 "fields": {f: [old, new] for f, old, new in fields}}
                for our, _their, fields in conflicts
            ] + [{"path": e["path"], "fields": {},
                  "note": "duplicate path inside the other ledger"}
                 for e in extra_conflicts],
            "dry_run": bool(args.dry_run),
        }, ensure_ascii=False, indent=2))
    else:
        _print_section("entries to add" if args.dry_run
                       else "entries added",
                       [e["path"] for e in result["added"]])
        print(f"identical entries skipped: "
              f"{result['identical'] + extra_skipped}")
        print(f"conflicts (existing entry kept): "
              f"{len(conflicts) + len(extra_conflicts)}")
        for our, _their, fields in conflicts:
            print(f"  - {our['path']}")
            for field, old, new in fields:
                print(f"      {field}: {old!r} (kept) != {new!r} (other)")
        for entry in extra_conflicts:
            print(f"  - {entry['path']} (duplicate path inside the "
                  f"other ledger with different fields; first "
                  f"occurrence used)")
    if result["added"] and not args.dry_run:
        ours["entries"].extend(result["added"])
        save_ledger(path, ours)
    if not args.json:
        total = len(ours["entries"]) + (
            len(result["added"]) if args.dry_run else 0)
        print(("dry run: ledger unchanged, would have "
               if args.dry_run else "ledger now has ")
              + _entry_count(total))
    return 1 if conflicts or extra_conflicts else 0


def cmd_diff(args) -> int:
    """Compare this project's ledger with another ledger file.

    "Added" means only in the other ledger, "removed" only in this
    one, "changed" in both with different fields. Exit code 0 when
    the ledgers record the same entries, 1 when they differ, 2 on
    errors. Nothing is written.
    """
    _project, _path, ours, theirs = _load_other_ledger(args)
    result = _compare_ledgers(ours, theirs)
    differs = bool(result["added"] or result["removed"]
                   or result["changed"])
    if args.json:
        print(json.dumps({
            "added": [e["path"] for e in result["added"]],
            "removed": [e["path"] for e in result["removed"]],
            "changed": [
                {"path": our["path"],
                 "fields": {f: [old, new] for f, old, new in fields}}
                for our, _their, fields in result["changed"]
            ],
            "identical": result["identical"],
        }, ensure_ascii=False, indent=2))
    else:
        _print_section("added (only in the other ledger)",
                       [e["path"] for e in result["added"]])
        _print_section("removed (only in this ledger)",
                       [e["path"] for e in result["removed"]])
        print(f"changed: {len(result['changed'])}")
        for our, _their, fields in result["changed"]:
            print(f"  - {our['path']}")
            for field, old, new in fields:
                print(f"      {field}: {old!r} -> {new!r}")
        print(f"identical: {result['identical']}")
        print("result: " + ("ledgers differ" if differs
                            else "ledgers are identical"))
    return 1 if differs else 0


def _find_entries(entries, wanted: str) -> list:
    """Entries recorded under ``wanted`` (already validated).

    Exact path matches win. With none, fall back to case-insensitive
    matching, the Windows rule used elsewhere in this tool: a ledger
    written as ``ASSETS/crate.glb`` refers to ``assets/Crate.GLB``.
    Duplicate entries under one path all match.
    """
    exact = [e for e in entries if e["path"] == wanted]
    if exact:
        return exact
    folded = wanted.casefold()
    return [e for e in entries if e["path"].casefold() == folded]


def cmd_remove(args) -> int:
    """Remove ledger entries by path.

    Exit codes: 0 = every named path was recorded (and removed, or
    would be with --dry-run); 1 = some named paths are not in the
    ledger (warned about; the recorded ones are still removed);
    2 = error (invalid path, unreadable ledger), nothing written.
    """
    # Validate every path before touching the ledger.
    wanted_paths = []
    seen = set()
    for raw in args.paths:
        normalized = validate_entry_path(raw)
        if normalized.casefold() not in seen:
            seen.add(normalized.casefold())
            wanted_paths.append(normalized)
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    ledger = load_ledger(path)
    entries = ledger["entries"]
    removed, missing = [], []
    for wanted in wanted_paths:
        matched = _find_entries(entries, wanted)
        if not matched:
            missing.append(wanted)
            print(f"warning: not in ledger, nothing removed: {wanted}",
                  file=sys.stderr)
            continue
        for entry in matched:
            entries.remove(entry)
            removed.append(entry["path"])
    verb = "would remove" if args.dry_run else "removed"
    for removed_path in removed:
        print(f"{verb} {removed_path}")
    if removed and not args.dry_run:
        save_ledger(path, ledger)
    suffix = " (dry run, ledger unchanged)" if args.dry_run else ""
    print(f"{verb} {_entry_count(len(removed))}, "
          f"{len(missing)} not found; ledger "
          f"{'would have ' if args.dry_run else 'has '}"
          f"{_entry_count(len(entries))}{suffix}")
    return 1 if missing else 0


# Fields `update` can set, in display order: (option dest, entry field).
_UPDATE_FIELDS = (
    ("new_path", "path"), ("kind", "kind"), ("origin", "origin"),
    ("tool", "tool"), ("model", "model"), ("license", "license"),
    ("credit", "credit"), ("source_url", "source_url"),
    ("license_checked_on", "license_checked_on"),
    ("attribution_required", "attribution_required"),
    ("human_edited", "human_edited"), ("notes", "notes"),
)


def cmd_update(args) -> int:
    """Update fields of the ledger entry (or entries) at one path.

    Only options actually given are changed; an empty string clears a
    text field. Validation matches `add`: kind/origin must be known
    values and a renamed path must stay inside the project.
    Exit codes: 0 = updated (or already set, or would update with
    --dry-run); 1 = path not in the ledger, nothing written;
    2 = error (no field option, invalid value, rename collision),
    nothing written.
    """
    changes = {}
    for dest, field in _UPDATE_FIELDS:
        value = getattr(args, dest)
        if value is not None:
            changes[field] = value
    if not changes:
        raise LedgerError(
            "nothing to update: give at least one field option "
            "(--license, --origin, --tool, --model, --credit, "
            "--source-url, --license-checked-on, "
            "--attribution-required, --kind, "
            "--human-edited/--no-human-edited, --notes, --new-path)"
        )
    if "path" in changes:
        changes["path"] = validate_entry_path(changes["path"])
    if "license_checked_on" in changes:
        changes["license_checked_on"] = validate_license_checked_on(
            changes["license_checked_on"])
    if "attribution_required" in changes:
        changes["attribution_required"] = _cli_attribution(
            changes["attribution_required"])
    wanted = validate_entry_path(args.path)
    project = resolve_project(args.project)
    path = ledger_path(project, args.ledger)
    ledger = load_ledger(path)
    entries = ledger["entries"]
    matched = _find_entries(entries, wanted)
    if not matched:
        print(f"warning: not in ledger, nothing updated: {wanted}",
              file=sys.stderr)
        return 1
    if "path" in changes:
        new_path = changes["path"]
        if len(matched) > 1 and any(
                e["path"].casefold() != new_path.casefold()
                for e in matched):
            raise LedgerError(
                f"cannot rename {_entry_count(len(matched))} recorded "
                f"under {wanted!r} to one path {new_path!r}; remove "
                f"the duplicates first"
            )
        matched_ids = {id(e) for e in matched}
        for entry in entries:
            if id(entry) not in matched_ids and \
                    entry["path"].casefold() == new_path.casefold():
                raise LedgerError(
                    f"cannot rename {wanted!r} to {new_path!r}: "
                    f"{entry['path']!r} is already recorded"
                )
    changed = 0
    for entry in matched:
        diffs = []
        for _dest, field in _UPDATE_FIELDS:
            if field not in changes:
                continue
            old = entry.get(field, _ENTRY_DEFAULTS.get(field, ""))
            if old != changes[field]:
                diffs.append(f"{field}: {old!r} -> {changes[field]!r}")
                entry[field] = changes[field]
        verb = "would update" if args.dry_run else "updated"
        if diffs:
            changed += 1
            print(f"{verb} {entry['path']}: {', '.join(diffs)}")
        else:
            print(f"no changes for {entry['path']} "
                  f"(values already set)")
    if changed and not args.dry_run:
        entries.sort(key=lambda e: e["path"])
        save_ledger(path, ledger)
    if args.dry_run:
        print("dry run, ledger unchanged")
    return 0



# --------------------------------------------------------------------------
# Scan baseline (known problems)
# --------------------------------------------------------------------------

_BASELINE_KINDS = ("unrecorded_files", "missing_license",
                   "missing_ai_info", "attribution_missing_credit",
                   "dangling_entries", "duplicate_entries",
                   "empty_entries")


def _problem_items(result: dict) -> list:
    """Flatten an audit result into comparable problem items.

    Each item is {"kind", "path"}; license spelling warnings also
    carry the license text and suggestion so a changed misspelling
    counts as a new problem, not the known one.
    """
    items = []
    for kind in _BASELINE_KINDS:
        for path in result.get(kind, []):
            items.append({"kind": kind, "path": path})
    for warning in result.get("license_warnings", []):
        items.append({"kind": "license_warning",
                      "path": warning["path"],
                      "license": warning["license"],
                      "suggestion": warning["suggestion"]})
    items.sort(key=lambda i: (i["kind"], i["path"],
                              i.get("license", "")))
    return items


def _item_key(item: dict):
    return (item["kind"], item["path"], item.get("license", ""),
            item.get("suggestion", ""))


def _failing_items(items, strict_license: bool) -> list:
    """Items that fail the scan.

    License warnings fail only under --strict-license; empty-entry
    warnings never fail (they are recorded in baselines so they can
    be tracked as known/resolved, like license warnings).
    """
    return [i for i in items
            if i["kind"] != "empty_entries"
            and (strict_license or i["kind"] != "license_warning")]


def _write_baseline(path: Path, items) -> None:
    data = {"schema_version": 1, "tool": "godot-asset-ledger",
            "problems": items}
    try:
        write_text_no_symlink(
            path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        raise LedgerError(f"cannot write baseline: {path} ({exc})")


def _load_baseline(path: Path) -> list:
    if not path.is_file():
        raise LedgerError(f"baseline file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"cannot read baseline: {path} ({exc})")
    _reject_lone_surrogates(data, "baseline", path, "baseline file")
    problems = data.get("problems") if isinstance(data, dict) else None
    if not isinstance(problems, list) or any(
            not isinstance(p, dict)
            or p.get("kind") not in _BASELINE_KINDS + ("license_warning",)
            or not isinstance(p.get("path"), str)
            for p in problems):
        raise LedgerError(
            f"invalid baseline file: {path} "
            f"(expected JSON with a 'problems' list of "
            f"{{kind, path}} items; create one with "
            f"scan --write-baseline)")
    return problems


def _baseline_diff(current, baseline):
    """(new, known, resolved) problem items against the baseline."""
    baseline_keys = {_item_key(p) for p in baseline}
    current_keys = {_item_key(p) for p in current}
    new = [p for p in current if _item_key(p) not in baseline_keys]
    known = [p for p in current if _item_key(p) in baseline_keys]
    resolved = [p for p in baseline if _item_key(p) not in current_keys]
    resolved.sort(key=lambda i: (i["kind"], i["path"]))
    return new, known, resolved


def _describe_item(item: dict) -> str:
    if item["kind"] == "license_warning":
        return (f"license_warning: {item['path']}: "
                f"{item.get('license', '')!r} "
                f"— did you mean {item.get('suggestion', '')!r}?")
    return f"{item['kind']}: {item['path']}"


def cmd_scan(args) -> int:
    fmt = getattr(args, "format", "text")
    if getattr(args, "json", False):
        if fmt != "text":
            raise LedgerError(
                "--json cannot be combined with --format; "
                "use --format json instead")
        fmt = "json"
    write_baseline = getattr(args, "write_baseline", None)
    baseline_file = getattr(args, "baseline", None)
    if write_baseline and baseline_file:
        raise LedgerError(
            "--write-baseline and --baseline cannot be combined; "
            "write the baseline first, then scan against it")
    project = resolve_project(args.project)
    config = load_config(project)
    show_path = _resolve_show_path(args, config)
    cli_strict = getattr(args, "strict_license", None)
    strict = cli_strict if cli_strict is not None else bool(
        config["strict_license"])
    ledger = load_ledger(ledger_path(project, args.ledger))
    result = audit(project, ledger,
                   _configured_excludes(config, args.exclude))
    if write_baseline:
        items = _problem_items(result)
        refuse_foreign_file(Path(write_baseline), _is_own_baseline,
                            getattr(args, "force", False))
        _write_baseline(Path(write_baseline), items)
        if fmt == "json":
            print(json.dumps(
                {"baseline_written": write_baseline,
                 "problems": items}, ensure_ascii=False, indent=2))
        elif fmt == "github":
            print("::notice title=Asset ledger baseline::"
                  f"wrote {len(items)} known problem(s) to "
                  f"{_github_escape_data(write_baseline)}")
        else:
            print(f"wrote baseline with {len(items)} known "
                  f"problem(s): {write_baseline}")
            print("future scans with --baseline fail only on new "
                  "problems")
        return 0
    diff = None
    if baseline_file:
        diff = _baseline_diff(_problem_items(result),
                              _load_baseline(Path(baseline_file)))
    if fmt == "json":
        if diff is not None:
            new, known, resolved = diff
            result = dict(result)
            result["baseline"] = {"new_problems": new,
                                  "known_problems": known,
                                  "resolved_problems": resolved}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif fmt == "github":
        if diff is not None:
            new, known, resolved = diff
            filtered = dict(result)
            for kind in _BASELINE_KINDS:
                filtered[kind] = [p["path"] for p in new
                                  if p["kind"] == kind]
            filtered["license_warnings"] = [
                {"path": p["path"], "license": p.get("license", ""),
                 "suggestion": p.get("suggestion", "")}
                for p in new if p["kind"] == "license_warning"]
            _print_github_scan(filtered, strict)
            print("::notice title=Asset ledger baseline::"
                  f"{len(known)} known problem(s) in baseline, "
                  f"{len(resolved)} resolved since baseline")
        else:
            _print_github_scan(result, strict)
    elif diff is not None:
        new, known, resolved = diff
        print(f"project: {_project_label(project, show_path)}")
        print(f"asset files found: {result['assets_found']}")
        print(f"ledger entries: {result['entries']}")
        _print_section("new problems (not in baseline)",
                       [_describe_item(p) for p in new])
        _print_section("known problems (in baseline)",
                       [_describe_item(p) for p in known])
        _print_section("resolved problems (in baseline, gone now; "
                       "consider refreshing the baseline)",
                       [_describe_item(p) for p in resolved])
        failing = _failing_items(new, strict)
        if failing:
            print(f"result: FAIL, {len(failing)} new problem(s) "
                  f"({len(known)} known, {len(resolved)} resolved)")
        else:
            print(f"result: OK, no new problems "
                  f"({len(known)} known, {len(resolved)} resolved)")
    else:
        print(f"project: {_project_label(project, show_path)}")
        print(f"asset files found: {result['assets_found']}")
        print(f"ledger entries: {result['entries']}")
        _print_section("unrecorded asset files", result["unrecorded_files"])
        _print_section("entries with empty license",
                       result["missing_license"])
        _print_section("AI entries missing tool or model",
                       result["missing_ai_info"])
        _print_section(
            "entries requiring attribution but with no credit line",
            result.get("attribution_missing_credit", []))
        _print_section("entries pointing at missing files",
                       result["dangling_entries"])
        _print_section("duplicate entries (same path recorded more "
                       "than once)", result["duplicate_entries"])
        _print_section(
            "entries matching no asset files "
            "(warnings, not counted as problems)",
            result.get("empty_entries", []))
        warnings = result.get("license_warnings", [])
        _print_section(
            "license spelling warnings"
            + ("" if strict else
               " (not counted as problems; --strict-license fails)"),
            [f"{w['path']}: {w['license']!r} "
             f"— did you mean {w['suggestion']!r}?"
             for w in warnings])
        total = problem_count(result, strict)
        empty = result.get("empty_entries", [])
        if total == 0 and (warnings or empty):
            notes = []
            if warnings:
                notes.append(f"{len(warnings)} license warning(s)")
            if empty:
                notes.append(
                    f"{len(empty)} entr"
                    f"{'y' if len(empty) == 1 else 'ies'} matching "
                    f"no asset files")
            print("result: OK, no problems ("
                  + ", ".join(notes) + ")")
        else:
            print("result: " + ("OK, no problems" if total == 0
                                else f"FAIL, {total} problem(s)"))
    if diff is not None:
        return 1 if _failing_items(diff[0], strict) else 0
    return 1 if problem_count(result, strict) else 0


def _share(part: int, whole: int) -> float:
    """part/whole as a 0..1 ratio; 0.0 when there is nothing to divide."""
    return part / whole if whole else 0.0


def _distribution(entries, field, blank_label):
    """Count entries by a free-text field, most common first.

    Blank values are grouped under ``blank_label`` so missing tools or
    licenses stay visible instead of silently disappearing.
    """
    counts = defaultdict(int)
    for e in entries:
        value = str(e.get(field, "")).strip() or blank_label
        counts[value] += 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def compute_stats(project: Path, ledger: dict, extra_excludes=(),
                  audit_result=None) -> dict:
    """Aggregate ledger statistics; writes nothing.

    Distributions by origin/kind include every known value (zero
    counts included) so consumers see a stable shape; tool/license
    are free text, so only values present appear, most common first,
    with blanks grouped under a label. Coverage reuses the audit:
    an asset file counts as recorded exactly when ``scan`` would not
    report it as unrecorded. Callers that already ran ``audit`` for
    the same project/ledger/excludes pass it as ``audit_result`` so
    the project is not walked twice (JSON report did exactly that).
    """
    entries = ledger["entries"]
    total = len(entries)
    ai_entries = [e for e in entries if e.get("origin") in AI_ORIGINS]
    human_edited = [e for e in entries if e.get("human_edited")]
    ai_human_edited = [e for e in ai_entries if e.get("human_edited")]
    result = audit_result if audit_result is not None else audit(
        project, ledger, extra_excludes)
    assets_found = result["assets_found"]
    unrecorded = len(result["unrecorded_files"])
    recorded = assets_found - unrecorded
    # File-basis counts: one glob entry may cover hundreds of files,
    # so entry shares alone misstate e.g. how much of the shipped
    # game is AI-made. Overlapping entries count a file once per
    # covering entry (the ledger, not the disk, is the unit here).
    file_counts = result.get("entry_file_counts", {})
    by_file = {o: sum(file_counts.get(e["path"], 0) for e in entries
                      if e.get("origin") == o) for o in ORIGINS}
    ai_files = sum(by_file[o] for o in AI_ORIGINS)
    # File-basis kind distribution: declared kind per entry, except
    # kind=mixed entries split by their estimated extension
    # breakdown, so "mixed" does not hide which areas ship.
    breakdowns = result.get("entry_kind_breakdowns", {})
    by_kind_files = {k: 0 for k in KINDS}
    for e in entries:
        if e.get("kind") == "mixed" and e["path"] in breakdowns:
            for k, n in breakdowns[e["path"]].items():
                by_kind_files[k] += n
        elif e.get("kind") in by_kind_files:
            by_kind_files[e["kind"]] += file_counts.get(e["path"], 0)
    return {
        "project": ledger.get("project", ""),
        "entries": total,
        "glob_entries": sum(1 for e in entries if is_glob(e["path"])),
        "by_origin": {o: sum(1 for e in entries
                              if e.get("origin") == o) for o in ORIGINS},
        "by_kind": {k: sum(1 for e in entries
                            if e.get("kind") == k) for k in KINDS},
        "by_tool": _distribution(entries, "tool", "(not recorded)"),
        "by_license": _distribution(entries, "license", "(empty)"),
        "by_file": by_file,
        "by_kind_files": by_kind_files,
        "ai_entries": len(ai_entries),
        "ai_share": _share(len(ai_entries), total),
        "ai_files": ai_files,
        "ai_file_share": _share(ai_files, assets_found),
        "human_edited": len(human_edited),
        "human_edited_share": _share(len(human_edited), total),
        "ai_human_edited": len(ai_human_edited),
        "ai_human_edited_share": _share(len(ai_human_edited),
                                        len(ai_entries)),
        "asset_files_found": assets_found,
        "recorded_asset_files": recorded,
        "unrecorded_asset_files": unrecorded,
        "coverage": _share(recorded, assets_found),
    }


def _print_distribution(title, counts, total, file_counts=None,
                        file_total=0):
    print(f"{title}:")
    if not counts:
        print("  (none)")
        return
    for value, count in counts.items():
        line = f"  {value}: {count} ({_share(count, total):.1%})"
        if file_counts is not None:
            files = file_counts.get(value, 0)
            line += (f" (by files: {files}, "
                     f"{_share(files, file_total):.1%})")
        print(line)


def cmd_stats(args) -> int:
    """Print ledger statistics. Informational: exit 0 even when
    coverage is incomplete (use ``scan`` to gate on problems),
    exit 2 on errors. Nothing is written."""
    project = resolve_project(args.project)
    config = load_config(project)
    ledger = load_ledger(ledger_path(project, args.ledger))
    stats = compute_stats(
        project, ledger, _configured_excludes(config, args.exclude))
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    total = stats["entries"]
    print(f"project: "
          f"{_project_label(project, _resolve_show_path(args, config))}")
    print(f"ledger entries: {total} "
          f"({stats['glob_entries']} glob)")
    _print_distribution("by origin", stats["by_origin"], total,
                        file_counts=stats.get("by_file"),
                        file_total=stats["asset_files_found"])
    _print_distribution("by kind", stats["by_kind"], total,
                        file_counts=stats.get("by_kind_files"),
                        file_total=stats["asset_files_found"])
    _print_distribution("by tool", stats["by_tool"], total)
    _print_distribution("by license", stats["by_license"], total)
    print(f"AI entries: {stats['ai_entries']} "
          f"({stats['ai_share']:.1%} of entries; "
          f"by files: {stats['ai_files']}, "
          f"{stats['ai_file_share']:.1%} of asset files)")
    print(f"human-edited entries: {stats['human_edited']} "
          f"({stats['human_edited_share']:.1%} of entries; "
          f"{stats['ai_human_edited']} of {stats['ai_entries']} AI "
          f"entries, {stats['ai_human_edited_share']:.1%})")
    print(f"asset files found: {stats['asset_files_found']}")
    print(f"recorded asset files: {stats['recorded_asset_files']} "
          f"({stats['coverage']:.1%} coverage, "
          f"{stats['unrecorded_asset_files']} unrecorded)")
    return 0


def filter_entries(entries, origin=None, kind=None, tool=None,
                   license_text=None, missing_license=False, ai=False,
                   missing_credit=False, attribution_required=None,
                   missing_license_checked_on=False):
    """Entries matching every given filter (AND).

    ``origin``/``kind`` match exactly; ``tool``/``license_text`` match
    as case-insensitive substrings so ``--license cc-by`` finds both
    CC-BY-4.0 and CC-BY-SA-4.0. ``missing_license`` keeps entries
    whose license is empty or whitespace; ``ai`` keeps AI origins.
    ``missing_credit`` keeps entries with an empty credit line;
    ``attribution_required`` is True/False/None-as-unknown (the
    string ``"unknown"`` keeps entries whose obligation is not
    decided yet); ``missing_license_checked_on`` keeps entries with
    no recorded license check date.
    """
    def matches(entry):
        if origin is not None and entry.get("origin") != origin:
            return False
        if kind is not None and entry.get("kind") != kind:
            return False
        if ai and entry.get("origin") not in AI_ORIGINS:
            return False
        if tool is not None and tool.casefold() not in str(
                entry.get("tool", "")).casefold():
            return False
        license_value = str(entry.get("license", ""))
        if missing_license and license_value.strip():
            return False
        if license_text is not None and license_text.casefold() not in \
                license_value.casefold():
            return False
        if missing_credit and str(
                entry.get("credit", "")).strip():
            return False
        if attribution_required is not None:
            obligation = entry.get("attribution_required")
            if attribution_required == "unknown":
                if obligation is not None:
                    return False
            elif obligation is not attribution_required:
                return False
        if missing_license_checked_on and str(
                entry.get("license_checked_on", "")).strip():
            return False
        return True

    return [e for e in entries if matches(e)]


def cmd_list(args) -> int:
    """List ledger entries matching the filters as a table (or JSON
    with ``--json``), with the match count. Informational: exit 0
    even when nothing matches, exit 2 on errors or contradictory
    filters. Nothing is written."""
    if args.ai and args.origin is not None \
            and args.origin not in AI_ORIGINS:
        raise LedgerError(
            f"--ai cannot be combined with --origin {args.origin} "
            f"(not an AI origin); use one of: {', '.join(AI_ORIGINS)}")
    if args.missing_license and args.license is not None:
        raise LedgerError(
            "--missing-license cannot be combined with --license")
    project = resolve_project(args.project)
    ledger = load_ledger(ledger_path(project, args.ledger))
    entries = ledger["entries"]
    matched = filter_entries(
        entries, origin=args.origin, kind=args.kind, tool=args.tool,
        license_text=args.license,
        missing_license=args.missing_license, ai=args.ai,
        missing_credit=args.missing_credit,
        attribution_required=(
            {"yes": True, "no": False}.get(
                args.attribution_required,
                args.attribution_required)),
        missing_license_checked_on=args.missing_license_checked_on)
    if args.json:
        print(json.dumps(
            {"count": len(matched), "total": len(entries),
             "entries": matched},
            ensure_ascii=False, indent=2))
        return 0
    columns = ("path", "kind", "origin", "tool", "model", "license")

    def cell(entry, field):
        value = " ".join(str(entry.get(field, "")).split())
        if value:
            return value
        return "(empty)" if field == "license" else "-"

    rows = [[cell(e, field) for field in columns] for e in matched]
    widths = [max(len(columns[i]),
                  *(len(row[i]) for row in rows)) if rows
              else len(columns[i]) for i in range(len(columns))]

    def render(row):
        return "  ".join(value.ljust(widths[i])
                          for i, value in enumerate(row)).rstrip()

    print(render(list(columns)))
    print(render(["-" * width for width in widths]))
    for row in rows:
        print(render(row))
    print(f"{_entry_count(len(matched))} of "
          f"{_entry_count(len(entries))} shown")
    return 0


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


STEAM_CONTENT_SURVEY_URL = (
    "https://partner.steamgames.com/doc/gettingstarted/contentsurvey"
)


def _group_file_count(items, entry_file_counts):
    """Real files covered by a group, or None when counts unknown."""
    if not entry_file_counts:
        return None
    return sum(entry_file_counts.get(e["path"], 1) for e in items)


def _group_kind_breakdown(items, entry_kind_breakdowns):
    """Aggregated estimated kind breakdown for a group ({} if none)."""
    if not entry_kind_breakdowns:
        return {}
    totals = defaultdict(int)
    for e in items:
        for k, n in entry_kind_breakdowns.get(e["path"], {}).items():
            totals[k] += n
    return {k: totals[k] for k in KINDS if totals.get(k)}


def _format_kind_breakdown(breakdown) -> str:
    """'model 120, texture 54' — largest area first."""
    ordered = sorted(breakdown.items(),
                       key=lambda kv: (-kv[1], KINDS.index(kv[0])))
    return ", ".join(f"{k} {n}" for k, n in ordered)


# Internal working markers that should not leak into a shared report
# unnoticed (see report --no-notes).
_NOTES_MARKER_RE = re.compile(r"\bTODO\b|확인\s*필요", re.IGNORECASE)


def _notes_marker_entries(entries):
    return [e["path"] for e in entries
            if _NOTES_MARKER_RE.search(str(e.get("notes", "")))]


def _pre_generated_draft_lines(groups, entry_file_counts=None,
                               entry_kind_breakdowns=None) -> list:
    """Paste-ready pre-generated disclosure lines for AI groups."""
    draft = [
        "This game contains content created with the help of AI "
        "tools that ships with the game and is consumed by "
        "players, in the following areas:",
        "",
    ]
    for (kind, tool), items in groups.items():
        models = sorted({str(e.get("model", "")).strip()
                         for e in items if str(e.get("model", "")).strip()})
        edited = sum(1 for e in items if e.get("human_edited"))
        generated = sum(1 for e in items
                        if e.get("origin") == "ai-generated")
        assisted = sum(1 for e in items
                       if e.get("origin") == "ai-assisted")
        origin_parts = []
        if generated:
            origin_parts.append(f"{generated} AI-generated")
        if assisted:
            origin_parts.append(f"{assisted} AI-assisted")
        covering = ""
        file_count = _group_file_count(items, entry_file_counts)
        if file_count is not None and file_count > len(items):
            covering = f", covering {file_count} file(s)"
        breakdown_text = ""
        if kind == "mixed":
            breakdown = _group_kind_breakdown(
                items, entry_kind_breakdowns)
            if breakdown:
                breakdown_text = (
                    "; estimated kind breakdown by file "
                    f"extension: {_format_kind_breakdown(breakdown)}")
        line = (f"- {kind} assets ({len(items)} recorded item(s)"
                f"{covering}: {', '.join(origin_parts)}"
                f"{breakdown_text}), "
                f"created with the help of {tool}")
        if models:
            line += f" (model(s): {', '.join(models)})"
        if edited:
            line += (f"; {edited} item(s) were further edited by a "
                     f"human before shipping")
        draft.append(line + ".")
    draft += [
        "",
        "All content created with the help of AI tools was "
        "reviewed by the developer before release and follows the "
        "same content rules as the rest of the game.",
        "",
        "The game contains no illegal or infringing content, and "
        "its store page and marketing materials accurately "
        "represent the game.",
    ]
    return draft


def render_steam_disclosure(ledger: dict, generated_on=None,
                            entry_file_counts=None,
                            entry_kind_breakdowns=None,
                            include_notes=True) -> str:
    entries = ledger["entries"]
    groups = _group_ai_entries(entries)
    if generated_on is None:
        generated_on = date.today()
    lines = [
        "# Steam AI Disclosure — draft",
        "",
        f"- Generated: {generated_on.isoformat()}",
        f"- Official source: {STEAM_CONTENT_SURVEY_URL} "
        f"(Steamworks Content Survey, Generative Artificial "
        f"Intelligence Content). Wording checked against that page; "
        f"re-check it before submitting, as some survey answers cannot "
        f"be changed after approval without contacting Steam Support.",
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
            "Content Survey can state that no content created with the "
            "help of AI tools ships with the game.",
            "",
        ]
    else:
        draft = _pre_generated_draft_lines(
            groups, entry_file_counts, entry_kind_breakdowns)
        lines += ["```text", *draft, "```", ""]
        lines += [
            "The last sentence of the draft (no illegal or infringing "
            "content; marketing accurately represents the game) is "
            "optional: keep it only if it is true for your game, "
            "otherwise delete or rewrite it before pasting.",
            "",
        ]
        lines += ["### Recorded items behind this draft", ""]
        for (kind, tool), items in groups.items():
            lines.append(f"#### {kind} — {tool}")
            lines.append("")
            for e in items:
                note = (f" — {e['notes']}"
                        if include_notes and e.get("notes") else "")
                lines.append(f"- `{e['path']}` ({e.get('origin')}){note}")
            lines.append("")
    lines += [
        "## Store page and marketing materials (confirm before "
        "submitting)",
        "",
        "The official wording does not explicitly name store-page or "
        "marketing assets in the AI section, but survey answers are "
        "checked against the build and the store page, and the game "
        "must match its marketing materials. Check conservatively so "
        "nothing is missed:",
        "",
        "- [ ] No AI tools were used for the store capsule, "
        "screenshots, trailer, or store description text.",
        "- [ ] AI tools were used for store or marketing materials. "
        "List what was made with which tool below, and consider "
        "describing it in the Content Survey:",
        "",
        "  Store/marketing AI use: _________________________________",
        "",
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
    lines += _evidence_lines(ledger["entries"])
    return "\n".join(lines)


ITCH_DISCLOSURE_URL = (
    "https://itch.io/t/4309690/generative-ai-disclosure-tagging"
)

# itch.io asks whether generative AI was used, and in which areas:
# Graphics, Sound, Text & Dialog, and Code. Ledger kinds map onto
# the first three; font/other (and mixed entries whose kind
# breakdown is unknown) do not map cleanly, so they are listed as
# needing a manual category choice instead of being guessed.
ITCH_CATEGORIES = ("Graphics", "Sound", "Text & Dialog", "Code")
ITCH_CATEGORY_BY_KIND = {
    "texture": "Graphics",
    "model": "Graphics",
    "audio": "Sound",
    "text": "Text & Dialog",
    "localization": "Text & Dialog",
}

ITCH_DISCLAIMER = (
    "> **Not legal advice.** This document was generated from the "
    "records in `asset-ledger.json`; it reports what those records "
    "say and does not verify that any recorded license is genuine. "
    "itch.io's disclosure rules change: always check the current "
    "itch.io generative AI disclosure requirements before "
    "submitting, and edit this draft yourself before copying its "
    "answers into your project page settings."
)


def _normalize_itch_code(value):
    """Confirmed itch.io Code answer as True, False, or None.

    Accepts only a boolean, None, or the CLI strings ``"yes"`` /
    ``"no"``. Anything else is a LedgerError rather than being
    silently read as "no" (a stray string) or leaking into the
    JSON report as a non-boolean category value.
    """
    if value is None or isinstance(value, bool):
        return value
    if value == "yes":
        return True
    if value == "no":
        return False
    raise LedgerError(
        "itch_code must be true or false (or --itch-code yes/no), "
        f"got {value!r}")


def _itch_summary(entries, entry_kind_breakdowns=None,
                  itch_code=None) -> dict:
    """itch.io disclosure answers derived from the ledger records.

    ``categories`` maps each itch area to whether recorded AI
    entries fall in it (Code comes from the confirmed
    ``--itch-code`` answer, since code is not a ledger asset;
    None when unanswered). While ``unmapped`` items exist, an
    asset area with no mapped entry yet is None (unknown), not
    False: a manually classified item may still belong there, so
    asserting "no" would be a guess. An area already True stays
    True. ``uses_ai`` is True when any AI entry or a yes code
    answer exists, False only when there are no AI entries and
    code is confirmed no, and None when the code answer is
    still missing. AI entries whose kind does not map to an
    itch area are listed in ``unmapped`` rather than guessed
    into a category; a mixed entry maps through its estimated
    kind breakdown when one is known.
    """
    itch_code = _normalize_itch_code(itch_code)
    ai_entries = [e for e in entries
                  if e.get("origin") in AI_ORIGINS]
    by_category = {c: [] for c in ITCH_CATEGORIES}
    unmapped = []
    for e in ai_entries:
        kind = e.get("kind", "other")
        if kind == "mixed":
            breakdown = (entry_kind_breakdowns or {}).get(
                e["path"], {})
            mapped = sorted({ITCH_CATEGORY_BY_KIND[k]
                             for k in breakdown
                             if k in ITCH_CATEGORY_BY_KIND})
            if mapped and all(k in ITCH_CATEGORY_BY_KIND
                              for k in breakdown):
                for category in mapped:
                    by_category[category].append(e)
                continue
            unmapped.append(e)
            for category in mapped:
                if e not in by_category[category]:
                    by_category[category].append(e)
            continue
        category = ITCH_CATEGORY_BY_KIND.get(kind)
        if category is None:
            unmapped.append(e)
        else:
            by_category[category].append(e)
    categories = {
        c: (True if by_category[c]
            else None if unmapped else False)
        for c in ITCH_CATEGORIES[:3]}
    categories["Code"] = itch_code
    if ai_entries or itch_code:
        uses_ai = True
    elif itch_code is False:
        uses_ai = False
    else:
        uses_ai = None
    return {
        "uses_ai": uses_ai,
        "categories": categories,
        "by_category": by_category,
        "unmapped": unmapped,
        "ai_entries": ai_entries,
        "itch_code": itch_code,
    }


def _resolve_itch_code(args, config: dict):
    """Confirmed itch.io Code answer: True, False, or None.

    From ``report --itch-code yes/no`` or the ``itch_code``
    config key; the command line wins. Independent of the Steam
    confirmed answers: answering only this question is fine.
    """
    value = getattr(args, "itch_code", None)
    if value is None:
        value = config.get("itch_code")
    return _normalize_itch_code(value)


def render_itch_disclosure(ledger: dict, generated_on=None,
                           entry_kind_breakdowns=None,
                           include_notes=True,
                           itch_code=None) -> str:
    """itch.io generative AI disclosure answers (worksheet draft).

    Maps recorded AI entries onto itch.io's Graphics / Sound /
    Text & Dialog areas, takes Code from the confirmed
    ``--itch-code`` answer (code is not recorded in the ledger),
    and leaves anything the records cannot answer as an explicit
    confirm item instead of guessing.
    """
    if generated_on is None:
        generated_on = date.today()
    summary = _itch_summary(ledger["entries"],
                            entry_kind_breakdowns, itch_code)
    itch_code = summary["itch_code"]
    categories = summary["categories"]
    lines = [
        "# itch.io AI Disclosure — draft",
        "",
        f"- Generated: {generated_on.isoformat()}",
        f"- Official source: {ITCH_DISCLOSURE_URL} "
        f"(itch.io generative AI disclosure tagging). Re-check "
        f"the current itch.io requirements before submitting; "
        f"the categories and wording can change.",
        "",
        ITCH_DISCLAIMER,
        "",
        "## Disclosure answers",
        "",
    ]
    if summary["uses_ai"] is True:
        lines += [
            "Generative AI was used: **yes** (based on the "
            "records below"
            + ("" if summary["ai_entries"]
               else " and the confirmed code answer")
            + ").",
            "",
        ]
    elif summary["uses_ai"] is False:
        lines += [
            "Generative AI was used: **no**. No AI-generated or "
            "AI-assisted entries are recorded in the ledger, and "
            "code is confirmed as not AI-assisted "
            "(`--itch-code no`). If both are accurate, answer "
            "no in the itch.io disclosure field.",
            "",
        ]
    else:
        lines += [
            "Generative AI was used: **confirm before "
            "submitting**. No AI-generated or AI-assisted "
            "entries are recorded in the ledger, but code is "
            "not recorded in the ledger either: if AI tools "
            "helped write the code, answer yes and check Code "
            "below; otherwise answer no. Re-run with "
            "`--itch-code yes` or `--itch-code no` to record "
            "the confirmed answer here.",
            "",
        ]
    lines += ["Areas where generative AI was used:", ""]
    for category in ITCH_CATEGORIES:
        items = summary["by_category"][category]
        if category == "Code":
            if itch_code is True:
                lines.append(
                    "- [x] Code — confirmed with "
                    "`--itch-code yes` (code is not recorded "
                    "in the ledger).")
            elif itch_code is False:
                lines.append(
                    "- [ ] Code — confirmed no with "
                    "`--itch-code no`.")
            else:
                lines.append(
                    "- [ ] Code — confirm: did AI tools help "
                    "write the code? The ledger records assets, "
                    "not code, so this cannot be derived. "
                    "Answer with `--itch-code yes/no`.")
            continue
        if items:
            kinds = sorted({str(e.get("kind", "other"))
                            for e in items})
            tools = sorted({str(e.get("tool", "")).strip()
                            or "(tool not recorded)"
                            for e in items})
            lines.append(
                f"- [x] {category} — {len(items)} recorded AI "
                f"item(s) ({', '.join(kinds)}), made with "
                f"{', '.join(tools)}.")
        elif summary["unmapped"]:
            lines.append(
                f"- [ ] {category} — confirm: a manual-category "
                f"item below may belong here, so this area is "
                f"not decided yet.")
        else:
            lines.append(f"- [ ] {category}")
    lines.append("")
    if summary["unmapped"]:
        lines += [
            "### Recorded AI items needing a manual category",
            "",
            "These entries' kinds (font, other, or mixed "
            "without a known kind breakdown) do not map "
            "cleanly onto an itch.io area. Decide which area "
            "each belongs to before submitting; they still "
            "count toward the yes answer above.",
            "",
        ]
        for e in summary["unmapped"]:
            note = (f" — {e['notes']}"
                    if include_notes and e.get("notes") else "")
            lines.append(
                f"- `{e['path']}` (kind: {e.get('kind')}, "
                f"{e.get('origin')}){note}")
        lines.append("")
    checked = [c for c in ITCH_CATEGORIES if categories[c]]
    # A paste-ready block listing "the following areas" asserts a
    # complete list, so it is withheld while the Code answer is
    # missing or manual-category items could add an area.
    incomplete = []
    if itch_code is None:
        incomplete.append(
            "confirm the Code answer (`--itch-code yes/no`)")
    if summary["unmapped"]:
        incomplete.append(
            "assign each manual-category item above to an "
            "itch.io area (or record a kind that maps cleanly)")
    if incomplete and summary["uses_ai"] is True:
        lines += [
            "## Project page description", "",
            "No paste-ready text yet: the area list is not "
            "complete, and a copied block would omit areas "
            "that may still apply. First "
            + " and ".join(incomplete)
            + ", then re-run `report`.",
            "",
        ]
    elif summary["uses_ai"] is True:
        lines += ["## Project page description "
                  "(paste-ready draft)", ""]
        areas = ", ".join(checked) if checked else (
            "areas to confirm from the items above")
        draft = [
            "This game was made with the help of generative "
            f"AI tools in the following areas: {areas}.",
        ]
        for category in checked:
            if category == "Code":
                draft.append(
                    "- Code: AI tools assisted with writing "
                    "code.")
                continue
            tools = sorted({str(e.get("tool", "")).strip()
                            or "(tool not recorded)"
                            for e in summary["by_category"]
                            [category]})
            draft.append(
                f"- {category}: made with the help of "
                f"{', '.join(tools)}.")
        draft += [
            "",
            "All AI-assisted content was reviewed by the "
            "developer before release.",
        ]
        lines += ["```text", *draft, "```", ""]
    elif summary["uses_ai"] is False:
        lines += [
            "## Project page description (paste-ready draft)",
            "",
            "```text",
            "No generative AI tools were used to make this "
            "game.",
            "```",
            "",
            "Keep this sentence only if it is true for the "
            "whole project, including code and any assets "
            "not recorded in the ledger.",
            "",
        ]
    else:
        lines += [
            "## Project page description", "",
            "No paste-ready text yet: confirm the Code answer "
            "above first (`--itch-code yes/no`), then re-run "
            "`report`.",
            "",
        ]
    if summary["ai_entries"]:
        lines += ["## Recorded AI items behind these answers", ""]
        for e in sorted(summary["ai_entries"],
                        key=lambda x: x["path"]):
            note = (f" — {e['notes']}"
                    if include_notes and e.get("notes") else "")
            lines.append(
                f"- `{e['path']}` (kind: {e.get('kind')}, "
                f"{e.get('origin')}){note}")
        lines.append("")
    lines += _evidence_lines(ledger["entries"])
    lines += [
        "## Not covered by this draft",
        "",
        "Assets and code that are not recorded in the ledger "
        "cannot appear here. Steam's disclosure categories "
        "differ from itch.io's (Steam focuses on content "
        "players consume; itch.io also asks about Code), so "
        "answer each store from its own draft: "
        "`STEAM_AI_DISCLOSURE.md` for Steam, this file for "
        "itch.io. Check the current itch.io wording for "
        "where each category belongs.",
        "",
    ]
    return "\n".join(lines)


_PLACEHOLDER_RE = re.compile(
    r"\b(todos?|tbd|placeholder|lorem ipsum|x{3,})\b"
    r"|<insert[^>]*>|_{4,}|미정", re.IGNORECASE)


def _resolve_disclosure_answers(args, config: dict):
    """Confirmed Steam disclosure answers, or None when unconfirmed.

    Answers come from ``report --live-generated/--store-ai`` (yes/no)
    plus ``--guardrails`` / ``--store-ai-details`` text, or the
    matching config keys; the command line wins. No answers at all
    means no final disclosure file. Partial or inconsistent answers
    are an error (exit 2) rather than a silently incomplete final
    file, so the worksheet checklist stays the safety net until the
    developer has actually decided both questions.
    """
    def pick(cli_value, key):
        return cli_value if cli_value is not None else config.get(key)

    def yes_no(cli_value, key):
        value = pick(cli_value, key)
        if isinstance(value, str):
            return value == "yes"
        return value

    def text(cli_value, key):
        value = pick(cli_value, key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    live = yes_no(getattr(args, "live_generated", None),
                  "live_generated")
    store = yes_no(getattr(args, "store_ai", None), "store_ai")
    guardrails = text(getattr(args, "guardrails", None), "guardrails")
    details = text(getattr(args, "store_ai_details", None),
                   "store_ai_details")
    if live is None and store is None and guardrails is None \
            and details is None:
        return None
    missing = []
    if live is None:
        missing.append("--live-generated yes/no")
    if store is None:
        missing.append("--store-ai yes/no")
    if missing:
        raise LedgerError(
            "confirmed disclosure answers are incomplete; also pass "
            + " and ".join(missing)
            + " (or set live_generated/store_ai in "
            + f"{CONFIG_NAME}), or pass none of them to write only "
            "the worksheet draft")
    if live and not guardrails:
        raise LedgerError(
            "--live-generated yes needs --guardrails TEXT describing "
            "how illegal live-generated content is prevented "
            "(or the guardrails config key)")
    if not live and guardrails:
        raise LedgerError(
            "--guardrails was given but live-generated is no; "
            "remove the guardrails text or answer "
            "--live-generated yes")
    if store and not details:
        raise LedgerError(
            "--store-ai yes needs --store-ai-details TEXT listing "
            "what was made with which tool (or the "
            "store_ai_details config key)")
    if not store and details:
        raise LedgerError(
            "--store-ai-details was given but store-ai is no; "
            "remove the details text or answer --store-ai yes")
    for label, value in (("--guardrails", guardrails),
                         ("--store-ai-details", details)):
        if value and _PLACEHOLDER_RE.search(value):
            raise LedgerError(
                f"{label} still contains a placeholder "
                f"({value!r}); write the confirmed answer instead")
    return {"live_generated": live, "store_ai": store,
            "guardrails": guardrails, "store_ai_details": details}


def render_final_ai_disclosure(ledger: dict, answers: dict,
                               generated_on=None,
                               entry_file_counts=None,
                               entry_kind_breakdowns=None) -> str:
    """Confirmed Steam AI disclosure (``ai-disclosure.md``).

    Unlike the worksheet draft, every checklist question is answered
    with exactly one declaration and there are no placeholders or
    unchosen options, so the file can be handed to a checker such as
    steam-release-doctor's ``--ai-disclosure`` as-is. Wording avoids
    stating a category and its negation in the same document.
    """
    groups = _group_ai_entries(ledger["entries"])
    if generated_on is None:
        generated_on = date.today()
    lines = [
        "# Steam AI Disclosure",
        "",
        f"- Generated: {generated_on.isoformat()}",
        f"- Official source: {STEAM_CONTENT_SURVEY_URL}",
        "",
        "## Content created before release",
        "",
    ]
    if groups:
        lines += [
            "Pre-generated AI content ships with the game.",
            "",
            *_pre_generated_draft_lines(
                groups, entry_file_counts, entry_kind_breakdowns),
            "",
        ]
    elif answers["live_generated"]:
        # A blanket "no AI" sentence would contradict the live
        # declaration below; answer the pre-generated category only.
        lines += [
            "Pre-generated: none recorded in the asset ledger. "
            "Every shipped asset was made by people or licensed "
            "from third parties, according to the ledger.",
            "",
        ]
    else:
        lines += [
            "No AI-generated or AI-assisted content ships with "
            "the game.",
            "",
        ]
    lines += ["## Content generated while the game runs", ""]
    if answers["live_generated"]:
        lines += [
            "The game generates content with AI while it runs "
            "(live-generated).",
            "",
            f"Guardrails: {answers['guardrails']}",
            "",
            "These guardrails prevent illegal content from being "
            "generated and keep live-generated content within the "
            "same content rules as the rest of the game.",
            "",
        ]
    elif groups:
        lines += [
            "Live-generated: none. The game does not generate "
            "content with AI while it runs.",
            "",
        ]
    else:
        lines += [
            "The game does not generate content with AI while "
            "it runs.",
            "",
        ]
    lines += ["## Store page and marketing materials", ""]
    if answers["store_ai"]:
        lines += [
            "AI tools were used for store or marketing materials.",
            "",
            answers["store_ai_details"],
            "",
        ]
    else:
        # No "AI" negation here: next to a pre-generated
        # declaration it would read as a blanket "no AI" claim.
        lines += [
            "The store capsule, screenshots, trailer, and store "
            "description text were all created by the developer "
            "by hand.",
            "",
        ]
    return "\n".join(lines)


def _md_cell(value) -> str:
    """Escape a value for a Markdown table cell."""
    return (str(value).replace("\r\n", " ").replace("\n", " ")
            .replace("\r", " ").replace("|", "\\|"))


def _evidence_summary(entries) -> dict:
    """Evidence / display-obligation counts for disclosure answers.

    ``source_url`` and ``license_checked_on`` are the recorded
    evidence behind a license claim; ``attribution_required`` is
    the display obligation (True/False, None = not decided yet,
    never guessed). Counts cover AI entries for evidence and all
    entries for attribution, since credits ship for both.
    """
    ai = [e for e in entries if e.get("origin") in AI_ORIGINS]
    return {
        "ai_entries": len(ai),
        "ai_with_source_url": sum(
            1 for e in ai if str(e.get("source_url", "")).strip()),
        "ai_with_license_checked_on": sum(
            1 for e in ai
            if str(e.get("license_checked_on", "")).strip()),
        "attribution_required_paths": sorted(
            e["path"] for e in entries
            if e.get("attribution_required") is True),
        "attribution_not_required": sum(
            1 for e in entries
            if e.get("attribution_required") is False),
        "attribution_unknown": sum(
            1 for e in entries
            if e.get("attribution_required") is None),
        "attribution_missing_credit_paths": sorted(
            e["path"] for e in entries
            if e.get("attribution_required") is True
            and not str(e.get("credit", "")).strip()),
    }


def _evidence_lines(entries) -> list:
    ev = _evidence_summary(entries)
    lines = [
        "## Evidence and attribution (from the ledger records)",
        "",
        f"- AI entries with a recorded source URL: "
        f"{ev['ai_with_source_url']} of {ev['ai_entries']}",
        f"- AI entries with a license check date "
        f"(`license_checked_on`): "
        f"{ev['ai_with_license_checked_on']} of {ev['ai_entries']}",
        f"- Entries that must display attribution "
        f"(`attribution_required`): "
        f"{len(ev['attribution_required_paths'])}"
        + (": " + ", ".join(
            f"`{p}`" for p in ev["attribution_required_paths"])
           if ev["attribution_required_paths"] else ""),
        f"- Entries with attribution not decided yet: "
        f"{ev['attribution_unknown']} (record yes/no per entry; "
        f"unknown is not treated as not required)",
    ]
    if ev["attribution_missing_credit_paths"]:
        lines.append(
            "- WARNING: attribution is required but the credit "
            "line is empty for: " + ", ".join(
                f"`{p}`"
                for p in ev["attribution_missing_credit_paths"]))
    lines.append("")
    return lines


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
    lines += _evidence_lines(entries)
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
        ("Entries requiring attribution but with no credit line",
         result.get("attribution_missing_credit", []),
         "Record the credit line that must be displayed."),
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


HTML_REPORT_NAME = "ASSET_LEDGER_REPORT.html"

_HTML_CSS = """
:root { color-scheme: light dark; }
body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
       margin: 2rem auto; max-width: 72rem; padding: 0 1rem;
       line-height: 1.5; background: #ffffff; color: #1a1a1a; }
h1 { font-size: 1.6rem; } h2 { margin-top: 2rem; font-size: 1.25rem; }
.table-wrap { overflow-x: auto; margin: 1rem 0; }
table { border-collapse: collapse; width: 100%;
        font-size: 0.9rem; }
/* The entries table has ten columns; below this width it scrolls
   sideways inside .table-wrap instead of crushing short columns
   (kind, model, human_edited) into mid-word breaks. */
table.entries { min-width: 68rem; table-layout: fixed; }
th, td { border: 1px solid #c9c9c9; padding: 0.35rem 0.5rem;
         text-align: left; vertical-align: top;
         overflow-wrap: break-word; }
th { background: #f0f0f0; white-space: nowrap; }
code { font-family: ui-monospace, Consolas, monospace; }
.disclaimer { border-left: 4px solid #b58900; padding: 0.5rem 1rem;
              background: #fff8e1; }
.pass { color: #137333; font-weight: 700; }
.fail { color: #b3261e; font-weight: 700; }
.meta { color: #555555; }
@media (prefers-color-scheme: dark) {
  body { background: #16181d; color: #e8e8e8; }
  th { background: #23262e; }
  th, td { border-color: #3a3e47; }
  .disclaimer { background: #2a2410; }
  .pass { color: #7bd88f; } .fail { color: #ff8a80; }
  .meta { color: #a8adb8; }
  a { color: #8ab4f8; }
}
""".strip()


def _esc(value) -> str:
    """Escape any ledger value for HTML text and attribute contexts."""
    return html.escape("" if value is None else str(value), quote=True)


def _source_cell(value) -> str:
    """Linkify http(s) source URLs only; anything else stays plain text
    (a ``javascript:`` or ``data:`` value in a shared ledger must not
    become a clickable payload)."""
    text = str(value or "").strip()
    if re.match(r"https?://", text, re.IGNORECASE):
        return f'<a href="{_esc(text)}" rel="noopener noreferrer">{_esc(text)}</a>'
    return _esc(text)


def render_html_report(project: Path, ledger: dict, result: dict,
                       generated_on=None, include_notes=True,
                       itch_code=None) -> str:
    """One self-contained HTML file: audit, entries, AI summary.

    Inline CSS only, no scripts and no external resources, so the file
    can be shared or archived as-is. Every ledger value is escaped.
    ``itch_code`` is the confirmed itch.io Code answer (True, False,
    or None); the itch.io summary below carries it the same way the
    Markdown and JSON reports do, so ``--itch-code`` is never
    silently dropped by ``--format html``.
    """
    if generated_on is None:
        generated_on = date.today()
    entries = sorted(ledger["entries"], key=lambda e: e["path"])
    total = problem_count(result)
    project_name = str(ledger.get("project") or project.name or project)
    verdict = ('<span class="pass">PASS, no problems</span>' if total == 0
               else f'<span class="fail">FAIL, {total} problem(s)</span>')
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Asset ledger report — {_esc(project_name)}</title>",
        f"<style>\n{_HTML_CSS}\n</style>",
        "</head>",
        "<body>",
        "<h1>Asset ledger report</h1>",
        f'<p class="meta">Project: {_esc(project_name)} · '
        f"Generated: {generated_on.isoformat()} · "
        f"godot-asset-ledger {VERSION}</p>",
        f'<div class="disclaimer"><strong>Not legal advice.</strong> '
        f"This report was generated from the records in "
        f"<code>{LEDGER_NAME}</code>; it reports what those records say "
        f"and does not verify that any recorded license is genuine. "
        f"Steam's rules change: always check the current "
        f'<a href="{STEAM_CONTENT_SURVEY_URL}" rel="noopener noreferrer">'
        f"Steamworks Content Survey</a> documentation before "
        f"submitting.</div>",
        "<h2>Audit result</h2>",
        f"<p>Result: {verdict}<br>"
        f"Asset files found: {result['assets_found']}<br>"
        f"Ledger entries: {result['entries']}</p>",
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
        parts.append(f"<h3>{_esc(title)}: {len(items)}</h3>")
        if items:
            parts.append("<ul>")
            parts += [f"<li><code>{_esc(p)}</code></li>" for p in items]
            parts.append("</ul>")
            parts.append(f"<p>Fix: {_esc(hint)}</p>")

    # AI disclosure summary: same grouping as the Markdown draft.
    parts.append("<h2>AI disclosure summary</h2>")
    groups = _group_ai_entries(entries)
    if not groups:
        parts.append(
            "<p>No AI-generated or AI-assisted assets are recorded in "
            "the ledger. If that is accurate, the pre-generated section "
            "of the Content Survey can state that no content created "
            "with the help of AI tools ships with the game.</p>")
    else:
        parts += [
            "<p>Content created with the help of AI tools that ships "
            "with the game, grouped by kind and tool. Use the Markdown "
            "report (<code>report</code> without <code>--format "
            "html</code>) for the paste-ready disclosure draft.</p>",
            '<div class="table-wrap"><table><thead><tr><th>Kind</th>'
            "<th>Tool</th><th>Model(s)</th>"
            "<th>Items</th><th>Files</th><th>AI-generated</th>"
            "<th>AI-assisted</th>"
            "<th>Human-edited</th></tr></thead><tbody>",
        ]
        for (kind, tool), items in groups.items():
            models = sorted({str(e.get("model", "")).strip()
                             for e in items
                             if str(e.get("model", "")).strip()})
            generated = sum(1 for e in items
                            if e.get("origin") == "ai-generated")
            assisted = sum(1 for e in items
                           if e.get("origin") == "ai-assisted")
            edited = sum(1 for e in items if e.get("human_edited"))
            file_count = _group_file_count(
                items, result.get("entry_file_counts"))
            kind_label = kind
            if kind == "mixed":
                breakdown = _group_kind_breakdown(
                    items, result.get("entry_kind_breakdowns"))
                if breakdown:
                    kind_label = (
                        f"mixed (estimated: "
                        f"{_format_kind_breakdown(breakdown)})")
            parts.append(
                f"<tr><td>{_esc(kind_label)}</td><td>{_esc(tool)}</td>"
                f"<td>{_esc(', '.join(models))}</td>"
                f"<td>{len(items)}</td>"
                f"<td>{len(items) if file_count is None else file_count}</td>"
                f"<td>{generated}</td>"
                f"<td>{assisted}</td><td>{edited}</td></tr>")
        parts.append("</tbody></table></div>")
    parts.append(
        "<p>Confirm before submitting: whether AI tools were used for "
        "store-page or marketing materials, and whether the game "
        "generates content with AI while it runs (live-generated) and, "
        "if so, what guardrails prevent illegal content.</p>")

    # itch.io summary: same answers as ITCH_AI_DISCLOSURE.md / the
    # JSON itch_disclosure object. A null category is "confirm",
    # never a guessed no (unanswered Code, or manual-category
    # items that may still belong to that area).
    itch = _itch_summary(entries,
                         result.get("entry_kind_breakdowns"),
                         itch_code)
    uses = {True: "yes", False: "no"}.get(
        itch["uses_ai"], "confirm before submitting")
    parts.append("<h2>itch.io AI disclosure summary</h2>")
    parts.append(
        f"<p>Generative AI was used: <strong>{uses}</strong> "
        + ("(from the ledger records)" if itch["ai_entries"]
           else "(from the confirmed code answer)"
           if itch["itch_code"] is not None
           else "(no AI entries recorded, code unanswered)")
        + ". See the Markdown report for the full "
        "<code>ITCH_AI_DISCLOSURE.md</code> draft; check the "
        "current "
        f'<a href="{ITCH_DISCLOSURE_URL}" '
        'rel="noopener noreferrer">itch.io generative AI '
        "disclosure requirements</a> before submitting.</p>")
    parts.append("<ul>")
    for category in ITCH_CATEGORIES:
        value = itch["categories"][category]
        label = {True: "yes", False: "no"}.get(
            value, "confirm (not decided yet)")
        parts.append(f"<li>{_esc(category)}: {_esc(label)}</li>")
    parts.append("</ul>")
    if itch["itch_code"] is None:
        parts.append(
            "<p>Code is not recorded in the ledger: answer with "
            "<code>--itch-code yes/no</code> (or the "
            "<code>itch_code</code> config key). Until then the "
            "Markdown draft withholds its paste-ready block, "
            "because the area list would be incomplete.</p>")
    if itch["unmapped"]:
        parts.append(
            "<p>Recorded AI items needing a manual itch.io "
            "category (their areas above stay &quot;confirm&quot; "
            "where undecided, and the Markdown draft withholds "
            "its paste-ready block until they are assigned):</p>"
            "<ul>")
        parts += [f"<li><code>{_esc(e['path'])}</code> "
                  f"(kind: {_esc(e.get('kind'))})</li>"
                  for e in itch["unmapped"]]
        parts.append("</ul>")

    # Full entry list.
    parts.append(f"<h2>Ledger entries: {len(entries)}</h2>")
    if not entries:
        parts.append("<p>No entries recorded yet.</p>")
    else:
        fields = [f for f in ENTRY_FIELDS
                  if include_notes or f != "notes"]
        header = "".join(f"<th>{_esc(field)}</th>" for field in fields)
        # Fixed layout with per-field shares keeps short columns
        # (kind, model, human_edited) at header width or wider and
        # stops long notes/URLs from pushing columns off-screen.
        widths = {"path": 15, "kind": 7, "origin": 8, "tool": 9,
                  "model": 6, "license": 11, "credit": 10,
                  "source_url": 11, "license_checked_on": 10,
                  "attribution_required": 10,
                  "human_edited": 10, "notes": 13}
        total_width = sum(widths[f] for f in fields)
        cols = "".join(
            f'<col style="width:{widths[f] * 100 / total_width:.1f}%">'
            for f in fields)
        parts.append('<div class="table-wrap"><table class="entries">'
                     f"<colgroup>{cols}</colgroup>"
                     f"<thead><tr>{header}</tr></thead><tbody>")
        for e in entries:
            cells = []
            for field in fields:
                if field == "source_url":
                    cells.append(f"<td>{_source_cell(e.get(field))}</td>")
                elif field == "human_edited":
                    cells.append(
                        f"<td>{'yes' if e.get(field) else 'no'}</td>")
                elif field == "attribution_required":
                    value = e.get(field)
                    cells.append(
                        "<td>" + ("yes" if value is True else
                                  "no" if value is False else
                                  "unknown") + "</td>")
                elif field == "path":
                    cells.append(f"<td><code>{_esc(e.get(field))}</code></td>")
                else:
                    cells.append(f"<td>{_esc(e.get(field))}</td>")
            parts.append("<tr>" + "".join(cells) + "</tr>")
        parts.append("</tbody></table></div>")
    parts += ["</body>", "</html>", ""]
    return "\n".join(parts)


JSON_REPORT_NAME = "ASSET_LEDGER_REPORT.json"

# Version of the JSON report shape (not the tool version). Bump when
# fields are removed or change meaning; adding fields keeps it.
JSON_REPORT_SCHEMA_VERSION = 1


def build_json_report(project: Path, ledger: dict, result: dict,
                      stats: dict = None, generated_on=None,
                      include_notes=True, answers: dict = None,
                      itch_code=None) -> dict:
    """Machine-readable report: audit, statistics, AI summary, entries.

    One dict with a stable shape for scripts and CI dashboards.
    ``stats`` may be passed in to avoid re-walking the project; when
    omitted it is computed here. ``answers`` is the confirmed Steam
    disclosure answers dict from ``_resolve_disclosure_answers`` (or
    None when unconfirmed); it is carried in ``ai_disclosure`` as
    ``live_generated`` / ``store_ai`` / ``guardrails`` /
    ``store_ai_details`` (null when unconfirmed) so a checker such as
    steam-release-doctor can read the confirmed answers from JSON.
    Adding these fields keeps ``schema_version`` at 1 (see the note
    on ``JSON_REPORT_SCHEMA_VERSION``); when both answers are
    confirmed, ``confirm_before_submitting`` is empty.
    ``itch_code`` is the confirmed itch.io Code answer (True,
    False, or None); the derived itch.io answers are carried in
    ``itch_disclosure`` the same additive way. In
    ``itch_disclosure.categories`` a value is ``true`` when a
    recorded AI entry (or a yes code answer) falls in that area,
    ``false`` only when the area is decided empty, and ``null``
    when it is not decided yet: unanswered Code, or an asset area
    with no mapped entry while ``unmapped_paths`` is non-empty
    (a manually classified item may still belong there).
    """
    if generated_on is None:
        generated_on = date.today()
    if stats is None:
        stats = compute_stats(project, ledger)
    entries = sorted(ledger["entries"], key=lambda e: e["path"])
    total = problem_count(result)
    groups = []
    for (kind, tool), items in _group_ai_entries(entries).items():
        groups.append({
            "kind": kind,
            "tool": tool,
            "models": sorted({str(e.get("model", "")).strip()
                              for e in items
                              if str(e.get("model", "")).strip()}),
            "items": len(items),
            "file_count": (
                _group_file_count(items,
                                  result.get("entry_file_counts"))
                if result.get("entry_file_counts") else len(items)),
            "kind_breakdown": (
                _group_kind_breakdown(
                    items, result.get("entry_kind_breakdowns"))
                if kind == "mixed" else {}),
            "ai_generated": sum(1 for e in items
                                if e.get("origin") == "ai-generated"),
            "ai_assisted": sum(1 for e in items
                               if e.get("origin") == "ai-assisted"),
            "human_edited": sum(1 for e in items
                                if e.get("human_edited")),
            "paths": sorted(e["path"] for e in items),
        })
    itch = _itch_summary(
        entries, result.get("entry_kind_breakdowns"), itch_code)
    return {
        "schema_version": JSON_REPORT_SCHEMA_VERSION,
        "tool": {"name": "godot-asset-ledger", "version": VERSION},
        "generated_on": generated_on.isoformat(),
        "project": str(ledger.get("project") or project.name or project),
        "disclaimer": (
            "Not legal advice. This report was generated from the "
            f"records in {LEDGER_NAME}; it reports what those records "
            "say and does not verify that any recorded license is "
            "genuine. Steam's rules change: always check the current "
            "Steamworks Content Survey documentation before submitting."
        ),
        "audit": {
            "passed": total == 0,
            "problem_count": total,
            "assets_found": result["assets_found"],
            "entries": result["entries"],
            "unrecorded_files": list(result["unrecorded_files"]),
            "missing_license": list(result["missing_license"]),
            "license_warnings": [dict(w)
                                 for w in result["license_warnings"]],
            "missing_ai_info": list(result["missing_ai_info"]),
            "attribution_missing_credit": list(
                result.get("attribution_missing_credit", [])),
            "dangling_entries": list(result["dangling_entries"]),
            "duplicate_entries": list(result["duplicate_entries"]),
        },
        "statistics": stats,
        "ai_disclosure": {
            "has_ai_content": bool(groups),
            "total_ai_entries": sum(g["items"] for g in groups),
            "groups": groups,
            "live_generated": (answers["live_generated"]
                               if answers else None),
            "store_ai": answers["store_ai"] if answers else None,
            "guardrails": answers["guardrails"] if answers else None,
            "store_ai_details": (answers["store_ai_details"]
                                 if answers else None),
            "evidence": _evidence_summary(entries),
            "steam_content_survey_url": STEAM_CONTENT_SURVEY_URL,
            "confirm_before_submitting": ([] if answers else [
                "whether AI tools were used for store-page or "
                "marketing materials",
                "whether the game generates content with AI while it "
                "runs (live-generated) and, if so, what guardrails "
                "prevent illegal content",
            ]),
        },
        "itch_disclosure": {
            "uses_ai": itch["uses_ai"],
            "categories": {
                "graphics": itch["categories"]["Graphics"],
                "sound": itch["categories"]["Sound"],
                "text_and_dialog":
                    itch["categories"]["Text & Dialog"],
                "code": itch["categories"]["Code"],
            },
            "ai_entries": len(itch["ai_entries"]),
            "unmapped_paths": sorted(
                e["path"] for e in itch["unmapped"]),
            "evidence": _evidence_summary(entries),
            "official_source_url": ITCH_DISCLOSURE_URL,
        },
        "entries": [
            {field: (bool(e.get(field)) if field == "human_edited"
                     else e.get(field) if field
                     == "attribution_required"
                     else e.get(field, ""))
             for field in ENTRY_FIELDS
             if include_notes or field != "notes"}
            for e in entries
        ],
    }


_REPORT_HEADINGS = {
    "STEAM_AI_DISCLOSURE.md": "# Steam AI Disclosure — draft",
    ITCH_DISCLOSURE_NAME: "# itch.io AI Disclosure — draft",
    "CREDITS.md": "# Credits and licenses",
    "AUDIT.md": "# Asset ledger audit",
    FINAL_DISCLOSURE_NAME: "# Steam AI Disclosure",
}


def render_json_report(project: Path, ledger: dict, result: dict,
                       stats: dict = None, generated_on=None,
                       include_notes=True, answers: dict = None,
                       itch_code=None) -> str:
    return json.dumps(
        build_json_report(project, ledger, result, stats=stats,
                          generated_on=generated_on,
                          include_notes=include_notes, answers=answers,
                          itch_code=itch_code),
        ensure_ascii=False, indent=2) + "\n"


def cmd_report(args) -> int:
    project = resolve_project(args.project)
    config = load_config(project)
    fmt = getattr(args, "format", None) or config["report_format"] \
        or "md"
    answers = _resolve_disclosure_answers(args, config)
    itch_code = _resolve_itch_code(args, config)
    excludes = _configured_excludes(config, args.exclude)
    ledger = load_ledger(ledger_path(project, args.ledger))
    result = audit(project, ledger, excludes)
    include_notes = not getattr(args, "no_notes", False)
    if include_notes:
        marked = _notes_marker_entries(ledger["entries"])
        if marked:
            print(f"warning: {len(marked)} ledger "
                  f"{'entry' if len(marked) == 1 else 'entries'} "
                  f"have notes with TODO/확인 필요 markers that will "
                  f"appear in the report ({', '.join(marked)}); "
                  f"use --no-notes to omit notes",
                  file=sys.stderr)
    out_dir = Path(args.out).resolve() if args.out else project
    if fmt == "html":
        outputs = {
            HTML_REPORT_NAME: render_html_report(
                project, ledger, result, include_notes=include_notes,
                itch_code=itch_code),
        }
    elif fmt == "json":
        outputs = {
            JSON_REPORT_NAME: render_json_report(
                project, ledger, result,
                stats=compute_stats(project, ledger, excludes,
                                    audit_result=result),
                include_notes=include_notes, answers=answers,
                itch_code=itch_code),
        }
    else:
        outputs = {
            "STEAM_AI_DISCLOSURE.md": render_steam_disclosure(
                ledger,
                entry_file_counts=result.get("entry_file_counts"),
                entry_kind_breakdowns=result.get(
                    "entry_kind_breakdowns"),
                include_notes=include_notes),
            ITCH_DISCLOSURE_NAME: render_itch_disclosure(
                ledger,
                entry_kind_breakdowns=result.get(
                    "entry_kind_breakdowns"),
                include_notes=include_notes,
                itch_code=itch_code),
            "CREDITS.md": render_credits(ledger),
            "AUDIT.md": render_audit(project, ledger, result),
        }
    if answers is not None:
        outputs[FINAL_DISCLOSURE_NAME] = render_final_ai_disclosure(
            ledger, answers,
            entry_file_counts=result.get("entry_file_counts"),
            entry_kind_breakdowns=result.get(
                "entry_kind_breakdowns"))
    # Refuse before writing anything if any output is a symlink, so a
    # planted link cannot redirect one report outside the project
    # while the others are written normally.
    for name in outputs:
        if (out_dir / name).is_symlink():
            raise LedgerError(
                f"refusing to write through a symlink: {out_dir / name} "
                f"(remove the link or choose a different output path)"
            )
    # Same for a file the user wrote, e.g. a hand-made CREDITS.md.
    for name in outputs:
        refuse_foreign_file(
            out_dir / name,
            lambda text, name=name: _is_own_report(name, text),
            getattr(args, "force", False))
    # Encode every output before writing any, so one unencodable
    # report cannot leave a half-written set behind.
    for name, text in outputs.items():
        _encode_text(out_dir / name, text)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, text in outputs.items():
            write_text_no_symlink(out_dir / name, text)
            print(f"wrote {out_dir / name}")
    except OSError as exc:
        raise LedgerError(
            f"cannot write report files to {out_dir} ({exc}); "
            f"check that the directory is writable"
        )
    total = problem_count(result)
    see = {"html": HTML_REPORT_NAME,
           "json": JSON_REPORT_NAME}.get(fmt, "AUDIT.md")
    print(f"audit: {'PASS' if total == 0 else f'FAIL, {total} problem(s)'} "
          f"(see {see})")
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
                    "the ledger and generate Steam and itch.io "
                    "AI-disclosure drafts, credits, and an audit "
                    "report. Defaults for exclude "
                    "patterns, scan strict-license, and report format can "
                    f"be set in <project>/{CONFIG_NAME}; command-line "
                    "options take precedence.",
    )
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command", metavar="command")

    def common(p):
        p.add_argument("project", nargs="?", default=".",
                       help="project directory (default: current directory)")
        p.add_argument("--ledger", default=None,
                       help=f"ledger file (default: <project>/{LEDGER_NAME})")

    def force_option(p):
        p.add_argument("--force", action="store_true",
                       help="replace an existing output file even if it "
                            "was not written by this command")

    p_init = sub.add_parser("init", help="create an empty asset-ledger.json")
    common(p_init)
    p_init.add_argument("--project-name", default=None,
                        help="project name stored in the ledger")
    p_init.add_argument("--force", action="store_true",
                        help="overwrite an existing ledger (no backup "
                             "is made)")
    p_init.add_argument("--scan", action="store_true",
                        help="pre-fill the ledger from the project's "
                             "asset files, grouped by folder as glob "
                             "entries (origin third-party, license "
                             "blank, TODO notes to review)")
    p_init.add_argument("--exclude", action="append", default=[],
                        metavar="PATTERN",
                        help="with --scan, exclude a directory name or "
                             "glob (repeatable; added to the config "
                             "file's exclude patterns)")
    p_init.set_defaults(func=cmd_init)

    p_add = sub.add_parser(
        "add", help="add a file, a folder (bulk), a glob pattern, "
                    "rows from a CSV file (--from-csv), or rows from an "
                    "ATTRIBUTION.md table (--from-attribution)")
    p_add.add_argument("targets", nargs="*",
                       help="file, folder, or glob (e.g. 'assets/textures/**')")
    p_add.add_argument("--from-csv", default=None, metavar="FILE",
                       help="import entries from a CSV file (as written by "
                            "export-csv); blank cells fall back to the "
                            "other add options, duplicates are skipped")
    p_add.add_argument("--from-attribution", default=None, metavar="FILE",
                       help="import entries from a Markdown attribution "
                            "table (File|Source|Author|License and common "
                            "variants); duplicates are skipped, rows that "
                            "cannot be parsed are reported by line number "
                            "and the exit code is 1")
    p_add.add_argument("--project", default=".",
                       help="project directory (default: current directory)")
    p_add.add_argument("--ledger", default=None,
                       help=f"ledger file (default: <project>/{LEDGER_NAME})")
    p_add.add_argument("--kind", choices=KINDS, default=None,
                       help="asset kind (default: detected from extension)")
    p_add.add_argument("--origin", choices=ORIGINS, default=None,
                       help="where the asset came from (default: self-made; "
                            "for --from-attribution, third-party unless a "
                            "row says AI made it)")
    p_add.add_argument("--tool", default="", help="generation tool, if AI")
    p_add.add_argument("--model", default="", help="generation model, if AI")
    p_add.add_argument("--license", default="", help="license name")
    p_add.add_argument("--credit", default="", help="credit line")
    p_add.add_argument("--source-url", default="", help="where it came from")
    p_add.add_argument("--license-checked-on", default="",
                       metavar="YYYY-MM-DD",
                       help="date the license/source was checked "
                            "(evidence for the disclosure)")
    p_add.add_argument("--attribution-required",
                       choices=("yes", "no", "unknown"),
                       default="unknown",
                       help="whether attribution must be displayed "
                            "for this asset (default: unknown, not "
                            "decided)")
    p_add.add_argument("--human-edited", action="store_true",
                       help="a human edited the asset after generation")
    p_add.add_argument("--notes", default="", help="free-form notes")
    p_add.add_argument("--as-glob", action="store_true",
                       help="record a folder as one 'folder/**' glob entry "
                            "instead of one entry per file")
    p_add.set_defaults(func=cmd_add)

    p_export = sub.add_parser(
        "export-csv", help="export the ledger to CSV for spreadsheet "
                           "editing (re-import with add --from-csv)")
    common(p_export)
    p_export.add_argument("--out", default=None, metavar="FILE",
                          help="output CSV file (default: "
                               "<project>/asset-ledger.csv; '-' for stdout)")
    force_option(p_export)
    p_export.set_defaults(func=cmd_export_csv)

    p_scan = sub.add_parser(
        "scan", help="audit the project against the ledger (exit 1 on "
                     "problems)")
    common(p_scan)
    p_scan.add_argument("--exclude", action="append", default=[],
                        metavar="PATTERN",
                        help="extra directory name or glob to exclude "
                             "(repeatable; added to the config file's "
                             "exclude patterns; .godot/.git are always "
                             "excluded)")
    p_scan.add_argument("--json", action="store_true",
                        help="print the audit result as JSON "
                             "(same as --format json)")
    p_scan.add_argument("--strict-license",
                        action=argparse.BooleanOptionalAction,
                        default=None,
                        help="count license spelling warnings (near-miss "
                             "SPDX identifiers such as 'MIT License' or "
                             "'CC BY') as problems; without this flag "
                             "they are warnings only and the exit code "
                             "stays 0. Free-form license wording is "
                             "never warned about. The config file's "
                             "strict_license sets the default; "
                             "--no-strict-license overrides it")
    p_scan.add_argument("--format", choices=("text", "json", "github"),
                        default="text",
                        help="text (default): human-readable summary; "
                             "json: audit result as JSON; github: "
                             "GitHub Actions ::error annotations, one "
                             "per problem, for CI")
    p_scan.add_argument("--write-baseline", default=None, metavar="FILE",
                        help="record the current problems as known in "
                             "FILE (JSON) and exit 0; later scans with "
                             "--baseline fail only on new problems")
    p_scan.add_argument("--baseline", default=None, metavar="FILE",
                        help="compare against a baseline written by "
                             "--write-baseline: known problems are "
                             "reported but do not fail the scan, new "
                             "problems fail (exit 1), and problems "
                             "that disappeared are reported as "
                             "resolved")
    p_scan.add_argument("--show-path",
                        action=argparse.BooleanOptionalAction,
                        default=None,
                        help="print the full project path in the "
                             "header instead of just the folder "
                             "name (the config file's show_path "
                             "sets the default; --no-show-path "
                             "overrides it)")
    force_option(p_scan)
    p_scan.set_defaults(func=cmd_scan)

    p_report = sub.add_parser(
        "report", help="generate STEAM_AI_DISCLOSURE.md, "
                       "ITCH_AI_DISCLOSURE.md, CREDITS.md, AUDIT.md "
                       "(files are written even when the audit "
                       "fails; exit 1 if problems are found)")
    common(p_report)
    p_report.add_argument("--out", default=None,
                          help="output directory (default: project directory)")
    p_report.add_argument("--exclude", action="append", default=[],
                          metavar="PATTERN",
                          help="extra directory name or glob to exclude "
                               "(repeatable; added to the config "
                               "file's exclude patterns)")
    p_report.add_argument("--format", choices=REPORT_FORMATS,
                          default=None,
                          help="md (default, or the config file's "
                               "report_format): STEAM_AI_DISCLOSURE.md, "
                               "ITCH_AI_DISCLOSURE.md, CREDITS.md, "
                               "AUDIT.md; html: one "
                               "self-contained ASSET_LEDGER_REPORT.html "
                               "with the audit, entry list, and AI "
                               "disclosure summary; json: one "
                               "ASSET_LEDGER_REPORT.json with the audit, "
                               "statistics, AI disclosure summary, and "
                               "entries for scripts and CI")
    p_report.add_argument("--no-notes", action="store_true",
                          help="omit ledger notes from the report "
                               "(internal working notes stay out of "
                               "shared reports); without it, notes "
                               "containing TODO/확인 필요 markers "
                               "print a warning to stderr")
    p_report.add_argument(
        "--live-generated", choices=("yes", "no"), default=None,
        help="confirmed answer: does the game generate content "
             "with AI while it runs? With --store-ai also answered "
             "(here or via the live_generated/store_ai config "
             f"keys), report also writes {FINAL_DISCLOSURE_NAME}, "
             "the confirmed disclosure with no checklist "
             "placeholders; without both answers only the "
             "worksheet draft is written")
    p_report.add_argument(
        "--store-ai", choices=("yes", "no"), default=None,
        help="confirmed answer: were AI tools used for the store "
             "capsule, screenshots, trailer, or store description "
             "text? See --live-generated")
    p_report.add_argument(
        "--guardrails", default=None, metavar="TEXT",
        help="required with --live-generated yes: how illegal "
             "live-generated content is prevented (or the "
             "guardrails config key)")
    p_report.add_argument(
        "--itch-code", choices=("yes", "no"), default=None,
        help="confirmed answer for the itch.io disclosure: did "
             "AI tools help write the code? Code is not recorded "
             "in the ledger, so ITCH_AI_DISCLOSURE.md (and the "
             "JSON report's itch_disclosure) cannot derive it; "
             "without this answer (or the itch_code config key) "
             "the Code area stays a confirm item. Independent "
             "of the Steam --live-generated/--store-ai answers")
    p_report.add_argument(
        "--store-ai-details", default=None, metavar="TEXT",
        help="required with --store-ai yes: what store/marketing "
             "material was made with which tool (or the "
             "store_ai_details config key)")
    force_option(p_report)
    p_report.set_defaults(func=cmd_report)

    p_merge = sub.add_parser(
        "merge", help="merge another ledger file's entries into this "
                      "project's ledger (identical entries skipped; "
                      "same path with different fields is a conflict: "
                      "reported, existing entry kept, exit 1)")
    p_merge.add_argument("other", metavar="OTHER_LEDGER",
                         help="ledger JSON file to merge from")
    p_merge.add_argument("--project", default=".",
                         help="project directory (default: current "
                              "directory)")
    p_merge.add_argument("--ledger", default=None,
                         help=f"ledger file (default: "
                              f"<project>/{LEDGER_NAME})")
    p_merge.add_argument("--dry-run", action="store_true",
                         help="report what would be added/conflict "
                              "without writing the ledger")
    p_merge.add_argument("--json", action="store_true",
                         help="print the merge result as JSON")
    p_merge.set_defaults(func=cmd_merge)

    p_diff = sub.add_parser(
        "diff", help="compare this project's ledger with another "
                     "ledger file (added = only in the other, removed "
                     "= only in this one, changed = different fields; "
                     "exit 0 identical, 1 differ, 2 error; writes "
                     "nothing)")
    p_diff.add_argument("other", metavar="OTHER_LEDGER",
                        help="ledger JSON file to compare against")
    p_diff.add_argument("--project", default=".",
                        help="project directory (default: current "
                             "directory)")
    p_diff.add_argument("--ledger", default=None,
                        help=f"ledger file (default: "
                             f"<project>/{LEDGER_NAME})")
    p_diff.add_argument("--json", action="store_true",
                        help="print the diff as JSON")
    p_diff.set_defaults(func=cmd_diff)

    p_remove = sub.add_parser(
        "remove", help="remove ledger entries by path (paths not in "
                       "the ledger are warned about and the exit code "
                       "is 1; recorded ones are still removed)")
    p_remove.add_argument("paths", nargs="+", metavar="PATH",
                          help="recorded entry path or glob to remove "
                               "(exact match, else case-insensitive)")
    p_remove.add_argument("--project", default=".",
                          help="project directory (default: current "
                               "directory)")
    p_remove.add_argument("--ledger", default=None,
                          help=f"ledger file (default: "
                               f"<project>/{LEDGER_NAME})")
    p_remove.add_argument("--dry-run", action="store_true",
                          help="report what would be removed without "
                               "writing the ledger")
    p_remove.set_defaults(func=cmd_remove)

    p_update = sub.add_parser(
        "update", help="update fields of the entry recorded at a path "
                       "(only given options change; an empty string "
                       "clears a text field; exit 1 if the path is "
                       "not in the ledger)")
    p_update.add_argument("path", metavar="PATH",
                          help="recorded entry path or glob to update "
                               "(exact match, else case-insensitive)")
    p_update.add_argument("--project", default=".",
                          help="project directory (default: current "
                               "directory)")
    p_update.add_argument("--ledger", default=None,
                          help=f"ledger file (default: "
                               f"<project>/{LEDGER_NAME})")
    p_update.add_argument("--new-path", default=None, metavar="PATH",
                          help="rename the entry to this path")
    p_update.add_argument("--kind", choices=KINDS, default=None,
                          help="asset kind")
    p_update.add_argument("--origin", choices=ORIGINS, default=None,
                          help="where the asset came from")
    p_update.add_argument("--tool", default=None,
                          help="generation tool, if AI ('' clears)")
    p_update.add_argument("--model", default=None,
                          help="generation model, if AI ('' clears)")
    p_update.add_argument("--license", default=None,
                          help="license name ('' clears)")
    p_update.add_argument("--credit", default=None,
                          help="credit line ('' clears)")
    p_update.add_argument("--source-url", default=None,
                          help="where it came from ('' clears)")
    p_update.add_argument("--license-checked-on", default=None,
                          metavar="YYYY-MM-DD",
                          help="date the license/source was checked "
                               "('' clears)")
    p_update.add_argument("--attribution-required",
                          choices=("yes", "no", "unknown"),
                          default=None,
                          help="whether attribution must be "
                               "displayed (unknown = not decided)")
    p_update.add_argument("--human-edited",
                          action=argparse.BooleanOptionalAction,
                          default=None,
                          help="a human edited the asset after "
                               "generation (--no-human-edited clears)")
    p_update.add_argument("--notes", default=None,
                          help="free-form notes ('' clears)")
    p_update.add_argument("--dry-run", action="store_true",
                          help="report what would change without "
                               "writing the ledger")
    p_update.set_defaults(func=cmd_update)

    p_stats = sub.add_parser(
        "stats", help="print ledger statistics: entry count, "
                      "origin/kind/tool/license distribution, AI and "
                      "human-edited share, asset-file coverage "
                      "(informational, exit 0; writes nothing)")
    common(p_stats)
    p_stats.add_argument("--exclude", action="append", default=[],
                         metavar="PATTERN",
                         help="extra directory name or glob to exclude "
                              "from the coverage count (repeatable; "
                              "added to the config file's exclude "
                              "patterns; .godot/.git are always "
                              "excluded)")
    p_stats.add_argument("--json", action="store_true",
                         help="print the statistics as JSON (shares "
                              "and coverage as 0..1 ratios)")
    p_stats.add_argument("--show-path",
                        action=argparse.BooleanOptionalAction,
                        default=None,
                        help="print the full project path in the "
                             "header instead of just the folder "
                             "name (the config file's show_path "
                             "sets the default; --no-show-path "
                             "overrides it)")
    p_stats.set_defaults(func=cmd_stats)

    p_list = sub.add_parser(
        "list", help="list ledger entries matching filters as a "
                     "table with a match count (filters combine "
                     "with AND; informational, exit 0; writes "
                     "nothing)")
    common(p_list)
    p_list.add_argument("--origin", choices=ORIGINS, default=None,
                        help="only entries with this origin")
    p_list.add_argument("--kind", choices=KINDS, default=None,
                        help="only entries of this kind")
    p_list.add_argument("--tool", default=None, metavar="TEXT",
                        help="only entries whose tool contains TEXT "
                             "(case-insensitive)")
    p_list.add_argument("--license", default=None, metavar="TEXT",
                        help="only entries whose license contains "
                             "TEXT (case-insensitive, so 'cc-by' "
                             "matches CC-BY-4.0 and CC-BY-SA-4.0)")
    p_list.add_argument("--missing-license", action="store_true",
                        help="only entries with an empty license")
    p_list.add_argument("--ai", action="store_true",
                        help="only AI entries (ai-generated or "
                             "ai-assisted)")
    p_list.add_argument("--missing-credit", action="store_true",
                        help="only entries with an empty credit line")
    p_list.add_argument("--attribution-required",
                        choices=("yes", "no", "unknown"),
                        default=None,
                        help="only entries whose attribution "
                             "obligation is yes, no, or unknown "
                             "(not decided yet)")
    p_list.add_argument("--missing-license-checked-on",
                        action="store_true",
                        help="only entries with no recorded "
                             "license check date")
    p_list.add_argument("--json", action="store_true",
                        help="print {count, total, entries} as JSON")
    p_list.set_defaults(func=cmd_list)

    p_completion = sub.add_parser(
        "completion", help="print a shell completion script for "
                           "bash, zsh, or PowerShell (static script "
                           "generated from the command definitions; "
                           "install instructions are in its header "
                           "comment)")
    p_completion.add_argument("shell",
                              choices=("bash", "zsh", "powershell"),
                              help="shell to generate completion for")
    p_completion.set_defaults(func=cmd_completion)

    return parser


# --------------------------------------------------------------------------
# Shell completion (static scripts generated from the parser definition,
# so commands, options, and choice values never drift out of sync)
# --------------------------------------------------------------------------

def _completion_spec():
    """[(command, help, [(option, help, choices-or-None), ...]), ...]"""
    parser = build_parser()
    spec = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        helps = {a.dest: (a.help or "") for a in action._choices_actions}
        for name, sub_parser in action.choices.items():
            options = []
            for opt in sub_parser._actions:
                if not opt.option_strings:
                    continue
                choices = (tuple(opt.choices)
                           if opt.choices else None)
                takes_value = not isinstance(
                    opt, (argparse._StoreTrueAction,
                          argparse._StoreFalseAction,
                          argparse._HelpAction,
                          argparse.BooleanOptionalAction))
                for flag in opt.option_strings:
                    options.append((flag, opt.help or "", choices,
                                    takes_value))
            spec.append((name, helps.get(name, ""), options))
    return spec


def _bash_completion(spec) -> str:
    commands = " ".join(name for name, _h, _o in spec)
    lines = [
        "# godot-asset-ledger bash completion.",
        "# Install: godot-asset-ledger completion bash > "
        "~/.local/share/bash-completion/completions/godot-asset-ledger",
        "# (or append the output to ~/.bashrc).",
        "_godot_asset_ledger() {",
        "    local cur prev cmd opts",
        "    cur=\"${COMP_WORDS[COMP_CWORD]}\"",
        "    prev=\"${COMP_WORDS[COMP_CWORD-1]}\"",
        "    cmd=\"${COMP_WORDS[1]}\"",
        "    case \"$cmd:$prev\" in",
    ]
    for name, _help, options in spec:
        for flag, _ohelp, choices, _v in options:
            if choices:
                lines.append(
                    f"        {name}:{flag}) COMPREPLY=( $(compgen "
                    f"-W \"{' '.join(choices)}\" -- \"$cur\") ); "
                    "return ;;")
    lines += [
        "    esac",
        "    if [ \"$COMP_CWORD\" -eq 1 ]; then",
        f"        COMPREPLY=( $(compgen -W \"{commands} --help "
        "--version\" -- \"$cur\") )",
        "        return",
        "    fi",
        "    case \"$cmd\" in",
    ]
    for name, _help, options in spec:
        opts = " ".join(flag for flag, _h, _c, _v in options)
        lines.append(f"        {name}) opts=\"{opts}\" ;;")
    lines += [
        "        *) opts=\"--help --version\" ;;",
        "    esac",
        "    if [[ \"$cur\" == -* ]]; then",
        "        COMPREPLY=( $(compgen -W \"$opts\" -- \"$cur\") )",
        "    else",
        "        COMPREPLY=( $(compgen -f -- \"$cur\") )",
        "    fi",
        "}",
        "complete -F _godot_asset_ledger godot-asset-ledger",
        "",
    ]
    return "\n".join(lines)


def _zsh_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace("'", "'\\''")
            .replace("[", "\\[").replace("]", "\\]")
            .replace(":", "\\:"))


def _zsh_completion(spec) -> str:
    lines = [
        "#compdef godot-asset-ledger",
        "# godot-asset-ledger zsh completion.",
        "# Install: godot-asset-ledger completion zsh > "
        "\"${fpath[1]}/_godot-asset-ledger\"  (then restart zsh, or "
        "run: autoload -Uz compinit && compinit)",
        "_godot_asset_ledger() {",
        "  local -a commands",
        "  commands=(",
    ]
    for name, help_text, _options in spec:
        lines.append(f"    '{name}:{_zsh_escape(help_text)}'")
    lines += [
        "  )",
        "  if (( CURRENT == 2 )); then",
        "    _describe 'command' commands",
        "    return",
        "  fi",
        "  case $words[2] in",
    ]
    for name, _help, options in spec:
        lines.append(f"    {name})")
        lines.append("      _arguments \\")
        specs = []
        for flag, ohelp, choices, takes_value in options:
            desc = _zsh_escape(ohelp)
            if choices:
                specs.append(f"'{flag}[{desc}]:value:"
                             f"({' '.join(choices)})'")
            elif takes_value:
                specs.append(f"'{flag}[{desc}]:value:'")
            else:
                specs.append(f"'{flag}[{desc}]'")
        specs.append("'*::file:_files'")
        lines.append(" \\\n        ".join(
            ["        " + s for s in specs]))
        lines.append("      ;;")
    lines += [
        "  esac",
        "}",
        "_godot_asset_ledger \"$@\"",
        "",
    ]
    return "\n".join(lines)




def _powershell_completion(spec) -> str:
    lines = [
        "# godot-asset-ledger PowerShell completion.",
        "# Install: godot-asset-ledger completion powershell | "
        "Out-String | Invoke-Expression",
        "# (add that line to your $PROFILE to keep it).",
        "$script:GodotAssetLedgerOptions = @{",
    ]
    for name, _help, options in spec:
        opts = ", ".join(f"'{flag}'" for flag, _h, _c, _v in options)
        lines.append(f"    '{name}' = @({opts})")
    lines.append("}")
    lines.append("$script:GodotAssetLedgerChoices = @{")
    for name, _help, options in spec:
        for flag, _ohelp, choices, _v in options:
            if choices:
                vals = ", ".join(f"'{c}'" for c in choices)
                lines.append(f"    '{name}|{flag}' = @({vals})")
    commands = ", ".join(f"'{name}'" for name, _h, _o in spec)
    lines += [
        "}",
        "Register-ArgumentCompleter -CommandName godot-asset-ledger "
        "-ScriptBlock {",
        "    param($wordToComplete, $commandAst, $cursorPosition)",
        "    $tokens = @($commandAst.CommandElements | "
        "ForEach-Object { $_.ToString() })",
        "    $previous = if ($tokens.Count -ge 2) "
        "{ $tokens[$tokens.Count - 2] } else { '' }",
        "    $choiceKey = \"$($tokens[1])|$previous\"",
        "    if ($tokens.Count -ge 2 -and "
        "$script:GodotAssetLedgerChoices.ContainsKey($choiceKey)) {",
        "        $script:GodotAssetLedgerChoices[$choiceKey] | "
        "Where-Object { $_ -like \"$wordToComplete*\" } | "
        "ForEach-Object {",
        "            [System.Management.Automation.CompletionResult]::"
        "new($_, $_, 'ParameterValue', $_) }",
        "        return",
        "    }",
        f"    $commands = @({commands}, '--help', '--version')",
        "    if ($tokens.Count -le 2) {",
        "        $commands | Where-Object { $_ -like "
        "\"$wordToComplete*\" } | ForEach-Object {",
        "            [System.Management.Automation.CompletionResult]::"
        "new($_, $_, 'ParameterValue', $_) }",
        "        return",
        "    }",
        "    $options = $script:GodotAssetLedgerOptions[$tokens[1]]",
        "    if ($options) {",
        "        $options | Where-Object { $_ -like "
        "\"$wordToComplete*\" } | ForEach-Object {",
        "            [System.Management.Automation.CompletionResult]::"
        "new($_, $_, 'ParameterName', $_) }",
        "    }",
        "}",
        "",
    ]
    return "\n".join(lines)


def cmd_completion(args) -> int:
    spec = _completion_spec()
    generators = {"bash": _bash_completion,
                  "zsh": _zsh_completion,
                  "powershell": _powershell_completion}
    sys.stdout.write(generators[args.shell](spec))
    return 0


def _force_utf8_output() -> None:
    """Make stdout/stderr UTF-8 so printing paths never crashes.

    A Windows console in a legacy code page (e.g. cp949) cannot encode
    emoji or other characters outside it; printing such a path raised
    UnicodeEncodeError and aborted the command. ``errors="replace"``
    keeps output going even if reconfiguration is only partial.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv=None) -> int:
    _force_utf8_output()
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
