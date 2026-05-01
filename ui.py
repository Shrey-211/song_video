"""
Particle Music Visualizer — desktop UI
Launches main.py with the correct arguments based on user selections.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

MUSIC_DIR = "music"

PATTERNS: list[tuple[int, str, str]] = [
    (1, "Lyric Circle", "Radial bars · cyan → pink · slow / sad / ballads"),
    (2, "EDM Drop",     "Mirror bars · neon · EDM / electronic / dance"),
    (3, "Calm Wave",    "Smooth wave · warm amber · lo-fi / acoustic / chill"),
    (4, "Stardust",     "Starfield · radial bars · ambient / orchestral / cinematic"),
]

# ── Palette ───────────────────────────────────────────────────────────────────
BG       = "#0b0b1a"
BG_CARD  = "#13132b"
BG_SEL   = "#1e1e40"
FG       = "#d0d8ff"
FG_DIM   = "#5a6080"
ACCENT   = "#6a6aff"
ACCENT_H = "#8888ff"
PINK     = "#ff70a8"
PINK_H   = "#ff90c0"
GREEN    = "#4ee09a"
BORDER   = "#2a2a50"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _normalise(stem: str) -> str:
    s = stem.lower()
    s = re.sub(r"[^a-z0-9\s_]", "", s)
    s = re.sub(r"[\s_]+", " ", s).strip()
    return s


def find_lrc_for(audio_path: str) -> str | None:
    folder = os.path.dirname(audio_path) or "."
    norm = _normalise(os.path.splitext(os.path.basename(audio_path))[0])
    try:
        for name in os.listdir(folder):
            if name.lower().endswith(".lrc") and _normalise(os.path.splitext(name)[0]) == norm:
                return os.path.join(folder, name)
    except OSError:
        pass
    return None


def scan_music_folder() -> list[str]:
    if not os.path.isdir(MUSIC_DIR):
        return []
    return [
        os.path.join(MUSIC_DIR, f)
        for f in sorted(os.listdir(MUSIC_DIR))
        if f.lower().endswith((".mp3", ".wav", ".ogg", ".flac"))
    ]


# ── Widgets ───────────────────────────────────────────────────────────────────

class _HoverButton(tk.Button):
    """Button that changes background on hover."""
    def __init__(self, parent: tk.Widget, hover_bg: str, **kw: object) -> None:
        super().__init__(parent, **kw)          # type: ignore[arg-type]
        self._normal_bg: str = str(kw.get("bg", BG_CARD))
        self._hover_bg = hover_bg
        self.bind("<Enter>", lambda _: self.config(bg=self._hover_bg))
        self.bind("<Leave>", lambda _: self.config(bg=self._normal_bg))


class _Section(tk.Frame):
    """Labelled card section."""
    def __init__(self, parent: tk.Widget, title: str) -> None:
        super().__init__(parent, bg=BG_CARD, bd=0)
        header = tk.Frame(self, bg=BG_CARD)
        header.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(header, text=title, font=("Segoe UI", 8, "bold"),
                 bg=BG_CARD, fg=ACCENT).pack(side="left")
        self.body = tk.Frame(self, bg=BG_CARD)
        self.body.pack(fill="x", padx=14, pady=(0, 12))


# ── Main application ──────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Particle Music Visualizer")
        self.configure(bg=BG)
        self.resizable(False, False)

        self._song_var    = tk.StringVar()
        self._lrc_var     = tk.StringVar()
        self._pattern_var = tk.IntVar(value=1)

        self._setup_ttk_style()
        self._build()
        self._center(2560, 1440)
        self._refresh_songs()

    def _setup_ttk_style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("dark.Horizontal.TProgressbar",
                        troughcolor=BG_CARD, background=ACCENT,
                        bordercolor=BG_CARD, lightcolor=ACCENT, darkcolor=ACCENT)
        style.configure("TScrollbar", troughcolor=BG_CARD,
                        background=BORDER, bordercolor=BG_CARD,
                        arrowcolor=FG_DIM)

    def _center(self, w: int, h: int) -> None:
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    # ── Build layout ─────────────────────────────────────────────────────────

    def _build(self) -> None:
        # Title bar
        title_bar = tk.Frame(self, bg=BG_CARD, pady=0)
        title_bar.pack(fill="x")
        tk.Canvas(title_bar, height=3, bg=ACCENT, bd=0, highlightthickness=0).pack(fill="x")
        inner = tk.Frame(title_bar, bg=BG_CARD)
        inner.pack(fill="x", padx=24, pady=14)
        tk.Label(inner, text="Particle Music Visualizer",
                 font=("Segoe UI", 16, "bold"), bg=BG_CARD, fg=FG).pack(side="left")
        tk.Label(inner, text="  choose song · style · action",
                 font=("Segoe UI", 9), bg=BG_CARD, fg=FG_DIM).pack(side="left", pady=(4, 0))

        scroll_canvas = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=scroll_canvas.yview,
                                  style="TScrollbar")
        self._scroll_frame = tk.Frame(scroll_canvas, bg=BG)
        self._scroll_frame.bind(
            "<Configure>",
            lambda e: scroll_canvas.configure(scrollregion=scroll_canvas.bbox("all"))
        )
        scroll_canvas.create_window((0, 0), window=self._scroll_frame, anchor="nw")
        scroll_canvas.configure(yscrollcommand=scrollbar.set)
        scroll_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.bind_all("<MouseWheel>",
                      lambda e: scroll_canvas.yview_scroll(-1 * (e.delta // 120), "units"))

        f = self._scroll_frame
        PAD = {"fill": "x", "padx": 16, "pady": 5}

        self._build_song_section(f, PAD)
        self._build_lyrics_section(f, PAD)
        self._build_pattern_section(f, PAD)
        self._build_action_bar()

    def _build_song_section(self, f: tk.Frame, PAD: dict) -> None:
        sec = _Section(f, "SONG")
        sec.pack(**PAD)

        # Listbox with songs from music/ folder
        lb_frame = tk.Frame(sec.body, bg=BG_CARD)
        lb_frame.pack(fill="x", pady=(0, 6))

        sb = ttk.Scrollbar(lb_frame, orient="vertical", style="TScrollbar")
        self._song_lb = tk.Listbox(
            lb_frame, height=4, bg=BG, fg=FG,
            selectbackground=BG_SEL, selectforeground=FG,
            font=("Segoe UI", 9), bd=0, highlightthickness=0,
            activestyle="none", yscrollcommand=sb.set,
        )
        sb.config(command=self._song_lb.yview)
        self._song_lb.pack(side="left", fill="x", expand=True, ipady=4)
        sb.pack(side="right", fill="y")
        self._song_lb.bind("<<ListboxSelect>>", self._on_song_select)

        # Browse + refresh row
        btn_row = tk.Frame(sec.body, bg=BG_CARD)
        btn_row.pack(fill="x")
        _HoverButton(btn_row, ACCENT_H, text="Browse…", command=self._pick_song,
                     font=("Segoe UI", 9), bg=ACCENT, fg="white",
                     relief="flat", padx=14, pady=5,
                     cursor="hand2").pack(side="left", padx=(0, 6))
        _HoverButton(btn_row, BG_SEL, text="↺ Refresh", command=self._refresh_songs,
                     font=("Segoe UI", 9), bg=BG, fg=FG_DIM,
                     relief="flat", padx=10, pady=5,
                     cursor="hand2").pack(side="left")
        self._selected_label = tk.Label(btn_row, text="No song selected",
                                        font=("Segoe UI", 8), bg=BG_CARD, fg=FG_DIM)
        self._selected_label.pack(side="right")

    def _build_lyrics_section(self, f: tk.Frame, PAD: dict) -> None:
        sec = _Section(f, "LYRICS")
        sec.pack(**PAD)

        top = tk.Frame(sec.body, bg=BG_CARD)
        top.pack(fill="x", pady=(0, 4))
        self._lrc_status = tk.Label(top, text="—", font=("Segoe UI", 9),
                                    bg=BG_CARD, fg=FG_DIM)
        self._lrc_status.pack(side="left")

        _HoverButton(sec.body, BG_SEL, text="Browse for .lrc…", command=self._pick_lrc,
                     font=("Segoe UI", 9), bg=BG, fg=FG_DIM,
                     relief="flat", padx=10, pady=4,
                     cursor="hand2").pack(anchor="w")

    def _build_pattern_section(self, f: tk.Frame, PAD: dict) -> None:
        sec = _Section(f, "VISUAL STYLE")
        sec.pack(**PAD)

        for pid, pname, pdesc in PATTERNS:
            row = tk.Frame(sec.body, bg=BG_CARD)
            row.pack(fill="x", pady=3)
            tk.Radiobutton(
                row, variable=self._pattern_var, value=pid,
                font=("Segoe UI", 10, "bold"),
                bg=BG_CARD, fg=FG, selectcolor=BG,
                activebackground=BG_CARD, activeforeground=ACCENT,
                text=f"  {pname}",
                cursor="hand2",
            ).pack(side="left")
            tk.Label(row, text=f"   {pdesc}",
                     font=("Segoe UI", 8), bg=BG_CARD, fg=FG_DIM).pack(side="left")

    def _build_action_bar(self) -> None:
        bar = tk.Frame(self, bg=BG_CARD, pady=0)
        bar.pack(fill="x", side="bottom")
        tk.Canvas(bar, height=1, bg=BORDER, bd=0, highlightthickness=0).pack(fill="x")
        btns = tk.Frame(bar, bg=BG_CARD)
        btns.pack(pady=14, padx=20, anchor="center")

        _HoverButton(btns, ACCENT_H,
                     text="  ▶   Play  ",
                     command=self._play,
                     font=("Segoe UI", 12, "bold"),
                     bg=ACCENT, fg="white", relief="flat",
                     padx=28, pady=10, cursor="hand2",
                     ).pack(side="left", padx=(0, 10))

        _HoverButton(btns, PINK_H,
                     text="  ⬇   Export MP4  ",
                     command=self._export,
                     font=("Segoe UI", 12, "bold"),
                     bg=PINK, fg="white", relief="flat",
                     padx=28, pady=10, cursor="hand2",
                     ).pack(side="left")

    # ── Logic ────────────────────────────────────────────────────────────────

    def _refresh_songs(self) -> None:
        self._songs = scan_music_folder()
        self._song_lb.delete(0, tk.END)
        for path in self._songs:
            self._song_lb.insert(tk.END, f"  {os.path.basename(path)}")
        if self._songs and not self._song_var.get():
            self._song_lb.select_set(0)
            self._set_song(self._songs[0])

    def _on_song_select(self, _event: object) -> None:
        sel = self._song_lb.curselection()
        if sel and self._songs:
            self._set_song(self._songs[sel[0]])

    def _set_song(self, path: str) -> None:
        self._song_var.set(path)
        name = os.path.basename(path)
        self._selected_label.config(text=name, fg=FG)
        lrc = find_lrc_for(path)
        if lrc:
            self._lrc_var.set(lrc)
            self._lrc_status.config(
                text=f"✓  {os.path.basename(lrc)}", fg=GREEN)
        else:
            self._lrc_var.set("")
            self._lrc_status.config(
                text="No .lrc found  (optional — browse to add one)", fg=FG_DIM)

    def _pick_song(self) -> None:
        path = filedialog.askopenfilename(
            title="Select audio file",
            filetypes=[("Audio", "*.mp3 *.wav *.ogg *.flac"), ("All files", "*.*")],
        )
        if path:
            if path not in self._songs:
                self._songs.append(path)
                self._song_lb.insert(tk.END, f"  {os.path.basename(path)}")
            idx = self._songs.index(path)
            self._song_lb.select_clear(0, tk.END)
            self._song_lb.select_set(idx)
            self._song_lb.see(idx)
            self._set_song(path)

    def _pick_lrc(self) -> None:
        path = filedialog.askopenfilename(
            title="Select lyrics file",
            filetypes=[("LRC lyrics", "*.lrc"), ("All files", "*.*")],
        )
        if path:
            self._lrc_var.set(path)
            self._lrc_status.config(text=f"✓  {os.path.basename(path)}", fg=GREEN)

    def _validate(self) -> bool:
        if not self._song_var.get():
            messagebox.showwarning("No song selected", "Please select an audio file first.")
            return False
        if not os.path.isfile(self._song_var.get()):
            messagebox.showerror("File not found", f"Cannot find:\n{self._song_var.get()}")
            return False
        return True

    def _build_cmd(self, export: bool) -> list[str]:
        cmd = [sys.executable, "main.py",
               "--song", self._song_var.get(),
               "--pattern", str(self._pattern_var.get())]
        lrc = self._lrc_var.get()
        if lrc and os.path.isfile(lrc):
            cmd += ["--lrc", lrc]
        if export:
            cmd.append("--export")
        return cmd

    def _play(self) -> None:
        if not self._validate():
            return
        subprocess.Popen(self._build_cmd(export=False))

    def _export(self) -> None:
        if not self._validate():
            return
        if shutil.which("ffmpeg") is None:
            messagebox.showerror(
                "ffmpeg not found",
                "ffmpeg is required to export video.\n\n"
                "Install it with:\n  winget install ffmpeg\n\nThen restart the app.",
            )
            return

        win = tk.Toplevel(self)
        win.title("Exporting…")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.geometry("400x160")
        win.grab_set()
        win.protocol("WM_DELETE_WINDOW", lambda: None)  # block closing during export

        song_name = os.path.basename(self._song_var.get())
        tk.Label(win, text="Exporting video…",
                 font=("Segoe UI", 12, "bold"), bg=BG, fg=FG).pack(pady=(22, 4))
        tk.Label(win, text=song_name,
                 font=("Segoe UI", 9), bg=BG, fg=FG_DIM).pack()
        pb = ttk.Progressbar(win, mode="indeterminate", length=340,
                             style="dark.Horizontal.TProgressbar")
        pb.pack(pady=14)
        pb.start(10)

        def _run() -> None:
            result = subprocess.run(self._build_cmd(export=True))
            pb.stop()
            win.destroy()
            if result.returncode == 0:
                stem = os.path.splitext(os.path.basename(self._song_var.get()))[0]
                out = os.path.abspath(f"{stem}.mp4")
                messagebox.showinfo("Export complete ✓", f"Saved to:\n{out}")
            else:
                messagebox.showerror("Export failed",
                                     "Something went wrong.\nCheck the terminal for details.")

        threading.Thread(target=_run, daemon=True).start()


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
