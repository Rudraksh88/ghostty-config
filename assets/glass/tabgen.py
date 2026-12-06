#!/usr/bin/env python3
"""Generate the glass tab pill images for glass-tabs.css.

The light is a per-pixel port of the glass-light shader (MusiK's
am_glassedge.frag, ~/.claude/skills/glass-light/assets): a rim light and an
exponential glow under it, swelling to mid-edge in a cosine bell across the
straight span; thin lines on the true distance from the edge (depth /
packing) so they stay even round the corners. All of it is solved on the
shader's cubic corner, so the corners are a squircle, not circular arcs.
There is no content tint and no frost: CSS backgrounds can't sample what is
beneath them.

Two departures, after Rex's panels. The shader fades its top light out over
a fixed band (verticalMask) and keeps a separate, dimmer side rim; on a pill
that is short enough for the corners to be most of the side, the light
dropped at the shoulder and read as cut off. Here the rim runs on round the
corner and fades with the distance from the top (or bottom) edge, to nothing
at mid-height. And the dark outline follows which way the edge faces: full
on the sides, OUTLINE_CENTER of that under the rim across the top and
bottom, eased round the corner, with the light inset by its width down the
sides.

Each image is rendered at device resolution (logical size x SCALE) and shown
by GTK at the logical size, so it lands 1:1 on the screen. That ties it to
the 1.5x display scale and to the tab size in glass-tabs.css: rerun with the
new numbers if either changes.

The image covers the tab's box, and the pill inside it may be smaller, so
that its edges land on whole device pixels:
  - Height: a 30px pill centred in the 44px bar has its edges on half
    pixels (7 x 1.5), which smears the 1px rim over two rows. The box stays
    32px (on whole pixels) and the 30px pill sits inside it on whole rows,
    a third of a pixel off centre.
  - Width: the tab is libadwaita's 215px, 322.5 device px. The image is
    323 px wide, anchored left (glass-tabs.css), and the pill 322 px of it,
    a third of a pixel short on the right. A 214px tab (321 px) needed a 1px
    margin to keep every tab on the same pixel phase, and with it libadwaita
    clipped the tab's right edge.

GTK composites ordinary (straight-alpha) images, so the light can't be added
plus-lighter (alpha 0) as the shader does. It is laid over as white instead,
at the alpha that adds the same light over the bar colour (BAR_LEVEL); over
the dark bar the difference is small.

usage: tabgen.py [outdir]   (default: this script's directory)
"""
import math
import os
import re
import sys

import numpy as np
from PIL import Image

SCALE = 1.5                      # device px per logical px
WIDTH = 255                      # --glass-tab-width in glass-tabs.css; odd (see there)
# Per image: (box, pill) heights. The box is --tab-height in glass-tabs.css.
HEIGHTS = {'': (32, 30), '-maximized': (30, 30)}

# Shape: a rounded rect on the shader's cubic corner. handle 0.5523 is a
# circle; higher is squarer (squircle-like). RADIUS is capped at half the
# pill's height (a capsule).
RADIUS = 11
HANDLE = 0.85

# Fill under the light (white, alpha).
FILL = 0.06
HOVER_FILL = 0.03
# The drag icon floats over arbitrary content: tabs.css's bar colour
# (--tabbar-bg) under tabs.css's drag wash (--tab-bg-drag), then the light.
DRAG_BASE = (18, 18, 18, 0.80)
DRAG_FILL = 0.13

# Light, in the shader's units (AmGlassEdge.qml values x INTENSITY).
INTENSITY = 0.396                # rim and glow together
RIM_LIGHT = 0.39                # AmGlassEdge 0.328
RIM_DEPTH = 1.0
GLOW_LIGHT = 0.07
GLOW_DEPTH = 11.0                # the card's 30.7 fills a 32px pill
BELL_ENDS = 0.77
BELL_PEAK = 1.22
# The rim fades with the distance from the top (bottom) edge, as
# (1 - d / half height) ** SIDE_FADE: 1 is linear, higher fades sooner.
SIDE_FADE = 4.0
GLOW_FALLOFF = 2.5               # kGlowFalloff

# Dark outline, all round: full on the sides, OUTLINE_CENTER of that across
# the top and bottom (the shader's outlineCenter), eased round the corner by
# s ** OUTLINE_POWER, s the sideways part of the edge's normal. With none
# across the top it stopped dead where the corner began.
OUTLINE = (0, 0, 0, 0.40)
OUTLINE_WIDTH = 1.0
OUTLINE_CENTER = 0.45
OUTLINE_POWER = 1.0

BAR_LEVEL = 0.07                 # the bar's brightness, for the white-over light


def corner(t, handle):
    """The top-left corner about its centre, radius 1, from (-1, 0) to (0, -1)."""
    u = 1.0 - t
    b = 3.0 * u * u * t
    c = 3.0 * u * t * t
    return (-(u ** 3) - b - c * handle, -b * handle - c - t ** 3)


