# iGame Database Tool

*by @mmoroca 2026*

Cross-platform Python reimplementation (GUI + CLI) of **I-Game Tool** to improve game titles, assign genres, and populate extended metadata (`Year`, `Players`, `Chipset`) for **Commodore Amiga iGame v2.x** CSV gamelists (`gameslist.csv`).

*Read this in Spanish: [README.es.md](README.es.md).*

<img width="1250" height="818" alt="iGame Database Tool interface" src="https://github.com/user-attachments/assets/5ae8c663-24be-453f-9521-6f220a366040" >
<img width="1280" height="720" alt="iGame running on TheA1200" src="https://github.com/user-attachments/assets/3c816dae-168a-4bf4-b278-8263d8bc2b80" />

## Credits

- **Original concept & databases:** Inspired by **IG_Tool** by **Paul Vince (MrV2K)** ([MrV2K/IG_Tool](https://github.com/MrV2K/IG_Tool)). The core files (`IG_Data.dat` and `genres`) are downloaded on demand from MrV2K's folder on Turran, and extended metadata (`Year`, `Players`, `Chipset`) is sourced from MrV2K's [WHDLoad-Database](https://github.com/MrV2K/WHDLoad-Database) (`WHDLoad_Database.json`).
- **iGame CSV specification:** Verified directly against **iGame** by **Emmanuel Vasilakis (MrZammler)** ([MrZammler/iGame](https://github.com/MrZammler/iGame)).

## Highlights

- **100% Python standard library** — zero `pip` dependencies; runs on Linux, macOS, and Windows (Python 3.9+).
- **Both GUI (`tkinter`/`ttk`) and CLI (`argparse`)** sharing the exact same core engine.
- **Extended Amiga metadata (`Year`, `Players`, `Chipset`):** Enriches matched entries from `MrV2K/WHDLoad-Database` (`WHDLoad_Database.json`, keeping `ECS-OCS` / `AGA` intact and resolving newer releases absent from `IG_Data.dat`). Can be toggled off with `--no-extended` (CLI) or the *Extended Metadata* checkbox (GUI).
- **Strict Amiga / iGame v2.4.x format compatibility:**
  - Always writes **ISO-8859-1** (AmigaOS native encoding) with **LF (`\n`)** line endings.
  - Preserves Amiga volume/drawer paths (`DH1:Games/A/1943/1943.slave`, `DH1:1943/1943.slave`, `Games:1943.slave`).
  - Sanitizes `;`, `"`, and line breaks in text fields and normalizes numeric fields to decimal integers so iGame's C `strtok(";")` loader never breaks.
  - Supports upgrading older iGame 2.0–2.3 CSV files (9–10 columns) to 13-column iGame 2.4.x format.
  - Uses atomic writes (`.tmp` + `os.replace`) so an interrupted save never corrupts `gameslist.csv`.
- **Fixes known quirks from IG_Tool 0.9a:**
  - Title case conversion (`lower` / `UPPER`) modifies **only titles**, never genres.
  - Duplicate detection checks all rows (including rows 0 and 1) regardless of sort order.
  - Editing a game refreshes all table columns and status bar fields cleanly.
  - Multi-level Undo stack (`Ctrl+Z`).
  - Downloads `IG_Data.dat` and `genres` atomically in a background thread and falls back to the local cache if offline.

## Requirements

- Python 3.9 or newer.
- For GUI mode on Linux, install your distribution's Tk package if not already present:
  - Arch / CachyOS: `sudo pacman -S tk`
  - Debian / Ubuntu: `sudo apt install python3-tk`
  - Fedora: `sudo dnf install python3-tkinter`
- CLI mode works without Tk on headless systems.

## Usage

You can run directly with `python3 igame-db-tool.py` (or `python3 -m ig_tool`), or install locally with `pip install --no-build-isolation -e .` to get `igame-db-tool` and `igame-db-tool-gui`.

### Graphical Interface (GUI)

```bash
python3 igame-db-tool.py
# Or open a CSV directly (use --no-splash to skip the 2-second splash screen):
python3 igame-db-tool.py gui path/to/gameslist.csv
```

### Command-Line Interface (CLI)

```bash
# Download or refresh IG_Data.dat, genres, and WHDLoad_Database.json into the local cache
python3 igame-db-tool.py update-db
# Or only IG_Data.dat and genres (skip the 7.9 MB extended database):
python3 igame-db-tool.py update-db --basic-only

# Fix titles, genres, year, players, and chipset, and export Amiga-ready CSV + genres
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --export-genres genres

# Classic IG_Tool mode (skip extended metadata):
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --no-extended

# Use 26-character short names, UPPER CASE titles, and reset play stats
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --short-names --case upper --reset-data

# Work completely offline using cached or explicit database files
python3 igame-db-tool.py fix gameslist.csv -o out.csv --offline
python3 igame-db-tool.py fix gameslist.csv -o out.csv --db /path/to/IG_Data.dat --genres /path/to/genres --extended-db /path/to/WHDLoad_Database.json

# Show gamelist summary statistics (optionally matched against IG_Data.dat in memory)
python3 igame-db-tool.py info gameslist.csv --match

# List duplicates or unknown entries in the terminal
python3 igame-db-tool.py list gameslist.csv --match --dupes
python3 igame-db-tool.py list gameslist.csv --match --unknown

# Batch Quick Tag entries matching a glob pattern
python3 igame-db-tool.py tag gameslist.csv -o tagged.csv --pattern "*AGA*" --tag AGA
```

## License

GNU General Public License v3.0 or later ([LICENSE](LICENSE)). Third-party databases (`IG_Data.dat`, `genres`, `WHDLoad_Database.json`) are downloaded on demand by the user and are not redistributed in this repository.
