"""Reader and writer for Commodore Amiga iGame v2.x gameslist.csv files.

Format verified against MrZammler/iGame src/fsfuncs.c (slavesListLoadFromCSV and
slavesListSaveToCSV):
  instance;"title";"genre";"path";favourite;times_played;last_played;hidden;deleted;"user_title";year;players;"chipset";\n

Important Amiga / iGame invariants enforced here:
  - Line endings are always Unix/Amiga LF ('\\n'), never CRLF.
  - Output encoding is ISO-8859-1 (AmigaOS native character set).
  - iGame parses CSV rows with C strtok(line, ";"), which collapses consecutive
    delimiters (';;') and does not treat quotes as escapes for ';'. Therefore:
      * Text fields are sanitized to remove ';', '"', '\\r', and '\\n'.
      * Empty text fields are always written as '""'.
      * Numeric fields are always written as decimal integers (default '0').
  - Title case conversion affects ONLY the title, never the genre (fixing a bug
    present in IG_Tool 0.9a where lower/upper casing also mutated genres).
  - Writes go to a temporary file in the destination directory and atomically
    replace the target file so an interrupted write never corrupts gameslist.csv.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Iterable, Sequence

from .models import CaseMode, GameEntry, extract_amiga_folder, split_amiga_path

AMIGA_ENCODING = "iso-8859-1"


class CSVFormatError(ValueError):
    """Raised when an input file does not match the iGame CSV format."""


def decode_amiga_bytes(raw: bytes) -> str:
    """Decode bytes from an Amiga or host-edited text file.

    Strips a UTF-8 BOM if present, tries strict UTF-8 first, and falls back to
    ISO-8859-1 (AmigaOS standard encoding) for files containing Latin-1 characters
    such as 'ß', '³', or accented letters.
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(AMIGA_ENCODING)


def strip_outer_quotes(field: str) -> str:
    """Remove a single pair of surrounding double quotes, matching iGame parse_field()."""
    if len(field) >= 2 and field[0] == '"' and field[-1] == '"':
        return field[1:-1]
    if field.startswith('"'):
        return field[1:]
    return field


def sanitize_csv_text(value: str) -> str:
    """Sanitize a text field so iGame's strtok(';') parser cannot break on it."""
    cleaned = value.replace("\r", " ").replace("\n", " ")
    cleaned = cleaned.replace(";", ",").replace('"', "'")
    return cleaned.strip()


def normalize_int_field(value: str, default: str = "0") -> str:
    """Ensure a numeric CSV column is a valid non-empty decimal integer string."""
    stripped = value.strip()
    if not stripped:
        return default
    try:
        return str(int(stripped))
    except ValueError:
        return default


def format_title_case(title: str, case_mode: CaseMode) -> str:
    """Apply the selected CaseMode to a game title."""
    if case_mode is CaseMode.LOWER:
        return title.lower()
    if case_mode is CaseMode.UPPER:
        return title.upper()
    return title