def depth_at(px, py, w, h, r, handle):
    """How far in the contour through each point lies (depthAt)."""
    qx = np.minimum(px, w - px)
    qy = np.minimum(py, h - py)
    diff = qx - qy
    depth = np.minimum(qx, qy)
    in_corner = np.abs(diff) < r
    target = diff / r
    lo = np.zeros_like(px)
    hi = np.ones_like(px)
    for _ in range(24):
        mid = 0.5 * (lo + hi)
        bx, by = corner(mid, handle)
        below = (bx - by) < target
        lo = np.where(below, mid, lo)
        hi = np.where(below, hi, mid)
    cx, _ = corner(0.5 * (lo + hi), handle)
    return np.where(in_corner, qx - r - r * cx, depth)


def derivatives(field):
    """dFdx / dFdy per device pixel."""
    dy, dx = np.gradient(field)
    return dx, dy


def coverage(distance):
    """Pixel coverage of distance < 0 from its slope (the shader's coverage())."""
    dx, dy = derivatives(distance)
    sx, sy = np.abs(dx), np.abs(dy)
    major = np.maximum(np.maximum(sx, sy), 1e-5)
    minor = np.minimum(sx, sy)
    x = np.abs(distance)
    edge = 0.5 * (major + minor) - x
    tail = np.where(x >= 0.5 * (major + minor), 0.0,
                    np.where(x <= 0.5 * (major - minor), 0.5 - x / major,
                             edge * edge / (2.0 * major * np.maximum(minor, 1e-5))))
    return np.where(distance < 0.0, 1.0 - tail, tail)


def bell(px, w, r):
    t = np.clip((px - r) / max(w - 2.0 * r, 1.0), 0.0, 1.0)
    return (BELL_PEAK + BELL_ENDS) * 0.5 + (BELL_PEAK - BELL_ENDS) * 0.5 * np.cos(2 * np.pi * (t - 0.5))


def glow_falloff(u):
    end = np.exp(-GLOW_FALLOFF)
    return (np.exp(-GLOW_FALLOFF * u) - end) / (1.0 - end)


def bands_added(lo, hi, depth, exponential, inner_edge):
    """Added light over depths lo .. hi per unit depth: one stroke of width
    step + 0.5 per band, at its shape's value."""
    if depth <= 0:
        return np.zeros_like(lo)
    steps = max(int(np.ceil(depth)), 1)
    step = depth / steps
    half = (step + 0.5) * 0.5
    total = np.zeros_like(lo)
    span = hi - lo
    for i in range(steps):
        centre = inner_edge + i * step
        u = i / steps
        shape = glow_falloff(u) if exponential else 1.0 - u
        total += shape * np.clip(np.minimum(hi, centre + half) - np.maximum(lo, centre - half), 0.0, span)
    return total / span


def bell_glow(depth, glow_light, inner_edge):
    f = depth - 0.5
    row = np.floor(f)
    a = np.where(row < 0, 0.0, bands_added(row, row + 1.0, GLOW_DEPTH, True, inner_edge))
    b = np.where(row + 1 < 0, 0.0, bands_added(row + 1.0, row + 2.0, GLOW_DEPTH, True, inner_edge))
    return glow_light * (a + (b - a) * (f - row))


def vertical_mask(py, h, band_depth, r, inner_edge):
    fade = min(max((inner_edge + r * 0.5 + band_depth) / h, 0.0), 0.5)
    t = py / h
    return np.clip(np.maximum(1.0 - t / fade, (t - (1.0 - fade)) / fade), 0.0, 1.0)


def hash12(x, y):
    p3 = np.stack([x, y, x], axis=-1) * 0.1031
    p3 = p3 - np.floor(p3)
    p3 = p3 + np.sum(p3 * (p3[..., [1, 2, 0]] + 33.33), axis=-1, keepdims=True)
    v = (p3[..., 0] + p3[..., 1]) * p3[..., 2]
    return v - np.floor(v)


