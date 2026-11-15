#!/usr/bin/env python3
"""Generate macOS glass traffic-light SVGs that mirror the KustomSierraBreeze
decoration's Glass highlights (drawMacSierraButtonFace / macGlass in
breezebutton.cpp).

Every circle is drawn in a 14x14 viewBox (radius 7), so the image box is the
circle's box. Two flavours:

  plus   - additive (plus-lighter) layers done with mix-blend-mode; exact in
           Chromium/Electron (Obsidian).
  baked  - additive layers replaced by normal-blend colours computed from what
           lies beneath them; for renderers without plus-lighter (librsvg/GTK).

usage: glassgen.py <outdir> <flavour> <device-radius-px>
"""
import math
import os
import sys

R = 7.0
C = 7.0

# --- constants copied from breezebutton.cpp -------------------------------
GLOW_EDGE = (0.486, 0.438, 0.0, 0.518)            # offset, width, minimumWidth px, falloff
RIM_EDGE = (0.568, 0.165, 2.31, 0.73)
MUTED_RIM_EDGE = (0.343, 0.2915, 0.0, 2.237)
MUTED_RIM_PEAK_EDGE = (2.309, 0.1364, 0.0, 0.475)
GLOW_STRENGTH = 0.348
RIM_LIGHT = 0.339
MUTED_RIM_STRENGTH = 0.375
MUTED_RIM_PEAK_STRENGTH = 0.33
HOVER_LIGHT = 0.16
PRESS_SHADE = 0.08
MUTED_HOVER_LIGHT = 0.47
MUTED_PRESS_SHADE = 0.25
MUTED_OPACITY = 0.2                                # MutedButtonOpacity
MUTED_TOP, MUTED_BOTTOM = 0.85, 0.575
BLOOM_OFFSET, BLOOM_RADIUS, BLOOM_CORE = 0.692, 0.771, 0.452

PALETTE = {  # top, bottom, bloom, glow
    'red':    ((253, 68, 56), (233, 80, 72), (231, 94, 87), (183, 168, 164)),
    'yellow': ((255, 159, 5), (246, 197, 0), (243, 196, 29), (162, 198, 26)),
    'green':  ((0, 183, 0), (19, 178, 0), (71, 187, 43), (255, 206, 127)),
}
STOPS = 8


def rgb(c):
    return 'rgb(%d,%d,%d)' % tuple(max(0, min(255, round(v))) for v in c)


def f(v):
    return ('%.4f' % v).rstrip('0').rstrip('.')


class Svg:
    def __init__(self):
        self.defs = []
        self.body = []
        self.n = 0

    def gid(self):
        self.n += 1
        return 'g%d' % self.n

    def circle(self, fill, extra=''):
        self.body.append('<circle cx="7" cy="7" r="7" fill="%s"%s/>' % (fill, extra))

    def linear(self, top, bottom):
        i = self.gid()
        stops = ''.join('<stop offset="%s" stop-color="%s" stop-opacity="%s"/>' % (o, rgb(c), f(a))
                        for o, (c, a) in ((0, top), (1, bottom)))
        self.defs.append('<linearGradient id="%s" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="14">%s</linearGradient>' % (i, stops))
        return 'url(#%s)' % i

    def radial(self, cy, r, stops):
        i = self.gid()
        s = ''.join('<stop offset="%s" stop-color="%s" stop-opacity="%s"/>' % (f(o), rgb(c), f(a)) for o, c, a in stops)
        self.defs.append('<radialGradient id="%s" gradientUnits="userSpaceOnUse" cx="7" cy="%s" r="%s">%s</radialGradient>' % (i, f(cy), f(r), s))
        return 'url(#%s)' % i

    def text(self):
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 14 14">'
                '<defs>%s</defs>%s</svg>\n' % (''.join(self.defs), ''.join(self.body)))


def edge_stops(edge, device_radius, mirrored, color, alpha):
    """fillMacGlassEdgeLight(): centre offset*R below (above) the circle's,
    radius R(1+offset), band width max(width*R, minimumWidth device px)."""
    offset, width, min_px, falloff = edge
    w = width * R
    if min_px > 0:
        w = max(w, min_px * R / device_radius)
    lr = R * (1 + offset)
    start = max(0.0, 1 - w / lr)
    cy = C + (-offset if mirrored else offset) * R
    stops = [(start + (1 - start) * i / STOPS, color, alpha * (i / STOPS) ** falloff) for i in range(STOPS + 1)]
    return cy, lr, stops


