"""End-to-end tests for the ig_tool CLI."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from ig_tool.amiga_csv import AMIGA_ENCODING
from ig_tool.cli import main

SAMPLE_DB = (
    "1943.slave;1943;Action / Shooter / Vertical;1943 - The Battle Of Midway;"
    "1943-The Battle Of Midway;1943.info;1943_v1.3.lha\r\n"
    "Alien3.Slave;Alien3;Action / Shooter / 2D;Alien³;Alien³;Alien3.info;Alien3_v1.0.lha\r\n"
)
SAMPLE_GENRES = "Action / Shooter / 2D\nAction / Shooter / Vertical\n"
SAMPLE_EXT_DB = [
    {
        "WHD_Folder": "1943",
        "WHD_Slave": "1943.slave",
        "WHD_Title": "1943 - The Battle Of Midway",
        "WHD_Short": "1943",
        "WHD_Genre": "Action / Shooter / Vertical",
        "WHD_Year": "1988",
        "WHD_Players": "2",
        "WHD_Chipset": "ECS-OCS",
        "WHD_Default_Icon": "1943.info",
        "WHD_LHAFile": "1943_v1.3.lha",
    },
    {
        "WHD_Folder": "Alien3",
        "WHD_Slave": "Alien3.Slave",
        "WHD_Title": "Alien³",
        "WHD_Short": "Alien³",
        "WHD_Genre": "Action / Shooter / 2D",
        "WHD_Year": "1992",
        "WHD_Players": "1",
        "WHD_Chipset": "ECS-OCS",
        "WHD_Default_Icon": "Alien3.info",
        "WHD_LHAFile": "Alien3_v1.0.lha",
    },
]
SAMPLE_CSV = (
    '0;"1943";"Unknown";"DH1:Games/1943/1943.slave";1;5;0;0;0;"";0;0;"";\n'
    '0;"Alien3";"Unknown";"DH1:Games/Alien3/Alien3.Slave";0;0;0;0;0;"";1991;9;"OCS";\n'
    '0;"Homebrew";"Unknown";"DH1:Games/Homebrew/Homebrew.slave";0;0;0;0;0;"";2024;1;"AGA";\n'
)


class TestCLI(unittest.TestCase):
    def test_fix_info_list_and_tag_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "IG_Data.dat"
            genres_path = root / "genres"
            ext_path = root / "WHDLoad_Database.json"
            in_csv = root / "gameslist.csv"
            out_csv = root / "fixed.csv"
            out_genres = root / "amiga_genres"

            db_path.write_bytes(SAMPLE_DB.encode(AMIGA_ENCODING))
            genres_path.write_bytes(SAMPLE_GENRES.encode(AMIGA_ENCODING))
            ext_path.write_text(json.dumps(SAMPLE_EXT_DB), encoding="utf-8")
            in_csv.write_bytes(SAMPLE_CSV.encode(AMIGA_ENCODING))

            # fix --short-names --case upper --export-genres --offline with extended DB
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(
                    [
                        "fix",
                        str(in_csv),
                        "-o",
                        str(out_csv),
                        "--short-names",
                        "--case",
                        "upper",
                        "--export-genres",
                        str(out_genres),
                        "--db",
                        str(db_path),
                        "--genres",
                        str(genres_path),
                        "--extended-db",
                        str(ext_path),
                        "--offline",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("matched: 2, enriched: 2, unknown: 1", buf.getvalue())

            fixed_text = out_csv.read_bytes().decode(AMIGA_ENCODING)
            # Title uppercased, genre NOT uppercased, extended year/players/chipset overwritten
            self.assertIn(
                '"1943-THE BATTLE OF MIDWAY";"Action / Shooter / Vertical";'
                '"DH1:Games/1943/1943.slave";1;5;0;0;0;"";1988;2;"ECS-OCS";',
                fixed_text,
            )
            self.assertIn(
                '"ALIEN³";"Action / Shooter / 2D";'
                '"DH1:Games/Alien3/Alien3.Slave";0;0;0;0;0;"";1992;1;"ECS-OCS";',
                fixed_text,
            )
            self.assertTrue(out_genres.is_file())
            self.assertNotIn(b"\r\n", out_genres.read_bytes())

            # fix --no-extended skips extended enrichment
            out_basic = root / "fixed_basic.csv"
            buf_basic = io.StringIO()
            with redirect_stdout(buf_basic):
                rc_basic = main(
                    [
                        "fix",
                        str(in_csv),
                        "-o",
                        str(out_basic),
                        "--db",
                        str(db_path),
                        "--genres",
                        str(genres_path),
                        "--no-extended",
                        "--offline",
                    ]
                )
            self.assertEqual(rc_basic, 0)
            self.assertIn("enriched: 0", buf_basic.getvalue())
            self.assertIn('0;0;"";', out_basic.read_bytes().decode(AMIGA_ENCODING))

            # info --match
            buf_info = io.StringIO()
            with redirect_stdout(buf_info):
                rc_info = main(
                    [
                        "info",
                        str(in_csv),
                        "--match",
                        "--db",
                        str(db_path),
                        "--genres",
                        str(genres_path),
                        "--extended-db",
                        str(ext_path),
                        "--offline",
                    ]
                )
            self.assertEqual(rc_info, 0)
            self.assertIn("Matched:    2", buf_info.getvalue())
            self.assertIn("Enriched:   2", buf_info.getvalue())
            self.assertIn("Unknown:    1", buf_info.getvalue())

            # list --match --unknown
            buf_list = io.StringIO()
            buf_err = io.StringIO()
            with redirect_stdout(buf_list), redirect_stderr(buf_err):
                rc_list = main(
                    [
                        "list",
                        str(in_csv),
                        "--match",
                        "--unknown",
                        "--db",
                        str(db_path),
                        "--genres",
                        str(genres_path),
                        "--extended-db",
                        str(ext_path),
                        "--offline",
                    ]
                )
            self.assertEqual(rc_list, 0)
            self.assertIn("[UNKNOWN] Homebrew", buf_list.getvalue())
            self.assertIn("2024 / 1P / AGA", buf_list.getvalue())
            self.assertNotIn("Alien³", buf_list.getvalue())

            # tag
            tagged_csv = root / "tagged.csv"
            buf_tag = io.StringIO()
            with redirect_stdout(buf_tag):
                rc_tag = main(
                    [
                        "tag",
                        str(in_csv),
                        "-o",
                        str(tagged_csv),
                        "--pattern",
                        "*homebrew*",
                        "--tag",
                        "AGA",
                    ]
                )
            self.assertEqual(rc_tag, 0)
            self.assertIn('"Homebrew (AGA)"', tagged_csv.read_bytes().decode(AMIGA_ENCODING))

    def test_update_db_prints_progress(self) -> None:
        class _FakeResp:
            def __init__(self, payload: bytes) -> None:
                self._buf = io.BytesIO(payload)
                self.headers = {"Content-Length": str(len(payload))}

            def read(self, size: int = -1) -> bytes:
                return self._buf.read(size)

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        db_bytes = SAMPLE_DB.encode(AMIGA_ENCODING)
        genres_bytes = SAMPLE_GENRES.encode(AMIGA_ENCODING)
        ext_bytes = json.dumps(SAMPLE_EXT_DB).encode("utf-8")

        def fake_urlopen(req: object, timeout: float = 30.0) -> _FakeResp:
            url = getattr(req, "full_url", str(req))
            if "IG_Data.dat" in url:
                return _FakeResp(db_bytes)
            if "WHDLoad_Database.json" in url:
                return _FakeResp(ext_bytes)
            return _FakeResp(genres_bytes)

        with tempfile.TemporaryDirectory() as td:
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with (
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
                redirect_stdout(out_buf),
                redirect_stderr(err_buf),
            ):
                rc = main(["update-db", "--data-dir", td])

            self.assertEqual(rc, 0)
            stderr = err_buf.getvalue()
            stdout = out_buf.getvalue()
            self.assertIn("Updating database in", stderr)
            self.assertIn("Downloading IG_Data.dat...", stderr)
            self.assertIn("Downloading genres...", stderr)
            self.assertIn("Downloading WHDLoad_Database.json...", stderr)
            self.assertIn("100%) - OK", stderr)
            self.assertIn("IG_Data.dat:", stdout)
            self.assertIn("WHDLoad_Database.json:", stdout)
            self.assertIn("(2 entries)", stdout)
            self.assertIn("(2 genres)", stdout)

        # Also verify --basic-only skips WHDLoad_Database.json
        with tempfile.TemporaryDirectory() as td:
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with (
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
                redirect_stdout(out_buf),
                redirect_stderr(err_buf),
            ):
                rc = main(["update-db", "--data-dir", td, "--basic-only"])
            self.assertEqual(rc, 0)
            self.assertNotIn("WHDLoad_Database.json", err_buf.getvalue())
            self.assertNotIn("WHDLoad_Database.json", out_buf.getvalue())

    def test_invalid_cli_args_show_banner_and_help(self) -> None:
        err_buf = io.StringIO()
        with redirect_stderr(err_buf), self.assertRaises(SystemExit) as cm:
            main(["--nonexistent-flag"])
        self.assertEqual(cm.exception.code, 2)
        err = err_buf.getvalue()
        self.assertIn("iGame Database Tool", err)
        self.assertIn("by @mmoroca 2026", err)
        self.assertIn("Paul Vince", err)
        self.assertIn("usage: igame-db-tool.py", err)

        # Subcommand argument error also shows banner and subcommand help
        err_sub = io.StringIO()
        with redirect_stderr(err_sub), self.assertRaises(SystemExit) as cm2:
            main(["fix", "missing_output.csv"])
        self.assertEqual(cm2.exception.code, 2)
        sub_out = err_sub.getvalue()
        self.assertIn("iGame Database Tool", sub_out)
        self.assertIn("by @mmoroca 2026", sub_out)
        self.assertIn("Error:", sub_out)
        self.assertIn("--output", sub_out)


if __name__ == "__main__":
    unittest.main()
