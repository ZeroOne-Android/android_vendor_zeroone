#!/usr/bin/env python3
"""Generate the extra ZeroOne boot animation styles (Dark + Light, 60fps, Dynamic Monet).

The default "0 -> 1" animation comes from generate_zeroone_bootanim.py. This script renders the
styles a user can pick in ZeroOne Customizations > Boot animation. They share its canvas,
monogram geometry and Monet channel encoding, so every style recolors with the wallpaper:

  pulse   Minimal heartbeat: one accent dot ignites, sends out hairline ripples, settles as the
          dot of the monogram and keeps beating.
  orbit   Two accent comets orbit each other, trace the '0', and one lands as the dot while the
          other keeps circling the '0'.
  binary  A field of tiny 0 and 1 glyphs lights up in a ripple from the centre, clears around the
          monogram, and a diagonal scan keeps flipping bits while it boots.

Usage: generate_zeroone_bootanim_styles.py OUT_DIR [STYLE ...]
Writes OUT_DIR/bootanimation-STYLE.zip, OUT_DIR/bootanimation-STYLE-dark.zip and a
preview_STYLE.png contact sheet for each style (all styles when none is named).
"""

import io
import math
import os
import sys
import zipfile
from multiprocessing import Pool, cpu_count

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_zeroone_bootanim as base  # noqa: E402
from generate_zeroone_bootanim import (  # noqa: E402
    FPS, H, RH, RW, ROI_X0, ROI_Y0, START_C0_HEX, START_C1_HEX, START_C2_HEX, START_C3_HEX, W,
    _GX, _GY, _WORDMARK_LETTERS, aa_fill, aa_stroke, clamp, compose_monet_rgba, ease_in_out_cubic,
    ease_out_cubic, ease_out_quint, embed_roi, sd_circle, sd_segment, sd_stadium, simulate_shader,
    spring_out, stadium_angle_norm,
)

# Monogram geometry, identical to the default animation so every style ends on the same mark.
CX = 540.0
CY = 975.0
ZERO_X = 456.0
ZERO_HW = 82.0
ZERO_HH = 132.0
STROKE_H = 13.5
ONE_X = 626.0
DOT_X = 674.0
DOT_Y = CY + ZERO_HH - 13.5
DOT_R = 13.5

TAU = 2.0 * math.pi


def _blank():
    z = np.zeros((RH, RW), dtype=np.float32)
    return z, z.copy(), z.copy()


def _scaled(scale):
    """Pixel grid mapped back through a uniform scale around the monogram centre."""
    if abs(scale - 1.0) < 1e-4:
        return _GX, _GY
    return CX + (_GX - CX) / scale, CY + (_GY - CY) / scale


def draw_monogram(neutral, c0, c1, alpha=1.0, zero_reveal=1.0, one_grow=1.0, dot=1.0,
                  dot_scale=1.0, scale=1.0):
    """Draw the '01' monogram: neutral '0' and '1', Monet accent dot."""
    if alpha <= 0.005:
        return neutral, c0, c1
    px, py = _scaled(scale)
    if zero_reveal > 0.005:
        ring = aa_stroke(sd_stadium(px, py, ZERO_X, CY, ZERO_HW, ZERO_HH), STROKE_H, 1.4 * scale)
        if zero_reveal < 0.999:
            ang = stadium_angle_norm(px, py, ZERO_X, CY)
            ring = ring * np.clip((zero_reveal - ang) / 0.02, 0.0, 1.0)
        neutral = np.maximum(neutral, ring * alpha)
    if one_grow > 0.005:
        top_y = CY - ZERO_HH + STROKE_H
        bot_y = CY + ZERO_HH - STROKE_H
        d_stem = sd_segment(px, py, ONE_X, top_y, ONE_X, top_y + (bot_y - top_y) * one_grow)
        st = clamp(one_grow * 2.2)
        d_spur = sd_segment(px, py, ONE_X, top_y, ONE_X - 42.0 * st, top_y + 34.0 * st)
        neutral = np.maximum(neutral, aa_fill(np.minimum(d_stem, d_spur) - STROKE_H, 1.4) * alpha)
    if dot > 0.005 and dot_scale > 0.005:
        m = aa_fill(sd_circle(px, py, DOT_X, DOT_Y, DOT_R * dot_scale), 1.35) * dot * alpha
        c1 = np.maximum(c1, m)
        c0 = np.maximum(c0, m * 0.22)
    return neutral, c0, c1


