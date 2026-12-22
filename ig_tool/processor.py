"""Core gamelist processing logic: matching, duplicate detection, filtering, tagging."""

from __future__ import annotations

import copy
from collections import Counter
from typing import Iterable, Sequence

from .amiga_csv import format_title_case
from .database import ExtendedDatabase, IGDatabase
from .models import CaseMode, ExtendedDbEntry, FixReport, GameEntry


def clone_entries(entries: Sequence[GameEntry]) -> list[GameEntry]:
    """Deep-copy a gamelist snapshot for undo history."""
    return copy.deepcopy(list(entries))


def sort_entries(entries: list[GameEntry]) -> None:
    """Sort entries in-place case-insensitively by name, then path and slave."""
    entries.sort(key=lambda e: (e.name.lower(), e.path.lower(), e.slave.lower()))


def display_title(
    entry: GameEntry,
    *,
    short_names: bool = False,
    case_mode: CaseMode = CaseMode.ORIGINAL,
) -> str:
    """Return the title as it will be displayed in the UI and exported to CSV."""
    base = entry.short_name if (short_names and entry.short_name) else entry.name
    return format_title_case(base, case_mode)


def find_duplicate_indices(entries: Sequence[GameEntry]) -> set[int]:
    """Return indices of entries sharing the same (name, path), case-insensitively.

    Unlike IG_Tool 0.9a (which skipped index 0/1 and only checked adjacent rows),
    this checks all entries accurately regardless of sort order or list position.
    """
    counts = Counter((e.name.lower(), e.path.lower()) for e in entries)
    return {
        idx
        for idx, entry in enumerate(entries)
        if counts[(entry.name.lower(), entry.path.lower())] > 1
    }


def _apply_extended_metadata(entry: GameEntry, ext: ExtendedDbEntry) -> None:
    """Overwrite year, players, and chipset with valid values from WHDLoad_Database.json."""
    if ext.year and ext.year != "0":
        entry.year = ext.year
    if ext.players and ext.players != "0":
        entry.players = ext.players
    if ext.chipset:
        entry.chipset = ext.chipset


def fix_list(
    entries: list[GameEntry],
    db: IGDatabase,
    extended_db: ExtendedDatabase | None = None,
) -> FixReport:
    """Match entries against IG_Data.dat and optionally enrich with WHDLoad_Database.json.

    Matching precedence:
      1. IG_Data.dat supplies title, 26-char short name, genre, .info, and .lha.
      2. When `extended_db` is provided, WHDLoad_Database.json overwrites year,
         players, and chipset whenever it has valid values (keeping 'ECS-OCS'/'AGA'
         as authored).
      3. Entries absent from IG_Data.dat but present in WHDLoad_Database.json (e.g.
         recent 2025-2026 releases) are resolved from the extended database instead
         of remaining Unknown.
    """
    matched = 0
    unknown = 0
    enriched = 0

    for entry in entries:
        hit = db.lookup(entry.folder, entry.slave)
        if hit is not None:
            entry.name = hit.name
            entry.short_name = hit.short_name
            entry.genre = hit.genre
            entry.info_file = hit.info_file or "Unknown"
            entry.lha_archive = hit.lha_archive
            entry.unknown = False
            matched += 1

            if extended_db is not None:
                ext = extended_db.lookup(entry.folder, entry.slave, entry.lha_archive)
                if ext is not None:
                    _apply_extended_metadata(entry, ext)
                    enriched += 1
        else:
            ext = extended_db.lookup(entry.folder, entry.slave) if extended_db is not None else None
            if ext is not None:
                if ext.name:
                    entry.name = ext.name
                entry.short_name = ext.short_name or entry.name
                entry.genre = ext.genre or "Unknown"
                entry.info_file = ext.info_file or "Unknown"
                entry.lha_archive = ext.lha_archive
                _apply_extended_metadata(entry, ext)
                entry.unknown = False
                matched += 1
                enriched += 1
            else:
                entry.unknown = True
                entry.short_name = entry.name
                entry.genre = "Unknown"
                fallback_info = db.lookup_info_by_slave(entry.slave)
                entry.info_file = fallback_info or "Unknown"
                entry.lha_archive = ""
                unknown += 1

    sort_entries(entries)
    dupes = find_duplicate_indices(entries)
    return FixReport(
        total=len(entries),
        matched=matched,
        unknown=unknown,
        duplicates=len(dupes),
        enriched=enriched,
    )


def filter_entry_indices(
    entries: Sequence[GameEntry],
    *,
    show_dupes: bool = False,
    show_unknown: bool = False,
    search_text: str = "",
) -> list[int]:
    """Return indices of entries matching active filter flags and optional search text.

    When both `show_dupes` and `show_unknown` are enabled, the union of duplicates
    and unknown entries is shown (matching IG_Tool behavior), further narrowed by
    `search_text` if non-empty.
    """
    dupe_indices = find_duplicate_indices(entries) if show_dupes else set()
    needle = search_text.strip().lower()

    result: list[int] = []
    for idx, entry in enumerate(entries):
        if show_dupes or show_unknown:
            keep = (show_dupes and idx in dupe_indices) or (show_unknown and entry.unknown)
            if not keep:
                continue

        if needle:
            haystack = " ".join(
                (
                    entry.name,
                    entry.short_name,
                    entry.genre,
                    entry.year,
                    entry.chipset,
                    entry.slave,
                    entry.path,
                )
            ).lower()
            if needle not in haystack:
                continue

        result.append(idx)

    return result


def apply_quick_tag(
    entries: list[GameEntry],
    indices: Iterable[int],
    tag: str,
    *,
    also_short: bool = False,
) -> int:
    """Append ' (<tag>)' to the name of each selected entry. Returns count modified."""
    clean_tag = tag.strip()
    if not clean_tag:
        return 0

    suffix = f" ({clean_tag})"
    modified = 0
    for idx in indices:
        if 0 <= idx < len(entries):
            entry = entries[idx]
            old_name = entry.name
            entry.name = f"{entry.name}{suffix}"
            if also_short or (entry.short_name and entry.short_name == old_name):
                entry.short_name = f"{entry.short_name or old_name}{suffix}"
            modified += 1

    return modified
