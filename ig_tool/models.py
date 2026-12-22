"""Data models and Amiga path helpers for iGame CSV gamelists and IG_Data databases."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CaseMode(str, Enum):
    """Title output casing modes for iGame CSV export and list preview."""

    ORIGINAL = "original"  # Preserves database/user casing ("Camel Case" in original IG_Tool)
    LOWER = "lower"
    UPPER = "upper"

    @property
    def label(self) -> str:
        return {
            CaseMode.ORIGINAL: "Camel Case",
            CaseMode.LOWER: "lower case",
            CaseMode.UPPER: "UPPER CASE",
        }[self]


def split_amiga_path(full_path: str) -> tuple[str, str]:
    """Split an Amiga full path into (directory_with_separator, filename).

    AmigaOS paths use ':' for volume/assign roots and '/' for subdirectories.
    Invariant: dir_path + filename == full_path.

    Examples:
        'DH1:Games/A/1943/1943.slave' -> ('DH1:Games/A/1943/', '1943.slave')
        'DH1:1943/1943.slave'         -> ('DH1:1943/', '1943.slave')
        'DH1:1943.slave'              -> ('DH1:', '1943.slave')
    """
    sep_idx = max(full_path.rfind("/"), full_path.rfind(":"))
    if sep_idx >= 0:
        return full_path[: sep_idx + 1], full_path[sep_idx + 1 :]
    return "", full_path


def extract_amiga_folder(dir_path: str) -> str:
    """Extract the immediate parent folder name from an Amiga directory path.

    Examples:
        'DH1:Games/A/1943/' -> '1943'
        'DH1:1943/'         -> '1943'
        'DH1:'              -> ''
        'Games/1943/'       -> '1943'
    """
    trimmed = dir_path.rstrip("/")
    if not trimmed or trimmed.endswith(":"):
        return ""
    sep_idx = max(trimmed.rfind("/"), trimmed.rfind(":"))
    if sep_idx >= 0:
        return trimmed[sep_idx + 1 :]
    return trimmed


@dataclass
class GameEntry:
    """A single row from an iGame v2.x gameslist.csv file.

    Field order matches MrZammler/iGame src/fsfuncs.c (slavesListLoadFromCSV / slavesListSaveToCSV):
      1. instance      (int)
      2. title         (quoted string -> name)
      3. genre         (quoted string)
      4. path          (quoted string -> path + slave)
      5. favourite     (int, 0/1)
      6. times_played  (int)
      7. last_played   (int)
      8. hidden        (int, 0/1)
      9. deleted       (int, 0/1)
     10. user_title    (quoted string)
     11. year          (int)
     12. players       (int)
     13. chipset       (quoted string)
    """

    name: str
    genre: str
    path: str
    slave: str
    folder: str
    short_name: str = ""
    instance: str = "0"
    favourite: str = "0"
    times_played: str = "0"
    last_played: str = "0"
    hidden: str = "0"
    deleted: str = "0"
    user_title: str = ""
    year: str = "0"
    players: str = "0"
    chipset: str = ""
    info_file: str = "Unknown"
    lha_archive: str = ""
    unknown: bool = False

    @property
    def full_path(self) -> str:
        """Full Amiga path combining directory path and slave filename."""
        return f"{self.path}{self.slave}"

    @property
    def lookup_key(self) -> str:
        """Database lookup key matching IG_Tool: lowercase '<folder>_<slave>'."""
        return f"{self.folder}_{self.slave}".lower()


@dataclass(frozen=True)
class DbEntry:
    """A single record from IG_Data.dat (7 semicolon-delimited columns, ISO-8859-1)."""

    slave: str
    folder: str
    genre: str
    name: str
    short_name: str
    info_file: str = ""
    lha_archive: str = ""

    @property
    def lookup_key(self) -> str:
        return f"{self.folder}_{self.slave}".lower()


@dataclass(frozen=True)
class ExtendedDbEntry:
    """A single record from MrV2K/WHDLoad-Database (WHDLoad_Database.json, UTF-8)."""

    slave: str
    folder: str
    genre: str
    name: str
    short_name: str
    info_file: str = ""
    lha_archive: str = ""
    year: str = "0"
    players: str = "0"
    chipset: str = ""
    developer: str = ""
    publisher: str = ""
    tv_system: str = ""
    language: str = ""

    @property
    def lookup_key(self) -> str:
        return f"{self.folder}_{self.slave}".lower()


@dataclass(frozen=True)
class FixReport:
    """Summary returned after matching a gamelist against IG_Data.dat (and optional extended DB)."""

    total: int
    matched: int
    unknown: int
    duplicates: int
    enriched: int = 0