def draw_wordmark(neutral, t, alpha=1.0):
    """'ZEROONE' under the monogram, gliding up from the centre letter outwards."""
    if t <= 0.005 or alpha <= 0.005:
        return neutral
    for li, (lx0, lx1, ly0, ly1, lmask) in enumerate(_WORDMARK_LETTERS):
        lt = ease_out_cubic(clamp((t - abs(li - 3) * 0.12) / 0.64))
        if lt <= 0.005:
            continue
        dy = int(round((1.0 - lt) * 16.0))
        if ly1 + dy <= RH:
            region = neutral[ly0 + dy:ly1 + dy, lx0:lx1]
            np.maximum(region, lmask * lt * 0.92 * alpha, out=region)
    return neutral


def ring_wave(px, py, cx, cy, radius, half_thickness, alpha):
    return aa_stroke(sd_circle(px, py, cx, cy, radius), half_thickness, 1.3) * alpha


def glow(px, py, cx, cy, sigma, amount):
    return np.exp(-(np.hypot(px - cx, py - cy) / sigma) ** 2) * amount


# ---------------------------------------------------------------------------------------------
# Pulse
# ---------------------------------------------------------------------------------------------

def render_pulse(part, idx):
    px, py = _GX, _GY
    neutral, c0, c1 = _blank()
    f = float(idx)

    if part == 0:
        # Ignition at the centre, ripples, then the spark glides to the dot as the mark forms.
        travel = ease_in_out_cubic((f - 26.0) / 22.0)
        sx = CX + (DOT_X - CX) * travel
        sy = CY + (DOT_Y - CY) * travel
        r = 15.0 * spring_out(f / 12.0, omega=11.0, zeta=0.55)
        r = r + (DOT_R - 15.0) * travel
        spark = aa_fill(sd_circle(px, py, sx, sy, max(r, 0.01)), 1.35) * clamp(f / 4.0)
        c1 = np.maximum(c1, spark)
        c0 = np.maximum(c0, spark * 0.35 + glow(px, py, sx, sy, 30.0, 0.5 * clamp(f / 6.0) * (1.0 - travel * 0.6)))
        for start, ch, reach, width in ((4.0, 0, 300.0, 2.6), (12.0, 1, 230.0, 2.0), (20.0, 0, 160.0, 1.6)):
            if f >= start:
                t = clamp((f - start) / 30.0)
                ring = ring_wave(px, py, CX, CY, 15.0 + reach * ease_out_cubic(t), width * (1.0 - 0.5 * t), (1.0 - t) ** 1.8 * 0.9)
                if ch == 0:
                    c0 = np.maximum(c0, ring)
                else:
                    c1 = np.maximum(c1, ring)
        mark = ease_out_quint((f - 30.0) / 26.0)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, alpha=mark, dot=0.0, scale=0.94 + 0.06 * mark)
        neutral = draw_wordmark(neutral, clamp((f - 46.0) / 26.0))
    elif part == 1:
        # Heartbeat: the dot swells twice per beat (lub-dub) and emits one ripple per loop.
        ph = f / 60.0
        beat = math.exp(-((ph - 0.10) / 0.05) ** 2) + 0.6 * math.exp(-((ph - 0.28) / 0.05) ** 2)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, dot_scale=1.0 + 0.22 * beat)
        c1 = np.maximum(c1, glow(px, py, DOT_X, DOT_Y, 30.0, 0.30 + 0.35 * beat))
        t = clamp((ph - 0.08) / 0.85)
        if 0.0 < t < 1.0:
            c0 = np.maximum(c0, ring_wave(px, py, DOT_X, DOT_Y, DOT_R + 110.0 * ease_out_cubic(t), 1.8, (1.0 - t) ** 2 * 0.8))
        neutral = draw_wordmark(neutral, 1.0)
    else:
        # Exhale: the mark grows slightly and dissolves; the dot flashes out last.
        t = clamp(f / 23.0)
        fade = 1.0 - ease_in_out_cubic(t)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, alpha=fade, dot=0.0, scale=1.0 + 0.05 * t)
        c1 = np.maximum(c1, aa_fill(sd_circle(px, py, DOT_X, DOT_Y, DOT_R * (1.0 + t)), 1.35) * (1.0 - t))
        c0 = np.maximum(c0, ring_wave(px, py, DOT_X, DOT_Y, DOT_R + 200.0 * ease_out_cubic(t), 2.0, (1.0 - t) * 0.8))
        neutral = draw_wordmark(neutral, 1.0, fade)
    return neutral, c0, c1


