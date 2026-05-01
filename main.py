import bisect
import colorsys
import math
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Optional, Protocol

import librosa
import numpy as np
import pygame

# ── Constants ────────────────────────────────────────────────────────────────────
MUSIC_DIR = "music"
WIDTH, HEIGHT = 2560, 1440
CX, CY = WIDTH // 2, HEIGHT // 2
FPS = 60
HOP_LENGTH = 512
LYRIC_FADE_MS = 350
LYRIC_MAX_WIDTH = 340


# ── Data types ────────────────────────────────────────────────────────────────────

@dataclass
class AudioData:
    stft: np.ndarray
    sr: int
    total_frames: int
    duration_s: float


@dataclass
class FrameData:
    stft_frame: np.ndarray   # raw STFT column — patterns may call stft_to_bars() themselves
    bars: np.ndarray         # 180 log-spaced normalised bars (default resolution)
    bass: float
    mid: float
    high: float
    progress: float
    elapsed_s: float
    pos_ms: int
    frame_num: int


@dataclass
class Fonts:
    lyric: pygame.font.Font
    next_line: pygame.font.Font
    time_big: pygame.font.Font
    time_small: pygame.font.Font


@dataclass
class LyricLine:
    time_ms: int
    text: str


@dataclass
class LyricState:
    lines: list[LyricLine]
    current_idx: int = field(default=-1)
    fade_start_ms: int = field(default=0)

    def update(self, pos_ms: int) -> bool:
        if not self.lines:
            return False
        times = [ln.time_ms for ln in self.lines]
        idx = bisect.bisect_right(times, pos_ms) - 1
        if idx != self.current_idx:
            self.current_idx = idx
            self.fade_start_ms = pos_ms
            return True
        return False

    @property
    def current_text(self) -> str:
        return self.lines[self.current_idx].text if 0 <= self.current_idx < len(self.lines) else ""

    @property
    def next_text(self) -> str:
        nxt = self.current_idx + 1
        return self.lines[nxt].text if 0 <= nxt < len(self.lines) else ""

    def fade_alpha(self, pos_ms: int) -> int:
        return min(255, int(255 * (pos_ms - self.fade_start_ms) / LYRIC_FADE_MS))


