"""Tests for gamelist fixing, duplicate detection, filtering, tagging, and undo cloning."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ig_tool.amiga_csv import AMIGA_ENCODING
from ig_tool.database import load_database, load_extended_database
from ig_tool.models import GameEntry
from ig_tool.processor import (
    apply_quick_tag,
    clone_entries,
    filter_entry_indices,
    find_duplicate_indices,
    fix_list,
)

SAMPLE_DB = (
    "1943.slave;1943;Action / Shooter / Vertical;1943 - The Battle Of Midway;"
    "1943-The Battle Of Midway;1943.info;1943_v1.3.lha\r\n"
    "1000Miglia.Slave;1000Miglia;Racing / Car / Chase View;1000 Miglia - 1927-1933 Volume 1;"
    "1000 Miglia;1000Miglia.info;1000Miglia_v1.2.lha\r\n"
)


def _entry(name: str, path: str, slave: str, folder: str) -> GameEntry:
    return GameEntry(name=name, genre="Unknown", path=path, slave=slave, folder=folder)


class TestProcessor(unittest.TestCase):
    def test_duplicates_detected_at_index_zero_and_one(self) -> None:
        # Regression test for IG_Tool 0.9a bug (ListIndex > 1 skipped rows 0 and 1)
        entries = [
            _entry("1943", "DH1:Games/1943/", "1943.slave", "1943"),
            _entry("1943", "DH1:Games/1943/", "1943_alt.slave", "1943"),
            _entry("Turrican", "DH1:Games/Turrican/", "Turrican.slave", "Turrican"),
        ]
        dupes = find_duplicate_indices(entries)
        self.assertEqual(dupes, {0, 1})

    def test_same_name_different_path_not_duplicate(self) -> None:
        entries = [
            _entry("1943", "DH1:Games/A/1943/", "1943.slave", "1943"),
            _entry("1943", "DH1:Games/B/1943/", "1943.slave", "1943"),
        ]
        self.assertEqual(find_duplicate_indices(entries), set())

    def test_fix_list_matches_unknowns_and_sorts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "IG_Data.dat"
            db_path.write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))
            db = load_database(db_path)

            entries = [
                _entry("MysteryGame", "DH1:M/Mystery/", "Mystery.slave", "Mystery"),
                _entry("1943", "DH1:1943/", "1943.slave", "1943"),
                _entry("1000Miglia", "DH1:R/1000Miglia/", "1000Miglia.Slave", "1000Miglia"),
            ]
            snapshot = clone_entries(entries)
            report = fix_list(entries, db)

            self.assertEqual(report.total, 3)
            self.assertEqual(report.matched, 2)
            self.assertEqual(report.unknown, 1)
            self.assertEqual(report.duplicates, 0)

            # Sorted alphabetically
            self.assertEqual(entries[0].name, "1000 Miglia - 1927-1933 Volume 1")
            self.assertEqual(entries[0].short_name, "1000 Miglia")
            self.assertEqual(entries[0].genre, "Racing / Car / Chase View")
            self.assertFalse(entries[0].unknown)

            self.assertEqual(entries[1].name, "1943 - The Battle Of Midway")
            self.assertEqual(entries[2].name, "MysteryGame")
            self.assertTrue(entries[2].unknown)
            self.assertEqual(entries[2].genre, "Unknown")

            # Undo snapshot unaffected
            self.assertEqual(snapshot[1].name, "1943")

    def test_filter_dupes_unknown_and_search(self) -> None:
        entries = [
            _entry("Alpha", "DH1:A/", "a1.slave", "A"),
            _entry("Alpha", "DH1:A/", "a2.slave", "A"),
            _entry("Beta", "DH1:B/", "b.slave", "B"),
        ]
        entries[2].unknown = True

        self.assertEqual(filter_entry_indices(entries, show_dupes=True), [0, 1])
        self.assertEqual(filter_entry_indices(entries, show_unknown=True), [2])
        self.assertEqual(filter_entry_indices(entries, show_dupes=True, show_unknown=True), [0, 1, 2])
        self.assertEqual(filter_entry_indices(entries, search_text="a2.slave"), [1])

    def test_quick_tag(self) -> None:
        entries = [
            _entry("Turrican", "DH1:T/", "t1.slave", "T"),
            _entry("Turrican", "DH1:T/", "t2.slave", "T"),
        ]
        n = apply_quick_tag(entries, [1], "AGA")
        self.assertEqual(n, 1)
        self.assertEqual(entries[0].name, "Turrican")
        self.assertEqual(entries[1].name, "Turrican (AGA)")
        self.assertEqual(find_duplicate_indices(entries), set())

    def test_fix_list_with_extended_db_overwrites_metadata_and_resolves_new_games(self) -> None:
        sample_ext = [
            {
                "WHD_Folder": "1000Miglia",
                "WHD_Slave": "1000Miglia.Slave",
                "WHD_Title": "1000 Miglia JSON Title",
                "WHD_Short": "1000M",
                "WHD_Genre": "Racing / Car / Chase View",
                "WHD_Year": "1992",
                "WHD_Players": "1",
                "WHD_Chipset": "ECS-OCS",
                "WHD_Default_Icon": "1000Miglia.info",
                "WHD_LHAFile": "1000Miglia_v1.2.lha",
            },
            {
                "WHD_Folder": "Fresh2026",
                "WHD_Slave": "Fresh2026.slave",
                "WHD_Title": "Fresh 2026 Game (AGA)",
                "WHD_Short": "Fresh 2026 AA",
                "WHD_Genre": "Platform / Action",
                "WHD_Year": "2026",
                "WHD_Players": "2",
                "WHD_Chipset": "AGA",
                "WHD_Default_Icon": "Fresh2026.info",
                "WHD_LHAFile": "Fresh2026_v1.0_AGA.lha",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "IG_Data.dat"
            ext_path = Path(td) / "WHDLoad_Database.json"
            db_path.write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))
            ext_path.write_text(json.dumps(sample_ext), encoding="utf-8")

            db = load_database(db_path)
            ext_db = load_extended_database(ext_path)

            e_existing = _entry("1000Miglia", "DH1:R/1000Miglia/", "1000Miglia.Slave", "1000Miglia")
            e_existing.year = "1990"
            e_existing.players = "9"
            e_existing.chipset = "OCS"

            e_new = _entry("Fresh2026", "DH1:F/Fresh2026/", "Fresh2026.slave", "Fresh2026")
            e_unknown = _entry("TotallyUnknown", "DH1:U/Unknown/", "Unknown.slave", "Unknown")

            entries = [e_existing, e_new, e_unknown]
            report = fix_list(entries, db, extended_db=ext_db)

            self.assertEqual(report.total, 3)
            self.assertEqual(report.matched, 2)
            self.assertEqual(report.enriched, 2)
            self.assertEqual(report.unknown, 1)

            # 1000 Miglia keeps IG_Data.dat title/short, but overwrites year/players/chipset
            self.assertEqual(entries[0].name, "1000 Miglia - 1927-1933 Volume 1")
            self.assertEqual(entries[0].short_name, "1000 Miglia")
            self.assertEqual(entries[0].year, "1992")
            self.assertEqual(entries[0].players, "1")
            self.assertEqual(entries[0].chipset, "ECS-OCS")

            # Fresh 2026 absent from IG_Data.dat is resolved from WHDLoad_Database.json
            self.assertEqual(entries[1].name, "Fresh 2026 Game (AGA)")
            self.assertEqual(entries[1].genre, "Platform / Action")
            self.assertEqual(entries[1].year, "2026")
            self.assertEqual(entries[1].players, "2")
            self.assertEqual(entries[1].chipset, "AGA")
            self.assertFalse(entries[1].unknown)

            # Search supports year and chipset too
            self.assertEqual(filter_entry_indices(entries, search_text="ECS-OCS"), [0])
            self.assertEqual(filter_entry_indices(entries, search_text="2026"), [1])


if __name__ == "__main__":
    unittest.main()