# ---------------------------------------------------------------------------------------------
# Orbit
# ---------------------------------------------------------------------------------------------

_SEG = ZERO_HH - ZERO_HW
ORBIT_OFFSET = 34.0
_PERIM = 4.0 * _SEG + TAU * ZERO_HW


def stadium_point(s, offset=0.0):
    """Point on the centre line of the '0' (pushed out by offset), s in [0, 1) clockwise from
    12 o'clock. The parameter follows arc length of the centre line."""
    d = (s % 1.0) * _PERIM
    q = math.pi * ZERO_HW / 2.0
    r = ZERO_HW + offset
    d_arc = lambda dd: dd / ZERO_HW  # noqa: E731  angle along the centre line
    if d < q:  # top right quarter
        a = d_arc(d)
        return ZERO_X + r * math.sin(a), CY - _SEG - r * math.cos(a)
    d -= q
    if d < 2.0 * _SEG:  # right side, going down
        return ZERO_X + r, CY - _SEG + d
    d -= 2.0 * _SEG
    if d < 2.0 * q:  # bottom half
        a = d_arc(d)
        return ZERO_X + r * math.sin(math.pi / 2.0 - a), CY + _SEG + r * math.cos(math.pi / 2.0 - a)
    d -= 2.0 * q
    if d < 2.0 * _SEG:  # left side, going up
        return ZERO_X - r, CY + _SEG - d
    d -= 2.0 * _SEG
    a = d_arc(d)  # top left quarter
    return ZERO_X - r * math.cos(a), CY - _SEG - r * math.sin(a)


def comet(px, py, positions, head_r, amount):
    """Comet from a list of positions, head first; the tail thins and fades."""
    out = np.zeros((RH, RW), dtype=np.float32)
    n = len(positions)
    for i, (x, y) in enumerate(positions):
        k = 1.0 - i / n
        rr = head_r * (0.35 + 0.65 * k)
        out = np.maximum(out, aa_fill(sd_circle(px, py, x, y, rr), 1.4) * (k ** 1.6))
    hx, hy = positions[0]
    return np.maximum(out, glow(px, py, hx, hy, head_r * 2.6, 0.45)) * amount


def orbit_pair(t, spread):
    """The two comets' centre, at phase t, on an ellipse growing with spread."""
    cx = CX + (ZERO_X - CX) * spread
    ax = 30.0 + (ZERO_HW - 30.0) * spread
    ay = 30.0 + (ZERO_HH - 30.0) * spread
    a = TAU * t
    return (cx + ax * math.sin(a), CY - ay * math.cos(a)), (cx - ax * math.sin(a), CY + ay * math.cos(a))


