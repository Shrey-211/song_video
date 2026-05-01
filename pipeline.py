"""
Interactive pipeline: scan music/, let the user pick a song and action,
then launch main.py accordingly.
"""
import os
import shutil
import subprocess
import sys

MUSIC_DIR = "music"
AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".flac")

# ── Helpers ──────────────────────────────────────────────────────────────────


def hr(char: str = "─", width: int = 50) -> None:
    print(f"  {char * width}")


def find_audio_files() -> list[str]:
    if not os.path.isdir(MUSIC_DIR):
        os.makedirs(MUSIC_DIR, exist_ok=True)
        return []
    return [
        os.path.join(MUSIC_DIR, f)
        for f in sorted(os.listdir(MUSIC_DIR))
        if f.lower().endswith(AUDIO_EXTS)
    ]


def _normalise(stem: str) -> str:
    """Lowercase, strip ALL non-alphanumeric chars, collapse spaces/underscores."""
    import re
    s = stem.lower()
    s = re.sub(r"[^a-z0-9\s_]", "", s)    # remove apostrophes, curly quotes, etc.
    s = re.sub(r"[\s_]+", " ", s).strip()  # underscores + spaces → single space
    return s


def find_lrc_for(audio_path: str) -> str | None:
    folder = os.path.dirname(audio_path)
    audio_stem = os.path.splitext(os.path.basename(audio_path))[0]
    audio_norm = _normalise(audio_stem)

    for name in os.listdir(folder):
        if not name.lower().endswith(".lrc"):
            continue
        lrc_stem = os.path.splitext(name)[0]
        if _normalise(lrc_stem) == audio_norm:
            return os.path.join(folder, name)
    return None


