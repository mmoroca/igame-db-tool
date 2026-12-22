"""Database (IG_Data.dat) and genres file management, caching, and HTTPS updates."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

ProgressCallback = Callable[[str, str, int, int | None], None]

from . import __version__
from .amiga_csv import AMIGA_ENCODING, decode_amiga_bytes, normalize_int_field
from .models import DbEntry, ExtendedDbEntry

IG_DATA_URL = (
    "https://ftp2.grandis.nu/turran/FTP/Non%20Amiga/Tools%20for%20Amiga/IG_Tool/IG_Data.dat"
)
GENRES_URL = (
    "https://ftp2.grandis.nu/turran/FTP/Non%20Amiga/Tools%20for%20Amiga/IG_Tool/genres"
)
EXTENDED_DB_URL = (
    "https://raw.githubusercontent.com/MrV2K/WHDLoad-Database/main/WHDLoad_Database.json"
)
USER_AGENT = f"ig-tool-py/{__version__} (+https://github.com/MrV2K/IG_Tool)"


class DatabaseError(RuntimeError):
    """Raised when IG_Data.dat, genres, or WHDLoad_Database.json cannot be downloaded or parsed."""


@dataclass(frozen=True)
class DatabaseFiles:
    """Resolved paths to local IG_Data.dat, genres, and optional WHDLoad_Database.json files."""

    db_path: Path
    genres_path: Path
    extended_db_path: Path | None = None
    updated_from_network: bool = False
    warning: str = ""


class IGDatabase:
    """In-memory index of IG_Data.dat records."""

    def __init__(self, entries: list[DbEntry]) -> None:
        self.entries: list[DbEntry] = entries
        self.by_folder_slave: dict[str, DbEntry] = {}
        self.by_slave: dict[str, DbEntry] = {}
        for entry in entries:
            # Sequential insertion matches IG_Tool's PureBasic Map behavior
            # where the last matching entry wins for the few duplicate keys.
            self.by_folder_slave[entry.lookup_key] = entry
            self.by_slave[entry.slave.lower()] = entry

    def __len__(self) -> int:
        return len(self.entries)

    def lookup(self, folder: str, slave: str) -> DbEntry | None:
        """Look up a game by (folder, slave), case-insensitively."""
        key = f"{folder}_{slave}".lower()
        return self.by_folder_slave.get(key)

    def lookup_info_by_slave(self, slave: str) -> str | None:
        """Fallback lookup for .info metadata by slave filename only."""
        hit = self.by_slave.get(slave.lower())
        return hit.info_file if (hit and hit.info_file) else None


class ExtendedDatabase:
    """In-memory index of MrV2K/WHDLoad-Database (WHDLoad_Database.json) records."""

    def __init__(self, entries: list[ExtendedDbEntry]) -> None:
        self.entries: list[ExtendedDbEntry] = entries
        self.by_folder_slave: dict[str, ExtendedDbEntry] = {}
        self.by_lha: dict[str, ExtendedDbEntry] = {}
        for entry in entries:
            if entry.folder or entry.slave:
                self.by_folder_slave[entry.lookup_key] = entry
            if entry.lha_archive:
                self.by_lha[entry.lha_archive.lower()] = entry

    def __len__(self) -> int:
        return len(self.entries)

    def lookup(
        self, folder: str, slave: str, lha_archive: str = ""
    ) -> ExtendedDbEntry | None:
        """Look up extended metadata by (folder, slave), with optional .lha fallback."""
        hit = self.by_folder_slave.get(f"{folder}_{slave}".lower())
        if hit is not None:
            return hit
        if lha_archive:
            return self.by_lha.get(lha_archive.lower())
        return None


def default_cache_dir() -> Path:
    """Return a platform-appropriate per-user cache directory for IG_Data.dat and genres."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "ig-tool-py"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ig-tool-py"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        if xdg:
            return Path(xdg) / "ig-tool-py"
    return Path.home() / ".cache" / "ig-tool-py"


