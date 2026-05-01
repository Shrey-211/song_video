## Learned User Preferences

- Prefers simple, classic music-visualizer aesthetics (similar to early Windows Media Player) over busy or chaotic visuals.
- For this particle visualizer, prefers a 1080p-sized window and smaller particle scale.
- Does not want an on-screen timer on visualization templates.
- For beat-driven / EDM-style visuals, prefers brighter colors and subtle ambient background motion (e.g. falling particles) while keeping the overall look calm.
- Wants a simple UI that mirrors the terminal flow: choose audio (and lyrics folder where relevant), pick visualization pattern/style, then preview or export.

## Learned Workspace Facts

- Python project for music-driven particle visualization: uses a virtual environment, `requirements.txt`, and a `music` folder for audio and lyric (`.lrc`) assets.
- Offers multiple selectable visualization patterns aimed at different genres (e.g. lyrical/slow songs vs EDM); synced lyrics via `.lrc` remain central for lyric-focused tracks.
- Includes video export with audio and a terminal-run pipeline that discovers media in the workspace and prompts for playback vs. saving final output.
- Machine has an NVIDIA RTX 4050 (6 GB VRAM). Prefer GPU-accelerated paths (NVENC via ffmpeg `h264_nvenc`) for video export, with CPU fallback.