def render(box_w, box_h, h, kind):
    """An image of the box_w x box_h tab box (rounded up to whole device
    pixels) with the pill in it, its edges on whole device pixels: h tall,
    and as wide as the box in whole pixels, from the left."""
    lit_on = kind != 'hover'
    dw, dh = int(np.ceil(box_w * SCALE - 1e-9)), int(round(box_h * SCALE))
    w = np.floor(box_w * SCALE + 1e-9) / SCALE
    offset = (dh - int(round(h * SCALE))) // 2
    jj, ii = np.mgrid[0:dh, 0:dw].astype(np.float64)
    px = (ii + 0.5) / SCALE
    py = (jj - offset + 0.5) / SCALE
    unit = 1.0 / SCALE
    r = min(RADIUS, h / 2.0, w / 2.0)

    depth = depth_at(px, py, w, h, r, HANDLE)
    gx, gy = derivatives(depth)
    slope = np.hypot(gx, gy)
    packing = np.clip(slope / unit, 0.0, 1.0)
    dist = depth / np.maximum(packing, 0.3)
    shape = np.clip(coverage(-dist), 0.0, 1.0)

    # Which way the edge faces: 1 on the sides, 0 across the top and bottom.
    sideways = (np.abs(gx) / np.maximum(slope, 1e-9)) ** OUTLINE_POWER
    outline_strength = OUTLINE_CENTER + (1.0 - OUTLINE_CENTER) * sideways
    # Down the sides the light starts inside the outline; across the top and
    # bottom it lies over it, on the outermost row.
    inner_edge = OUTLINE_WIDTH * sideways
    inside = coverage(inner_edge - dist)

    lit = np.zeros_like(px)
    if lit_on:
        across = bell(px, w, r)
        from_edge = np.clip(np.minimum(py, h - py) / (h / 2.0), 0.0, 1.0)
        rim_row = across * (1.0 - from_edge) ** SIDE_FADE
        rim = RIM_LIGHT * INTENSITY * bands_added(dist - 0.5 * unit, dist + 0.5 * unit,
                                                  RIM_DEPTH, False, inner_edge)
        glow = bell_glow(depth, GLOW_LIGHT * INTENSITY, 0.0)
        lit = (glow * vertical_mask(py, h, GLOW_DEPTH, r, 0.0) * across * packing
               + rim * rim_row) * inside
        lit = np.clip(lit, 0.0, 1.0)

    band = np.clip(coverage(dist - OUTLINE_WIDTH) - coverage(dist), 0.0, 1.0)
    oa = OUTLINE[3] * band * outline_strength if lit_on else np.zeros_like(px)

    # Composite, premultiplied: fill, outline over it, light over both.
    a = np.zeros_like(px)
    c = np.zeros(px.shape + (3,))
    if kind == 'drag':
        ba = DRAG_BASE[3] * shape
        c = np.array(DRAG_BASE[:3]) / 255.0 * ba[..., None]
        a = ba
    fa = {'active': FILL, 'hover': HOVER_FILL, 'drag': DRAG_FILL}[kind] * shape
    c = fa[..., None] + c * (1.0 - fa[..., None])
    a = fa + a * (1.0 - fa)
    orgb = np.array(OUTLINE[:3]) / 255.0
    c = orgb * oa[..., None] + c * (1.0 - oa[..., None])
    a = oa + a * (1.0 - oa)
    la = lit / (1.0 - BAR_LEVEL)
    c = la[..., None] + c * (1.0 - la[..., None])
    a = la + a * (1.0 - la)

    # Straight alpha, 8 bit, with the shader's triangular dither on alpha
    # (the glow is a few code values deep and would band).
    rgb = np.where(a[..., None] > 1e-6, c / np.maximum(a[..., None], 1e-6), 0.0)
    noise = hash12(ii + 0.5, jj + 0.5) + hash12(ii + 17.5, jj + 59.5) - 1.0
    alpha = np.clip(np.floor(a * 255.0 + noise + 0.5), 0, 255)
    out = np.dstack([np.clip(np.round(rgb * 255.0), 0, 255), alpha]).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


def check_css():
    """Warn when glass-tabs.css's widths don't match WIDTH: GTK would scale
    the images, and the pill came out squeezed and crooked."""
    css_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'glass-tabs.css')
    image_width = math.ceil(WIDTH * SCALE - 1e-9) / SCALE
    want = {'--glass-tab-width': '%gpx' % WIDTH,
            '--glass-tab-image-width': '%.3fpx' % image_width}
    try:
        css = open(css_path).read()
    except OSError as error:
        print('tabgen: could not read %s: %s' % (css_path, error), file=sys.stderr)
        return
    ok = True
    for name, value in want.items():
        found = re.search(r'%s:\s*([0-9.]+)px' % re.escape(name), css)
        if not found or abs(float(found.group(1)) - float(value[:-2])) > 0.002:
            ok = False
            print('tabgen: glass-tabs.css has %s: %s, the images need %s'
                  % (name, found.group(1) + 'px' if found else '(missing)', value), file=sys.stderr)
    if WIDTH % 2 == 0:
        ok = False
        print('tabgen: WIDTH %d is even; with libadwaita\'s 5px gap every other tab'
              ' lands half a device pixel off. Use an odd width.' % WIDTH, file=sys.stderr)
    if not ok:
        print('tabgen: in glass-tabs.css :root, set\n    %s: %s;\n    %s: %s;'
              % ('--glass-tab-width', want['--glass-tab-width'],
                 '--glass-tab-image-width', want['--glass-tab-image-width']), file=sys.stderr)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
    os.makedirs(out, exist_ok=True)
    for suffix, (box_h, h) in HEIGHTS.items():
        render(WIDTH, box_h, h, 'active').save(os.path.join(out, 'tab-active%s.png' % suffix))
        render(WIDTH, box_h, h, 'hover').save(os.path.join(out, 'tab-hover%s.png' % suffix))
    render(WIDTH, *HEIGHTS[''], 'drag').save(os.path.join(out, 'tab-drag.png'))
    check_css()


if __name__ == '__main__':
    main()