def download_file(
    url: str,
    dest: Path,
    timeout: float = 30.0,
    on_progress: ProgressCallback | None = None,
) -> Path:
    """Download a file over HTTP(S) atomically without deleting an existing cached file first."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if on_progress is not None:
        on_progress(dest.name, "start", 0, None)

    chunks: list[bytes] = []
    downloaded = 0
    total: int | None = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_length = resp.headers.get("Content-Length") if resp.headers else None
            if content_length and content_length.isdigit():
                total = int(content_length)
            while True:
                chunk = resp.read(16384)
                if not chunk:
                    break
                chunks.append(chunk)
                downloaded += len(chunk)
                if on_progress is not None:
                    on_progress(dest.name, "chunk", downloaded, total)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if on_progress is not None:
            on_progress(dest.name, "error", downloaded, total)
        raise DatabaseError(f"Failed to download '{url}': {exc}") from exc

    data = b"".join(chunks)
    if not data:
        if on_progress is not None:
            on_progress(dest.name, "error", 0, total)
        raise DatabaseError(f"Downloaded empty file from '{url}'.")

    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    if on_progress is not None:
        on_progress(dest.name, "done", downloaded, total or downloaded)
    return dest


def load_database(path: Path | str) -> IGDatabase:
    """Parse IG_Data.dat (ISO-8859-1, semicolon-delimited, 7 columns) into an IGDatabase."""
    file_path = Path(path)
    if not file_path.is_file():
        raise DatabaseError(f"Database file not found: {file_path}")

    raw = file_path.read_bytes()
    # IG_Data.dat is authored in ISO-8859-1 (e.g. 0xDF 'ß', 0xB3 '³').
    text = raw.decode(AMIGA_ENCODING)

    entries: list[DbEntry] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split(";")
        if len(parts) < 5:
            continue
        entries.append(
            DbEntry(
                slave=parts[0].strip(),
                folder=parts[1].strip(),
                genre=parts[2].strip() or "Unknown",
                name=parts[3].strip(),
                short_name=parts[4].strip(),
                info_file=parts[5].strip() if len(parts) > 5 else "",
                lha_archive=parts[6].strip() if len(parts) > 6 else "",
            )
        )

    if not entries:
        raise DatabaseError(f"Database file '{file_path}' contains no valid records.")

    return IGDatabase(entries)


def load_extended_database(path: Path | str) -> ExtendedDatabase:
    """Parse MrV2K's WHDLoad_Database.json (UTF-8) into an ExtendedDatabase.

    Verified schema keys: WHD_Folder, WHD_Slave, WHD_Title, WHD_Short, WHD_Genre,
    WHD_Year, WHD_Players, WHD_Chipset ('ECS-OCS'/'AGA'), WHD_Default_Icon,
    WHD_LHAFile, WHD_Developer, WHD_Publisher, WHD_TV_System, WHD_Language.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise DatabaseError(f"Extended database file not found: {file_path}")

    try:
        text = decode_amiga_bytes(file_path.read_bytes())
        raw_data = json.loads(text)
    except (ValueError, OSError) as exc:
        raise DatabaseError(
            f"Failed to parse extended database '{file_path}': {exc}"
        ) from exc

    if not isinstance(raw_data, list):
        raise DatabaseError(
            f"Extended database '{file_path}' has unexpected top-level JSON type "
            f"({type(raw_data).__name__}); expected list."
        )

    entries: list[ExtendedDbEntry] = []
    for item in raw_data:
        if not isinstance(item, dict):
            continue
        slave = str(item.get("WHD_Slave") or "").strip()
        folder = str(item.get("WHD_Folder") or "").strip()
        if not slave and not folder:
            continue
        entries.append(
            ExtendedDbEntry(
                slave=slave,
                folder=folder,
                genre=str(item.get("WHD_Genre") or "").strip() or "Unknown",
                name=str(item.get("WHD_Title") or "").strip(),
                short_name=str(item.get("WHD_Short") or "").strip(),
                info_file=str(item.get("WHD_Default_Icon") or "").strip(),
                lha_archive=str(item.get("WHD_LHAFile") or "").strip(),
                year=normalize_int_field(str(item.get("WHD_Year") or ""), default="0"),
                players=normalize_int_field(str(item.get("WHD_Players") or ""), default="0"),
                chipset=str(item.get("WHD_Chipset") or "").strip(),
                developer=str(item.get("WHD_Developer") or "").strip(),
                publisher=str(item.get("WHD_Publisher") or "").strip(),
                tv_system=str(item.get("WHD_TV_System") or "").strip(),
                language=str(item.get("WHD_Language") or "").strip(),
            )
        )

    if not entries:
        raise DatabaseError(f"Extended database '{file_path}' contains no valid records.")

    return ExtendedDatabase(entries)


def load_genres(path: Path | str, *, include_unknown: bool = True) -> list[str]:
    """Load an iGame genres file (one genre per line) into a sorted deduplicated list."""
    file_path = Path(path)
    if not file_path.is_file():
        raise DatabaseError(f"Genres file not found: {file_path}")

    text = decode_amiga_bytes(file_path.read_bytes())
    seen: set[str] = set()
    genres: list[str] = []

    for line in text.splitlines():
        item = line.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            genres.append(item)

    if include_unknown and "unknown" not in seen:
        genres.append("Unknown")

    genres.sort(key=str.lower)
    return genres