class VisPattern(Protocol):
    name: str
    description: str
    def draw(self, surface: pygame.Surface, fd: FrameData,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None: ...


# ── Audio ─────────────────────────────────────────────────────────────────────────

def load_audio(path: str) -> AudioData:
    y, sr = librosa.load(path)
    stft = np.abs(librosa.stft(y, hop_length=HOP_LENGTH))
    max_val = float(np.max(stft))
    if max_val > 0:
        stft = stft / max_val
    return AudioData(stft=stft, sr=sr, total_frames=stft.shape[1], duration_s=len(y) / sr)


def stft_to_bars(frame: np.ndarray, num_bars: int, gain: float = 3.5) -> np.ndarray:
    n = frame.shape[0]
    indices = np.logspace(0, np.log10(n - 1), num_bars + 1).astype(int)
    out = np.zeros(num_bars)
    for i in range(num_bars):
        lo = indices[i]
        hi = max(lo + 1, indices[i + 1])
        out[i] = float(np.mean(frame[lo:hi]))
    return np.clip(out * gain, 0.0, 1.0)


def stft_to_bars_edm(frame: np.ndarray, num_bars: int) -> np.ndarray:
    """High-gain log-scaled bars for EDM — fills the screen even on quiet passages."""
    n = frame.shape[0]
    indices = np.logspace(0, np.log10(n - 1), num_bars + 1).astype(int)
    out = np.zeros(num_bars)
    for i in range(num_bars):
        lo = indices[i]
        hi = max(lo + 1, indices[i + 1])
        out[i] = float(np.mean(frame[lo:hi]))
    # Log scale compresses dynamics so quiet passages still look active
    out = np.log1p(out * 40.0) / math.log(41.0)
    return np.clip(out, 0.0, 1.0)


def compute_frame_data(audio: AudioData, pos_ms: int, frame_num: int) -> FrameData:
    elapsed_s = pos_ms / 1000.0
    idx = min(int(elapsed_s * audio.sr / HOP_LENGTH), audio.total_frames - 1)
    stft_frame = audio.stft[:, idx]
    bars = stft_to_bars(stft_frame, 180)

    n = stft_frame.shape[0]
    freqs = np.linspace(0, audio.sr / 2, n)

    def band_energy(mask: np.ndarray) -> float:
        raw = float(np.mean(stft_frame[mask])) if mask.any() else 0.0
        return float(math.log1p(raw * 40.0) / math.log(41.0))

    bass = min(1.0, band_energy(freqs < 250))
    mid  = min(1.0, band_energy((freqs >= 250) & (freqs < 4000)))
    high = min(1.0, band_energy(freqs >= 4000))

    return FrameData(
        stft_frame=stft_frame,
        bars=bars,
        bass=bass, mid=mid, high=high,
        progress=min(1.0, elapsed_s / max(audio.duration_s, 1.0)),
        elapsed_s=elapsed_s,
        pos_ms=pos_ms,
        frame_num=frame_num,
    )


# ── Lyrics ────────────────────────────────────────────────────────────────────────

_LRC_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")


def parse_lrc(path: str) -> list[LyricLine]:
    lines: list[LyricLine] = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            m = _LRC_RE.match(raw.strip())
            if m:
                text = m.group(3).strip()
                if text:
                    ms = int((int(m.group(1)) * 60 + float(m.group(2))) * 1000)
                    lines.append(LyricLine(time_ms=ms, text=text))
    return sorted(lines, key=lambda ln: ln.time_ms)


def _normalise_stem(stem: str) -> str:
    s = stem.lower()
    s = re.sub(r"[^a-z0-9\s_]", "", s)
    s = re.sub(r"[\s_]+", " ", s).strip()
    return s


def find_lrc_for(music_path: str) -> Optional[str]:
    folder = os.path.dirname(music_path)
    audio_norm = _normalise_stem(os.path.splitext(os.path.basename(music_path))[0])
    for name in os.listdir(folder):
        if name.lower().endswith(".lrc") and _normalise_stem(os.path.splitext(name)[0]) == audio_norm:
            return os.path.join(folder, name)
    return None


def find_music_file() -> Optional[str]:
    os.makedirs(MUSIC_DIR, exist_ok=True)
    for name in sorted(os.listdir(MUSIC_DIR)):
        if name.lower().endswith((".mp3", ".wav", ".ogg", ".flac")):
            return os.path.join(MUSIC_DIR, name)
    return None


# ── Shared drawing utilities ──────────────────────────────────────────────────────

def format_time(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def angle_to_color(angle_deg: float) -> tuple[int, int, int]:
    hue = (180.0 + angle_deg * 0.42) % 360.0
    r, g, b = colorsys.hsv_to_rgb(hue / 360.0, 1.0, 1.0)
    return (int(r * 255), int(g * 255), int(b * 255))


def wrap_text(font: pygame.font.Font, text: str, max_w: int) -> list[str]:
    words, result, current = text.split(), [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if font.size(candidate)[0] <= max_w:
            current = candidate
        else:
            if current:
                result.append(current)
            current = word
    if current:
        result.append(current)
    return result


def draw_lyric_center(surface: pygame.Surface, fd: FrameData,
                      lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
    if has_lyrics and lyric_state.current_text:
        alpha = lyric_state.fade_alpha(fd.pos_ms)
        wrapped = wrap_text(fonts.lyric, lyric_state.current_text, LYRIC_MAX_WIDTH)
        lh = fonts.lyric.get_linesize()
        y = CY - lh * len(wrapped) // 2 - (fonts.next_line.get_linesize() // 2 if lyric_state.next_text else 0)
        for line in wrapped:
            txt  = fonts.lyric.render(line, True, (170, 210, 255)); txt.set_alpha(alpha)
            glow = fonts.lyric.render(line, True, (40, 80, 200));   glow.set_alpha(alpha // 3)
            for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                surface.blit(glow, glow.get_rect(center=(CX + ox, y + lh // 2 + oy)))
            surface.blit(txt, txt.get_rect(center=(CX, y + lh // 2)))
            y += lh
        if lyric_state.next_text:
            nxt = fonts.next_line.render(lyric_state.next_text, True, (90, 110, 170))
            nxt.set_alpha(min(180, alpha))
            surface.blit(nxt, nxt.get_rect(center=(CX, y + fonts.next_line.get_linesize() // 2 + 4)))


# ── Pattern 1 — Lyric Circle ─────────────────────────────────────────────────────
# Slow / sad / ballad — radial bars + lyrics + progress ring

class Pattern1LyricCircle:
    name = "Lyric Circle"
    description = "Radial bars · cyan→pink · lyrics · slow / sad / ballads"

    _INNER_R   = 210
    _BAR_START = 224
    _BAR_MAX   = 150
    _DOT_R     = 400
    _NUM_DOTS  = 120

    def __init__(self) -> None:
        self._bar_angles = [math.radians(-90.0 + i * 2.0) for i in range(180)]
        self._bar_colors: list[tuple[int, int, int]] = [
            angle_to_color((-90.0 + i * 2.0) % 360.0) for i in range(180)]
        self._dot_pos = [
            (int(CX + math.cos(math.radians(-90.0 + d * 3.0)) * self._DOT_R),
             int(CY + math.sin(math.radians(-90.0 + d * 3.0)) * self._DOT_R))
            for d in range(self._NUM_DOTS)]
        self._dot_colors: list[tuple[int, int, int]] = [
            angle_to_color((-90.0 + d * 3.0) % 360.0) for d in range(self._NUM_DOTS)]
        self._inner_surf = self._build_inner_ring()
        self._glow = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)

    def _build_inner_ring(self) -> pygame.Surface:
        surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        for offset, alpha in [(14, 5), (10, 10), (6, 20), (3, 40)]:
            pygame.draw.circle(surf, (80, 180, 255, alpha), (CX, CY), self._INNER_R + offset, 2 + offset // 2)
        pygame.draw.circle(surf, (120, 205, 255, 230), (CX, CY), self._INNER_R, 2)
        return surf

    def draw(self, surface: pygame.Surface, fd: FrameData,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
        surface.fill((4, 4, 16))

        self._glow.fill((0, 0, 0, 0))
        for i in range(180):
            a = self._bar_angles[i]
            blen = max(3, int(fd.bars[i] * self._BAR_MAX))
            rc, gc, bc = self._bar_colors[i]
            sx = int(CX + math.cos(a) * self._BAR_START)
            sy = int(CY + math.sin(a) * self._BAR_START)
            ex = int(CX + math.cos(a) * (self._BAR_START + blen))
            ey = int(CY + math.sin(a) * (self._BAR_START + blen))
            pygame.draw.line(self._glow, (rc, gc, bc, 35), (sx, sy), (ex, ey), 7)
            pygame.draw.line(self._glow, (rc, gc, bc, 70), (sx, sy), (ex, ey), 4)
            pygame.draw.line(surface, self._bar_colors[i], (sx, sy), (ex, ey), 2)
        surface.blit(self._glow, (0, 0))
        surface.blit(self._inner_surf, (0, 0))

        lit = int(fd.progress * self._NUM_DOTS)
        for d in range(self._NUM_DOTS):
            px, py = self._dot_pos[d]
            if d < lit:
                pygame.draw.circle(surface, self._dot_colors[d], (px, py), 3)
            else:
                pygame.draw.circle(surface, (22, 22, 44), (px, py), 2)

        lyric_state.update(fd.pos_ms)
        draw_lyric_center(surface, fd, lyric_state, fonts, has_lyrics)


# ── Pattern 2 — EDM Drop ─────────────────────────────────────────────────────────
# EDM / electronic / dance — mirror bars + neon + beat rings + burst particles

@dataclass
class _Ring:
    r: float
    alpha: int
    color: tuple[int, int, int]

@dataclass
class _BurstParticle:
    x: float; y: float
    vx: float; vy: float
    life: float
    color: tuple[int, int, int]


class Pattern2EDMDrop:
    name = "EDM Drop"
    description = "Mirror bars · neon · beat rings · EDM / electronic / dance"

    _NUM_BARS = 128
    _BAR_MAX_H = 360
    _PAD = 60

    def __init__(self, rng: np.random.Generator) -> None:
        self._rng = rng
        avail = WIDTH - 2 * self._PAD
        self._bar_w = max(2, (avail - (self._NUM_BARS - 1) * 2) // self._NUM_BARS)
        self._bar_xs = [self._PAD + i * (self._bar_w + 2) for i in range(self._NUM_BARS)]
        self._glow = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self._rings: list[_Ring] = []
        self._particles: list[_BurstParticle] = []
        self._prev_bass = 0.0

    def _neon(self, hue: float) -> tuple[int, int, int]:
        r, g, b = colorsys.hsv_to_rgb(hue % 1.0, 1.0, 1.0)
        return (int(r * 255), int(g * 255), int(b * 255))

    def _spawn_burst(self, color: tuple[int, int, int], n: int = 24) -> None:
        for _ in range(n):
            angle = self._rng.uniform(0, 2 * math.pi)
            speed = self._rng.uniform(3, 9)
            self._particles.append(_BurstParticle(
                x=CX, y=CY,
                vx=math.cos(angle) * speed,
                vy=math.sin(angle) * speed,
                life=1.0, color=color))

    def draw(self, surface: pygame.Surface, fd: FrameData,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
        t = fd.frame_num / FPS
        base_hue = t * 0.05

        surface.fill((2, 2, 8))

        # Beat detection (log-scaled bass, so threshold ~0.35 catches real hits)
        beat = fd.bass > 0.35 and self._prev_bass <= 0.35
        self._prev_bass = fd.bass
        if beat:
            c = self._neon(base_hue + 0.5)
            self._rings.append(_Ring(r=0.0, alpha=200, color=c))
            self._spawn_burst(c, n=30)

        # Draw expanding rings
        self._glow.fill((0, 0, 0, 0))
        next_rings: list[_Ring] = []
        for ring in self._rings:
            ring.r += 10.0
            ring.alpha = max(0, ring.alpha - 5)
            if ring.alpha > 0:
                rc, gc, bc = ring.color
                pygame.draw.circle(self._glow, (rc, gc, bc, ring.alpha), (CX, CY), int(ring.r), 3)
                next_rings.append(ring)
        self._rings = next_rings

        # Draw burst particles
        next_p: list[_BurstParticle] = []
        for p in self._particles:
            p.x += p.vx; p.y += p.vy
            p.vy += 0.15  # gravity
            p.life -= 0.025
            if p.life > 0:
                f = max(0.0, p.life)
                r, g, b = p.color
                pygame.draw.circle(surface, (int(r * f), int(g * f), int(b * f)),
                                   (int(p.x), int(p.y)), max(1, int(3 * f)))
                next_p.append(p)
        self._particles = next_p

        # Mirror spectrum bars (up + down from center) — log-scaled for full visual range
        bars = stft_to_bars_edm(fd.stft_frame, self._NUM_BARS)
        for i in range(self._NUM_BARS):
            bh = max(2, int(bars[i] * self._BAR_MAX_H))
            bx = self._bar_xs[i]
            hue = (base_hue + i / self._NUM_BARS * 0.4) % 1.0
            color = self._neon(hue)
            rc, gc, bc = color
            # Glow pass
            pygame.draw.rect(self._glow, (rc, gc, bc, 30), (bx - 2, CY - bh - 2, self._bar_w + 4, bh * 2 + 4))
            # Up bar
            pygame.draw.rect(surface, color, (bx, CY - bh, self._bar_w, bh))
            # Down bar (mirrored)
            pygame.draw.rect(surface, color, (bx, CY, self._bar_w, bh))

        surface.blit(self._glow, (0, 0))

        # Center pulsing circle
        pulse_r = int(55 + fd.bass * 55)
        pygame.draw.circle(surface, self._neon(base_hue + 0.15), (CX, CY), pulse_r, 3)
        pygame.draw.circle(surface, self._neon(base_hue), (CX, CY), pulse_r - 6, 2)


# ── Pattern 3 — Calm Wave ────────────────────────────────────────────────────────
# Lo-fi / acoustic / chill — smooth spectrum curve + warm amber + floating dust

@dataclass
class _DustParticle:
    x: float; y: float; vy: float; size: float; alpha: float


class Pattern3CalmWave:
    name = "Calm Wave"
    description = "Smooth wave · warm amber · lo-fi / acoustic / chill"

    _NUM_PTS = 220
    _MAX_WAVE = 280

    def __init__(self, rng: np.random.Generator) -> None:
        self._rng = rng
        self._xs = np.linspace(0, WIDTH, self._NUM_PTS, dtype=int)
        self._smooth_k = np.ones(9) / 9  # moving-average kernel
        self._dust = [self._make_dust() for _ in range(70)]
        self._glow = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)

    def _make_dust(self) -> _DustParticle:
        return _DustParticle(
            x=float(self._rng.uniform(0, WIDTH)),
            y=float(self._rng.uniform(0, HEIGHT)),
            vy=float(self._rng.uniform(0.1, 0.45)),
            size=float(self._rng.uniform(1.0, 2.5)),
            alpha=float(self._rng.uniform(0.3, 0.8)),
        )

    def draw(self, surface: pygame.Surface, fd: FrameData,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
        surface.fill((10, 6, 2))  # very dark warm

        spectrum = stft_to_bars(fd.stft_frame, self._NUM_PTS)
        smooth = np.convolve(spectrum, self._smooth_k, mode="same")
        y_off = (smooth * self._MAX_WAVE).astype(int)

        # Color: warm amber shifting slightly with mid energy
        hue = 0.07 + fd.mid * 0.04
        r, g, b = colorsys.hsv_to_rgb(hue, 0.92, 1.0)
        color: tuple[int, int, int] = (int(r * 255), int(g * 255), int(b * 255))
        dim: tuple[int, int, int]   = (int(r * 80),  int(g * 80),  int(b * 80))

        pts_up  = [(int(self._xs[i]), CY - y_off[i]) for i in range(self._NUM_PTS)]
        pts_dn  = [(int(self._xs[i]), CY + y_off[i]) for i in range(self._NUM_PTS)]

        # Filled area between curves (subtle)
        self._glow.fill((0, 0, 0, 0))
        fill_pts = pts_up + list(reversed(pts_dn))
        if len(fill_pts) > 2:
            pygame.draw.polygon(self._glow, (*dim, 35), fill_pts)
        surface.blit(self._glow, (0, 0))

        # Glow outline
        if len(pts_up) > 1:
            pygame.draw.lines(surface, dim, False, pts_up, 4)
            pygame.draw.lines(surface, dim, False, pts_dn, 4)
        # Crisp outline
        if len(pts_up) > 1:
            pygame.draw.lines(surface, color, False, pts_up, 2)
            pygame.draw.lines(surface, color, False, pts_dn, 2)

        # Center line
        pygame.draw.line(surface, (int(r * 40), int(g * 40), int(b * 40)), (0, CY), (WIDTH, CY), 1)

        # Dust particles
        for p in self._dust:
            p.y -= p.vy
            if p.y < -5:
                p.y = float(HEIGHT + 5)
                p.x = float(self._rng.uniform(0, WIDTH))
            fc = max(0.0, min(1.0, p.alpha))
            pygame.draw.circle(surface, (int(r * 255 * fc), int(g * 255 * fc), int(b * 255 * fc)),
                                (int(p.x), int(p.y)), max(1, int(p.size)))

        # Progress line at bottom
        prog_x = int(fd.progress * WIDTH)
        pygame.draw.line(surface, color, (0, HEIGHT - 4), (prog_x, HEIGHT - 4), 3)

        lyric_state.update(fd.pos_ms)
        draw_lyric_center(surface, fd, lyric_state, fonts, has_lyrics)


# ── Pattern 4 — Stardust ─────────────────────────────────────────────────────────
# Ambient / orchestral / cinematic — starfield + radial frequency lines + nebula glow

@dataclass
class _Star:
    x: float; y: float; base_r: float; phase: float; speed: float


@dataclass
class _ShootingStar:
    x: float; y: float          # current head position
    vx: float; vy: float        # velocity (always moving down-right or down-left)
    length: float               # trail length in px
    life: float                 # 1.0 → 0.0
    decay: float                # life lost per frame


class Pattern4Stardust:
    name = "Stardust"
    description = "Starfield · radial bars · nebula · ambient / orchestral / cinematic"

    _INNER_R  = 160
    _BAR_MAX  = 130
    _NUM_BARS = 180
    _MAX_SHOOTING = 6

    def __init__(self, rng: np.random.Generator) -> None:
        self._rng = rng
        self._stars = [_Star(
            x=float(rng.uniform(0, WIDTH)), y=float(rng.uniform(0, HEIGHT)),
            base_r=float(rng.uniform(0.5, 2.2)),
            phase=float(rng.uniform(0, math.tau)),
            speed=float(rng.uniform(0.015, 0.06)),
        ) for _ in range(280)]
        self._shooting: list[_ShootingStar] = []
        self._spawn_timer = 0.0
        self._bar_angles = [math.radians(-90.0 + i * 2.0) for i in range(self._NUM_BARS)]
        self._glow = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self._nebula = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self._build_nebula()

    def _build_nebula(self) -> None:
        # Brighter, more vivid nebula center
        for radius, alpha in [(130, 6), (100, 12), (75, 20), (50, 35), (30, 55)]:
            pygame.draw.circle(self._nebula, (80, 30, 180, alpha), (CX, CY), radius)
        pygame.draw.circle(self._nebula, (130, 80, 255, 210), (CX, CY), self._INNER_R - 20, 2)

    def _spawn_shooting_star(self) -> None:
        rng = self._rng
        # Start anywhere across the top or left/right edges
        side = int(rng.integers(0, 3))
        if side == 0:   # top
            sx, sy = float(rng.uniform(0, WIDTH)), float(rng.uniform(-20, 0))
        elif side == 1: # left
            sx, sy = float(rng.uniform(-20, 0)), float(rng.uniform(0, HEIGHT // 2))
        else:           # right
            sx, sy = float(rng.uniform(WIDTH, WIDTH + 20)), float(rng.uniform(0, HEIGHT // 2))

        angle = float(rng.uniform(math.radians(20), math.radians(70)))  # steep downward diagonal
        if sx > WIDTH // 2:
            angle = math.pi - angle  # mirror for right-side spawns
        speed = float(rng.uniform(8, 18))
        self._shooting.append(_ShootingStar(
            x=sx, y=sy,
            vx=math.cos(angle) * speed,
            vy=math.sin(angle) * speed,
            length=float(rng.uniform(60, 180)),
            life=1.0,
            decay=float(rng.uniform(0.012, 0.025)),
        ))

    def draw(self, surface: pygame.Surface, fd: FrameData,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
        surface.fill((2, 2, 12))

        # ── Twinkling background stars (brighter) ────────────────────────────
        for star in self._stars:
            star.phase += star.speed * (1.0 + fd.high * 2.0)
            twinkle = 0.55 + 0.45 * math.sin(star.phase)
            radius = star.base_r * twinkle * (1.0 + fd.mid * 0.5)
            br = int(200 * twinkle + 55)   # was 150+30, now much brighter
            # Slight blue-white tint, occasional warm star
            if star.phase % (2 * math.pi) < 0.3:
                color_star: tuple[int, int, int] = (br, int(br * 0.85), int(br * 0.6))  # warm
            else:
                color_star = (br, br, min(255, br + 60))  # cool white-blue
            pygame.draw.circle(surface, color_star,
                               (int(star.x), int(star.y)), max(1, int(radius)))

        # ── Shooting stars ────────────────────────────────────────────────────
        self._spawn_timer += 1
        # Spawn rate: every ~3s normally, every ~1s on bass hit
        interval = max(20, int(180 - fd.bass * 120))
        if self._spawn_timer >= interval and len(self._shooting) < self._MAX_SHOOTING:
            self._spawn_shooting_star()
            self._spawn_timer = 0.0

        alive: list[_ShootingStar] = []
        for ss in self._shooting:
            ss.x += ss.vx
            ss.y += ss.vy
            ss.life -= ss.decay
            if ss.life <= 0 or ss.x < -200 or ss.x > WIDTH + 200 or ss.y > HEIGHT + 200:
                continue
            alive.append(ss)
            # Draw tail: line from head back along velocity direction
            f = max(0.0, ss.life)
            tail_x = ss.x - ss.vx * (ss.length / math.hypot(ss.vx, ss.vy))
            tail_y = ss.y - ss.vy * (ss.length / math.hypot(ss.vx, ss.vy))
            # Gradient: head bright white, tail transparent
            head_br = int(255 * f)
            mid_br  = int(160 * f)
            head_col: tuple[int, int, int] = (head_br, head_br, min(255, head_br + 20))
            mid_col:  tuple[int, int, int] = (mid_br,  mid_br,  min(255, mid_br + 30))
            mid_x = (ss.x + tail_x) / 2
            mid_y = (ss.y + tail_y) / 2
            pygame.draw.line(surface, mid_col,  (int(tail_x), int(tail_y)), (int(mid_x), int(mid_y)), 1)
            pygame.draw.line(surface, head_col, (int(mid_x),  int(mid_y)),  (int(ss.x),  int(ss.y)),  2)
            pygame.draw.circle(surface, (255, 255, 255), (int(ss.x), int(ss.y)), max(1, int(2 * f)))
        self._shooting = alive

        # ── Radial frequency bars (brighter colors) ───────────────────────────
        bars = stft_to_bars(fd.stft_frame, self._NUM_BARS, gain=5.0)
        self._glow.fill((0, 0, 0, 0))
        for i in range(self._NUM_BARS):
            a = self._bar_angles[i]
            blen = max(3, int(bars[i] * self._BAR_MAX))
            ang_d = (-90.0 + i * 2.0) % 360.0
            hue = (210.0 + ang_d * 0.20) / 360.0
            # Full saturation + brightness for vivid colors
            r, g, b = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
            color: tuple[int, int, int] = (int(r * 255), int(g * 255), int(b * 255))
            rc, gc, bc = color
            sx = int(CX + math.cos(a) * self._INNER_R)
            sy = int(CY + math.sin(a) * self._INNER_R)
            ex = int(CX + math.cos(a) * (self._INNER_R + blen))
            ey = int(CY + math.sin(a) * (self._INNER_R + blen))
            pygame.draw.line(self._glow, (rc, gc, bc, 80), (sx, sy), (ex, ey), 5)
            pygame.draw.line(surface,    color,            (sx, sy), (ex, ey), 2)
        surface.blit(self._glow, (0, 0))

        # ── Nebula + bass pulse ───────────────────────────────────────────────
        pulse_extra = int(fd.bass * 40)
        nb = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        for radius, alpha in [(130 + pulse_extra, 5), (100 + pulse_extra, 10),
                               (70  + pulse_extra, 18), (45 + pulse_extra, 30)]:
            pygame.draw.circle(nb, (80, 30, 180, alpha), (CX, CY), radius)
        surface.blit(nb, (0, 0))
        surface.blit(self._nebula, (0, 0))

        # Progress arc
        if fd.progress > 0:
            arc_r = pygame.Rect(CX - self._INNER_R + 15, CY - self._INNER_R + 15,
                                (self._INNER_R - 15) * 2, (self._INNER_R - 15) * 2)
            end_angle = -math.pi / 2 + fd.progress * math.tau
            try:
                pygame.draw.arc(surface, (130, 80, 255), arc_r, -math.pi / 2, end_angle, 2)
            except Exception:
                pass

        lyric_state.update(fd.pos_ms)
        draw_lyric_center(surface, fd, lyric_state, fonts, has_lyrics)


# ── Pattern registry ──────────────────────────────────────────────────────────────

def build_patterns(rng: np.random.Generator) -> list[VisPattern]:
    return [
        Pattern1LyricCircle(),          # type: ignore[list-item]
        Pattern2EDMDrop(rng),           # type: ignore[list-item]
        Pattern3CalmWave(rng),          # type: ignore[list-item]
        Pattern4Stardust(rng),          # type: ignore[list-item]
    ]


# ── Export ────────────────────────────────────────────────────────────────────────

def check_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        print("ERROR: ffmpeg not found. Install it and make sure it is on your PATH.")
        sys.exit(1)


def nvenc_available() -> bool:
    try:
        result = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                                capture_output=True, text=True, timeout=10)
        return "h264_nvenc" in result.stdout
    except (subprocess.SubprocessError, FileNotFoundError):
        return False


def build_video_encoder_args(use_nvenc: bool) -> list[str]:
    if use_nvenc:
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "18", "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p"]


def make_fonts() -> Fonts:
    return Fonts(
        lyric=pygame.font.SysFont("segoeui", 30, bold=True),
        next_line=pygame.font.SysFont("segoeui", 22),
        time_big=pygame.font.SysFont("segoeui", 82, bold=True),
        time_small=pygame.font.SysFont("segoeui", 20),
    )


def export_video(music_path: str, audio: AudioData, pattern: VisPattern,
                 lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
    check_ffmpeg()
    use_nvenc = nvenc_available()
    print(f"  Encoder : {'h264_nvenc (GPU)' if use_nvenc else 'libx264 (CPU)'}")

    stem = os.path.splitext(os.path.basename(music_path))[0]
    output_path = f"{stem}.mp4"
    total_frames = int(math.ceil(audio.duration_s * FPS))

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "pipe:0", "-i", music_path,
        *build_video_encoder_args(use_nvenc),
        "-c:a", "aac", "-b:a", "192k", "-shortest", output_path,
    ]

    print(f"  Output  : {output_path}")
    print(f"  Frames  : {total_frames} @ {FPS} fps ({audio.duration_s:.1f}s)\n")

    render_surf = pygame.Surface((WIDTH, HEIGHT))

    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        assert proc.stdin is not None
        for fn in range(total_frames):
            pos_ms = int(fn * 1000 / FPS)
            fd = compute_frame_data(audio, pos_ms, fn)
            pattern.draw(render_surf, fd, lyric_state, fonts, has_lyrics)
            proc.stdin.write(pygame.surfarray.array3d(render_surf).transpose(1, 0, 2).tobytes())
            if fn % (FPS * 5) == 0:
                print(f"  {fn / total_frames * 100:5.1f}%  {format_time(pos_ms / 1000)} / {format_time(audio.duration_s)}", end="\r")
            pygame.event.pump()
        proc.stdin.close()
        proc.wait()

    print(f"\n  Done → {os.path.abspath(output_path)}")


def run_live(music_path: str, audio: AudioData, pattern: VisPattern,
             lyric_state: LyricState, fonts: Fonts, has_lyrics: bool) -> None:
    pygame.mixer.music.load(music_path)
    pygame.mixer.music.play()
    screen = pygame.display.get_surface()
    assert screen is not None
    clock = pygame.time.Clock()
    fn = 0

    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False

        pos_ms = pygame.mixer.music.get_pos()
        if pos_ms < 0:
            break

        fd = compute_frame_data(audio, pos_ms, fn)
        pattern.draw(screen, fd, lyric_state, fonts, has_lyrics)
        pygame.display.flip()
        clock.tick(FPS)
        fn += 1

    pygame.mixer.music.stop()


# ── Arg parsing & main ────────────────────────────────────────────────────────────

def _parse_args() -> tuple[bool, Optional[str], Optional[str], int]:
    """Returns (export_mode, song_path, lrc_path, pattern_index 1-based)."""
    export_mode = "--export" in sys.argv

    def _get(flag: str) -> Optional[str]:
        if flag in sys.argv:
            i = sys.argv.index(flag)
            if i + 1 < len(sys.argv):
                return sys.argv[i + 1]
        return None

    song_path = _get("--song")
    lrc_path  = _get("--lrc")
    pattern_idx = 1
    raw = _get("--pattern")
    if raw is not None:
        try:
            pattern_idx = int(raw)
        except ValueError:
            pass
    return export_mode, song_path, lrc_path, pattern_idx


def main() -> None:
    export_mode, song_override, lrc_override, pattern_idx = _parse_args()

    music_path = song_override or find_music_file()
    if music_path is None:
        print(f"No music in '{MUSIC_DIR}/'. Add .mp3 / .wav / .ogg / .flac and re-run.")
        sys.exit(1)
    if not os.path.isfile(music_path):
        print(f"File not found: {music_path}")
        sys.exit(1)

    # --lrc from UI takes priority; fall back to auto-detect
    resolved_lrc = lrc_override if (lrc_override and os.path.isfile(lrc_override)) \
                   else find_lrc_for(music_path)
    lyrics_lines = parse_lrc(resolved_lrc) if resolved_lrc else []
    has_lyrics = len(lyrics_lines) > 0
    lyric_state = LyricState(lines=lyrics_lines)

    print(f"Lyrics  : {f'{resolved_lrc} ({len(lyrics_lines)} lines)' if has_lyrics else 'none'}")
    print(f"Loading : {music_path} ...")
    audio = load_audio(music_path)
    print(f"Ready   — {audio.duration_s:.1f}s")

    pygame.init()
    if not export_mode:
        pygame.mixer.init()
        pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("Visualizer — ESC to quit")
    else:
        pygame.display.set_mode((WIDTH, HEIGHT), pygame.NOFRAME)

    fonts = make_fonts()
    rng = np.random.default_rng(seed=0)
    patterns = build_patterns(rng)
    chosen = patterns[max(0, min(pattern_idx - 1, len(patterns) - 1))]
    print(f"Pattern : [{pattern_idx}] {chosen.name}")

    if export_mode:
        export_video(music_path, audio, chosen, lyric_state, fonts, has_lyrics)
    else:
        run_live(music_path, audio, chosen, lyric_state, fonts, has_lyrics)

    pygame.quit()


if __name__ == "__main__":
    main()