def count_lrc_lines(lrc_path: str) -> int:
    count = 0
    try:
        with open(lrc_path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.strip() and line.strip().startswith("["):
                    count += 1
    except OSError:
        pass
    return count


def ask(prompt: str, valid: list[str]) -> str:
    while True:
        ans = input(prompt).strip().lower()
        if ans in valid:
            return ans
        print(f"  Please enter one of: {', '.join(valid)}")


# ── Main ─────────────────────────────────────────────────────────────────────


def main() -> None:
    print()
    hr("═")
    print("   Particle Music Visualizer  —  Pipeline")
    hr("═")
    print()

    # ── Scan music folder ────────────────────────────────────────────────────
    print(f"  Scanning {MUSIC_DIR}/ ...")
    audio_files = find_audio_files()

    if not audio_files:
        print()
        print(f"  No audio files found in '{MUSIC_DIR}/'.")
        print(f"  Drop in a .mp3 / .wav / .ogg / .flac file and run again.")
        print()
        input("  Press Enter to exit...")
        sys.exit(0)

    print()
    hr()
    print(f"  Found {len(audio_files)} audio file(s):\n")
    for i, af in enumerate(audio_files, 1):
        name = os.path.basename(af)
        lrc = find_lrc_for(af)
        if lrc:
            lines = count_lrc_lines(lrc)
            tag = f"✓ lyrics ({lines} lines)"
        else:
            tag = "  no lyrics"
        print(f"  [{i}]  {name}")
        print(f"        {tag}")
    hr()

    # ── Select song if multiple ──────────────────────────────────────────────
    if len(audio_files) == 1:
        selected = audio_files[0]
    else:
        print()
        while True:
            raw = input(f"  Select song [1–{len(audio_files)}]: ").strip()
            if raw.isdigit() and 1 <= int(raw) <= len(audio_files):
                selected = audio_files[int(raw) - 1]
                break
            print("  Invalid choice — try again.")

    lrc_path = find_lrc_for(selected)

    print()
    hr()
    print(f"  Song   :  {os.path.basename(selected)}")
    if lrc_path:
        lines = count_lrc_lines(lrc_path)
        print(f"  Lyrics :  {os.path.basename(lrc_path)}  ({lines} lines)")
    else:
        print(f"  Lyrics :  none  (add a .lrc file next to the song to enable)")
    hr()

    # ── Pick visual pattern ───────────────────────────────────────────────────
    print()
    hr()
    print("  Visual pattern:\n")
    patterns = [
        ("1", "Lyric Circle", "Radial bars · cyan→pink · slow / sad / ballads"),
        ("2", "EDM Drop",     "Mirror bars · neon · EDM / electronic / dance"),
        ("3", "Calm Wave",    "Smooth wave · warm amber · lo-fi / acoustic / chill"),
        ("4", "Stardust",     "Starfield · radial bars · ambient / orchestral / cinematic"),
    ]
    for pid, pname, pdesc in patterns:
        print(f"  [{pid}]  {pname:<16}  {pdesc}")
    hr()
    print()
    pattern_choice = ask("  Select pattern [1–4]: ", ["1", "2", "3", "4"])

    # ── Pick action ──────────────────────────────────────────────────────────
    print()
    hr()
    print("  What would you like to do?\n")
    print("  [1]  Play   — open the live visualizer window")
    print("  [2]  Export — render full MP4 with audio  (needs ffmpeg)")
    print()

    action = ask("  Your choice [1/2]: ", ["1", "2"])

    # ── Validate ffmpeg for export ───────────────────────────────────────────
    if action == "2" and shutil.which("ffmpeg") is None:
        print()
        print("  ffmpeg not found — it is required to export video.")
        print()
        if shutil.which("winget"):
            ans = ask("  Install ffmpeg automatically via winget? [y/n]: ", ["y", "n"])
            if ans == "y":
                print()
                print("  Running: winget install --id Gyan.FFmpeg -e --accept-source-agreements ...")
                result = subprocess.run(
                    ["winget", "install", "--id", "Gyan.FFmpeg", "-e",
                     "--accept-source-agreements", "--accept-package-agreements"],
                    check=False,
                )
                # winget returns non-zero when "already installed / no upgrade" — that's still OK
                already_installed = result.returncode != 0 and result.returncode != 1

                if result.returncode == 1:
                    # Hard failure (code 1 = true error)
                    print()
                    print("  winget install failed. Download manually:")
                    print("  https://ffmpeg.org/download.html  →  add bin/ to PATH, then re-run.")
                    print()
                    input("  Press Enter to exit...")
                    sys.exit(1)

                if already_installed:
                    print("  ffmpeg is already installed — locating it ...")

                # Patch PATH in this process so shutil.which can find it without a restart.
                # winget puts symlinks in:  %LOCALAPPDATA%\Microsoft\WinGet\Links
                local_app = os.environ.get("LOCALAPPDATA", "")
                search_dirs = [
                    os.path.join(local_app, "Microsoft", "WinGet", "Links"),
                    os.path.join(local_app, "Microsoft", "WinGet", "Packages"),
                    r"C:\Program Files\ffmpeg\bin",
                    r"C:\ffmpeg\bin",
                ]
                for search_root in search_dirs:
                    if not os.path.isdir(search_root):
                        continue
                    for root, _dirs, files in os.walk(search_root):
                        if "ffmpeg.exe" in files:
                            os.environ["PATH"] = root + os.pathsep + os.environ["PATH"]
                            break
                    if shutil.which("ffmpeg"):
                        break

                if shutil.which("ffmpeg") is None:
                    print()
                    print("  ffmpeg is installed but could not be located automatically.")
                    print("  Open a new terminal and run run.bat again — it will be on PATH.")
                    print()
                    input("  Press Enter to exit...")
                    sys.exit(0)

                print("  ffmpeg ready!")
            else:
                print()
                print("  Download ffmpeg from https://ffmpeg.org/download.html")
                print("  Add the bin/ folder to your PATH, then re-run.")
                print()
                input("  Press Enter to exit...")
                sys.exit(1)
        else:
            print("  Download ffmpeg from: https://ffmpeg.org/download.html")
            print("  Add its bin/ folder to your system PATH, then re-run.")
            print()
            input("  Press Enter to exit...")
            sys.exit(1)

    # ── Launch ───────────────────────────────────────────────────────────────
    print()
    hr()

    cmd = [sys.executable, "main.py", "--song", selected, "--pattern", pattern_choice]
    if action == "2":
        cmd.append("--export")

    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as exc:
        print(f"\n  Process exited with code {exc.returncode}.")

    print()
    if action == "2":
        stem = os.path.splitext(os.path.basename(selected))[0]
        out = os.path.abspath(f"{stem}.mp4")
        if os.path.isfile(out):
            print(f"  Saved: {out}")
    input("  Press Enter to exit...")


if __name__ == "__main__":
    main()
