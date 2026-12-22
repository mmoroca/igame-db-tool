"""Command-line interface for iGame Database Tool."""

from __future__ import annotations

import argparse
import fnmatch
import sys
from collections import Counter
from pathlib import Path
from typing import NoReturn

from . import APP_AUTHOR, APP_BANNER, APP_NAME, ORIGINAL_AUTHOR_CREDIT, __version__
from .amiga_csv import CSVFormatError, load_igame_csv, save_igame_csv
from .database import (
    DatabaseError,
    ExtendedDatabase,
    default_cache_dir,
    ensure_database_files,
    load_database,
    load_extended_database,
    load_genres,
    save_genres_amiga,
)
from .models import CaseMode
from .processor import (
    apply_quick_tag,
    display_title,
    filter_entry_indices,
    find_duplicate_indices,
    fix_list,
)


def _add_db_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=f"Directory for cached IG_Data.dat and genres (default: {default_cache_dir()})",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to a local IG_Data.dat file (skips downloading IG_Data.dat)",
    )
    parser.add_argument(
        "--genres",
        type=Path,
        default=None,
        help="Path to a local genres file (skips downloading genres)",
    )
    parser.add_argument(
        "--extended-db",
        type=Path,
        default=None,
        help="Path to a local WHDLoad_Database.json file (skips downloading it)",
    )
    parser.add_argument(
        "--no-extended",
        action="store_true",
        help="Skip WHDLoad_Database.json extended metadata (year, players, chipset)",
    )
    parser.add_argument(
        "--update-db",
        action="store_true",
        help="Force downloading fresh database files from Turran and GitHub",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Never access the network; fail if required local database files are missing",
    )