def load_igame_csv(path: Path | str) -> list[GameEntry]:
    """Load an iGame v2.x gameslist.csv file into a sorted list of GameEntry objects.

    Supports both iGame 2.4.x (13 columns) and older iGame 2.0-2.3 CSV files
    (9-10 columns), normalizing missing metadata fields safely.
    """
    file_path = Path(path)
    raw = file_path.read_bytes()
    text = decode_amiga_bytes(raw)
    lines = text.splitlines()

    entries: list[GameEntry] = []
    for line_no, raw_line in enumerate(lines, start=1):
        if not raw_line.strip():
            continue
        if ";" not in raw_line:
            raise CSVFormatError(
                f"Line {line_no} in '{file_path.name}' does not contain ';' delimiters "
                "(not a valid iGame v2.x CSV file)."
            )

        fields = raw_line.split(";")
        if len(fields) < 4:
            raise CSVFormatError(
                f"Line {line_no} in '{file_path.name}' has only {len(fields)} column(s); "
                "expected at least 4 iGame CSV columns."
            )

        def get_field(idx: int, default: str = "") -> str:
            if idx < len(fields):
                return strip_outer_quotes(fields[idx])
            return default

        instance = normalize_int_field(get_field(0, "0"))
        name = get_field(1, "")
        genre = get_field(2, "") or "Unknown"
        full_path = get_field(3, "")
        dir_path, slave = split_amiga_path(full_path)
        folder = extract_amiga_folder(dir_path)

        favourite = normalize_int_field(get_field(4, "0"))
        times_played = normalize_int_field(get_field(5, "0"))
        last_played = normalize_int_field(get_field(6, "0"))
        hidden = normalize_int_field(get_field(7, "0"))
        deleted = normalize_int_field(get_field(8, "0"))
        user_title = get_field(9, "")
        year = normalize_int_field(get_field(10, "0"))
        players = normalize_int_field(get_field(11, "0"))
        chipset = get_field(12, "")

        entries.append(
            GameEntry(
                name=name,
                genre=genre,
                path=dir_path,
                slave=slave,
                folder=folder,
                short_name="",
                instance=instance,
                favourite=favourite,
                times_played=times_played,
                last_played=last_played,
                hidden=hidden,
                deleted=deleted,
                user_title=user_title,
                year=year,
                players=players,
                chipset=chipset,
                info_file="Unknown",
                lha_archive="",
                unknown=False,
            )
        )

    entries.sort(key=lambda e: (e.name.lower(), e.path.lower(), e.slave.lower()))
    return entries


def format_igame_csv_line(
    entry: GameEntry,
    *,
    short_names: bool = False,
    case_mode: CaseMode = CaseMode.ORIGINAL,
    keep_data: bool = True,
    preserve_user_title: bool = False,
) -> str:
    """Serialize a single GameEntry into an iGame 2.4.x CSV line (without trailing LF)."""
    raw_title = entry.short_name if (short_names and entry.short_name) else entry.name
    title = sanitize_csv_text(format_title_case(raw_title, case_mode))
    genre = sanitize_csv_text(entry.genre or "Unknown")
    full_path = sanitize_csv_text(entry.full_path)

    if keep_data:
        fav = normalize_int_field(entry.favourite)
        plays = normalize_int_field(entry.times_played)
        last_played = normalize_int_field(entry.last_played)
        hidden = normalize_int_field(entry.hidden)
        deleted = normalize_int_field(entry.deleted)
        user_title = sanitize_csv_text(entry.user_title) if preserve_user_title else ""
    else:
        fav = plays = last_played = hidden = deleted = "0"
        user_title = ""

    year = normalize_int_field(entry.year)
    players = normalize_int_field(entry.players)
    chipset = sanitize_csv_text(entry.chipset)

    # Instance is reset to 0 on export because titles may have been renamed;
    # iGame uses instance only to disambiguate identical titles across paths.
    return (
        f'0;"{title}";"{genre}";"{full_path}";'
        f'{fav};{plays};{last_played};{hidden};{deleted};"{user_title}";'
        f'{year};{players};"{chipset}";'
    )


def save_igame_csv(
    entries: Sequence[GameEntry] | Iterable[GameEntry],
    path: Path | str,
    *,
    short_names: bool = False,
    case_mode: CaseMode = CaseMode.ORIGINAL,
    keep_data: bool = True,
    preserve_user_title: bool = False,
) -> int:
    """Write entries to an iGame v2.x CSV file using Amiga ISO-8859-1 and LF endings.

    Returns the number of entries written.
    """
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []
    for entry in entries:
        lines.append(
            format_igame_csv_line(
                entry,
                short_names=short_names,
                case_mode=case_mode,
                keep_data=keep_data,
                preserve_user_title=preserve_user_title,
            )
        )

    payload_text = ("\n".join(lines) + "\n") if lines else ""
    payload_bytes = payload_text.encode(AMIGA_ENCODING, errors="replace")

    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(payload_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return len(lines)
