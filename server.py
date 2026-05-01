"""
Particle Music Visualizer — web server
Serves the node-based UI and delegates play/export to main.py.
"""
import os
import re
import subprocess
import sys
import threading
import uuid
import webbrowser
from typing import Optional

from flask import Flask, jsonify, render_template, request, Response
import tkinter
from tkinter import filedialog

app = Flask(__name__)
MUSIC_DIR = "music"

# ── Job store for export progress ─────────────────────────────────────────────
_jobs: dict[str, dict] = {}   # job_id → {status, message, returncode}


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise(stem: str) -> str:
    s = stem.lower()
    s = re.sub(r"[^a-z0-9\s_]", "", s)
    s = re.sub(r"[\s_]+", " ", s).strip()
    return s


def _find_lrc(audio_path: str) -> Optional[str]:
    folder = os.path.dirname(audio_path) or "."
    norm = _normalise(os.path.splitext(os.path.basename(audio_path))[0])
    try:
        for name in os.listdir(folder):
            if name.lower().endswith(".lrc") and _normalise(os.path.splitext(name)[0]) == norm:
                return os.path.join(folder, name)
    except OSError:
        pass
    return None


def _build_cmd(song: str, pattern: int, lrc: Optional[str], export: bool) -> list[str]:
    cmd = [sys.executable, "main.py", "--song", song, "--pattern", str(pattern)]
    if lrc and os.path.isfile(lrc):
        cmd += ["--lrc", lrc]
    if export:
        cmd.append("--export")
    return cmd


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/api/browse")
def api_browse() -> Response:
    """Open a native OS file-picker and return the chosen audio path."""
    root = tkinter.Tk()
    root.withdraw()
    root.wm_attributes("-topmost", True)
    path = filedialog.askopenfilename(
        title="Select an audio file",
        filetypes=[
            ("Audio files", "*.mp3 *.wav *.ogg *.flac *.aac *.m4a"),
            ("All files",   "*.*"),
        ],
    )
    root.destroy()
    if not path:
        return jsonify({"path": None})
    lrc = _find_lrc(path)
    return jsonify({
        "path": path,
        "name": os.path.basename(path),
        "lrc":  lrc,
    })


@app.route("/api/songs")
def api_songs() -> Response:
    os.makedirs(MUSIC_DIR, exist_ok=True)
    songs = []
    for name in sorted(os.listdir(MUSIC_DIR)):
        if name.lower().endswith((".mp3", ".wav", ".ogg", ".flac")):
            full = os.path.join(MUSIC_DIR, name)
            lrc  = _find_lrc(full)
            songs.append({
                "name": name,
                "path": full,
                "lrc":  os.path.basename(lrc) if lrc else None,
            })
    return jsonify(songs)


@app.route("/api/play", methods=["POST"])
def api_play() -> Response:
    data    = request.get_json(force=True)
    song    = data.get("song", "")
    pattern = int(data.get("pattern", 1))
    lrc     = data.get("lrc") or None

    if not song or not os.path.isfile(song):
        return jsonify({"error": "Song file not found"}), 400

    subprocess.Popen(_build_cmd(song, pattern, lrc, export=False))
    return jsonify({"status": "launched"})


@app.route("/api/export", methods=["POST"])
def api_export() -> Response:
    data    = request.get_json(force=True)
    song    = data.get("song", "")
    pattern = int(data.get("pattern", 1))
    lrc     = data.get("lrc") or None

    if not song or not os.path.isfile(song):
        return jsonify({"error": "Song file not found"}), 400

    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "running", "message": "Starting…", "returncode": None}

    def _run() -> None:
        cmd = _build_cmd(song, pattern, lrc, export=True)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            _jobs[job_id]["message"] = line.strip() or _jobs[job_id]["message"]
        proc.wait()
        rc = proc.returncode
        _jobs[job_id]["returncode"] = rc
        _jobs[job_id]["status"] = "done" if rc == 0 else "error"
        if rc == 0:
            stem = os.path.splitext(os.path.basename(song))[0]
            _jobs[job_id]["output"] = os.path.abspath(f"{stem}.mp4")

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"job_id": job_id})


@app.route("/api/export/<job_id>")
def api_export_status(job_id: str) -> Response:
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"error": "Unknown job"}), 404
    return jsonify(job)


# ── Entry point ────────────────────────────────────────────────────────────────

def main() -> None:
    port = 5050
    url  = f"http://localhost:{port}"
    print(f"\n  Particle Visualizer — Web UI")
    print(f"  Open: {url}\n")
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