def render_orbit(part, idx):
    px, py = _GX, _GY
    neutral, c0, c1 = _blank()
    f = float(idx)
    TRAIL = 12

    if part == 0:
        # f 0..40: the pair spins up at the centre and widens into the '0'.
        # f 40..64: comet A rides the stroke and draws the '0'; comet B arcs down into the dot.
        # f 56..90: the '1' rises and the wordmark glides in.
        if f < 40.0:
            spread = ease_in_out_cubic(f / 40.0)
            ph = 0.9 * (f / 40.0) ** 1.6
            appear = clamp(f / 6.0)
            pa = [orbit_pair(ph - 0.012 * i, spread)[0] for i in range(TRAIL)]
            pb = [orbit_pair(ph - 0.012 * i, spread)[1] for i in range(TRAIL)]
            c0 = np.maximum(c0, comet(px, py, pa, 11.0, appear))
            c1 = np.maximum(c1, comet(px, py, pb, 11.0, appear))
        else:
            draw = ease_in_out_cubic((f - 40.0) / 24.0)
            s = draw * 0.999
            # After drawing the '0' the comet keeps going and steps out onto the orbit track,
            # arriving where part1 starts (s = 0, top) at the last frame.
            if f < 64.0:
                pa = [stadium_point(max(s - 0.012 * i, 0.0)) for i in range(TRAIL)]
                c0 = np.maximum(c0, comet(px, py, pa, 11.0, 1.0))
            else:
                u = (f - 64.0) / 26.0
                off = ORBIT_OFFSET * ease_in_out_cubic(u)
                # One more lap: from rest at the top (where the '0' was closed) back to the top,
                # arriving at the loop's speed (1/90 per frame) so part1 continues without a jolt.
                v1 = 26.0 / 90.0
                sc = (3.0 * u * u - 2.0 * u ** 3) + (u ** 3 - u * u) * v1
                pa = [stadium_point(sc - 0.012 * i, off) for i in range(TRAIL)]
                c0 = np.maximum(c0, comet(px, py, pa, 11.0 - 3.0 * u, 1.0 - 0.15 * u))
            neutral, c0, c1 = draw_monogram(neutral, c0, c1, zero_reveal=draw, one_grow=0.0, dot=0.0)
            land = ease_out_cubic((f - 40.0) / 22.0)
            _, (bx, by) = orbit_pair(0.9, 1.0)
            x = bx + (DOT_X - bx) * land
            y = by + (DOT_Y - by) * land - 70.0 * math.sin(math.pi * land)
            r = 11.0 + (DOT_R - 11.0) * land
            c1 = np.maximum(c1, aa_fill(sd_circle(px, py, x, y, r), 1.35) + glow(px, py, x, y, 28.0, 0.45 * (1.0 - land)))
            grow = ease_out_quint((f - 56.0) / 22.0)
            neutral, c0, c1 = draw_monogram(neutral, c0, c1, zero_reveal=0.0, one_grow=grow, dot=0.0)
            neutral = draw_wordmark(neutral, clamp((f - 64.0) / 26.0))
            if land >= 0.999:
                c0 = np.maximum(c0, glow(px, py, DOT_X, DOT_Y, 26.0, 0.5 * (1.0 - clamp((f - 62.0) / 12.0))))
    elif part == 1:
        # One revolution per loop: comet A glides on the '0', a faint echo trails half a lap behind.
        s = f / 90.0
        # The comets ride a track just outside the stroke, where the white '0' cannot hide them.
        pa = [stadium_point(s - 0.012 * i, ORBIT_OFFSET) for i in range(TRAIL)]
        neutral, c0, c1 = draw_monogram(neutral, c0, c1)
        c0 = np.maximum(c0, comet(px, py, pa, 8.0, 0.85))
        pe = [stadium_point(s + 0.5 - 0.010 * i, ORBIT_OFFSET) for i in range(8)]
        c1 = np.maximum(c1, comet(px, py, pe, 5.5, 0.45))
        c1 = np.maximum(c1, glow(px, py, DOT_X, DOT_Y, 26.0, 0.25 + 0.15 * math.sin(TAU * s)))
        neutral = draw_wordmark(neutral, 1.0)
    else:
        # The comet spirals out of the '0' while the mark fades.
        t = clamp(f / 29.0)
        fade = 1.0 - ease_in_out_cubic(t)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, alpha=fade)
        pts = []
        for i in range(TRAIL):
            tt = max(t - 0.02 * i, 0.0)
            x, y = stadium_point(tt * 0.8)
            k = 1.0 + 1.6 * ease_out_cubic(tt)
            pts.append((ZERO_X + (x - ZERO_X) * k, CY + (y - CY) * k))
        c0 = np.maximum(c0, comet(px, py, pts, 9.0, 0.65 * (1.0 - t)))
        neutral = draw_wordmark(neutral, 1.0, fade)
    return neutral, c0, c1


# ---------------------------------------------------------------------------------------------
# Binary
# ---------------------------------------------------------------------------------------------

CELL = 40
COLS = RW // CELL
ROWS = RH // CELL
GRID_X0 = (RW - COLS * CELL) // 2
GRID_Y0 = (RH - ROWS * CELL) // 2


def _glyph_tiles():
    yy, xx = np.mgrid[0:CELL, 0:CELL].astype(np.float32)
    c = CELL / 2.0 - 0.5
    zero = aa_stroke(sd_stadium(xx, yy, c, c, 5.5, 9.5), 1.5, 1.2)
    one = aa_fill(np.minimum(sd_segment(xx, yy, c + 1.0, c - 8.0, c + 1.0, c + 8.0),
                             sd_segment(xx, yy, c + 1.0, c - 8.0, c - 3.5, c - 4.5)) - 1.6, 1.2)
    return zero.astype(np.float32), one.astype(np.float32)