def edge_alpha(edge, device_radius, mirrored, x, y):
    """Strength (0..1) of an edge light at a point, for baking."""
    offset, width, min_px, falloff = edge
    w = width * R
    if min_px > 0:
        w = max(w, min_px * R / device_radius)
    lr = R * (1 + offset)
    cy = C + (-offset if mirrored else offset) * R
    d = math.hypot(x - C, y - cy)
    t = (d - (lr - w)) / w
    return max(0.0, min(1.0, t)) ** falloff


def over(c, layer, a):
    return tuple(ci * (1 - a) + li * a for ci, li in zip(c, layer))


def active(hue, state, flavour, device_radius):
    top, bottom, bloom, glow = PALETTE[hue]
    add = HOVER_LIGHT * 255 if state == 'hover' else 0.0
    mul = 1 - PRESS_SHADE if state == 'pressed' else 1.0
    baked = flavour == 'baked'
    # Hover light and press shade sit between the glow and the rims. Baked,
    # they are folded into the colours of the layers beneath: adding white to
    # a stack of normal-blend layers adds it to each layer, and laying black
    # over it scales each one.
    adj = (lambda c: tuple(min(255.0, v + add) * mul for v in c)) if baked else (lambda c: c)

    s = Svg()
    s.circle(s.linear((adj(top), 1), (adj(bottom), 1)))
    s.circle(s.radial(C + BLOOM_OFFSET * R, BLOOM_RADIUS * R,
                      [(0, adj(bloom), 1), (BLOOM_CORE, adj(bloom), 1), (1, adj(bloom), 0)]))
    cy, lr, st = edge_stops(GLOW_EDGE, device_radius, False, adj(glow), GLOW_STRENGTH)
    s.circle(s.radial(cy, lr, st))

    if not baked:
        if state == 'hover':
            s.circle('#fff', ' fill-opacity="%s" style="mix-blend-mode:plus-lighter"' % f(HOVER_LIGHT))
        elif state == 'pressed':
            s.circle('#000', ' fill-opacity="%s"' % f(PRESS_SHADE))
        for mirrored in (False, True):
            cy, lr, st = edge_stops(RIM_EDGE, device_radius, mirrored, (255, 255, 255), RIM_LIGHT)
            s.circle(s.radial(cy, lr, st), ' style="mix-blend-mode:plus-lighter"')
        return s.text()

    # Baked rims: plus-lighter adds 255*a*RIM_LIGHT to the colour beneath.
    # Laying colour (beneath + 255*RIM_LIGHT) over it at alpha a matches that
    # wherever no channel clips. "Beneath" is the stack at the rim's centre.
    for mirrored, y in ((False, 0.25), (True, 13.75)):
        c = tuple(min(255.0, v + add) for v in (top if not mirrored else bottom))
        if not mirrored:
            c = over(c, tuple(min(255.0, v + add) for v in glow),
                     GLOW_STRENGTH * edge_alpha(GLOW_EDGE, device_radius, False, 7, y))
        else:
            c = tuple(min(255.0, v + add) for v in bloom)
        c = tuple(v * mul for v in c)
        lit = tuple(v + 255 * RIM_LIGHT for v in c)
        cy, lr, st = edge_stops(RIM_EDGE, device_radius, mirrored, lit, 1.0)
        s.circle(s.radial(cy, lr, st))
    return s.text()


def muted(state, device_radius):
    """What whiteTint() makes of the muted glass: white at the muted opacity
    times the fill's alpha, with white rims laid over it."""
    o = MUTED_OPACITY * {'idle': 1.0, 'hover': 1 + MUTED_HOVER_LIGHT, 'pressed': 1 - MUTED_PRESS_SHADE}[state]
    white = (255, 255, 255)
    s = Svg()
    s.circle(s.linear((white, o * MUTED_TOP), (white, o * MUTED_BOTTOM)))
    for edge, strength in ((MUTED_RIM_EDGE, MUTED_RIM_STRENGTH), (MUTED_RIM_PEAK_EDGE, MUTED_RIM_PEAK_STRENGTH)):
        for mirrored in (False, True):
            cy, lr, st = edge_stops(edge, device_radius, mirrored, white, strength)
            s.circle(s.radial(cy, lr, st))
    return s.text()


def main():
    out, flavour, device_radius = sys.argv[1], sys.argv[2], float(sys.argv[3])
    os.makedirs(out, exist_ok=True)
    for state in ('idle', 'hover', 'pressed'):
        for hue in PALETTE:
            with open(os.path.join(out, '%s-%s.svg' % (hue, state)), 'w') as fh:
                fh.write(active(hue, state, flavour, device_radius))
        with open(os.path.join(out, 'inactive-%s.svg' % state), 'w') as fh:
            fh.write(muted(state, device_radius))


if __name__ == '__main__':
    main()
