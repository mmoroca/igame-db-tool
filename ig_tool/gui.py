"""Cross-platform Tkinter/ttk graphical interface for iGame Database Tool.

Reimplements the workflow of Paul Vince's (MrV2K) Windows PureBasic IG_Tool 0.9a
using only Python's standard library, while fixing known 0.9a bugs:
  - Case conversion affects only titles, never genres.
  - Duplicate detection covers all indices (including rows 0 and 1).
  - Editing an entry refreshes all displayed columns cleanly.
  - Multi-level Undo stack instead of single-step Undo.
  - Background database download with local cache fallback.
  - Amiga ISO-8859-1 + LF atomic CSV and genres export.
"""

from __future__ import annotations

import queue
import sys
import threading
from pathlib import Path
from typing import Any

from . import APP_AUTHOR, APP_BANNER, APP_NAME, ORIGINAL_AUTHOR_CREDIT, __version__
from .amiga_csv import CSVFormatError, load_igame_csv, save_igame_csv
from .database import (
    DatabaseError,
    DatabaseFiles,
    ExtendedDatabase,
    IGDatabase,
    ensure_database_files,
    load_database,
    load_extended_database,
    load_genres,
    save_genres_amiga,
)
from .models import CaseMode, GameEntry
from .processor import (
    apply_quick_tag,
    clone_entries,
    display_title,
    filter_entry_indices,
    find_duplicate_indices,
    fix_list,
)

HELP_TEXT = f"""{APP_BANNER}
{ORIGINAL_AUTHOR_CREDIT}
iGame CSV format based on MrZammler/iGame v2.x (Emmanuel Vasilakis)

*** CAUTION ***
This tool supports iGame v2.x CSV gamelists ('gameslist.csv').
If your iGame installation uses an older non-CSV gamelist, update iGame from:
https://github.com/MrZammler/iGame/releases
Always keep a backup copy of your original gameslist.csv before replacing it.

*** INSTRUCTIONS ***
1. Copy 'gameslist.csv' from your Amiga iGame drawer to your computer.
2. Click 'Load CSV' (Ctrl+O) to open your gamelist.
3. Click 'Fix List' to match entries against IG_Data.dat, assign genres, and
   (when 'Extended Metadata' is enabled) populate Year, Players, and Chipset
   from MrV2K/WHDLoad-Database (WHDLoad_Database.json).
   Databases are cached locally and can be refreshed online via 'Update DB'.
4. Review highlighted entries and make any edits or quick tags.
5. Click 'Save CSV' (Ctrl+S) to write an Amiga-compatible CSV (ISO-8859-1, LF).
6. Click 'Export Genres' if you also need a fresh 'genres' file for your Amiga.
7. Copy the saved 'gameslist.csv' (and 'genres') back to your iGame drawer.

*** COLOR CODING ***
- Red:    Duplicate entry (same title and path).
- Blue:   Unknown entry (not matched in IG_Data.dat after 'Fix List').
- Purple: Both duplicate and unknown.

*** EDITING & SHORTCUTS ***
- Double-click (or press Enter) on a row to edit Name, Short Name, Slave,
  Genre, Year, Players, and Chipset.
- 'Quick Tag' appends ' (Tag)' to all selected rows (use Ctrl/Shift-click
  for multi-selection) to easily distinguish duplicate entries.
- 'Undo' (Ctrl+Z) supports multiple undo levels.
- 'Keep Data' preserves favourite, play count, last played, hidden, and
  deleted flags from the original CSV.
- 'Short Names' uses the 26-character short titles from IG_Data.dat.
- 'Title Case' changes only title casing (Camel Case, lower case, UPPER CASE)
  without altering genre names.
- Ctrl+F focuses the search box; F1 opens this Help window.
"""


def _tk_install_hint() -> str:
    if sys.platform.startswith("linux"):
        return (
            "Tkinter/Tk is not installed on this Linux system.\n"
            "Install Tk using your package manager, for example:\n"
            "  Arch / CachyOS:  sudo pacman -S tk\n"
            "  Debian / Ubuntu: sudo apt install python3-tk\n"
            "  Fedora:          sudo dnf install python3-tkinter\n"
            "Note: The CLI mode ('python3 igame-db-tool.py fix ...', 'list ...') works without Tk."
        )
    return (
        "Tkinter is not available in this Python installation.\n"
        "Reinstall Python with Tcl/Tk support enabled, or use the CLI commands."
    )