_ZERO_TILE, _ONE_TILE = _glyph_tiles()
_rng = np.random.default_rng(0x01)
_BITS = _rng.integers(0, 2, size=(ROWS, COLS)).astype(np.float32)
_JITTER = _rng.random((ROWS, COLS)).astype(np.float32)
_cy, _cx = np.mgrid[0:ROWS, 0:COLS].astype(np.float32)
_CELL_X = ROI_X0 + GRID_X0 + (_cx + 0.5) * CELL
_CELL_Y = ROI_Y0 + GRID_Y0 + (_cy + 0.5) * CELL
_CELL_R = np.hypot(_CELL_X - CX, _CELL_Y - CY)
# Cells under the monogram and wordmark stay dark so the mark reads cleanly.
_ELLIPSE = np.sqrt(((_CELL_X - CX) / 230.0) ** 2 + ((_CELL_Y - (CY + 40.0)) / 330.0) ** 2)
_CLEAR = np.clip((_ELLIPSE - 1.0) * 3.0, 0.0, 1.0).astype(np.float32)


def _expand(cells):
    big = np.kron(cells, np.ones((CELL, CELL), dtype=np.float32))
    out = np.zeros((RH, RW), dtype=np.float32)
    out[GRID_Y0:GRID_Y0 + ROWS * CELL, GRID_X0:GRID_X0 + COLS * CELL] = big
    return out


def _layer(tile):
    """A glyph in every cell of the grid, in ROI coordinates."""
    out = np.zeros((RH, RW), dtype=np.float32)
    out[GRID_Y0:GRID_Y0 + ROWS * CELL, GRID_X0:GRID_X0 + COLS * CELL] = np.tile(tile, (ROWS, COLS))
    return out


_ZERO_LAYER = _layer(_ZERO_TILE)
_ONE_LAYER = _layer(_ONE_TILE)


def binary_field(c0, c1, level, bits):
    """Light each cell by level (rows x cols); bits picks 0 or 1 glyphs and their Monet channel."""
    lv0 = _expand(level * (1.0 - bits))
    lv1 = _expand(level * bits)
    c0 = np.maximum(c0, _ZERO_LAYER * lv0)
    c1 = np.maximum(c1, _ONE_LAYER * lv1)
    return c0, c1


def render_binary(part, idx):
    neutral, c0, c1 = _blank()
    f = float(idx)
    idle = 0.16

    if part == 0:
        # A ripple from the centre switches the cells on; they settle to a dim idle glow and the
        # area under the mark clears while the monogram resolves.
        front = 40.0 + 15.0 * f
        lit = np.clip((front - _CELL_R) / 60.0, 0.0, 1.0)
        crest = np.exp(-((_CELL_R - front) / 70.0) ** 2)
        clear = 1.0 - (1.0 - _CLEAR) * ease_in_out_cubic((f - 30.0) / 30.0)
        level = np.clip(lit * idle + crest * 0.95, 0.0, 1.0) * clear
        flip = (crest > 0.5) & (_JITTER > 0.5)
        bits = np.where(flip, 1.0 - _BITS, _BITS)
        c0, c1 = binary_field(c0, c1, level, bits)
        mark = ease_out_quint((f - 38.0) / 28.0)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, alpha=mark, scale=0.96 + 0.04 * mark)
        neutral = draw_wordmark(neutral, clamp((f - 54.0) / 26.0))
    elif part == 1:
        # A diagonal scan sweeps once per loop; cells flip their bit while it passes.
        ph = f / 90.0
        diag = (_CELL_X - ROI_X0) * 0.6 + (_CELL_Y - ROI_Y0)
        span = RW * 0.6 + RH
        pos = -200.0 + (span + 400.0) * ph
        band = np.exp(-((diag - pos) / 70.0) ** 2)
        twinkle = 0.06 * (0.5 + 0.5 * np.sin(TAU * (ph * 2.0 + _JITTER)))
        level = np.clip(idle + twinkle + band * 0.85, 0.0, 1.0) * _CLEAR
        bits = np.where((band > 0.45) & (_JITTER > 0.35), 1.0 - _BITS, _BITS)
        c0, c1 = binary_field(c0, c1, level, bits)
        neutral, c0, c1 = draw_monogram(neutral, c0, c1)
        c1 = np.maximum(c1, glow(_GX, _GY, DOT_X, DOT_Y, 26.0, 0.3))
        neutral = draw_wordmark(neutral, 1.0)
    else:
        # Cells switch off from the edges inwards, then the mark fades.
        t = clamp(f / 29.0)
        edge = _CELL_R.max() * (1.0 - ease_in_out_cubic(t))
        level = np.where(_CELL_R < edge, idle, 0.0) * _CLEAR * (1.0 - t)
        c0, c1 = binary_field(c0, c1, level.astype(np.float32), _BITS)
        fade = 1.0 - ease_in_out_cubic(clamp((f - 6.0) / 23.0))
        neutral, c0, c1 = draw_monogram(neutral, c0, c1, alpha=fade)
        neutral = draw_wordmark(neutral, 1.0, fade)
    return neutral, c0, c1