def save_genres_amiga(genres: Iterable[str], dest: Path | str) -> int:
    """Export a genres file in Amiga iGame format (ISO-8859-1, LF line endings)."""
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)

    cleaned = [g.replace("\r", "").replace("\n", "").strip() for g in genres if g.strip()]
    payload = ("\n".join(cleaned) + "\n").encode(AMIGA_ENCODING, errors="replace") if cleaned else b""

    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return len(cleaned)


def ensure_database_files(
    *,
    data_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    genres_path: Path | str | None = None,
    extended_db_path: Path | str | None = None,
    include_extended: bool = True,
    force_update: bool = False,
    offline: bool = False,
    timeout: float = 30.0,
    on_progress: ProgressCallback | None = None,
) -> DatabaseFiles:
    """Resolve local IG_Data.dat, genres, and optional WHDLoad_Database.json files.

    Downloads missing or forced-update files from Turran / GitHub. If a network
    update fails while a valid local cache already exists, falls back to the
    cached copy and records a warning in `DatabaseFiles.warning`.
    """
    cache_dir = Path(data_dir) if data_dir is not None else default_cache_dir()
    resolved_db = Path(db_path) if db_path is not None else (cache_dir / "IG_Data.dat")
    resolved_genres = Path(genres_path) if genres_path is not None else (cache_dir / "genres")
    resolved_ext: Path | None = None
    if include_extended or extended_db_path is not None:
        resolved_ext = (
            Path(extended_db_path)
            if extended_db_path is not None
            else (cache_dir / "WHDLoad_Database.json")
        )

    need_db_download = db_path is None and (force_update or not resolved_db.is_file())
    need_genres_download = genres_path is None and (force_update or not resolved_genres.is_file())
    need_ext_download = (
        resolved_ext is not None
        and extended_db_path is None
        and (force_update or not resolved_ext.is_file())
    )

    if offline:
        if not resolved_db.is_file():
            raise DatabaseError(
                f"Offline mode enabled, but database file is missing: {resolved_db}"
            )
        if not resolved_genres.is_file():
            raise DatabaseError(
                f"Offline mode enabled, but genres file is missing: {resolved_genres}"
            )
        if extended_db_path is not None and resolved_ext is not None and not resolved_ext.is_file():
            raise DatabaseError(
                f"Offline mode enabled, but extended database file is missing: {resolved_ext}"
            )
        ext_result = resolved_ext if (resolved_ext is not None and resolved_ext.is_file()) else None
        return DatabaseFiles(
            db_path=resolved_db,
            genres_path=resolved_genres,
            extended_db_path=ext_result,
            updated_from_network=False,
        )

    updated = False
    warnings: list[str] = []

    if need_db_download:
        try:
            download_file(IG_DATA_URL, resolved_db, timeout=timeout, on_progress=on_progress)
            updated = True
        except DatabaseError as exc:
            if resolved_db.is_file():
                warnings.append(f"Could not update IG_Data.dat online; using cached copy ({exc})")
            else:
                raise

    if need_genres_download:
        try:
            download_file(GENRES_URL, resolved_genres, timeout=timeout, on_progress=on_progress)
            updated = True
        except DatabaseError as exc:
            if resolved_genres.is_file():
                warnings.append(f"Could not update genres online; using cached copy ({exc})")
            else:
                raise

    ext_result = resolved_ext
    if need_ext_download and resolved_ext is not None:
        try:
            download_file(
                EXTENDED_DB_URL,
                resolved_ext,
                timeout=max(timeout, 60.0),
                on_progress=on_progress,
            )
            updated = True
        except DatabaseError as exc:
            if resolved_ext.is_file():
                warnings.append(
                    f"Could not update WHDLoad_Database.json online; using cached copy ({exc})"
                )
            else:
                warnings.append(
                    f"Could not download WHDLoad_Database.json; continuing without extended metadata ({exc})"
                )
                ext_result = None
    elif ext_result is not None and not ext_result.is_file():
        raise DatabaseError(f"Extended database file not found: {ext_result}")

    return DatabaseFiles(
        db_path=resolved_db,
        genres_path=resolved_genres,
        extended_db_path=ext_result,
        updated_from_network=updated,
        warning="; ".join(warnings),
    )
