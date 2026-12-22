"""Tests for IG_Data.dat and genres loading, Amiga export, and cache fallback."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from ig_tool.amiga_csv import AMIGA_ENCODING
from ig_tool.database import (
    DatabaseError,
    download_file,
    ensure_database_files,
    load_database,
    load_extended_database,
    load_genres,
    save_genres_amiga,
)

SAMPLE_DB = (
    "1943.slave;1943;Action / Shooter / Vertical;1943 - The Battle Of Midway;"
    "1943-The Battle Of Midway;1943.info;1943_v1.3.lha\r\n"
    "AddamsFamily.Slave;AddamsFamily;Platform / Action;Addams Family (Beta);"
    "Addams Family ß;AddamsFamily.info;AddamsFamily_beta.lha\r\n"
    "AddamsFamily.Slave;AddamsFamily;Platform / Action;Addams Family, The;"
    "Addams Family;AddamsFamily.info;AddamsFamily_v1.2.lha\r\n"
    "Alien3.Slave;Alien3;Action / Shooter / 2D;Alien³;Alien³;Alien3.info;Alien3_v1.0.lha\r\n"
)

SAMPLE_GENRES = "Platform / Action\nAction / Shooter / 2D\nPlatform / Action\n"


class TestDatabase(unittest.TestCase):
    def test_load_database_iso8859_and_last_wins(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "IG_Data.dat"
            db_path.write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))

            db = load_database(db_path)
            self.assertEqual(len(db), 4)

            hit_1943 = db.lookup("1943", "1943.SLAVE")
            self.assertIsNotNone(hit_1943)
            assert hit_1943 is not None
            self.assertEqual(hit_1943.name, "1943 - The Battle Of Midway")
            self.assertEqual(hit_1943.info_file, "1943.info")

            # Duplicate key: last entry wins (matches IG_Tool Map behavior)
            hit_addams = db.lookup("addamsfamily", "addamsfamily.slave")
            self.assertIsNotNone(hit_addams)
            assert hit_addams is not None
            self.assertEqual(hit_addams.name, "Addams Family, The")

            # ISO-8859-1 character preserved
            hit_alien = db.lookup("Alien3", "Alien3.slave")
            self.assertIsNotNone(hit_alien)
            assert hit_alien is not None
            self.assertEqual(hit_alien.name, "Alien³")

    def test_load_and_export_genres(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            g_path = Path(td) / "genres"
            g_path.write_text(SAMPLE_GENRES, encoding="utf-8")

            with_unknown = load_genres(g_path, include_unknown=True)
            self.assertEqual(
                with_unknown, ["Action / Shooter / 2D", "Platform / Action", "Unknown"]
            )

            without_unknown = load_genres(g_path, include_unknown=False)
            self.assertEqual(without_unknown, ["Action / Shooter / 2D", "Platform / Action"])

            exported = Path(td) / "amiga_genres"
            count = save_genres_amiga(without_unknown, exported)
            self.assertEqual(count, 2)
            raw = exported.read_bytes()
            self.assertNotIn(b"\r\n", raw)
            self.assertEqual(raw, b"Action / Shooter / 2D\nPlatform / Action\n")

    def test_download_failure_preserves_existing_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            db_path = cache_dir / "IG_Data.dat"
            genres_path = cache_dir / "genres"
            db_path.write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))
            genres_path.write_bytes(SAMPLE_GENRES.encode(AMIGA_ENCODING))

            with mock.patch(
                "urllib.request.urlopen", side_effect=urllib.error.URLError("offline")
            ):
                with self.assertRaises(DatabaseError):
                    download_file("https://example.invalid/IG_Data.dat", db_path)
                # Existing cached file must still be intact!
                self.assertEqual(db_path.read_bytes(), SAMPLE_DB.encode(AMIGA_ENCODING))

                # ensure_database_files falls back to cache with warning
                files = ensure_database_files(data_dir=cache_dir, force_update=True, offline=False)
                self.assertEqual(files.db_path, db_path)
                self.assertFalse(files.updated_from_network)
                self.assertIn("cached copy", files.warning)

    def test_offline_mode_missing_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(DatabaseError):
                ensure_database_files(data_dir=Path(td), offline=True)

    def test_load_extended_database_and_lookups(self) -> None:
        sample_ext = [
            {
                "WHD_Folder": "1000Miglia",
                "WHD_Slave": "1000Miglia.Slave",
                "WHD_Title": "1000 Miglia - 1927-1933 Volume 1",
                "WHD_Short": "1000 Miglia",
                "WHD_Genre": "Racing / Car / Chase View",
                "WHD_Year": "1992",
                "WHD_Players": "1",
                "WHD_Chipset": "ECS-OCS",
                "WHD_Default_Icon": "1000Miglia.info",
                "WHD_LHAFile": "1000Miglia_v1.2.lha",
                "WHD_Developer": "Simulmondo",
                "WHD_Publisher": "Simulmondo",
                "WHD_TV_System": "PAL",
                "WHD_Language": "English",
            },
            {
                "WHD_Folder": "New2026Game",
                "WHD_Slave": "New2026.Slave",
                "WHD_Title": "New 2026 Release (AGA)",
                "WHD_Short": "New 2026 AA",
                "WHD_Genre": "Platform / Action",
                "WHD_Year": "2026",
                "WHD_Players": "2",
                "WHD_Chipset": "AGA",
                "WHD_Default_Icon": "New2026.info",
                "WHD_LHAFile": "New2026_v1.0_AGA.lha",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            ext_path = Path(td) / "WHDLoad_Database.json"
            ext_path.write_text(json.dumps(sample_ext), encoding="utf-8")

            ext_db = load_extended_database(ext_path)
            self.assertEqual(len(ext_db), 2)

            hit = ext_db.lookup("1000miglia", "1000miglia.slave")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit.year, "1992")
            self.assertEqual(hit.players, "1")
            self.assertEqual(hit.chipset, "ECS-OCS")

            # Fallback lookup by LHA archive name
            by_lha = ext_db.lookup("OtherFolder", "Other.slave", "new2026_v1.0_aga.lha")
            self.assertIsNotNone(by_lha)
            assert by_lha is not None
            self.assertEqual(by_lha.chipset, "AGA")
            self.assertEqual(by_lha.year, "2026")

    def test_extended_download_failure_degrades_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            (cache_dir / "IG_Data.dat").write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))
            (cache_dir / "genres").write_bytes(SAMPLE_GENRES.encode(AMIGA_ENCODING))

            with mock.patch(
                "urllib.request.urlopen", side_effect=urllib.error.URLError("github down")
            ):
                files = ensure_database_files(
                    data_dir=cache_dir, include_extended=True, force_update=False, offline=False
                )
            self.assertIsNone(files.extended_db_path)
            self.assertIn("continuing without extended metadata", files.warning)


if __name__ == "__main__":
    unittest.main()