STYLES = {
    # name: (renderer, frames per part)
    "pulse": (render_pulse, (72, 60, 24)),
    "orbit": (render_orbit, (90, 90, 30)),
    "binary": (render_binary, (80, 90, 30)),
}


def _render_job(args):
    style, part, idx = args
    neutral, c0, c1 = STYLES[style][0](part, idx)
    out = []
    for light in (False, True):
        full = embed_roi(compose_monet_rgba(neutral, c0, c1, light=light), light=light)
        buf = io.BytesIO()
        Image.fromarray(full, "RGBA").save(buf, format="PNG", optimize=True, compress_level=6)
        out.append(buf.getvalue())
    return part, idx, f"part{part}/{style}_{idx:03d}.png", out[0], out[1]


def build(style, out_dir, pool):
    frames = STYLES[style][1]
    jobs = [(style, p, i) for p in range(3) for i in range(frames[p])]
    print(f"[{style}] rendering {len(jobs)} frames x2", flush=True)
    results = sorted(pool.map(_render_job, jobs, chunksize=4), key=lambda r: (r[0], r[1]))

    def desc(bg):
        return (
            f"{W} {H} {FPS}\n"
            f"dynamic_colors part0 {START_C0_HEX} {START_C1_HEX} {START_C2_HEX} {START_C3_HEX} 0 {frames[0] - 1}\n"
            f"c 1 0 part0 {bg}\n"
            f"c 0 0 part1 {bg}\n"
            f"c 1 0 part2 {bg}\n"
        )

    dark_zip = os.path.join(out_dir, f"bootanimation-{style}-dark.zip")
    light_zip = os.path.join(out_dir, f"bootanimation-{style}.zip")
    with zipfile.ZipFile(dark_zip, "w") as zd, zipfile.ZipFile(light_zip, "w") as zl:
        zd.writestr("desc.txt", desc("#000000"), compress_type=zipfile.ZIP_STORED)
        zl.writestr("desc.txt", desc("#FFFFFF"), compress_type=zipfile.ZIP_STORED)
        for _, _, name, bd, bl in results:
            zd.writestr(name, bd, compress_type=zipfile.ZIP_STORED)
            zl.writestr(name, bl, compress_type=zipfile.ZIP_STORED)
    for z in (dark_zip, light_zip):
        print(f"[{style}] wrote {z} ({os.path.getsize(z) / 1e6:.2f} MB)", flush=True)

    by_key = {(p, i): (bd, bl) for p, i, _, bd, bl in results}
    n0, n1, n2 = frames
    picks = [(0, n0 // 6), (0, n0 // 3), (0, n0 // 2), (0, n0 - 1), (1, n1 // 3), (2, n2 // 2)]
    tw, th = 270, 540
    palettes = [
        ("dark", (0, 212, 255), (124, 92, 255)),
        ("dark", (52, 211, 153), (251, 191, 36)),
        ("light", (0, 155, 220), (108, 72, 235)),
    ]
    sheet = Image.new("RGB", (tw * len(picks), th * len(palettes)), (18, 18, 22))
    for row, (mode, a, b) in enumerate(palettes):
        for col, key in enumerate(picks):
            raw = by_key[key][0] if mode == "dark" else by_key[key][1]
            sheet.paste(simulate_shader(raw, a, b).resize((tw, th), Image.Resampling.LANCZOS), (col * tw, row * th))
    sheet.save(os.path.join(out_dir, f"preview_{style}.png"), optimize=True)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    out_dir = sys.argv[1]
    styles = sys.argv[2:] or list(STYLES)
    for s in styles:
        if s not in STYLES:
            raise SystemExit(f"unknown style {s}; known: {', '.join(STYLES)}")
    os.makedirs(out_dir, exist_ok=True)
    with Pool(min(cpu_count(), 32)) as pool:
        for s in styles:
            build(s, out_dir, pool)


if __name__ == "__main__":
    main()