def launch_gui(
    initial_csv: Path | None = None,
    data_dir: Path | None = None,
    splash_ms: int = 2000,
) -> int:
    """Import Tkinter lazily and run the main GUI window. Returns process exit code."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, simpledialog, ttk
    except ImportError as exc:
        print(f"Error: Cannot start GUI ({exc}).\n{_tk_install_hint()}", file=sys.stderr)
        return 1

    class EditDialog(tk.Toplevel):
        """Modal dialog for editing a single GameEntry."""

        def __init__(self, parent: tk.Misc, entry: GameEntry, genres: list[str]) -> None:
            super().__init__(parent)
            self.title("Edit Game Entry")
            self.resizable(True, False)
            self.transient(parent)
            self.grab_set()
            self.result: dict[str, str] | None = None

            self.columnconfigure(1, weight=1)

            self.var_name = tk.StringVar(value=entry.name)
            self.var_short = tk.StringVar(value=entry.short_name)
            self.var_slave = tk.StringVar(value=entry.slave)
            self.var_genre = tk.StringVar(value=entry.genre or "Unknown")
            self.var_year = tk.StringVar(value=entry.year or "0")
            self.var_players = tk.StringVar(value=entry.players or "0")
            self.var_chipset = tk.StringVar(value=entry.chipset)

            genre_values = list(genres)
            if entry.genre and entry.genre not in genre_values:
                genre_values.append(entry.genre)
                genre_values.sort(key=str.lower)

            pad = {"padx": 8, "pady": 4}
            row = 0

            ttk.Label(self, text="Name:").grid(row=row, column=0, sticky="e", **pad)
            self.ent_name = ttk.Entry(self, textvariable=self.var_name, width=48)
            self.ent_name.grid(row=row, column=1, sticky="ew", **pad)
            row += 1

            ttk.Label(self, text="Short:").grid(row=row, column=0, sticky="e", **pad)
            self.ent_short = ttk.Entry(self, textvariable=self.var_short, width=48)
            self.ent_short.grid(row=row, column=1, sticky="ew", **pad)
            row += 1

            ttk.Label(self, text="Slave:").grid(row=row, column=0, sticky="e", **pad)
            self.ent_slave = ttk.Entry(self, textvariable=self.var_slave, width=48)
            self.ent_slave.grid(row=row, column=1, sticky="ew", **pad)
            row += 1

            ttk.Label(self, text="Genre:").grid(row=row, column=0, sticky="e", **pad)
            self.cmb_genre = ttk.Combobox(
                self, textvariable=self.var_genre, values=genre_values, width=46
            )
            self.cmb_genre.grid(row=row, column=1, sticky="ew", **pad)
            row += 1

            meta = ttk.Frame(self)
            meta.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8, pady=4)
            ttk.Label(meta, text="Year:").pack(side="left", padx=(0, 4))
            ttk.Entry(meta, textvariable=self.var_year, width=8).pack(side="left", padx=(0, 12))
            ttk.Label(meta, text="Players:").pack(side="left", padx=(0, 4))
            ttk.Entry(meta, textvariable=self.var_players, width=6).pack(side="left", padx=(0, 12))
            ttk.Label(meta, text="Chipset:").pack(side="left", padx=(0, 4))
            ttk.Entry(meta, textvariable=self.var_chipset, width=14).pack(side="left", fill="x", expand=True)
            row += 1

            ttk.Label(self, text=f"Path: {entry.path}", foreground="#555555").grid(
                row=row, column=0, columnspan=2, sticky="w", padx=8, pady=(2, 6)
            )
            row += 1

            btns = ttk.Frame(self)
            btns.grid(row=row, column=0, columnspan=2, sticky="e", padx=8, pady=(4, 10))
            ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=(6, 0))
            ttk.Button(btns, text="OK", command=self._on_ok).pack(side="right")

            self.bind("<Return>", lambda _e: self._on_ok())
            self.bind("<Escape>", lambda _e: self.destroy())

            self.update_idletasks()
            self._center_over(parent)
            self.ent_name.focus_set()
            self.ent_name.select_range(0, tk.END)

        def _center_over(self, parent: tk.Misc) -> None:
            px = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
            py = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(0, px)}+{max(0, py)}")

        def _on_ok(self) -> None:
            self.result = {
                "name": self.var_name.get().strip(),
                "short_name": self.var_short.get().strip(),
                "slave": self.var_slave.get().strip(),
                "genre": self.var_genre.get().strip() or "Unknown",
                "year": self.var_year.get().strip() or "0",
                "players": self.var_players.get().strip() or "0",
                "chipset": self.var_chipset.get().strip(),
            }
            self.destroy()

    class IGToolApp:
        """Main Tkinter application window."""

        CASE_CHOICES = [
            (CaseMode.ORIGINAL.label, CaseMode.ORIGINAL),
            (CaseMode.LOWER.label, CaseMode.LOWER),
            (CaseMode.UPPER.label, CaseMode.UPPER),
        ]

        def __init__(self, root: tk.Tk, csv_path: Path | None, cache_dir: Path | None) -> None:
            self.root = root
            self.data_dir = cache_dir
            self.csv_path: Path | None = None
            self.entries: list[GameEntry] = []
            self.filtered_indices: list[int] = []
            self.undo_stack: list[list[GameEntry]] = []
            self.db: IGDatabase | None = None
            self.ext_db: ExtendedDatabase | None = None
            self.db_files: DatabaseFiles | None = None
            self.genres: list[str] = ["Unknown"]
            self.fixed_once = False
            self.dirty = False

            self.var_keep_data = tk.BooleanVar(value=True)
            self.var_extended = tk.BooleanVar(value=True)
            self.var_short_names = tk.BooleanVar(value=False)
            self.var_show_dupes = tk.BooleanVar(value=False)
            self.var_show_unknown = tk.BooleanVar(value=False)
            self.var_case = tk.StringVar(value=CaseMode.ORIGINAL.label)
            self.var_search = tk.StringVar(value="")

            self.var_st_genre = tk.StringVar(value="Genre: -")
            self.var_st_info = tk.StringVar(value="Info: -")
            self.var_st_year = tk.StringVar(value="Year: -")
            self.var_st_players = tk.StringVar(value="Players: -")
            self.var_st_chipset = tk.StringVar(value="Chipset: -")
            self.var_st_counts = tk.StringVar(value="Ready")

            self._build_ui()
            self._bind_shortcuts()
            self._update_controls_state()

            if csv_path is not None:
                self.root.after(50, lambda: self._load_csv_file(csv_path))

        def _current_case_mode(self) -> CaseMode:
            label = self.var_case.get()
            for lbl, mode in self.CASE_CHOICES:
                if lbl == label:
                    return mode
            return CaseMode.ORIGINAL

        def _build_ui(self) -> None:
            self.root.title(f"{APP_NAME} v{__version__}")
            self.root.geometry("1120x660")
            self.root.minsize(900, 520)
            self.root.protocol("WM_DELETE_WINDOW", self._on_close)

            # Top search bar
            top_bar = ttk.Frame(self.root, padding=(8, 6, 8, 4))
            top_bar.pack(fill="x")
            ttk.Label(top_bar, text="Search:").pack(side="left", padx=(0, 6))
            self.ent_search = ttk.Entry(top_bar, textvariable=self.var_search)
            self.ent_search.pack(side="left", fill="x", expand=True)
            self.var_search.trace_add("write", lambda *_: self._refresh_table())
            ttk.Button(
                top_bar, text="Clear", width=7, command=lambda: self.var_search.set("")
            ).pack(side="left", padx=(6, 0))

            # Main table with scrollbars
            table_frame = ttk.Frame(self.root, padding=(8, 0, 8, 4))
            table_frame.pack(fill="both", expand=True)
            table_frame.rowconfigure(0, weight=1)
            table_frame.columnconfigure(0, weight=1)

            columns = ("name", "genre", "year", "players", "chipset", "slave", "path")
            self.tree = ttk.Treeview(
                table_frame, columns=columns, show="headings", selectmode="extended"
            )
            self.tree.heading("name", text="Name")
            self.tree.heading("genre", text="Genre")
            self.tree.heading("year", text="Year")
            self.tree.heading("players", text="Players")
            self.tree.heading("chipset", text="Chipset")
            self.tree.heading("slave", text="Slave")
            self.tree.heading("path", text="Path")

            self.tree.column("name", width=290, minwidth=140, stretch=True)
            self.tree.column("genre", width=170, minwidth=95, stretch=False)
            self.tree.column("year", width=58, minwidth=50, anchor="center", stretch=False)
            self.tree.column("players", width=62, minwidth=52, anchor="center", stretch=False)
            self.tree.column("chipset", width=82, minwidth=64, anchor="center", stretch=False)
            self.tree.column("slave", width=165, minwidth=100, stretch=False)
            self.tree.column("path", width=215, minwidth=110, stretch=True)

            vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
            hsb = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
            self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

            self.tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")

            self.tree.tag_configure("even", background="#f3f4f6")
            self.tree.tag_configure("odd", background="#ffffff")
            self.tree.tag_configure("dupe", foreground="#c62828")
            self.tree.tag_configure("unknown", foreground="#1565c0")
            self.tree.tag_configure("dupe_unknown", foreground="#7b1fa2")

            self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selected_status())
            self.tree.bind("<Double-1>", lambda _e: self._on_edit_selected())
            self.tree.bind("<Return>", lambda _e: self._on_edit_selected())

            # Control bar
            ctrl = ttk.Frame(self.root, padding=(8, 6, 8, 6))
            ctrl.pack(fill="x")

            btn_bar = ttk.Frame(ctrl)
            btn_bar.pack(side="left", fill="x")

            self.btn_load = ttk.Button(btn_bar, text="Load CSV", command=self._on_load_csv)
            self.btn_fix = ttk.Button(btn_bar, text="Fix List", command=self._on_fix_list)
            self.btn_save = ttk.Button(btn_bar, text="Save CSV", command=self._on_save_csv)
            self.btn_genres = ttk.Button(
                btn_bar, text="Export Genres", command=self._on_export_genres
            )
            self.btn_tag = ttk.Button(btn_bar, text="Quick Tag", command=self._on_quick_tag)
            self.btn_clear = ttk.Button(btn_bar, text="Clear List", command=self._on_clear_list)
            self.btn_undo = ttk.Button(btn_bar, text="Undo", command=self._on_undo)

            for btn in (
                self.btn_load,
                self.btn_fix,
                self.btn_save,
                self.btn_genres,
                self.btn_tag,
                self.btn_clear,
                self.btn_undo,
            ):
                btn.pack(side="left", padx=(0, 4))

            self.btn_help = ttk.Button(ctrl, text="Help", command=self._on_help)
            self.btn_help.pack(side="right")

            # Options row
            opts = ttk.Frame(self.root, padding=(8, 0, 8, 6))
            opts.pack(fill="x")

            self.chk_keep = ttk.Checkbutton(
                opts, text="Keep Data", variable=self.var_keep_data
            )
            self.chk_extended = ttk.Checkbutton(
                opts, text="Extended Metadata", variable=self.var_extended
            )
            self.chk_short = ttk.Checkbutton(
                opts, text="Short Names", variable=self.var_short_names, command=self._refresh_table
            )
            self.chk_dupes = ttk.Checkbutton(
                opts, text="Show Dupes", variable=self.var_show_dupes, command=self._refresh_table
            )
            self.chk_unknown = ttk.Checkbutton(
                opts,
                text="Show Unknown",
                variable=self.var_show_unknown,
                command=self._refresh_table,
            )
            for chk in (
                self.chk_keep,
                self.chk_extended,
                self.chk_short,
                self.chk_dupes,
                self.chk_unknown,
            ):
                chk.pack(side="left", padx=(0, 10))

            ttk.Label(opts, text="Title Case:").pack(side="left", padx=(12, 4))
            self.cmb_case = ttk.Combobox(
                opts,
                textvariable=self.var_case,
                values=[lbl for lbl, _ in self.CASE_CHOICES],
                state="readonly",
                width=14,
            )
            self.cmb_case.pack(side="left")
            self.cmb_case.bind("<<ComboboxSelected>>", lambda _e: self._refresh_table())

            self.btn_refresh_db = ttk.Button(
                opts, text="Update DB", command=lambda: self._on_fix_list(force_update=True)
            )
            self.btn_refresh_db.pack(side="right")

            # Status bar
            status = ttk.Frame(self.root, relief="sunken", padding=(6, 3))
            status.pack(fill="x", side="bottom")
            for var, width in (
                (self.var_st_genre, 24),
                (self.var_st_info, 22),
                (self.var_st_year, 12),
                (self.var_st_players, 12),
                (self.var_st_chipset, 14),
            ):
                ttk.Label(status, textvariable=var, width=width, anchor="w").pack(
                    side="left", padx=(0, 6)
                )
            ttk.Label(status, textvariable=self.var_st_counts, anchor="e").pack(
                side="right", fill="x", expand=True
            )

        def _bind_shortcuts(self) -> None:
            self.root.bind("<Control-o>", lambda _e: self._on_load_csv())
            self.root.bind("<Control-s>", lambda _e: self._on_save_csv())
            self.root.bind("<Control-z>", lambda _e: self._on_undo())
            self.root.bind("<Control-f>", lambda _e: self.ent_search.focus_set())
            self.root.bind("<F1>", lambda _e: self._on_help())

        def _push_undo(self) -> None:
            self.undo_stack.append(clone_entries(self.entries))
            if len(self.undo_stack) > 50:
                self.undo_stack.pop(0)
            self._update_controls_state()

        def _update_controls_state(self) -> None:
            has_entries = bool(self.entries)
            state_data = "normal" if has_entries else "disabled"
            for widget in (
                self.btn_fix,
                self.btn_save,
                self.btn_clear,
                self.chk_keep,
                self.chk_extended,
                self.chk_dupes,
                self.btn_refresh_db,
            ):
                widget.configure(state=state_data)

            self.cmb_case.configure(state="readonly" if has_entries else "disabled")
            self.btn_tag.configure(
                state="normal" if (has_entries and self.filtered_indices) else "disabled"
            )
            self.chk_short.configure(
                state="normal" if (has_entries and self.fixed_once) else "disabled"
            )
            self.chk_unknown.configure(
                state="normal" if (has_entries and self.fixed_once) else "disabled"
            )
            self.btn_genres.configure(
                state="normal" if (self.db_files is not None) else "disabled"
            )

            undo_n = len(self.undo_stack)
            self.btn_undo.configure(
                text=f"Undo ({undo_n})" if undo_n else "Undo",
                state="normal" if undo_n else "disabled",
            )

        def _update_window_title(self) -> None:
            mark = "*" if self.dirty else ""
            if self.entries:
                shown = len(self.filtered_indices)
                total = len(self.entries)
                self.root.title(
                    f"{APP_NAME} v{__version__}{mark} (Showing {shown} of {total} Games)"
                )
            else:
                self.root.title(f"{APP_NAME} v{__version__}")

        def _refresh_table(self, keep_selection_entry_idx: int | None = None) -> None:
            self.tree.delete(*self.tree.get_children())
            self.filtered_indices = filter_entry_indices(
                self.entries,
                show_dupes=self.var_show_dupes.get(),
                show_unknown=self.var_show_unknown.get(),
                search_text=self.var_search.get(),
            )
            dupes = find_duplicate_indices(self.entries)
            short_names = self.var_short_names.get()
            case_mode = self._current_case_mode()

            target_iid: str | None = None
            for row_pos, entry_idx in enumerate(self.filtered_indices):
                entry = self.entries[entry_idx]
                title = display_title(entry, short_names=short_names, case_mode=case_mode)
                tags = ["even" if row_pos % 2 == 0 else "odd"]
                is_dupe = entry_idx in dupes
                if is_dupe and entry.unknown:
                    tags.append("dupe_unknown")
                elif is_dupe:
                    tags.append("dupe")
                elif entry.unknown:
                    tags.append("unknown")

                iid = str(entry_idx)
                year_disp = entry.year if (entry.year and entry.year != "0") else ""
                players_disp = entry.players if (entry.players and entry.players != "0") else ""
                self.tree.insert(
                    "",
                    "end",
                    iid=iid,
                    values=(
                        title,
                        entry.genre,
                        year_disp,
                        players_disp,
                        entry.chipset,
                        entry.slave,
                        entry.path,
                    ),
                    tags=tuple(tags),
                )
                if keep_selection_entry_idx is not None and entry_idx == keep_selection_entry_idx:
                    target_iid = iid

            if target_iid is not None:
                self.tree.selection_set(target_iid)
                self.tree.focus(target_iid)
                self.tree.see(target_iid)
            elif self.filtered_indices:
                first_iid = str(self.filtered_indices[0])
                self.tree.selection_set(first_iid)
                self.tree.focus(first_iid)

            unknown_cnt = sum(1 for e in self.entries if e.unknown)
            self.var_st_counts.set(
                f"Showing {len(self.filtered_indices)}/{len(self.entries)} | "
                f"Dupes: {len(dupes)} | Unknown: {unknown_cnt}"
            )
            self._update_selected_status()
            self._update_window_title()
            self._update_controls_state()

        def _update_selected_status(self) -> None:
            sel = self.tree.selection()
            if not sel:
                self.var_st_genre.set("Genre: -")
                self.var_st_info.set("Info: -")
                self.var_st_year.set("Year: -")
                self.var_st_players.set("Players: -")
                self.var_st_chipset.set("Chipset: -")
                return
            entry = self.entries[int(sel[0])]
            self.var_st_genre.set(f"Genre: {entry.genre or '-'}")
            self.var_st_info.set(f"Info: {entry.info_file or '-'}")
            self.var_st_year.set(f"Year: {entry.year or '0'}")
            self.var_st_players.set(f"Players: {entry.players or '0'}")
            self.var_st_chipset.set(f"Chipset: {entry.chipset or '-'}")

        def _on_load_csv(self) -> None:
            chosen = filedialog.askopenfilename(
                parent=self.root,
                title="Open iGame CSV",
                filetypes=[("iGame CSV files", "*.csv"), ("All files", "*.*")],
            )
            if not chosen:
                return
            self._load_csv_file(Path(chosen))

        def _load_csv_file(self, path: Path) -> None:
            try:
                loaded = load_igame_csv(path)
            except (CSVFormatError, OSError) as exc:
                messagebox.showerror("Load CSV Error", str(exc), parent=self.root)
                return

            self.csv_path = path
            self.entries = loaded
            self.undo_stack.clear()
            self.fixed_once = False
            self.dirty = False
            self.var_short_names.set(False)
            self.var_show_dupes.set(False)
            self.var_show_unknown.set(False)
            self.var_case.set(CaseMode.ORIGINAL.label)
            self._refresh_table()

        def _on_fix_list(self, force_update: bool = False) -> None:
            if not self.entries:
                return

            use_extended = self.var_extended.get()
            need_load = force_update or self.db is None or (use_extended and self.ext_db is None)
            if not need_load:
                self._apply_fix_with_loaded_db()
                return

            # Load or download IG_Data.dat, genres, and optional WHDLoad_Database.json on a worker thread
            progress = tk.Toplevel(self.root)
            progress.title("Database")
            progress.resizable(False, False)
            progress.transient(self.root)
            progress.grab_set()
            var_prog = tk.StringVar(value="Preparing databases...")
            lbl = ttk.Label(progress, textvariable=var_prog, width=48, anchor="center", padding=(16, 14))
            lbl.pack()
            bar = ttk.Progressbar(progress, mode="indeterminate", length=320)
            bar.pack(padx=20, pady=(0, 14))
            bar.start(12)
            progress.update_idletasks()
            px = self.root.winfo_rootx() + (self.root.winfo_width() - progress.winfo_width()) // 2
            py = self.root.winfo_rooty() + (self.root.winfo_height() - progress.winfo_height()) // 2
            progress.geometry(f"+{max(0, px)}+{max(0, py)}")

            result_q: queue.Queue[tuple[str, Any]] = queue.Queue()

            def _fmt_bytes(num_bytes: int) -> str:
                if num_bytes >= 1024 * 1024:
                    return f"{num_bytes / (1024 * 1024):.1f} MB"
                if num_bytes >= 1024:
                    return f"{num_bytes / 1024:.1f} KB"
                return f"{num_bytes} B"

            def on_progress(
                filename: str, stage: str, downloaded: int, total: int | None
            ) -> None:
                result_q.put(("progress", (filename, stage, downloaded, total)))

            def worker() -> None:
                try:
                    files = ensure_database_files(
                        data_dir=self.data_dir,
                        include_extended=use_extended,
                        force_update=force_update,
                        offline=False,
                        on_progress=on_progress,
                    )
                    result_q.put(("stage", "Loading databases into memory..."))
                    db = load_database(files.db_path)
                    genres = load_genres(files.genres_path, include_unknown=True)
                    ext_db = (
                        load_extended_database(files.extended_db_path)
                        if (use_extended and files.extended_db_path is not None)
                        else None
                    )
                    result_q.put(("ok", (files, db, genres, ext_db)))
                except (DatabaseError, OSError) as exc:
                    result_q.put(("err", str(exc)))

            threading.Thread(target=worker, daemon=True).start()

            def poll() -> None:
                while True:
                    try:
                        status, payload = result_q.get_nowait()
                    except queue.Empty:
                        self.root.after(40, poll)
                        return

                    if status == "progress":
                        filename, stage, downloaded, total = payload
                        if stage == "start":
                            bar.stop()
                            bar.configure(mode="indeterminate")
                            bar.start(12)
                            var_prog.set(f"Downloading {filename}...")
                        elif stage == "chunk":
                            if total:
                                bar.stop()
                                bar.configure(mode="determinate", maximum=total, value=downloaded)
                                pct = min(100, int(downloaded * 100 / total))
                                var_prog.set(
                                    f"Downloading {filename}... "
                                    f"{_fmt_bytes(downloaded)} / {_fmt_bytes(total)} ({pct}%)"
                                )
                            else:
                                var_prog.set(f"Downloading {filename}... {_fmt_bytes(downloaded)}")
                        elif stage == "done":
                            if total:
                                bar.stop()
                                bar.configure(mode="determinate", maximum=total, value=total)
                            var_prog.set(f"Downloaded {filename} ({_fmt_bytes(downloaded)})")
                        continue

                    if status == "stage":
                        bar.stop()
                        bar.configure(mode="indeterminate")
                        bar.start(12)
                        var_prog.set(payload)
                        continue

                    bar.stop()
                    progress.destroy()
                    if status == "err":
                        messagebox.showerror("Database Error", payload, parent=self.root)
                        return

                    files, db, genres, ext_db = payload
                    self.db_files = files
                    self.db = db
                    self.genres = genres
                    if ext_db is not None:
                        self.ext_db = ext_db
                    if files.warning:
                        messagebox.showwarning("Database Warning", files.warning, parent=self.root)
                    self._apply_fix_with_loaded_db()
                    return

            self.root.after(40, poll)

        def _apply_fix_with_loaded_db(self) -> None:
            assert self.db is not None
            self._push_undo()
            ext_db = self.ext_db if self.var_extended.get() else None
            report = fix_list(self.entries, self.db, extended_db=ext_db)
            self.fixed_once = True
            self.dirty = True
            self._refresh_table()
            messagebox.showinfo(
                "Fix List Complete",
                f"Total entries: {report.total}\n"
                f"Matched: {report.matched}\n"
                f"Extended metadata (Year/Players/Chipset): {report.enriched}\n"
                f"Unknown: {report.unknown}\n"
                f"Duplicates: {report.duplicates}",
                parent=self.root,
            )

        def _on_save_csv(self) -> None:
            if not self.entries:
                return

            target: Path | None = None
            if self.csv_path is not None and self.csv_path.exists():
                ans = messagebox.askyesnocancel(
                    "Save CSV",
                    f"Overwrite existing file?\n{self.csv_path}\n\nSelect 'No' to save as a new file.",
                    parent=self.root,
                )
                if ans is None:
                    return
                if ans:
                    target = self.csv_path

            if target is None:
                chosen = filedialog.asksaveasfilename(
                    parent=self.root,
                    title="Save iGame CSV",
                    defaultextension=".csv",
                    initialfile=(self.csv_path.name if self.csv_path else "gameslist.csv"),
                    filetypes=[("iGame CSV files", "*.csv"), ("All files", "*.*")],
                )
                if not chosen:
                    return
                target = Path(chosen)
                if target.suffix.lower() != ".csv":
                    target = target.with_suffix(".csv")

            try:
                count = save_igame_csv(
                    self.entries,
                    target,
                    short_names=self.var_short_names.get(),
                    case_mode=self._current_case_mode(),
                    keep_data=self.var_keep_data.get(),
                )
            except OSError as exc:
                messagebox.showerror("Save CSV Error", str(exc), parent=self.root)
                return

            self.csv_path = target
            self.dirty = False
            self._update_window_title()
            messagebox.showinfo(
                "Saved",
                f"Saved {count} entries to:\n{target}\n(Amiga ISO-8859-1, LF line endings)",
                parent=self.root,
            )

        def _on_export_genres(self) -> None:
            if self.db_files is None:
                return
            initial_dir = str(self.csv_path.parent) if self.csv_path else None
            chosen = filedialog.asksaveasfilename(
                parent=self.root,
                title="Export Amiga genres file",
                initialdir=initial_dir,
                initialfile="genres",
                filetypes=[("All files", "*.*")],
            )
            if not chosen:
                return
            try:
                genres_raw = load_genres(self.db_files.genres_path, include_unknown=False)
                count = save_genres_amiga(genres_raw, chosen)
            except (DatabaseError, OSError) as exc:
                messagebox.showerror("Export Genres Error", str(exc), parent=self.root)
                return
            messagebox.showinfo(
                "Genres Exported", f"Exported {count} genres to:\n{chosen}", parent=self.root
            )

        def _on_edit_selected(self) -> None:
            sel = self.tree.selection()
            if not sel:
                return
            entry_idx = int(sel[0])
            entry = self.entries[entry_idx]

            # Populate genres from local cache if available even before clicking Fix List
            if len(self.genres) <= 1:
                try:
                    files = ensure_database_files(data_dir=self.data_dir, offline=True)
                    self.db_files = files
                    self.genres = load_genres(files.genres_path, include_unknown=True)
                except DatabaseError:
                    pass

            dlg = EditDialog(self.root, entry, self.genres)
            self.root.wait_window(dlg)
            if dlg.result is None:
                return

            self._push_undo()
            entry.name = dlg.result["name"]
            entry.short_name = dlg.result["short_name"]
            entry.slave = dlg.result["slave"]
            entry.genre = dlg.result["genre"]
            entry.year = dlg.result["year"]
            entry.players = dlg.result["players"]
            entry.chipset = dlg.result["chipset"]
            self.dirty = True
            self._refresh_table(keep_selection_entry_idx=entry_idx)

        def _on_quick_tag(self) -> None:
            sel = self.tree.selection()
            if not sel:
                messagebox.showinfo(
                    "Quick Tag", "Select one or more games first.", parent=self.root
                )
                return

            tag = simpledialog.askstring(
                "Quick Tag",
                f"Enter tag to append to {len(sel)} selected game(s):",
                parent=self.root,
            )
            if not tag or not tag.strip():
                return

            indices = [int(iid) for iid in sel]
            self._push_undo()
            apply_quick_tag(self.entries, indices, tag)
            self.dirty = True
            self._refresh_table(keep_selection_entry_idx=indices[0])

        def _on_undo(self) -> None:
            if not self.undo_stack:
                return
            self.entries = self.undo_stack.pop()
            self.dirty = True
            self._refresh_table()

        def _on_clear_list(self) -> None:
            if not self.entries:
                return
            if not messagebox.askyesno("Clear List", "Clear all loaded data?", parent=self.root):
                return
            self.entries.clear()
            self.filtered_indices.clear()
            self.undo_stack.clear()
            self.csv_path = None
            self.fixed_once = False
            self.dirty = False
            self.var_search.set("")
            self.var_show_dupes.set(False)
            self.var_show_unknown.set(False)
            self.var_short_names.set(False)
            self.var_case.set(CaseMode.ORIGINAL.label)
            self._refresh_table()

        def _on_help(self) -> None:
            win = tk.Toplevel(self.root)
            win.title("Help")
            win.geometry("560x500")
            win.transient(self.root)

            frame = ttk.Frame(win, padding=8)
            frame.pack(fill="both", expand=True)
            txt = tk.Text(frame, wrap="word", padx=8, pady=8)
            sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
            txt.configure(yscrollcommand=sb.set)
            txt.insert("1.0", HELP_TEXT)
            txt.configure(state="disabled")
            txt.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")

            ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 8))
            win.bind("<Escape>", lambda _e: win.destroy())

        def _on_close(self) -> None:
            if self.dirty:
                if not messagebox.askyesno(
                    "Exit", "You have unsaved changes. Quit anyway?", parent=self.root
                ):
                    return
            self.root.destroy()

    def _show_splash(root: tk.Tk, duration_ms: int) -> None:
        """Display a centered borderless splash screen before revealing the main window."""
        root.withdraw()
        splash = tk.Toplevel(root)
        splash.overrideredirect(True)
        try:
            splash.attributes("-topmost", True)
        except tk.TclError:
            pass

        bg = "#c8c8c8"
        black = "#000000"
        white = "#ffffff"

        outer = tk.Frame(splash, bg=black, bd=0, padx=2, pady=2)
        outer.pack(fill="both", expand=True)
        inner = tk.Frame(outer, bg=white, bd=0, padx=1, pady=1)
        inner.pack(fill="both", expand=True)
        card = tk.Frame(inner, bg=bg, padx=28, pady=22)
        card.pack(fill="both", expand=True)

        header = tk.Frame(card, bg=black, padx=18, pady=10)
        header.pack(fill="x", pady=(0, 14))
        tk.Label(
            header,
            text=APP_NAME,
            bg=black,
            fg=white,
            font=("TkDefaultFont", 18, "bold"),
        ).pack()

        tk.Label(
            card,
            text=f"v{__version__}  •  {APP_AUTHOR}",
            bg=bg,
            fg=black,
            font=("TkDefaultFont", 11, "bold"),
        ).pack(pady=(0, 10))
        tk.Frame(card, bg=white, height=1).pack(fill="x")
        tk.Frame(card, bg=black, height=1).pack(fill="x", pady=(0, 10))
        tk.Label(
            card,
            text="Commodore Amiga iGame v2.x CSV & Metadata Manager",
            bg=bg,
            fg=black,
            font=("TkDefaultFont", 10),
        ).pack()
        tk.Label(
            card,
            text=ORIGINAL_AUTHOR_CREDIT,
            bg=bg,
            fg=black,
            font=("TkDefaultFont", 9),
        ).pack(pady=(6, 14))
        tk.Label(
            card,
            text="Click or press any key to continue...",
            bg=bg,
            fg=black,
            font=("TkDefaultFont", 8),
        ).pack()

        splash.update_idletasks()
        w = splash.winfo_reqwidth()
        h = splash.winfo_reqheight()
        x = (splash.winfo_screenwidth() - w) // 2
        y = (splash.winfo_screenheight() - h) // 2
        splash.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        splash.update()

        closed = False

        def finish(_event: object = None) -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            if splash.winfo_exists():
                splash.destroy()
            root.deiconify()
            root.lift()
            try:
                root.focus_force()
            except tk.TclError:
                pass

        splash.bind("<Button-1>", finish)
        splash.bind("<Key>", finish)
        splash.focus_set()
        root.after(duration_ms, finish)

    root = tk.Tk()
    if splash_ms > 0:
        _show_splash(root, splash_ms)
    IGToolApp(root, csv_path=initial_csv, cache_dir=data_dir)
    root.mainloop()
    return 0


def main() -> int:
    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
