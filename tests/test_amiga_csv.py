"""Tests for Amiga path helpers and iGame v2.x CSV reader/writer."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ig_tool.amiga_csv import (
    AMIGA_ENCODING,
    CSVFormatError,
    load_igame_csv,
    save_igame_csv,
)
from ig_tool.models import CaseMode, extract_amiga_folder, split_amiga_path


class TestAmigaPaths(unittest.TestCase):
    def test_nested_drawer(self) -> None:
        d, s = split_amiga_path("DH1:Games/A/1943/1943.slave")
        self.assertEqual(d, "DH1:Games/A/1943/")
        self.assertEqual(s, "1943.slave")
        self.assertEqual(extract_amiga_folder(d), "1943")

    def test_root_drawer_on_volume(self) -> None:
        d, s = split_amiga_path("DH1:1943/1943.slave")
        self.assertEqual(d, "DH1:1943/")
        self.assertEqual(s, "1943.slave")
        self.assertEqual(extract_amiga_folder(d), "1943")

    def test_slave_directly_in_volume_root(self) -> None:
        d, s = split_amiga_path("Games:1943.slave")
        self.assertEqual(d, "Games:")
        self.assertEqual(s, "1943.slave")
        self.assertEqual(extract_amiga_folder(d), "")

    def test_relative_drawer(self) -> None:
        d, s = split_amiga_path("Games/Action/Turrican/Turrican.slave")
        self.assertEqual(d, "Games/Action/Turrican/")
        self.assertEqual(s, "Turrican.slave")
        self.assertEqual(extract_amiga_folder(d), "Turrican")


class TestIGameCSV(unittest.TestCase):
    def test_round_trip_iso8859_and_lf(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "gameslist.csv"
            # Mix Latin-1 characters ('³', 'ß') and stats
            line = (
                '0;"Alien³";"Action / Shooter / 2D";"DH1:Games/A/Alien3/Alien3.Slave";'
                '1;12;1;0;0;"Old User Title";1992;1;"ECS";\n'
            )
            src.write_bytes(line.encode(AMIGA_ENCODING))

            entries = load_igame_csv(src)
            self.assertEqual(len(entries), 1)
            e = entries[0]
            self.assertEqual(e.name, "Alien³")
            self.assertEqual(e.genre, "Action / Shooter / 2D")
            self.assertEqual(e.path, "DH1:Games/A/Alien3/")
            self.assertEqual(e.slave, "Alien3.Slave")
            self.assertEqual(e.folder, "Alien3")
            self.assertEqual(e.favourite, "1")
            self.assertEqual(e.times_played, "12")
            self.assertEqual(e.year, "1992")
            self.assertEqual(e.players, "1")
            self.assertEqual(e.chipset, "ECS")

            out = Path(td) / "out.csv"
            save_igame_csv(entries, out, keep_data=True)
            raw = out.read_bytes()
            self.assertNotIn(b"\r\n", raw)
            self.assertTrue(raw.endswith(b"\n"))
            decoded = raw.decode(AMIGA_ENCODING)
            # user_title cleared by default so iGame displays the improved title
            self.assertEqual(
                decoded,
                '0;"Alien³";"Action / Shooter / 2D";"DH1:Games/A/Alien3/Alien3.Slave";'
                '1;12;1;0;0;"";1992;1;"ECS";\n',
            )

    def test_case_mode_never_mutates_genre(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_bytes(
                b'0;"Turrican II";"Platform / Action";"DH1:T/Turrican2/Turrican2.slave";'
                b'0;5;0;0;0;"";1991;1;"OCS";\n'
            )
            entries = load_igame_csv(src)

            out_upper = Path(td) / "upper.csv"
            save_igame_csv(entries, out_upper, case_mode=CaseMode.UPPER)
            text_upper = out_upper.read_bytes().decode(AMIGA_ENCODING)
            self.assertIn('0;"TURRICAN II";"Platform / Action";', text_upper)

            out_lower = Path(td) / "lower.csv"
            save_igame_csv(entries, out_lower, case_mode=CaseMode.LOWER)
            text_lower = out_lower.read_bytes().decode(AMIGA_ENCODING)
            self.assertIn('0;"turrican ii";"Platform / Action";', text_lower)

    def test_older_igame_2_0_csv_normalized_for_strtok(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "old.csv"
            # Older iGame CSV without year/players/chipset columns
            src.write_bytes(b'0;"1943";"Unknown";"DH1:1943/1943.slave";0;2;0;0;0;\n')
            entries = load_igame_csv(src)
            out = Path(td) / "new.csv"
            save_igame_csv(entries, out, keep_data=True)
            line = out.read_bytes().decode(AMIGA_ENCODING).strip()
            self.assertNotIn(";;", line)
            self.assertEqual(
                line,
                '0;"1943";"Unknown";"DH1:1943/1943.slave";0;2;0;0;0;"";0;0;"";',
            )

    def test_reset_data_zeroes_stats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_bytes(
                b'0;"Shadow";"Action";"DH1:S/Shadow/Shadow.slave";1;99;1;1;0;"MyTitle";1989;1;"OCS";\n'
            )
            entries = load_igame_csv(src)
            out = Path(td) / "out.csv"
            save_igame_csv(entries, out, keep_data=False)
            self.assertEqual(
                out.read_bytes().decode(AMIGA_ENCODING),
                '0;"Shadow";"Action";"DH1:S/Shadow/Shadow.slave";0;0;0;0;0;"";1989;1;"OCS";\n',
            )

    def test_sanitizes_semicolons_and_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_bytes(
                b'0;"Clean";"Action";"DH1:C/Clean/Clean.slave";0;0;0;0;0;"";1990;1;"OCS";\n'
            )
            entries = load_igame_csv(src)
            entries[0].name = 'Bad; "Title"\nHere'
            out = Path(td) / "out.csv"
            save_igame_csv(entries, out)
            written = out.read_bytes().decode(AMIGA_ENCODING).strip()
            # Exactly 13 trailing-semicolon columns -> 14 split parts (last is '')
            self.assertEqual(len(written.split(";")), 14)
            self.assertIn("\"Bad, 'Title' Here\"", written)

    def test_rejects_non_csv_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "not_csv.txt"
            bad.write_text("title=Old iGame format\npath=DH1:Games/Foo\n", encoding="utf-8")
            with self.assertRaises(CSVFormatError):
                load_igame_csv(bad)


if __name__ == "__main__":
    unittest.main()
