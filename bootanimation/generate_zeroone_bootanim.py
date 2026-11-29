#!/usr/bin/env python3
"""Generate ZeroOne OS 60fps Dynamic Monet Bootanimation (Dark + Light) + Shader Preview.

Renders crisp anti-aliased SDF geometry for the "0 -> 1" kinetic morph:
  - part0 (100f @ 60fps): Dot ignition -> ripple -> '0' orbital draw -> binary split births '1' + accent dot -> 'ZEROONE' wordmark + hairline bar
  - part1 ( 96f @ 60fps): Seamless 360-deg Monet orbital energy arc around '0' + heartbeat accent dot + hairline shimmer
  - part2 ( 32f @ 60fps): Clean ripple expansion & dissolve handoff

Directly outputs Android BootAnimation Dynamic Monet RGBA channel masks
matching BootAnimationShaders.h (IMAGE_FRAG_DYNAMIC_COLORING_SHADER_SOURCE):
  - R channel = color0 (Monet primary accent, start #00D4FF)
  - G channel = color1 (Monet secondary accent, start #7C5CFF)
  - B, A      = neutral luminance when all 4 channels >= 0.05 (useWhiteMask=1)
"""

import io
import math
import os
import sys
import zipfile
from multiprocessing import Pool, cpu_count

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 2160
FPS = 60

N_PART0 = 100
N_PART1 = 96
N_PART2 = 32

# Start colors before Monet wallpaper transition completes
START_C0_HEX = "#00D4FF"  # Electric cyan
START_C1_HEX = "#7C5CFF"  # Indigo violet
START_C2_HEX = "#000000"
START_C3_HEX = "#000000"

# Precompute a compact ROI (only active central region needs heavy SDF evaluation!)
# Monogram + wordmark + ripples all live comfortably inside x:[140, 940], y:[560, 1460]
ROI_X0, ROI_X1 = 140, 940
ROI_Y0, ROI_Y1 = 560, 1460
RW = ROI_X1 - ROI_X0
RH = ROI_Y1 - ROI_Y0

# Global coordinate grid for ROI
_GX, _GY = np.meshgrid(
    np.arange(ROI_X0, ROI_X1, dtype=np.float32),
    np.arange(ROI_Y0, ROI_Y1, dtype=np.float32),
)


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0 + 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def ease_out_cubic(t):
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t):
    t = clamp(t)
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def ease_out_quint(t):
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 5