class _FriendlyArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that prints the app banner and full help on CLI argument errors."""

    def error(self, message: str) -> NoReturn:
        if not (self.description and APP_BANNER in self.description):
            print(f"{APP_BANNER}", file=sys.stderr)
            print(f"{ORIGINAL_AUTHOR_CREDIT}\n", file=sys.stderr)
        print(f"Error: {message}\n", file=sys.stderr)
        self.print_help(sys.stderr)
        self.exit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _FriendlyArgumentParser(
        prog="igame-db-tool.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            f"{APP_BANNER}\n"
            f"{ORIGINAL_AUTHOR_CREDIT}\n\n"
            "Clean titles, assign genres, and enrich Year/Players/Chipset metadata for "
            "Commodore Amiga iGame v2.x CSV gamelists."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_BANNER}\n{ORIGINAL_AUTHOR_CREDIT}",
    )

    sub = parser.add_subparsers(dest="command")

    # gui
    p_gui = sub.add_parser("gui", help="Launch the cross-platform Tkinter graphical interface")
    p_gui.add_argument("csv", nargs="?", type=Path, default=None, help="Optional CSV file to open")
    p_gui.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directory for cached IG_Data.dat, genres, and WHDLoad_Database.json",
    )
    p_gui.add_argument(
        "--no-splash",
        action="store_true",
        help="Skip the startup splash screen",
    )

    # update-db
    p_upd = sub.add_parser(
        "update-db",
        help="Download latest IG_Data.dat, genres, and WHDLoad_Database.json",
    )
    p_upd.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=f"Destination directory (default: {default_cache_dir()})",
    )
    p_upd.add_argument(
        "--basic-only",
        action="store_true",
        help="Download only IG_Data.dat and genres (skip WHDLoad_Database.json)",
    )

    # fix
    p_fix = sub.add_parser(
        "fix", help="Match a gameslist.csv against IG_Data.dat and write the cleaned CSV"
    )
    p_fix.add_argument("input_csv", type=Path, help="Input iGame gameslist.csv file")
    out_group = p_fix.add_mutually_exclusive_group(required=True)
    out_group.add_argument("-o", "--output", type=Path, help="Output CSV file path")
    out_group.add_argument(
        "-i", "--in-place", action="store_true", help="Overwrite the input CSV file atomically"
    )
    p_fix.add_argument(
        "--short-names",
        action="store_true",
        help="Write 26-character short game titles instead of full titles",
    )
    p_fix.add_argument(
        "--case",
        choices=[m.value for m in CaseMode],
        default=CaseMode.ORIGINAL.value,
        help="Output title casing (affects titles only, never genres; default: original)",
    )
    p_fix.add_argument(
        "--reset-data",
        action="store_true",
        help="Reset iGame stats (favourite, times played, last played, hidden, deleted) to 0",
    )
    p_fix.add_argument(
        "--preserve-user-title",
        action="store_true",
        help="Keep existing user_title column instead of clearing it (warning: overrides title in iGame)",
    )
    p_fix.add_argument(
        "--export-genres",
        type=Path,
        default=None,
        help="Also export the genres file in Amiga format (ISO-8859-1, LF) to this path",
    )
    _add_db_args(p_fix)

    # info
    p_info = sub.add_parser("info", help="Show statistics for a gameslist.csv (optionally matched)")
    p_info.add_argument("input_csv", type=Path, help="Input iGame gameslist.csv file")
    p_info.add_argument(
        "--match",
        action="store_true",
        help="Run database matching in memory to report matched/unknown/duplicate counts",
    )
    _add_db_args(p_info)

    # list
    p_list = sub.add_parser("list", help="Inspect entries in a gameslist.csv from the terminal")
    p_list.add_argument("input_csv", type=Path, help="Input iGame gameslist.csv file")
    p_list.add_argument(
        "--match",
        action="store_true",
        help="Match against IG_Data.dat in memory before listing/filtering",
    )
    p_list.add_argument("--dupes", action="store_true", help="Show duplicate (name, path) entries")
    p_list.add_argument("--unknown", action="store_true", help="Show entries not found in database")
    p_list.add_argument("--search", default="", help="Filter by substring in name/genre/slave/path")
    p_list.add_argument("--short-names", action="store_true", help="Display short names")
    p_list.add_argument(
        "--case",
        choices=[m.value for m in CaseMode],
        default=CaseMode.ORIGINAL.value,
        help="Title display casing",
    )
    _add_db_args(p_list)

    # tag
    p_tag = sub.add_parser("tag", help="Append a quick tag ' (TAG)' to entries matching a pattern")
    p_tag.add_argument("input_csv", type=Path, help="Input iGame gameslist.csv file")
    out_tag = p_tag.add_mutually_exclusive_group(required=True)
    out_tag.add_argument("-o", "--output", type=Path, help="Output CSV file path")
    out_tag.add_argument("-i", "--in-place", action="store_true", help="Overwrite input CSV")
    p_tag.add_argument(
        "--pattern",
        required=True,
        help="Case-insensitive glob pattern matched against name, slave, or path (e.g. '*AGA*')",
    )
    p_tag.add_argument("--tag", required=True, help="Tag text to append in parentheses")
    p_tag.add_argument(
        "--reset-data",
        action="store_true",
        help="Reset iGame play statistics to 0 on save",
    )

    return parser


def _format_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def _cli_download_progress(
    filename: str, stage: str, downloaded: int, total: int | None
) -> None:
    """Print live download progress to stderr so CLI users see what is happening."""
    is_tty = sys.stderr.isatty()
    if stage == "start":
        if is_tty:
            print(f"Downloading {filename}...", end="", file=sys.stderr, flush=True)
        else:
            print(f"Downloading {filename}...", file=sys.stderr, flush=True)
    elif stage == "chunk":
        if is_tty:
            if total:
                pct = min(100, int(downloaded * 100 / total))
                msg = (
                    f"\rDownloading {filename}... "
                    f"{_format_size(downloaded)} / {_format_size(total)} ({pct}%)"
                )
            else:
                msg = f"\rDownloading {filename}... {_format_size(downloaded)}"
            print(msg, end="", file=sys.stderr, flush=True)
    elif stage == "done":
        prefix = "\r" if is_tty else ""
        if total:
            detail = f"{_format_size(downloaded)} / {_format_size(total)} (100%) - OK"
        else:
            detail = f"{_format_size(downloaded)} - OK"
        print(f"{prefix}Downloading {filename}... {detail}", file=sys.stderr, flush=True)
    elif stage == "error":
        prefix = "\r" if is_tty else ""
        print(
            f"{prefix}Downloading {filename}... FAILED                    ",
            file=sys.stderr,
            flush=True,
        )


def _load_optional_extended_db(ext_path: Path | None) -> ExtendedDatabase | None:
    if ext_path is None:
        return None
    return load_extended_database(ext_path)


def _cmd_update_db(args: argparse.Namespace) -> int:
    target_dir = args.data_dir if args.data_dir is not None else default_cache_dir()
    print(f"Updating database in {target_dir}...", file=sys.stderr, flush=True)
    files = ensure_database_files(
        data_dir=args.data_dir,
        include_extended=not args.basic_only,
        force_update=True,
        offline=False,
        on_progress=_cli_download_progress,
    )
    db = load_database(files.db_path)
    genres = load_genres(files.genres_path, include_unknown=False)
    print(f"IG_Data.dat:           {files.db_path} ({len(db)} entries)")
    print(f"genres:                {files.genres_path} ({len(genres)} genres)")
    if files.extended_db_path is not None:
        ext_db = load_extended_database(files.extended_db_path)
        print(f"WHDLoad_Database.json: {files.extended_db_path} ({len(ext_db)} entries)")
    if files.warning:
        print(f"Warning: {files.warning}", file=sys.stderr)
    return 0


def _cmd_fix(args: argparse.Namespace) -> int:
    entries = load_igame_csv(args.input_csv)
    files = ensure_database_files(
        data_dir=args.data_dir,
        db_path=args.db,
        genres_path=args.genres,
        extended_db_path=args.extended_db,
        include_extended=not args.no_extended,
        force_update=args.update_db,
        offline=args.offline,
        on_progress=_cli_download_progress,
    )
    if files.warning:
        print(f"Warning: {files.warning}", file=sys.stderr)

    db = load_database(files.db_path)
    ext_db = _load_optional_extended_db(files.extended_db_path)
    report = fix_list(entries, db, extended_db=ext_db)

    out_path = args.input_csv if args.in_place else args.output
    written = save_igame_csv(
        entries,
        out_path,
        short_names=args.short_names,
        case_mode=CaseMode(args.case),
        keep_data=not args.reset_data,
        preserve_user_title=args.preserve_user_title,
    )

    print(
        f"Saved {written} entries to {out_path} "
        f"(matched: {report.matched}, enriched: {report.enriched}, "
        f"unknown: {report.unknown}, duplicates: {report.duplicates})"
    )

    if args.export_genres is not None:
        genres = load_genres(files.genres_path, include_unknown=False)
        g_count = save_genres_amiga(genres, args.export_genres)
        print(f"Exported {g_count} genres to {args.export_genres}")

    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    entries = load_igame_csv(args.input_csv)
    report = None
    if args.match:
        files = ensure_database_files(
            data_dir=args.data_dir,
            db_path=args.db,
            genres_path=args.genres,
            extended_db_path=args.extended_db,
            include_extended=not args.no_extended,
            force_update=args.update_db,
            offline=args.offline,
            on_progress=_cli_download_progress,
        )
        if files.warning:
            print(f"Warning: {files.warning}", file=sys.stderr)
        db = load_database(files.db_path)
        ext_db = _load_optional_extended_db(files.extended_db_path)
        report = fix_list(entries, db, extended_db=ext_db)

    dupes = find_duplicate_indices(entries)
    genres = Counter(e.genre for e in entries)
    with_year = sum(1 for e in entries if e.year and e.year != "0")
    with_chipset = sum(1 for e in entries if e.chipset)

    print(f"File:       {args.input_csv}")
    print(f"Entries:    {len(entries)}")
    if report is not None:
        print(f"Matched:    {report.matched}")
        print(f"Enriched:   {report.enriched}")
        print(f"Unknown:    {report.unknown}")
    print(f"With Year:  {with_year}")
    print(f"Chipsets:   {with_chipset}")
    print(f"Duplicates: {len(dupes)}")
    print(f"Genres:     {len(genres)} unique")
    for genre, count in genres.most_common(10):
        print(f"  {count:5d}  {genre}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    entries = load_igame_csv(args.input_csv)
    if args.match:
        files = ensure_database_files(
            data_dir=args.data_dir,
            db_path=args.db,
            genres_path=args.genres,
            extended_db_path=args.extended_db,
            include_extended=not args.no_extended,
            force_update=args.update_db,
            offline=args.offline,
            on_progress=_cli_download_progress,
        )
        if files.warning:
            print(f"Warning: {files.warning}", file=sys.stderr)
        db = load_database(files.db_path)
        ext_db = _load_optional_extended_db(files.extended_db_path)
        fix_list(entries, db, extended_db=ext_db)

    dupes = find_duplicate_indices(entries)
    indices = filter_entry_indices(
        entries,
        show_dupes=args.dupes,
        show_unknown=args.unknown,
        search_text=args.search,
    )
    case_mode = CaseMode(args.case)

    for idx in indices:
        entry = entries[idx]
        flags = []
        if idx in dupes:
            flags.append("DUPE")
        if entry.unknown:
            flags.append("UNKNOWN")
        flag_str = f"[{'/'.join(flags)}] " if flags else ""
        title = display_title(entry, short_names=args.short_names, case_mode=case_mode)
        meta_parts = []
        if entry.year and entry.year != "0":
            meta_parts.append(entry.year)
        if entry.players and entry.players != "0":
            meta_parts.append(f"{entry.players}P")
        if entry.chipset:
            meta_parts.append(entry.chipset)
        meta_str = f" | {' / '.join(meta_parts)}" if meta_parts else ""
        print(f"{flag_str}{title} | {entry.genre}{meta_str} | {entry.slave} | {entry.path}")

    print(f"\nShowing {len(indices)} of {len(entries)} entries.", file=sys.stderr)
    return 0


def _cmd_tag(args: argparse.Namespace) -> int:
    entries = load_igame_csv(args.input_csv)
    pat = args.pattern.lower()
    matching = [
        idx
        for idx, e in enumerate(entries)
        if fnmatch.fnmatch(e.name.lower(), pat)
        or fnmatch.fnmatch(e.slave.lower(), pat)
        or fnmatch.fnmatch(e.full_path.lower(), pat)
    ]
    modified = apply_quick_tag(entries, matching, args.tag)
    out_path = args.input_csv if args.in_place else args.output
    save_igame_csv(entries, out_path, keep_data=not args.reset_data)
    print(f"Tagged {modified} of {len(entries)} entries with ' ({args.tag.strip()})' -> {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    # Default to GUI when invoked with no subcommand
    if args.command is None:
        from .gui import launch_gui

        return launch_gui()

    try:
        if args.command == "gui":
            from .gui import launch_gui

            return launch_gui(
                initial_csv=args.csv,
                data_dir=args.data_dir,
                splash_ms=0 if args.no_splash else 2000,
            )
        if args.command == "update-db":
            return _cmd_update_db(args)
        if args.command == "fix":
            return _cmd_fix(args)
        if args.command == "info":
            return _cmd_info(args)
        if args.command == "list":
            return _cmd_list(args)
        if args.command == "tag":
            return _cmd_tag(args)
    except (CSVFormatError, DatabaseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