def spring_out(t, omega=9.5, zeta=0.68):
    t = clamp(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    wd = omega * math.sqrt(max(1e-6, 1.0 - zeta * zeta))
    val = 1.0 - math.exp(-zeta * omega * t) * (
        math.cos(wd * t) + (zeta * omega / wd) * math.sin(wd * t)
    )
    # Normalize so val(1.0) == 1.0 cleanly
    end_val = 1.0 - math.exp(-zeta * omega) * (
        math.cos(wd) + (zeta * omega / wd) * math.sin(wd)
    )
    return val / end_val


def sd_circle(px, py, cx, cy, r):
    return np.hypot(px - cx, py - cy) - r


def sd_segment(px, py, ax, ay, bx, by):
    pax = px - ax
    pay = py - ay
    bax = bx - ax
    bay = by - ay
    h = np.clip((pax * bax + pay * bay) / (bax * bax + bay * bay + 1e-9), 0.0, 1.0)
    return np.hypot(pax - bax * h, pay - bay * h)


def sd_stadium(px, py, cx, cy, half_w, half_h):
    """Vertical capsule (stadium) SDF centered at (cx, cy).
    Total width = 2*half_w, total height = 2*half_h (requires half_h >= half_w).
    """
    r = half_w
    seg_half = max(0.0, half_h - r)
    dx = px - cx
    dy = np.clip(py - cy, -seg_half, seg_half)
    return np.hypot(dx, (py - cy) - dy) - r


def stadium_angle_norm(px, py, cx, cy):
    """Normalized clockwise angle in [0, 1) starting from top (12 o'clock)."""
    ang = np.arctan2(px - cx, -(py - cy))  # 0 at top, +pi/2 right, pi/-pi bottom, -pi/2 left
    return np.mod(ang / (2.0 * math.pi), 1.0)


def sd_box(px, py, cx, cy, hw, hh, r=0.0):
    qx = np.abs(px - cx) - (hw - r)
    qy = np.abs(py - cy) - (hh - r)
    outside = np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
    inside = np.minimum(np.maximum(qx, qy), 0.0)
    return outside + inside - r


def aa_fill(sd, feather=1.35):
    return np.clip(0.5 - sd / feather, 0.0, 1.0)


def aa_stroke(sd, half_thickness, feather=1.35):
    return aa_fill(np.abs(sd) - half_thickness, feather)


# Pre-render crisp 2x supersampled geometric wordmark "ZEROONE" masks per letter
def _build_wordmark_letters():
    """Draw ultra-clean wide-tracked geometric 'ZEROONE' using crisp SDF/vector strokes."""
    letters = "ZEROONE"
    # Render each letter as a crisp vector-stroke mask in ROI space
    # Total width ~ 396 px across 7 letters (stride = 60 px, letter size ~ 22x30 px)
    stride = 62.0
    lh = 32.0  # letter height
    lw = 22.0  # letter width
    sw = 2.9   # stroke half-thickness
    y_center = 1236.0
    x_start = 540.0 - 3.0 * stride  # 7 letters -> centers at -3..+3 * stride

    masks = []
    for idx, ch in enumerate(letters):
        cx = x_start + idx * stride
        cy = y_center
        hw = lw * 0.5
        hh = lh * 0.5
        # Local bounding sub-slice for speed
        x0 = max(ROI_X0, int(cx - hw - 12))
        x1 = min(ROI_X1, int(cx + hw + 12))
        y0 = max(ROI_Y0, int(cy - hh - 12))
        y1 = min(ROI_Y1, int(cy + hh + 12))
        px = _GX[y0 - ROI_Y0 : y1 - ROI_Y0, x0 - ROI_X0 : x1 - ROI_X0]
        py = _GY[y0 - ROI_Y0 : y1 - ROI_Y0, x0 - ROI_X0 : x1 - ROI_X0]

        if ch == "Z":
            d = np.minimum(
                sd_segment(px, py, cx - hw, cy - hh, cx + hw, cy - hh),
                np.minimum(
                    sd_segment(px, py, cx + hw, cy - hh, cx - hw, cy + hh),
                    sd_segment(px, py, cx - hw, cy + hh, cx + hw, cy + hh),
                ),
            )
            m = aa_fill(d - sw, 1.25)
        elif ch == "E":
            d = np.minimum(
                sd_segment(px, py, cx - hw, cy - hh, cx - hw, cy + hh),
                np.minimum(
                    sd_segment(px, py, cx - hw, cy - hh, cx + hw, cy - hh),
                    np.minimum(
                        sd_segment(px, py, cx - hw, cy, cx + hw * 0.78, cy),
                        sd_segment(px, py, cx - hw, cy + hh, cx + hw, cy + hh),
                    ),
                ),
            )
            m = aa_fill(d - sw, 1.25)
        elif ch == "R":
            stem = sd_segment(px, py, cx - hw, cy - hh, cx - hw, cy + hh)
            top = sd_segment(px, py, cx - hw, cy - hh, cx + hw * 0.25, cy - hh)
            mid = sd_segment(px, py, cx - hw, cy + 1.0, cx + hw * 0.25, cy + 1.0)
            # Bowl arc on right
            br = (hh + 1.0) * 0.5
            bcx = cx + hw * 0.25
            bcy = cy - hh + br
            bowl_d = np.abs(np.hypot(px - bcx, py - bcy) - br)
            bowl = np.where(px >= bcx - 0.5, bowl_d, 999.0)
            leg = sd_segment(px, py, cx + hw * 0.15, cy + 1.5, cx + hw, cy + hh)
            d = np.minimum(stem, np.minimum(top, np.minimum(mid, np.minimum(bowl, leg))))
            m = aa_fill(d - sw, 1.25)
        elif ch == "O":
            d = np.abs(sd_stadium(px, py, cx, cy, hw, hh))
            m = aa_fill(d - sw, 1.25)
        elif ch == "N":
            d = np.minimum(
                sd_segment(px, py, cx - hw, cy - hh, cx - hw, cy + hh),
                np.minimum(
                    sd_segment(px, py, cx - hw, cy - hh, cx + hw, cy + hh),
                    sd_segment(px, py, cx + hw, cy - hh, cx + hw, cy + hh),
                ),
            )
            m = aa_fill(d - sw, 1.25)
        else:
            m = np.zeros_like(px)

        masks.append((x0 - ROI_X0, x1 - ROI_X0, y0 - ROI_Y0, y1 - ROI_Y0, m.astype(np.float32)))
    return masks


_WORDMARK_LETTERS = _build_wordmark_letters()


def compose_monet_rgba(neutral, c0, c1, light=False):
    """Encode neutral [0..1] + Monet accent c0 [0..1] + c1 [0..1] into exact Android
    BootAnimation Dynamic Coloring RGBA mask (BootAnimationShaders.h).
    """
    neutral = np.clip(neutral, 0.0, 1.0)
    c0 = np.clip(c0, 0.0, 1.0)
    c1 = np.clip(c1, 0.0, 1.0)
    c_strength = np.maximum(c0, c1)

    if not light:
        # Dark mode: background (0,0,0,0), neutral white (w,w,w,w) where w>=0.055.
        # Because b=0,a=0 forces useWhiteMask=0, Monet c0/c1 fade smoothly all the way
        # to 0.000 with zero hard cutoff! Neutral wins where crisp white body dominates.
        w = np.where(neutral >= 0.055, neutral, 0.0)
        use_color = (w == 0.0) | (c_strength > w * 0.62)
        r = np.where(use_color, c0, w)
        g = np.where(use_color, c1, w)
        b = np.where(use_color, 0.0, w)
        a = np.where(use_color, 0.0, w)
    else:
        # Light mode: background (1,1,1,1) -> pure white.
        # Neutral charcoal ink stays in [0.10..1.0] (always >= 0.05 -> useWhiteMask=1).
        # Monet color pixels (c_strength > 0.30) use (c0, c1, 0, 0) for crisp vivid Monet.
        ink = 1.0 - 0.88 * neutral
        use_color = c_strength > 0.30
        # Boost saturation cleanly on white so anti-aliased edge doesn't go dark
        c_norm = np.maximum(c_strength, 1e-6)
        # Keep rich Monet color where active
        r = np.where(use_color, np.clip(c0 / np.maximum(c_norm, 0.65), 0.0, 1.0), ink)
        g = np.where(use_color, np.clip(c1 / np.maximum(c_norm, 0.65), 0.0, 1.0), ink)
        b = np.where(use_color, 0.0, ink)
        a = np.where(use_color, 0.0, ink)

    rgba = np.empty((RH, RW, 4), dtype=np.uint8)
    rgba[:, :, 0] = np.clip(r * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba[:, :, 1] = np.clip(g * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba[:, :, 2] = np.clip(b * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba[:, :, 3] = np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return rgba


def embed_roi(roi_rgba, light=False):
    fill_val = 255 if light else 0
    full = np.full((H, W, 4), fill_val, dtype=np.uint8)
    full[ROI_Y0:ROI_Y1, ROI_X0:ROI_X1, :] = roi_rgba
    return full


def render_scene(part, idx):
    """Compute (neutral, c0, c1) float32 masks in ROI for (part, frame_idx)."""
    px, py = _GX, _GY
    neutral = np.zeros((RH, RW), dtype=np.float32)
    c0 = np.zeros((RH, RW), dtype=np.float32)
    c1 = np.zeros((RH, RW), dtype=np.float32)

    # Final anchor layout for '01' monogram
    CY = 975.0
    ZERO_HW = 82.0
    ZERO_HH = 132.0
    STROKE_H = 13.5  # 27 px crisp architectural stroke
    ZERO_X_FINAL = 456.0
    ONE_X_FINAL = 626.0
    DOT_X_FINAL = 674.0
    DOT_Y_FINAL = CY + ZERO_HH - 13.5

    # Default state (steady loop)
    zero_x = ZERO_X_FINAL
    zero_scale = 1.0
    zero_draw = 1.0        # 0..1 sweep of '0'
    zero_alpha = 1.0
    one_alpha = 1.0
    one_x = ONE_X_FINAL
    one_grow = 1.0         # 0..1 vertical reveal of '1'
    dot_scale = 1.0
    dot_alpha = 1.0
    dot_glow = 0.0
    word_t = 1.0           # 0..1 wordmark reveal
    bar_w = 72.0           # half-width of hairline accent bar
    bar_shimmer = -1.0     # normalized shimmer pos
    orbit_head = 0.0       # [0..1) phase around '0'
    orbit_len = 0.30       # arc length fraction of perimeter
    orbit_alpha = 1.0
    ambient_glow = 0.0
    global_fade = 1.0
    global_scale = 1.0

    # Extra intro/outro effects
    ripples = []  # (cx, cy, radius, thickness, alpha, channel: 0 or 1)
    init_dot_r = 0.0
    init_dot_a = 0.0
    close_flash = 0.0

    if part == 0:
        f = float(idx)
        # 1) Singularity ignition (f 0..18)
        if f < 22.0:
            s_in = spring_out(f / 14.0, omega=10.5, zeta=0.62)
            s_out = 1.0 - ease_in_out_cubic((f - 12.0) / 10.0)
            init_dot_r = 16.0 * s_in * (0.4 + 0.6 * s_out)
            init_dot_a = clamp(f / 5.0) * s_out
            # Dual expanding minimal ripples
            if f >= 4.0:
                rt1 = clamp((f - 4.0) / 28.0)
                ripples.append((540.0, CY, 16.0 + 185.0 * ease_out_cubic(rt1), 3.2 * (1.0 - 0.6 * rt1), (1.0 - rt1) ** 1.6 * 0.85, 0))
            if f >= 10.0:
                rt2 = clamp((f - 10.0) / 28.0)
                ripples.append((540.0, CY, 14.0 + 145.0 * ease_out_cubic(rt2), 2.4 * (1.0 - 0.5 * rt2), (1.0 - rt2) ** 1.7 * 0.70, 1))
        elif f < 40.0:
            rt1 = clamp((f - 4.0) / 28.0)
            if rt1 < 1.0:
                ripples.append((540.0, CY, 16.0 + 185.0 * ease_out_cubic(rt1), 3.2 * (1.0 - 0.6 * rt1), (1.0 - rt1) ** 1.6 * 0.85, 0))
            rt2 = clamp((f - 10.0) / 28.0)
            if rt2 < 1.0:
                ripples.append((540.0, CY, 14.0 + 145.0 * ease_out_cubic(rt2), 2.4 * (1.0 - 0.5 * rt2), (1.0 - rt2) ** 1.7 * 0.70, 1))

        # 2) Drawing the '0' (f 14..48)
        if f < 14.0:
            zero_alpha = 0.0
            zero_draw = 0.0
            orbit_alpha = 0.0
        else:
            dt = ease_in_out_cubic((f - 14.0) / 32.0)
            zero_draw = dt
            zero_alpha = clamp((f - 14.0) / 6.0)
            zero_scale = 0.82 + 0.18 * ease_out_cubic((f - 14.0) / 22.0)
            # Comet tracks the drawing tip, then smoothly transitions into loop head=0 at f=100
            if f <= 46.0:
                orbit_head = dt
                orbit_len = 0.24 * clamp(dt * 3.0)
                orbit_alpha = zero_alpha
            else:
                # From f=46..100, glide smoothly from 0.0 to 1.0 so part1 starts at exact 0.0!
                u = (f - 46.0) / (N_PART0 - 46.0)
                orbit_head = (0.0 + 1.0 * ease_in_out_cubic(u)) % 1.0
                orbit_len = 0.24 + 0.06 * u
                orbit_alpha = 1.0
            # Crisp subtle spark when '0' closes at f=46
            if 43.0 <= f <= 58.0:
                cf = (f - 43.0) / 15.0
                close_flash = math.sin(cf * math.pi) ** 2 * 0.85

        # 3) Binary split: '0' glides left & births '1' (f 44..76)
        split_t = spring_out((f - 44.0) / 30.0, omega=8.8, zeta=0.76)
        zero_x = 540.0 + (ZERO_X_FINAL - 540.0) * split_t

        if f < 46.0:
            one_alpha = 0.0
            one_grow = 0.0
        else:
            ot = spring_out((f - 46.0) / 28.0, omega=9.0, zeta=0.75)
            one_alpha = clamp((f - 46.0) / 10.0)
            one_grow = ease_out_quint((f - 46.0) / 24.0)
            one_x = 532.0 + (ONE_X_FINAL - 532.0) * ot

        # Signature Monet dot pops next to '1' (f 60..82)
        if f < 60.0:
            dot_alpha = 0.0
            dot_scale = 0.0
        else:
            dot_scale = spring_out((f - 60.0) / 20.0, omega=11.0, zeta=0.58)
            dot_alpha = clamp((f - 60.0) / 8.0)
            dot_glow = 0.35 * (1.0 - clamp((f - 68.0) / 24.0))

        # 4) Wordmark & hairline reveal (f 66..99)
        word_t = clamp((f - 66.0) / 28.0)
        bar_w = 72.0 * ease_out_quint((f - 72.0) / 26.0)
        ambient_glow = 0.14 * ease_out_cubic((f - 48.0) / 48.0)

    elif part == 1:
        # Seamless 96-frame loop (exact periodicity!)
        u = float(idx) / float(N_PART1)
        orbit_head = u
        orbit_len = 0.30
        orbit_alpha = 1.0
        # Gentle heartbeat on dot & ambient glow
        pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * u)
        dot_scale = 1.0 + 0.10 * pulse
        dot_glow = 0.20 + 0.45 * pulse
        ambient_glow = 0.12 + 0.09 * pulse
        # Subtle shimmer glides across hairline bar once per loop
        if 0.15 <= u <= 0.65:
            bar_shimmer = (u - 0.15) / 0.50

    else:
        # Part 2: Graceful exit (32 frames)
        u = float(idx) / float(N_PART2 - 1)
        eu = ease_in_out_cubic(u)
        global_fade = 1.0 - ease_in_out_cubic(clamp((u - 0.10) / 0.90))
        global_scale = 1.0 - 0.06 * eu
        orbit_head = (0.35 * eu) % 1.0
        orbit_len = 0.30 * (1.0 - 0.5 * eu)
        orbit_alpha = global_fade
        ambient_glow = 0.12 * global_fade
        # Outward final whisper ring
        ripples.append((ZERO_X_FINAL, CY, 110.0 + 130.0 * ease_out_cubic(u), 2.5, (1.0 - u) ** 1.5 * 0.65, 0))

    # Apply global scale around visual center (540, 1050) for part2 exit
    if global_scale != 1.0:
        px = 540.0 + (px - 540.0) / global_scale
        py = 1050.0 + (py - 1050.0) / global_scale

    # --- 0. Subtle Ambient Radial Glow (Dark mode polish, Monet dual-tone) ---
    if ambient_glow > 0.005:
        d_glow0 = np.hypot((px - zero_x) * 0.85, (py - CY) * 0.72)
        g0 = np.exp(-(d_glow0 / 165.0) ** 2) * ambient_glow * 0.75
        d_glow1 = np.hypot((px - one_x) * 0.90, (py - CY) * 0.75)
        g1 = np.exp(-(d_glow1 / 155.0) ** 2) * ambient_glow * 0.65
        c0 = np.maximum(c0, g0)
        c1 = np.maximum(c1, g1)

    # --- 1. Intro/Outro Ripples ---
    for rcx, rcy, rrad, rthick, ralp, ch in ripples:
        if ralp <= 0.01:
            continue
        rm = aa_stroke(sd_circle(px, py, rcx, rcy, rrad), rthick, 1.8) * ralp
        if ch == 0:
            c0 = np.maximum(c0, rm)
        else:
            c1 = np.maximum(c1, rm)

    # --- 2. Singularity Dot (f 0..22) ---
    if init_dot_a > 0.01 and init_dot_r > 0.5:
        dm = aa_fill(sd_circle(px, py, 540.0, CY, init_dot_r), 1.5) * init_dot_a
        halo = np.exp(-(np.hypot(px - 540.0, py - CY) / (init_dot_r * 2.4 + 4.0)) ** 2) * init_dot_a * 0.45
        c0 = np.maximum(c0, np.maximum(dm, halo))
        neutral = np.maximum(neutral, aa_fill(sd_circle(px, py, 540.0, CY, init_dot_r * 0.48), 1.2) * init_dot_a)

    # --- 3. Monogram '0' (Precision Stadium + Monet Orbital Energy Arc) ---
    if zero_alpha > 0.01:
        hw = ZERO_HW * zero_scale
        hh = ZERO_HH * zero_scale
        sh = STROKE_H * zero_scale
        sd0 = sd_stadium(px, py, zero_x, CY, hw, hh)
        ring_mask = aa_stroke(sd0, sh, 1.4) * zero_alpha
        ang = stadium_angle_norm(px, py, zero_x, CY)

        if zero_draw < 0.999:
            # Smoothly reveal stroke clockwise from angle 0 to zero_draw
            draw_edge = np.clip((zero_draw - ang) / 0.025, 0.0, 1.0)
            ring_mask = ring_mask * draw_edge

        # Neutral crisp architectural '0' core
        neutral = np.maximum(neutral, ring_mask * global_fade)

        # Precision outer orbital ring around '0' (matches ZeroOne brand banner!)
        hair_sd = sd_stadium(px, py, zero_x, CY, hw + 24.0 * zero_scale, hh + 24.0 * zero_scale)
        hair_base = aa_stroke(hair_sd, 2.2, 1.35) * zero_alpha * global_fade
        if zero_draw < 0.999:
            hair_base = hair_base * np.clip((zero_draw - ang) / 0.04, 0.0, 1.0)
        # Subtle dual-tone gradient around the full outer precision ring (top-left c0, bottom-right c1)
        ring_grad = 0.5 + 0.5 * np.sin(ang * 2.0 * math.pi - 0.6)
        c0 = np.maximum(c0, hair_base * (0.28 + 0.28 * (1.0 - ring_grad)))
        c1 = np.maximum(c1, hair_base * (0.22 + 0.30 * ring_grad))

        # Monet Orbital Energy Arc gliding smoothly along BOTH the outer ring and '0' contour!
        if orbit_alpha > 0.01 and orbit_len > 0.01:
            dist_behind = np.mod(orbit_head - ang, 1.0)
            in_arc = dist_behind <= orbit_len
            u_arc = np.where(in_arc, dist_behind / orbit_len, 1.0)
            head_fade = smoothstep(0.0, 0.08, u_arc)
            tail_fade = (1.0 - smoothstep(0.08, 1.0, u_arc)) ** 1.35
            arc_env = np.where(in_arc, head_fade * tail_fade, 0.0) * orbit_alpha * global_fade

            c0_w = np.clip(1.0 - u_arc * 1.45, 0.0, 1.0)
            c1_w = np.clip((u_arc - 0.15) * 1.35, 0.0, 1.0) * (1.0 - u_arc * 0.5)

            # Vivid highlight gliding on the outer precision orbital ring
            outer_comet = aa_stroke(hair_sd, 3.0, 1.4) * arc_env
            c0 = np.maximum(c0, outer_comet * (0.35 + 0.65 * c0_w) * 1.2)
            c1 = np.maximum(c1, outer_comet * c1_w * 1.1)

            # Matching luminous reflection sweeping across the inner '0' stroke
            arc_on_ring = ring_mask * arc_env
            c0 = np.maximum(c0, arc_on_ring * (0.25 + 0.75 * c0_w) * 1.10)
            c1 = np.maximum(c1, arc_on_ring * c1_w * 1.00)

            # Soft luminous aura hugging the orbital arc
            aura_band = np.exp(-((np.abs(hair_sd)) / 18.0) ** 2) * arc_env * 0.40
            c0 = np.maximum(c0, aura_band * c0_w)
            c1 = np.maximum(c1, aura_band * c1_w)

        # Closure spark at top of '0' when ring finishes drawing
        if close_flash > 0.01:
            d_sp = np.hypot(px - zero_x, py - (CY - hh))
            sp = np.exp(-(d_sp / 28.0) ** 2) * close_flash
            c0 = np.maximum(c0, sp)
            neutral = np.maximum(neutral, np.exp(-(d_sp / 12.0) ** 2) * close_flash * 0.85)

    # --- 4. Monogram '1' (Architectural Monolith + Diagonal Serif) ---
    if one_alpha > 0.01 and one_grow > 0.01:
        top_y = CY - ZERO_HH + STROKE_H
        bot_y = CY + ZERO_HH - STROKE_H
        cur_bot = top_y + (bot_y - top_y) * one_grow

        # Vertical stem (rounded ends via segment SDF)
        d_stem = sd_segment(px, py, one_x, top_y, one_x, cur_bot)
        # Architectural 42-degree top-left spur (grows in with the top of '1')
        spur_t = clamp(one_grow * 2.2)
        spur_ax = one_x
        spur_ay = top_y
        spur_bx = one_x - 42.0 * spur_t
        spur_by = top_y + 34.0 * spur_t
        d_spur = sd_segment(px, py, spur_ax, spur_ay, spur_bx, spur_by)

        d_one = np.minimum(d_stem, d_spur)
        one_mask = aa_fill(d_one - STROKE_H, 1.4) * one_alpha * global_fade
        neutral = np.maximum(neutral, one_mask)

        # Subtle Monet vertical sheen along top spur of '1'
        if one_grow > 0.5:
            spur_glow = aa_fill(d_spur - STROKE_H, 1.4) * one_alpha * global_fade * 0.28
            # Keep '1' predominantly crisp neutral white/ink so '0' orbital + dot carry Monet balance
            _ = spur_glow

    # --- 5. Signature Kinetic Monet Dot beside foot of '1' ---
    if dot_alpha > 0.01 and dot_scale > 0.01:
        dr = 13.5 * dot_scale
        d_dot = sd_circle(px, py, DOT_X_FINAL, DOT_Y_FINAL, dr)
        dot_mask = aa_fill(d_dot, 1.35) * dot_alpha * global_fade
        c1 = np.maximum(c1, dot_mask)
        # Subtle cyan-violet blend inside dot core
        c0 = np.maximum(c0, dot_mask * 0.22)
        if dot_glow > 0.01:
            dg = np.exp(-(np.hypot(px - DOT_X_FINAL, py - DOT_Y_FINAL) / 34.0) ** 2) * dot_glow * dot_alpha * global_fade * 0.55
            c1 = np.maximum(c1, dg)

    # --- 6. Wordmark 'ZEROONE' (Masked Staggered Glide-Up) ---
    if word_t > 0.01:
        # Center-out stagger order for indices 0..6 (O=3, R/O=2,4, E/N=1,5, Z/E=0,6)
        for li, (lx0, lx1, ly0, ly1, lmask) in enumerate(_WORDMARK_LETTERS):
            dist_c = abs(li - 3)
            delay = dist_c * 0.12
            lt = ease_out_cubic(clamp((word_t - delay) / (1.0 - 0.36)))
            if lt <= 0.005:
                continue
            dy_px = int(round((1.0 - lt) * 16.0))
            sy0 = ly0 + dy_px
            sy1 = ly1 + dy_px
            if sy1 <= RH and sy0 >= 0:
                neutral[sy0:sy1, lx0:lx1] = np.maximum(
                    neutral[sy0:sy1, lx0:lx1],
                    lmask * lt * 0.92 * global_fade,
                )

    # --- 7. Minimalist Hairline Monet Accent Bar under Wordmark ---
    if bar_w > 1.0:
        bar_y = 1294.0
        d_bar = sd_box(px, py, 540.0, bar_y, bar_w, 1.8, 1.8)
        bar_mask = aa_fill(d_bar, 1.2) * global_fade
        # Smooth left-to-right gradient c0 -> c1 across bar
        bx = np.clip((px - (540.0 - bar_w)) / (2.0 * bar_w + 1e-6), 0.0, 1.0)
        base_int = 0.72
        if bar_shimmer >= 0.0:
            sh = np.exp(-((bx - bar_shimmer) / 0.14) ** 2) * 0.38
            base_int = np.clip(base_int + sh, 0.0, 1.0)
        c0 = np.maximum(c0, bar_mask * (1.0 - bx * 0.75) * base_int)
        c1 = np.maximum(c1, bar_mask * (0.25 + bx * 0.75) * base_int)

    return neutral, c0, c1


def _render_job(args):
    part, idx = args
    neutral, c0, c1 = render_scene(part, idx)

    dark_roi = compose_monet_rgba(neutral, c0, c1, light=False)
    light_roi = compose_monet_rgba(neutral, c0, c1, light=True)

    dark_full = embed_roi(dark_roi, light=False)
    light_full = embed_roi(light_roi, light=True)

    buf_d = io.BytesIO()
    Image.fromarray(dark_full, "RGBA").save(buf_d, format="PNG", optimize=True, compress_level=6)
    buf_l = io.BytesIO()
    Image.fromarray(light_full, "RGBA").save(buf_l, format="PNG", optimize=True, compress_level=6)

    fname = f"part{part}/zeroone_{idx:03d}.png"
    return part, idx, fname, buf_d.getvalue(), buf_l.getvalue()


def simulate_shader(rgba_bytes, c0_rgb, c1_rgb):
    """Simulate exact Android BootAnimationShaders.h dynamic color GLSL output for preview."""
    arr = np.array(Image.open(io.BytesIO(rgba_bytes)).convert("RGBA"), dtype=np.float32) / 255.0
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]
    use_white = (r >= 0.05) & (g >= 0.05) & (b >= 0.05) & (a >= 0.05)
    c0 = np.array(c0_rgb, dtype=np.float32) / 255.0
    c1 = np.array(c1_rgb, dtype=np.float32) / 255.0
    col = r[:, :, None] * c0 + g[:, :, None] * c1
    w = ((r + g + b + a) * 0.25)[:, :, None]
    out = np.where(use_white[:, :, None], w, col)
    return Image.fromarray(np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8), "RGB")


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "/tmp/zeroone_bootanim"
    os.makedirs(out_dir, exist_ok=True)

    jobs = (
        [(0, i) for i in range(N_PART0)]
        + [(1, i) for i in range(N_PART1)]
        + [(2, i) for i in range(N_PART2)]
    )
    workers = min(cpu_count(), 32)
    print(f"Rendering {len(jobs)} frames x2 (dark + light) across {workers} workers...", flush=True)

    with Pool(workers) as pool:
        results = pool.map(_render_job, jobs, chunksize=4)

    results.sort(key=lambda x: (x[0], x[1]))

    desc_dark = (
        f"{W} {H} {FPS}\n"
        f"dynamic_colors part0 {START_C0_HEX} {START_C1_HEX} {START_C2_HEX} {START_C3_HEX} 0 {N_PART0 - 1}\n"
        f"c 1 0 part0 #000000\n"
        f"c 0 0 part1 #000000\n"
        f"c 1 0 part2 #000000\n"
    )
    desc_light = (
        f"{W} {H} {FPS}\n"
        f"dynamic_colors part0 {START_C0_HEX} {START_C1_HEX} {START_C2_HEX} {START_C3_HEX} 0 {N_PART0 - 1}\n"
        f"c 1 0 part0 #FFFFFF\n"
        f"c 0 0 part1 #FFFFFF\n"
        f"c 1 0 part2 #FFFFFF\n"
    )

    dark_zip = os.path.join(out_dir, "bootanimation-dark.zip")
    light_zip = os.path.join(out_dir, "bootanimation.zip")

    with zipfile.ZipFile(dark_zip, "w") as zd, zipfile.ZipFile(light_zip, "w") as zl:
        zd.writestr("desc.txt", desc_dark.encode("utf-8"), compress_type=zipfile.ZIP_STORED)
        zl.writestr("desc.txt", desc_light.encode("utf-8"), compress_type=zipfile.ZIP_STORED)
        for part, idx, fname, bd, bl in results:
            zd.writestr(fname, bd, compress_type=zipfile.ZIP_STORED)
            zl.writestr(fname, bl, compress_type=zipfile.ZIP_STORED)

    print(f"Wrote {dark_zip} ({os.path.getsize(dark_zip) / 1e6:.2f} MB)", flush=True)
    print(f"Wrote {light_zip} ({os.path.getsize(light_zip) / 1e6:.2f} MB)", flush=True)

    # Render visual contact sheet simulating exact Android Monet GLSL shader!
    by_key = {(p, i): (bd, bl) for p, i, _, bd, bl in results}
    picks = [(0, 12), (0, 32), (0, 56), (0, 82), (1, 24), (1, 66)]
    tw, th = 270, 540
    # 3 rows: Dark (ZeroOne Cyan/Violet), Dark (Monet Emerald/Mint), Light (ZeroOne Cyan/Violet)
    sheet = Image.new("RGB", (tw * len(picks), th * 3), (18, 18, 22))
    palettes = [
        ("dark", (0, 212, 255), (124, 92, 255)),
        ("dark", (52, 211, 153), (251, 191, 36)),
        ("light", (0, 155, 220), (108, 72, 235)),
    ]
    for row, (mode, c0, c1) in enumerate(palettes):
        for col, key in enumerate(picks):
            raw = by_key[key][0] if mode == "dark" else by_key[key][1]
            img = simulate_shader(raw, c0, c1).resize((tw, th), Image.Resampling.LANCZOS)
            sheet.paste(img, (col * tw, row * th))
    preview_path = os.path.join(out_dir, "preview_sheet.png")
    sheet.save(preview_path, optimize=True)
    print(f"Wrote preview: {preview_path}", flush=True)


if __name__ == "__main__":
    main()
