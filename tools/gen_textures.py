#!/usr/bin/env python3
"""
Aurora Realism - procedural LabPBR 1.3 resource pack generator.

Every texture written by this script is an ORIGINAL procedural work: nothing is
read from, copied from or derived from Mojang's textures or any other pack.  All
patterns are built from seeded, periodic (tileable) noise:

  * spectral (FFT-filtered) gaussian noise  - periodic by construction
  * toroidal-distance Voronoi               - periodic by construction
  * stamped shapes (leaves, blades, pebbles) with modulo-wrapped coordinates

For every block texture <name>.png we also write
  <name>_n.png  LabPBR 1.3 normal map : R,G = normal XY (DirectX, Y-down),
                                        B = material AO, A = height (255 = top)
  <name>_s.png  LabPBR 1.3 specular   : R = perceptual smoothness, G = F0 / metal id,
                                        B = porosity (0-64) or SSS (65-255),
                                        A = emission (0-254), 255 = none

Usage:
  python3 tools/gen_textures.py                    # 64x64, writes resourcepack/
  python3 tools/gen_textures.py --size 128
  python3 tools/gen_textures.py --only stone,bricks --no-preview

Pure numpy + Pillow, fully deterministic (seeds derive from material names).
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
import zlib
from dataclasses import dataclass
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_DIR = os.path.join("assets", "minecraft", "textures", "block")


# =============================================================================
#  Deterministic context
# =============================================================================
class Ctx:
    """Per-material generation context: resolution + named, seeded RNG streams.

    ``s`` is the resolution scale relative to the 64px design size, used for
    every quantity expressed in pixels (mortar width, blade width, ...).  All
    other quantities are expressed in *tile units* so that --size 128 gives
    the same look with finer detail.
    """

    def __init__(self, name: str, n: int):
        self.name = name
        self.n = n
        self.s = n / 64.0
        self._seed = zlib.crc32(name.encode("utf-8"))

    def rng(self, tag: str) -> np.random.Generator:
        return np.random.default_rng([self._seed, zlib.crc32(tag.encode("utf-8"))])

    def child(self, name: str) -> "Ctx":
        return Ctx(name, self.n)

    def noise(self, tag: str, **kw) -> np.ndarray:
        return spectral_noise(self.rng(tag), self.n, **kw)

    def coords(self):
        """Pixel-centre coordinates in pixels (x = column, y = row, row grows downward)."""
        y, x = np.mgrid[0:self.n, 0:self.n].astype(np.float64)
        return x + 0.5, y + 0.5


# =============================================================================
#  Periodic noise & helpers
# =============================================================================
def spectral_noise(rng, n, beta=2.0, fmin=1.0, fmax=None, elong=(1.0, 1.0), angle=0.0):
    """Tileable gaussian noise with power spectrum ~ f^-beta.

    Frequencies are integer cycles per tile, so the result is exactly periodic.
    ``elong=(ex, ey)`` stretches features: elong=(1, 6) gives streaks elongated
    along the vertical (row) axis.  Output has zero mean and unit std.
    """
    f1 = np.fft.fftfreq(n) * n
    fx, fy = np.meshgrid(f1, f1)
    if angle:
        c, s = math.cos(angle), math.sin(angle)
        fx, fy = c * fx + s * fy, -s * fx + c * fy
    f = np.hypot(fx * elong[0], fy * elong[1])
    amp = np.zeros_like(f)
    m = f >= fmin * 0.999
    amp[m] = f[m] ** (-beta / 2.0)
    if fmax is not None:
        amp *= np.exp(-((f / fmax) ** 4))
    w = rng.standard_normal((n, n))
    out = np.real(np.fft.ifft2(np.fft.fft2(w) * amp))
    out -= out.mean()
    sd = out.std()
    return out / sd if sd > 0 else out


def blur(a, sigma):
    """Periodic (wrap-around) gaussian blur, sigma in pixels."""
    if sigma <= 0:
        return a.copy()
    n0, n1 = a.shape[:2]
    f0 = np.fft.fftfreq(n0)[:, None]
    f1 = np.fft.fftfreq(n1)[None, :]
    g = np.exp(-2.0 * (math.pi * sigma) ** 2 * (f0 ** 2 + f1 ** 2))
    if a.ndim == 3:
        g = g[..., None]
    return np.real(np.fft.ifft2(np.fft.fft2(a, axes=(0, 1)) * g, axes=(0, 1)))


def nrm(a):
    lo, hi = float(np.min(a)), float(np.max(a))
    return (a - lo) / (hi - lo) if hi - lo > 1e-12 else np.zeros_like(a)


def sstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def rgb(c):
    return np.asarray(c, dtype=np.float64) / 255.0


def mix(a, b, t):
    """Lerp colours/fields; t may be (n,n) while a/b are (n,n,3) or (3,)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    if (a.ndim == 3 or b.ndim == 1 or a.ndim == 1) and t.ndim == 2:
        t = t[..., None]
    return a + (b - a) * t


def ramp(t, stops):
    """Map scalar field t (0..1) through colour stops [(pos, (r,g,b)), ...] (0-255)."""
    t = np.clip(t, 0.0, 1.0)
    pos = np.array([p for p, _ in stops], dtype=np.float64)
    cols = np.array([c for _, c in stops], dtype=np.float64) / 255.0
    out = np.empty(t.shape + (3,))
    for ch in range(3):
        out[..., ch] = np.interp(t, pos, cols[:, ch])
    return out


def gray(v):
    v = np.asarray(v, dtype=np.float64)
    return np.repeat(v[..., None], 3, axis=-1)


def luminance(c):
    return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722


def match_mean(alb, target, mask=None):
    """Scale each channel so its mean equals ``target`` (sRGB 0-255).

    Used to keep the overall brightness/colour of each material close to the
    typical Minecraft brightness of that block so the pack also reads well
    without shaders.  Patterns keep their relative contrast.
    """
    tgt = rgb(target)
    out = alb.copy()
    m = np.ones(alb.shape[:2], bool) if mask is None else mask
    for _ in range(4):
        cur = out[m].mean(axis=0)
        out = np.clip(out * (tgt / np.maximum(cur, 1e-4)), 0.0, 1.0)
    return out


def full(x, n):
    return np.broadcast_to(np.asarray(x, dtype=np.float64), (n, n)).copy()


def periodic_wave(n, kx, ky, phase=0.0):
    """cos(2pi(kx*u + ky*v) + phase) with integer kx, ky -> exactly tileable."""
    y, x = np.mgrid[0:n, 0:n].astype(np.float64)
    u, v = (x + 0.5) / n, (y + 0.5) / n
    return np.cos(2 * math.pi * (kx * u + ky * v) + phase)


# =============================================================================
#  Toroidal Voronoi
# =============================================================================
@dataclass
class Vor:
    f1: np.ndarray    # distance to nearest site (tile units)
    f2: np.ndarray    # distance to 2nd nearest site
    edge: np.ndarray  # distance to the nearest cell border (tile units)
    idx: np.ndarray   # index of nearest site


def jitter_grid(rng, nx, ny, jitter=0.8):
    gy, gx = np.mgrid[0:ny, 0:nx].astype(np.float64)
    px = (gx + 0.5 + (rng.random(gx.shape) - 0.5) * jitter) / nx
    py = (gy + 0.5 + (rng.random(gy.shape) - 0.5) * jitter) / ny
    return np.stack([px.ravel(), py.ravel()], axis=-1) % 1.0


def poisson_points(rng, k, min_dist, tries=4000):
    """Dart-throwing on the torus: k sites at least ``min_dist`` apart (tile units)."""
    pts = []
    for _ in range(tries):
        p = rng.random(2)
        if pts:
            d = np.asarray(pts) - p
            d -= np.round(d)
            if np.min(np.hypot(d[:, 0], d[:, 1])) < min_dist:
                continue
        pts.append(p)
        if len(pts) == k:
            break
    return np.asarray(pts)


def voronoi(n, pts, warp=None, weights=None, stretch=(1.0, 1.0)):
    """Voronoi on a torus (wrap-around distances) -> tileable cells.

    pts: (k, 2) sites in [0,1)^2 as (x, y).  ``warp`` = (du, dv) periodic
    domain-warp fields (tile units) to make borders irregular.  ``weights``
    gives an additively weighted diagram (bigger weight = bigger cell).
    ``stretch`` scales offsets (stretch=(1,0.5) -> cells elongated vertically).
    """
    y, x = np.mgrid[0:n, 0:n].astype(np.float64)
    u, v = (x + 0.5) / n, (y + 0.5) / n
    if warp is not None:
        u = u + warp[0]
        v = v + warp[1]
    ox = u[..., None] - pts[None, None, :, 0]
    oy = v[..., None] - pts[None, None, :, 1]
    ox -= np.round(ox)          # shortest offset on the torus
    oy -= np.round(oy)
    ox *= stretch[0]
    oy *= stretch[1]
    d = np.hypot(ox, oy)
    if weights is not None:
        d = d - np.asarray(weights)[None, None, :]
    idx = np.argmin(d, axis=-1)
    f1 = np.take_along_axis(d, idx[..., None], -1)[..., 0]
    d2 = d.copy()
    np.put_along_axis(d2, idx[..., None], np.inf, -1)
    f2 = d2.min(axis=-1)
    if weights is not None:
        edge = (f2 - f1) * 0.5
    else:
        # exact distance to the bisector with every other site, take the min
        o1x = np.take_along_axis(ox, idx[..., None], -1)
        o1y = np.take_along_axis(oy, idx[..., None], -1)
        sep = np.hypot(ox - o1x, oy - o1y)
        with np.errstate(divide="ignore", invalid="ignore"):
            e = (d ** 2 - f1[..., None] ** 2) / (2.0 * sep)
        np.put_along_axis(e, idx[..., None], np.inf, -1)
        e[~np.isfinite(e)] = np.inf
        edge = e.min(axis=-1)
    return Vor(f1, f2, edge, idx)


def warp_field(g: Ctx, tag, amp, fmin=1.0, beta=3.0):
    return (amp * g.noise(tag + "_wx", beta=beta, fmin=fmin),
            amp * g.noise(tag + "_wy", beta=beta, fmin=fmin))


# =============================================================================
#  Shape stamping (leaves, blades, pebbles)
# =============================================================================
def stamp(n, cx, cy, half_len, half_wid, ang, wrap=True):
    """Local pixel window around (cx, cy) in a frame rotated by ``ang``.

    Returns rows, cols, a (coordinate along the shape), b (across) and a
    validity mask.  With wrap=True coordinates wrap modulo n (tileable).
    """
    r = int(math.ceil(max(half_len, half_wid))) + 2
    oy, ox = np.mgrid[-r:r + 1, -r:r + 1]
    ix = int(math.floor(cx)) + ox
    iy = int(math.floor(cy)) + oy
    dx = ix + 0.5 - cx
    dy = iy + 0.5 - cy
    c, s = math.cos(ang), math.sin(ang)
    a = dx * c + dy * s
    b = -dx * s + dy * c
    if wrap is True:
        valid = np.ones_like(a, bool)
        return iy % n, ix % n, a, b, valid
    if wrap == "x":            # wrap horizontally only (grass fringe on block sides)
        valid = (iy >= 0) & (iy < n)
        return np.clip(iy, 0, n - 1), ix % n, a, b, valid
    valid = (ix >= 0) & (ix < n) & (iy >= 0) & (iy < n)
    return np.clip(iy, 0, n - 1), np.clip(ix, 0, n - 1), a, b, valid


def leaf_shape(a, b, half_len, half_wid, base_bias=0.2, power=0.65):
    """Pointed leaf outline.  Returns (inside mask, t along -1..1, q across -1..1)."""
    t = a / half_len
    w = half_wid * np.clip(1.0 - t * t, 0.0, None) ** power * (1.0 + base_bias * t)
    inside = (np.abs(t) <= 1.0) & (np.abs(b) <= w)
    q = b / np.maximum(w, 1e-6)
    return inside, t, q


# =============================================================================
#  Normal / AO / height encoding
# =============================================================================
def height_to_normal(h_px):
    """Tangent-space normal from a height field, LabPBR (DirectX, Y-down) convention.

    h_px is the height in texel units.  Image rows grow DOWNWARD.

    Derivation (do not "simplify" the signs):
      * For a height field z = h(x, y) the surface normal is (-dh/dx, -dh/dy, 1)
        in a right-handed frame whose +Y axis is the y used for the derivative.
      * OpenGL-style normal maps use +Y = UP in the image.  Moving up one texel
        is moving -1 row, so dh/dy_up = -dh/drow and n_gl.y = -dh/dy_up = +dh/drow.
      * LabPBR 1.3 stores DirectX normals whose +Y points DOWN the image, i.e.
        n_dx.y = -n_gl.y = -dh/drow.   (x is the same in both: n.x = -dh/dcol.)
      * Check with a hill: on its upper slope (smaller row index than the peak)
        the height increases with the row index, dh/drow > 0, so n_dx.y < 0 and
        the stored green is < 128.  The surface there faces up in the image,
        which DirectX encodes as negative Y.  tools/validate_resourcepack.py
        unit-tests exactly this case.
    Derivatives use a wrap-around Sobel kernel so normals tile seamlessly.
    """
    def sh(dr, dc):  # value at [row + dr, col + dc] with wrap-around
        return np.roll(h_px, (-dr, -dc), axis=(0, 1))

    d_col = (sh(-1, 1) + 2 * sh(0, 1) + sh(1, 1) - sh(-1, -1) - 2 * sh(0, -1) - sh(1, -1)) / 8.0
    d_row = (sh(1, -1) + 2 * sh(1, 0) + sh(1, 1) - sh(-1, -1) - 2 * sh(-1, 0) - sh(-1, 1)) / 8.0
    nx = -d_col
    ny = -d_row          # DirectX Y (down)
    # limit the tilt so that z >= 0.15 (keeps x^2 + y^2 <= 1 after 8-bit rounding)
    slope = np.hypot(nx, ny)
    max_slope = math.sqrt(1 - 0.15 ** 2) / 0.15
    k = np.where(slope > max_slope, max_slope / np.maximum(slope, 1e-9), 1.0)
    nx, ny = nx * k, ny * k
    inv = 1.0 / np.sqrt(nx * nx + ny * ny + 1.0)
    return nx * inv, ny * inv, inv


def encode_unit(v):
    return np.clip(np.round((v * 0.5 + 0.5) * 255.0), 0, 255).astype(np.uint8)


def cavity_ao(hn, s, strength):
    """Material AO from height cavities (blurred height minus height), wrap-around."""
    c1 = blur(hn, 1.2 * s) - hn
    c2 = blur(hn, 3.5 * s) - hn
    cav = np.clip(0.55 * c1 + 0.45 * c2, 0.0, None)
    return np.clip(1.0 - strength * np.clip(cav * 2.4, 0.0, 0.75), 0.0, 1.0)


@dataclass
class Mat:
    """A material before encoding.  Scalars or (n,n) arrays are accepted."""
    albedo: np.ndarray            # (n,n,3) sRGB 0..1
    height: np.ndarray            # (n,n) any range, higher = closer to viewer
    smooth: object = 0.3          # perceptual smoothness 0..1
    f0: object = 0.04             # linear F0 for dielectrics (encoded G = f0*255, <= 229)
    metal: object = 0             # 0 = dielectric, otherwise LabPBR id 230..237 or 255
    porosity: object = 0.0        # 0..1  -> B 0..64
    sss: object = 0.0             # 0..1  -> B 65..255 (overrides porosity where > 0)
    emission: object = 0.0        # 0..1  -> A 0..254 ; 0 -> A 255 (no emission)
    alpha: object = None          # None = opaque
    bump: float = 3.0             # height relief in texels at 64px (normal strength)
    pom: float = 0.35             # fraction of the alpha range used by the height map
    ao: float = 1.0               # cavity AO strength
    ao_mul: object = None         # extra AO multiplier field


def encode(mat: Mat, n: int):
    s = n / 64.0
    alb = np.clip(mat.albedo, 0.0, 1.0)
    alpha = np.ones((n, n)) if mat.alpha is None else full(mat.alpha, n)

    base = np.empty((n, n, 4), np.uint8)
    base[..., :3] = np.round(alb * 255.0).astype(np.uint8)
    base[..., 3] = np.round(np.clip(alpha, 0, 1) * 255.0).astype(np.uint8)

    h = np.asarray(mat.height, dtype=np.float64)
    hn = nrm(h) if np.ptp(h) > 1e-9 else np.ones((n, n))
    nx, ny, _ = height_to_normal(hn * mat.bump * s)
    ao = cavity_ao(hn, s, mat.ao)
    if mat.ao_mul is not None:
        ao = ao * full(mat.ao_mul, n)
    nmap = np.empty((n, n, 4), np.uint8)
    nmap[..., 0] = encode_unit(nx)
    nmap[..., 1] = encode_unit(ny)
    nmap[..., 2] = np.round(np.clip(ao, 0, 1) * 255.0).astype(np.uint8)
    nmap[..., 3] = np.clip(np.round(255.0 - mat.pom * 254.0 * (1.0 - hn)), 1, 255).astype(np.uint8)

    smap = np.empty((n, n, 4), np.uint8)
    smap[..., 0] = np.round(np.clip(full(mat.smooth, n), 0, 1) * 255.0).astype(np.uint8)
    g_f0 = np.clip(np.round(full(mat.f0, n) * 255.0), 0, 229)
    metal = full(mat.metal, n).astype(np.int64)
    smap[..., 1] = np.where(metal > 0, metal, g_f0).astype(np.uint8)
    sss = np.clip(full(mat.sss, n), 0, 1)
    por = np.clip(full(mat.porosity, n), 0, 1)
    smap[..., 2] = np.where(sss > 0.004, 65 + np.round(sss * 190.0), np.round(por * 64.0)).astype(np.uint8)
    em = np.clip(full(mat.emission, n), 0, 1)
    smap[..., 3] = np.where(em >= 0.5 / 254.0, np.clip(np.round(em * 254.0), 1, 254), 255).astype(np.uint8)

    # transparent (cutout) texels: neutral data so nothing odd leaks through filtering
    clear = base[..., 3] == 0
    nmap[clear] = (128, 128, 255, 255)
    return base, nmap, smap


# =============================================================================
#  Shared building blocks
# =============================================================================
def frame_bevel(g: Ctx, width_px):
    """0 at the tile border rising to 1 at ``width_px`` (x s) inside: block edge bevel."""
    x, y = g.coords()
    n = g.n
    e = np.minimum(np.minimum(x, n - x), np.minimum(y, n - y))
    return sstep(0.0, width_px * g.s, e), e


def speckles(g: Ctx, tag, threshold=2.0, softness=0.6, beta=0.0, fmin=1.0):
    return sstep(threshold, threshold + softness, g.noise(tag, beta=beta, fmin=fmin))


def crack_field(g: Ctx, tag, cells=9, width=0.9, coverage=0.45, warp=0.045):
    """Thin, partially-present fracture lines (warped toroidal Voronoi borders)."""
    pts = g.rng(tag + "_pts").random((cells, 2))
    vor = voronoi(g.n, pts, warp=warp_field(g, tag, warp, fmin=2.0, beta=2.6))
    edge_px = vor.edge * g.n
    keep = sstep(-coverage, 1.0 - coverage, g.noise(tag + "_mask", beta=3.0, fmin=1.0))
    return (1.0 - sstep(0.0, width * g.s, edge_px)) * keep


def pebble_layer(g: Ctx, tag, count, rmin, rmax, colors, color_var=0.08):
    """Small rounded pebbles stamped with wrap-around.  Returns mask, dome, colour."""
    n, s = g.n, g.s
    rng = g.rng(tag)
    mask = np.zeros((n, n), bool)
    dome = np.zeros((n, n))
    col = np.zeros((n, n, 3))
    for _ in range(count):
        cx, cy = rng.random(2) * n
        r = rng.uniform(rmin, rmax) * s
        asp = rng.uniform(0.6, 1.0)
        ang = rng.random() * math.pi
        rows, cols, a, b, _ = stamp(n, cx, cy, r, r * asp, ang)
        d2 = (a / r) ** 2 + (b / (r * asp)) ** 2
        m = d2 <= 1.0
        c = rgb(colors[rng.integers(len(colors))]) * (1 + rng.uniform(-color_var, color_var))
        shade = 1.0 - 0.18 * (a[m] / r) - 0.10 * (b[m] / r)   # baked soft lighting
        mask[rows[m], cols[m]] = True
        dome[rows[m], cols[m]] = np.sqrt(np.clip(1.0 - d2[m], 0, 1))
        col[rows[m], cols[m]] = np.clip(c[None, :] * shade[:, None], 0, 1)
    return mask, dome, col


# =============================================================================
#  ROCK FAMILY: stone, andesite, granite, diorite, polished variants,
#               deepslate, smooth stone, obsidian
# =============================================================================
def stone(g: Ctx) -> Mat:
    """Fine-grained grey stone: broad mottling, mineral speckles, hairline cracks."""
    big = g.noise("big", beta=2.6, fmin=2.0, elong=(1.0, 1.4))
    mid = g.noise("mid", beta=2.0, fmin=4.0)
    grain = g.noise("grain", beta=0.7, fmin=8.0)
    crack = crack_field(g, "crack", cells=8, width=0.85, coverage=0.55)
    light = speckles(g, "sp_l", 2.1, 0.5)
    dark = speckles(g, "sp_d", 2.0, 0.6, beta=0.4)
    t = 0.5 + 0.17 * big + 0.10 * mid + 0.07 * grain
    alb = ramp(t, [(0.0, (86, 86, 88)), (0.5, (124, 124, 123)), (1.0, (162, 160, 156))])
    alb = mix(alb, rgb((176, 173, 168)), 0.65 * light)
    alb = mix(alb, rgb((66, 66, 70)), 0.55 * dark)
    alb = mix(alb, rgb((64, 63, 63)), 0.75 * crack)
    alb = match_mean(alb, (125, 125, 125))
    h = 0.12 * big + 0.12 * mid + 0.06 * grain - 0.55 * crack + 0.04 * light
    return Mat(alb, h,
               smooth=np.clip(0.30 + 0.05 * mid - 0.15 * crack + 0.30 * light, 0, 1),
               f0=0.039 + 0.006 * light,
               porosity=np.clip(0.42 + 0.06 * grain + 0.3 * crack, 0, 1),
               bump=3.0, pom=0.3)


# Minerals for crystalline rocks: (weight, colour, colour variation, smoothness, F0, height offset)
GRANITE_MINERALS = [
    (0.50, (178, 112, 92), 0.10, 0.42, 0.040, 0.00),   # K-feldspar (salmon)
    (0.20, (150, 140, 136), 0.12, 0.62, 0.045, 0.05),  # quartz (grey, glassy)
    (0.17, (196, 170, 150), 0.08, 0.40, 0.040, 0.00),  # plagioclase (cream)
    (0.13, (40, 34, 34), 0.25, 0.66, 0.050, -0.06),    # biotite (black mica)
]
DIORITE_MINERALS = [
    (0.66, (214, 212, 208), 0.05, 0.40, 0.040, 0.03),  # plagioclase (white)
    (0.22, (44, 44, 46), 0.25, 0.55, 0.045, -0.04),    # hornblende (black)
    (0.12, (150, 150, 152), 0.10, 0.50, 0.042, 0.00),  # grey groundmass
]
ANDESITE_MINERALS = [
    (0.86, None, 0.0, 0.32, 0.039, 0.00),              # fine-grained matrix (noise coloured)
    (0.08, (184, 184, 180), 0.06, 0.45, 0.042, 0.04),  # plagioclase phenocrysts
    (0.06, (62, 62, 64), 0.20, 0.50, 0.045, -0.03),    # pyroxene / hornblende
]


def crystal_rock(g: Ctx, minerals, cells, matrix_ramp, target, cluster=0.0, grain_groove=0.6):
    """Igneous rock made of toroidal Voronoi grains, each grain one mineral.

    Returns (Mat, info) where info carries per-pixel mineral data reused by the
    polished variants (which share the exact same grain pattern).
    """
    n, s = g.n, g.s
    rng = g.rng("sites")
    pts = rng.random((cells, 2))
    vor = voronoi(n, pts, warp=warp_field(g, "w", 0.012, fmin=3.0, beta=2.0))
    # mineral assignment, optionally clustered by a low-frequency field
    clus = g.noise("cluster", beta=3.0, fmin=1.0)
    cx = np.clip((pts[:, 0] * n).astype(int), 0, n - 1)
    cy = np.clip((pts[:, 1] * n).astype(int), 0, n - 1)
    cfield = clus[cy, cx]
    w = np.array([m[0] for m in minerals])
    cum = np.cumsum(w / w.sum())
    r = np.clip(rng.random(cells) + cluster * 0.25 * cfield, 0, 0.9999)
    kind = np.searchsorted(cum, r)
    cell_var = rng.uniform(-1, 1, cells)

    k = kind[vor.idx]
    var = cell_var[vor.idx]
    matrix_t = 0.5 + 0.14 * g.noise("m1", beta=2.4, fmin=2.0) + 0.10 * g.noise("m2", beta=1.0, fmin=6.0)
    alb = ramp(matrix_t, matrix_ramp)
    smooth = np.zeros((n, n))
    f0 = np.zeros((n, n))
    hoff = np.zeros((n, n))
    intra = g.noise("intra", beta=1.2, fmin=6.0)
    for i, (_, col, cv, sm, f, ho) in enumerate(minerals):
        m = k == i
        if col is not None:
            c = rgb(col)[None, :] * (1.0 + cv * var[m][:, None] + 0.04 * intra[m][:, None])
            alb[m] = np.clip(c, 0, 1)
        smooth[m] = sm
        f0[m] = f
        hoff[m] = ho
    edge_px = vor.edge * n
    groove = 1.0 - sstep(0.0, 0.9 * s, edge_px)
    # grain boundaries only show between different minerals or randomly
    alb = mix(alb, alb * 0.82, groove * grain_groove)
    alb = match_mean(alb, target)
    h = 0.10 * matrix_t + hoff + 0.03 * intra - 0.10 * groove * grain_groove
    h = h + 0.10 * g.noise("hbig", beta=3.0, fmin=2.0)
    info = dict(kind=k, smooth=smooth, f0=f0, groove=groove, intra=intra)
    mat = Mat(alb, h, smooth=np.clip(smooth - 0.1 * groove + 0.03 * intra, 0, 1), f0=f0,
              porosity=0.30 + 0.25 * groove, bump=2.6, pom=0.25)
    return mat, info


def andesite(g: Ctx):
    return crystal_rock(g, ANDESITE_MINERALS, 420,
                        [(0, (102, 103, 104)), (0.5, (134, 135, 135)), (1, (160, 160, 158))],
                        (136, 136, 137), cluster=0.0, grain_groove=0.15)[0]


def granite(g: Ctx):
    return crystal_rock(g, GRANITE_MINERALS, 330,
                        [(0, (150, 100, 85)), (1, (175, 120, 100))],
                        (149, 103, 86), cluster=0.2, grain_groove=0.5)[0]


def diorite(g: Ctx):
    return crystal_rock(g, DIORITE_MINERALS, 420,
                        [(0, (150, 150, 150)), (1, (180, 180, 180))],
                        (189, 188, 189), cluster=0.4, grain_groove=0.35)[0]


def polished(g: Ctx, base_name: str) -> Mat:
    """Polished slab: same grain pattern as the raw rock, honed flat, bevelled block edge."""
    raw_fn = {"andesite": andesite, "granite": granite, "diorite": diorite}[base_name]
    raw = raw_fn(g.child(base_name))
    bevel, _ = frame_bevel(g, 2.2)
    scratches = speckles(g, "scr", 2.3, 0.5, beta=0.0)
    target = {"andesite": (132, 135, 134), "granite": (154, 107, 89), "diorite": (193, 193, 195)}[base_name]
    alb = mix(raw.albedo, raw.albedo * 0.80, (1 - bevel) * 0.8)
    alb = match_mean(alb * 1.0, target)
    h = 0.08 * nrm(raw.height) + 0.92 * bevel
    sm = np.clip(0.62 + 0.45 * full(raw.smooth, g.n) - 0.25 * (1 - bevel) - 0.2 * scratches, 0, 0.92)
    return Mat(alb, h, smooth=sm, f0=raw.f0, porosity=0.08 + 0.15 * (1 - bevel),
               bump=2.2, pom=0.12, ao=0.6)


def deepslate(g: Ctx) -> Mat:
    """Dark slate with vertical foliation streaks and sparse mica glints."""
    fol = g.noise("fol", beta=2.4, fmin=1.0, elong=(1.0, 5.0))
    fol2 = g.noise("fol2", beta=1.4, fmin=4.0, elong=(1.0, 3.0))
    grain = g.noise("grain", beta=0.6, fmin=8.0)
    crack = crack_field(g, "crack", cells=6, width=0.8, coverage=0.4)
    ridges = 1.0 - np.abs(fol2)
    glint = speckles(g, "glint", 2.4, 0.4)
    t = 0.5 + 0.16 * fol + 0.08 * fol2 + 0.05 * grain
    alb = ramp(t, [(0, (52, 52, 57)), (0.5, (80, 80, 84)), (1, (110, 110, 113))])
    alb = mix(alb, rgb((128, 128, 134)), 0.5 * glint)
    alb = mix(alb, rgb((38, 38, 42)), 0.7 * crack)
    alb = match_mean(alb, (80, 80, 83))
    h = 0.15 * fol + 0.12 * ridges + 0.04 * grain - 0.5 * crack
    return Mat(alb, h, smooth=np.clip(0.34 + 0.06 * ridges + 0.4 * glint - 0.15 * crack, 0, 1),
               f0=0.04 + 0.01 * glint, porosity=0.22 + 0.25 * crack, bump=3.0, pom=0.3)


def deepslate_top(g: Ctx) -> Mat:
    """Cross-section of the slate pillar: isotropic grain, fine fractures."""
    big = g.noise("big", beta=2.6, fmin=2.0)
    mid = g.noise("mid", beta=1.6, fmin=4.0)
    grain = g.noise("grain", beta=0.5, fmin=8.0)
    crack = crack_field(g, "crack", cells=10, width=0.8, coverage=0.55)
    glint = speckles(g, "glint", 2.4, 0.4)
    t = 0.5 + 0.16 * big + 0.13 * mid + 0.09 * grain
    alb = ramp(t, [(0, (54, 54, 58)), (0.5, (86, 86, 89)), (1, (118, 118, 121))])
    alb = mix(alb, rgb((130, 130, 136)), 0.45 * glint)
    alb = mix(alb, rgb((40, 40, 44)), 0.7 * crack)
    alb = match_mean(alb, (87, 87, 90))
    h = 0.12 * big + 0.10 * mid + 0.05 * grain - 0.5 * crack
    return Mat(alb, h, smooth=np.clip(0.33 + 0.4 * glint - 0.15 * crack, 0, 1),
               f0=0.04, porosity=0.22 + 0.25 * crack, bump=2.6, pom=0.28)


def smooth_stone(g: Ctx) -> Mat:
    """Honed limestone-like slab with bevelled block edge."""
    big = g.noise("big", beta=3.0, fmin=1.0)
    grain = g.noise("grain", beta=0.6, fmin=8.0)
    fossil = speckles(g, "fossil", 2.2, 0.6, beta=1.2, fmin=6.0)
    bevel, _ = frame_bevel(g, 2.4)
    t = 0.5 + 0.12 * big + 0.06 * grain
    alb = ramp(t, [(0, (138, 138, 137)), (0.5, (160, 160, 158)), (1, (178, 177, 174))])
    alb = mix(alb, rgb((182, 180, 175)), 0.4 * fossil)
    alb = mix(alb, alb * 0.78, (1 - bevel) * 0.9)
    alb = match_mean(alb, (159, 159, 159))
    h = 0.92 * bevel + 0.05 * big + 0.02 * grain
    return Mat(alb, h, smooth=np.clip(0.46 + 0.04 * big - 0.2 * (1 - bevel), 0, 1), f0=0.04,
               porosity=0.25, bump=2.0, pom=0.12, ao=0.6)


def obsidian(g: Ctx) -> Mat:
    """Volcanic glass: conchoidal fracture facets, glassy, near-black with purple sheen."""
    n, s = g.n, g.s
    rng = g.rng("sites")
    pts = rng.random((16, 2))
    vor = voronoi(n, pts, warp=warp_field(g, "w", 0.03, fmin=2.0))
    # conchoidal ripples: concentric rings around each fracture origin
    ripple = np.cos(vor.f1 * n * 0.9 + rng.uniform(0, 6, 16)[vor.idx])
    tilt_x = rng.uniform(-1, 1, 16)[vor.idx]
    tilt_y = rng.uniform(-1, 1, 16)[vor.idx]
    x, y = g.coords()
    plane = (tilt_x * x + tilt_y * y) / n * 0.4
    edge = 1.0 - sstep(0.0, 1.2 * s, vor.edge * n)
    sheen = sstep(0.4, 1.6, g.noise("sheen", beta=2.6, fmin=2.0, elong=(1.0, 2.0)))
    alb = ramp(0.5 + 0.2 * g.noise("c", beta=2.0, fmin=2.0),
               [(0, (8, 6, 14)), (0.5, (16, 11, 26)), (1, (28, 20, 44))])
    alb = mix(alb, rgb((60, 38, 92)), 0.55 * sheen)
    alb = mix(alb, rgb((70, 60, 90)), 0.35 * edge)
    alb = match_mean(alb, (15, 11, 25))
    h = 0.10 * ripple * (1 - edge) + plane - 0.15 * (vor.f1 * n / 10.0) + 0.25 * edge
    return Mat(alb, h, smooth=np.clip(0.88 - 0.25 * edge, 0, 1), f0=0.047, porosity=0.0,
               bump=2.0, pom=0.15)


# =============================================================================
#  COBBLE FAMILY: cobblestone, mossy_cobblestone, cobbled_deepslate, gravel
# =============================================================================
def cobble_layout(g: Ctx, count, min_dist):
    rng = g.rng("layout")
    pts = poisson_points(rng, count, min_dist)
    vor = voronoi(g.n, pts, warp=warp_field(g, "w", 0.02, fmin=2.0, beta=2.4))
    return vor, len(pts), rng


def cobblestone_base(g: Ctx, deep=False):
    """Rounded field stones (toroidal weighted Voronoi) set in dark recessed mortar."""
    n, s = g.n, g.s
    vor, k, rng = cobble_layout(g, 30 if deep else 21, 0.12 if deep else 0.145)
    edge_px = vor.edge * n
    mw = (1.0 if deep else 1.15) * s * (1.0 + 0.45 * g.noise("mw", beta=2.0, fmin=2.0))
    e = np.clip((edge_px - mw) / ((4.0 if deep else 7.0) * s), 0, 1)
    if deep:
        dome = sstep(0.0, 1.0, e) ** 0.6           # flat-topped, angular plates
    else:
        dome = np.sqrt(1.0 - (1.0 - e) ** 2)       # rounded field stones
    mortar = edge_px < mw
    cell_h = rng.uniform(0.7, 1.0, k)[vor.idx]
    cell_v = rng.uniform(-1, 1, k)[vor.idx]
    cell_tint = rng.integers(0, 4, k)[vor.idx]
    surf = g.noise("surf", beta=1.5, fmin=4.0)
    pores = speckles(g, "pores", 2.0, 0.6, beta=0.3)
    if deep:
        fol = g.noise("fol", beta=2.0, fmin=2.0, elong=(1.0, 3.0))
        base = 0.29 + 0.05 * cell_v + 0.03 * surf + 0.025 * fol
        tints = np.array([[1.0, 1.0, 1.04], [1.0, 1.0, 1.0], [0.98, 0.98, 1.03], [1.02, 1.0, 1.0]])
    else:
        base = 0.52 + 0.07 * cell_v + 0.045 * surf
        tints = np.array([[1.0, 1.0, 1.0], [1.04, 1.01, 0.96], [0.97, 0.99, 1.03], [1.0, 1.0, 0.99]])
    alb = gray(base) * tints[cell_tint]
    alb = mix(alb, alb * 0.6, pores * 0.6)
    # stones get darker toward their rim (grime) and lighter on worn tops
    alb = alb * (0.78 + 0.22 * dome)[..., None]
    grit = g.noise("grit", beta=0.5, fmin=8.0)
    mort_col = gray((0.16 if deep else 0.24) + 0.04 * grit)
    alb = np.where(mortar[..., None], mort_col, alb)
    h = np.where(mortar, 0.06 * grit, 0.25 + 0.75 * dome * cell_h + 0.06 * surf)
    sm = np.where(mortar, 0.10, 0.30 + 0.14 * dome * cell_h + 0.03 * surf)
    por = np.where(mortar, 0.85, 0.40)
    return dict(alb=alb, h=h, sm=sm, por=por, dome=dome, mortar=mortar)


def cobblestone(g: Ctx) -> Mat:
    c = cobblestone_base(g)
    alb = match_mean(c["alb"], (127, 127, 127))
    return Mat(alb, c["h"], smooth=c["sm"], f0=0.04, porosity=c["por"], bump=5.0, pom=0.5)


def mossy_cobblestone(g: Ctx) -> Mat:
    c = cobblestone_base(g.child("cobblestone"))          # same stones as cobblestone
    hn = nrm(c["h"])
    low = g.noise("moss_lo", beta=2.6, fmin=2.0)
    fuzz = g.noise("moss_fz", beta=0.8, fmin=6.0)
    # moss lives in the joints and creeps onto stones where the patch field is high
    moss = sstep(0.45, 0.8, 0.25 * low + 0.85 * (1 - hn) + 0.15 * fuzz)
    moss = np.maximum(moss, sstep(1.0, 1.5, low + 0.3 * fuzz))
    mcol = ramp(0.5 + 0.25 * fuzz + 0.15 * low,
                [(0, (52, 72, 30)), (0.5, (82, 108, 44)), (1, (120, 138, 62))])
    alb = mix(c["alb"], mcol, moss)
    alb = match_mean(alb, (110, 118, 95))
    h = c["h"] + moss * (0.22 + 0.08 * fuzz)
    return Mat(alb, h, smooth=np.where(moss > 0.5, 0.12, c["sm"]), f0=0.04,
               porosity=np.clip(c["por"] * (1 - moss) + 0.9 * moss, 0, 1), bump=4.5, pom=0.5)


def cobbled_deepslate(g: Ctx) -> Mat:
    c = cobblestone_base(g, deep=True)
    alb = match_mean(c["alb"], (77, 77, 81))
    return Mat(alb, c["h"], smooth=c["sm"] + 0.04, f0=0.04, porosity=c["por"] * 0.7, bump=4.5, pom=0.45)


def gravel(g: Ctx) -> Mat:
    """Loose rounded pebbles of mixed lithology with dark voids between them."""
    n, s = g.n, g.s
    rng = g.rng("layout")
    pts = poisson_points(rng, 70, 0.072)
    k = len(pts)
    vor = voronoi(n, pts, warp=warp_field(g, "w", 0.018, fmin=3.0, beta=2.2))
    edge_px = vor.edge * n
    gap = 0.75 * s * (1 + 0.5 * g.noise("gap", beta=1.5, fmin=4.0))
    e = np.clip((edge_px - gap) / (2.8 * s), 0, 1)
    dome = np.sqrt(1.0 - (1.0 - e) ** 2)
    pal = np.array([(140, 136, 132), (116, 112, 108), (156, 150, 144), (96, 94, 94),
                    (146, 128, 112), (84, 82, 84), (128, 122, 118), (160, 156, 150)], float) / 255
    ci = rng.integers(0, len(pal), k)[vor.idx]
    cv = rng.uniform(-0.06, 0.06, k)[vor.idx]
    surf = g.noise("surf", beta=1.0, fmin=8.0)
    alb = pal[ci] * (1 + cv + 0.05 * surf)[..., None]
    x, y = g.coords()
    alb = alb * (0.62 + 0.38 * dome)[..., None]
    voids = edge_px < gap
    alb = np.where(voids[..., None], rgb((40, 37, 35)), alb)
    alb = match_mean(alb, (132, 127, 127))
    cell_h = rng.uniform(0.6, 1.0, k)[vor.idx]
    h = np.where(voids, 0.0, 0.2 + 0.8 * dome * cell_h + 0.04 * surf)
    return Mat(alb, h, smooth=np.where(voids, 0.05, 0.36 + 0.12 * dome), f0=0.04,
               porosity=np.where(voids, 0.9, 0.45), bump=4.0, pom=0.45)


# =============================================================================
#  MASONRY FAMILY: bricks, stone_bricks, mud_bricks
# =============================================================================
def brick_layout(g: Ctx, courses, per_course, offset=0.5):
    """Running-bond layout.  Returns edge distance (px), brick id, local coords."""
    n = g.n
    x, y = g.coords()
    ch = n / courses
    bl = n / per_course
    row = np.floor(y / ch)
    xs = (x + (row % 2) * offset * bl) % n
    col = np.floor(xs / bl)
    lx = xs - col * bl
    ly = y - row * ch
    edge = np.minimum(np.minimum(lx, bl - lx), np.minimum(ly, ch - ly))
    bid = (row * per_course + col).astype(int)
    return edge, bid, lx / bl, ly / ch


def bricks(g: Ctx) -> Mat:
    """Fired clay bricks (4 courses, running bond) with recessed lime mortar."""
    n, s = g.n, g.s
    edge, bid, lu, lv = brick_layout(g, 4, 2)
    nb = int(bid.max()) + 1
    rng = g.rng("bricks")
    chip = 0.7 * s * g.noise("chip", beta=1.6, fmin=6.0)
    e = edge + chip
    mw = 1.6 * s
    mortar = e < mw
    body = sstep(mw, mw + 1.6 * s, e)
    pal = np.array([(150, 72, 56), (138, 64, 50), (162, 88, 66), (122, 58, 46),
                    (148, 80, 60), (170, 98, 74), (112, 54, 44)], float) / 255
    pick = rng.integers(0, len(pal), nb)[bid]
    tone = rng.uniform(-0.06, 0.06, nb)[bid]
    surf = g.noise("surf", beta=1.4, fmin=6.0)
    sand = g.noise("sand", beta=0.3, fmin=8.0)
    pits = speckles(g, "pits", 1.9, 0.6, beta=0.6)
    burnt = sstep(0.55, 0.95, rng.random(nb)[bid]) * sstep(0.0, 0.5, np.abs(lu - 0.5) * 2 - 0.3)
    alb = pal[pick] * (1 + tone + 0.05 * surf + 0.03 * sand)[..., None]
    alb = mix(alb, alb * 0.62, 0.6 * burnt)
    alb = mix(alb, alb * 0.55, 0.7 * pits)
    alb = mix(alb, rgb((176, 160, 150)), 0.18 * speckles(g, "lime", 2.2, 0.5))   # efflorescence specks
    mcol = ramp(0.5 + 0.2 * sand + 0.1 * surf, [(0, (138, 132, 122)), (1, (180, 174, 162))])
    alb = np.where(mortar[..., None], mcol, alb)
    alb = match_mean(alb, (150, 97, 83))
    tilt = rng.uniform(-0.06, 0.06, (nb, 2))
    h = np.where(mortar, 0.08 + 0.03 * sand,
                 0.35 + 0.6 * body + tilt[bid, 0] * (lu - 0.5) + tilt[bid, 1] * (lv - 0.5)
                 + 0.04 * surf - 0.25 * pits)
    return Mat(alb, h, smooth=np.where(mortar, 0.12, 0.30 + 0.05 * surf - 0.15 * pits), f0=0.04,
               porosity=np.where(mortar, 0.8, 0.55), bump=4.0, pom=0.45)


def stone_bricks(g: Ctx) -> Mat:
    """Dressed stone blocks (2 courses) with thin dark joints, chipped arrises, a few cracks."""
    n, s = g.n, g.s
    edge, bid, lu, lv = brick_layout(g, 2, 1)
    nb = int(bid.max()) + 1
    rng = g.rng("bricks")
    chip = 0.9 * s * np.clip(g.noise("chip", beta=1.4, fmin=6.0), -3, 1.0)
    e = edge + chip
    mw = 1.1 * s
    mortar = e < mw
    body = sstep(mw, mw + 2.2 * s, e)
    big = g.noise("big", beta=2.6, fmin=1.0)
    mid = g.noise("mid", beta=1.6, fmin=4.0)
    grain = g.noise("grain", beta=0.6, fmin=8.0)
    crack = crack_field(g, "crack", cells=7, width=0.8, coverage=0.25)
    tone = rng.uniform(-0.07, 0.07, nb)[bid]
    t = 0.5 + tone + 0.10 * big + 0.08 * mid + 0.06 * grain
    alb = ramp(t, [(0, (88, 88, 88)), (0.5, (124, 123, 122)), (1, (156, 155, 152))])
    alb = mix(alb, rgb((70, 70, 70)), 0.7 * crack)
    alb = alb * (0.80 + 0.20 * body)[..., None]
    alb = np.where(mortar[..., None], gray(0.20 + 0.04 * grain), alb)
    alb = match_mean(alb, (122, 122, 122))
    h = np.where(mortar, 0.03 * grain, 0.3 + 0.62 * body + 0.05 * big + 0.04 * mid - 0.35 * crack)
    return Mat(alb, h, smooth=np.where(mortar, 0.1, 0.32 + 0.04 * mid - 0.15 * crack), f0=0.04,
               porosity=np.where(mortar, 0.8, 0.40 + 0.2 * crack), bump=4.0, pom=0.45)


def mud_bricks(g: Ctx) -> Mat:
    """Sun-dried adobe bricks with straw fibres and soft, eroded arrises."""
    n, s = g.n, g.s
    edge, bid, lu, lv = brick_layout(g, 4, 2)
    nb = int(bid.max()) + 1
    rng = g.rng("bricks")
    e = edge + 0.9 * s * g.noise("chip", beta=2.0, fmin=4.0)
    mw = 1.4 * s
    mortar = e < mw
    body = sstep(mw, mw + 2.5 * s, e)
    surf = g.noise("surf", beta=1.8, fmin=4.0)
    grain = g.noise("grain", beta=0.4, fmin=8.0)
    # straw fibres: short thin light strokes
    straw = np.zeros((n, n))
    srng = g.rng("straw")
    for _ in range(70):
        cx, cy = srng.random(2) * n
        L = srng.uniform(2.0, 4.5) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, 0.6 * s, srng.random() * math.pi)
        m = (np.abs(a) <= L) & (np.abs(b) <= 0.55 * s)
        straw[rows[m], cols[m]] = srng.uniform(0.5, 1.0)
    tone = rng.uniform(-0.05, 0.05, nb)[bid]
    alb = ramp(0.5 + tone + 0.12 * surf + 0.06 * grain,
               [(0, (112, 82, 60)), (0.5, (140, 106, 80)), (1, (164, 128, 98))])
    alb = mix(alb, rgb((190, 166, 112)), 0.65 * straw)
    alb = alb * (0.84 + 0.16 * body)[..., None]
    mcol = ramp(0.5 + 0.15 * grain, [(0, (98, 76, 58)), (1, (124, 98, 76))])
    alb = np.where(mortar[..., None], mcol, alb)
    alb = match_mean(alb, (137, 104, 79))
    h = np.where(mortar, 0.1 + 0.04 * grain, 0.35 + 0.55 * body + 0.07 * surf + 0.05 * straw)
    return Mat(alb, h, smooth=np.where(mortar, 0.08, 0.16 + 0.04 * surf), f0=0.035,
               porosity=0.85, bump=3.5, pom=0.4)


# =============================================================================
#  SOIL & SEDIMENT FAMILY: dirt, coarse_dirt, sand, red_sand, sandstone*, clay,
#                          terracotta, snow
# =============================================================================
def dirt_base(g: Ctx, coarse=False):
    n, s = g.n, g.s
    clump = g.noise("clump", beta=2.4, fmin=2.0)
    mid = g.noise("mid", beta=1.2, fmin=6.0)
    grain = g.noise("grain", beta=0.4, fmin=8.0)
    organic = speckles(g, "org", 1.5, 0.8, beta=1.4, fmin=6.0)
    cracks = crack_field(g, "crack", cells=14, width=0.7, coverage=0.35, warp=0.06)
    t = 0.5 + 0.17 * clump + 0.09 * mid + 0.07 * grain
    alb = ramp(t, [(0, (78, 54, 36)), (0.5, (124, 89, 62)), (1, (160, 120, 88))])
    alb = mix(alb, rgb((52, 37, 26)), 0.55 * organic)
    alb = mix(alb, rgb((48, 34, 24)), 0.6 * cracks)
    stones = [(140, 124, 106), (118, 104, 92), (160, 146, 126), (98, 86, 76), (150, 120, 92)]
    pm, pd, pc = pebble_layer(g, "peb", 55 if coarse else 16, 0.8, 2.0 if coarse else 1.6, stones)
    if coarse:
        pm2, pd2, pc2 = pebble_layer(g, "peb2", 110, 0.5, 1.0, stones)
        pm, pd, pc = pm | pm2, np.where(pm2, pd2, pd), np.where(pm2[..., None], pc2, pc)
    alb = np.where(pm[..., None], pc, alb)
    h = 0.20 * clump + 0.10 * mid + 0.06 * grain - 0.4 * cracks + np.where(pm, 0.35 + 0.35 * pd, 0)
    sm = np.where(pm, 0.30, 0.11 + 0.03 * mid)
    por = np.where(pm, 0.35, 0.88)
    return dict(alb=alb, h=h, sm=sm, por=por)


def dirt(g: Ctx) -> Mat:
    d = dirt_base(g)
    return Mat(match_mean(d["alb"], (134, 96, 67)), d["h"], smooth=d["sm"], f0=0.032,
               porosity=d["por"], bump=3.2, pom=0.35)


def coarse_dirt(g: Ctx) -> Mat:
    d = dirt_base(g, coarse=True)
    return Mat(match_mean(d["alb"], (119, 85, 59)), d["h"], smooth=d["sm"], f0=0.032,
               porosity=d["por"], bump=3.8, pom=0.4)


def sand_base(g: Ctx, palette, target, dark_col, light_col):
    ripple_warp = 0.25 * g.noise("rw", beta=3.0, fmin=1.0)
    x, y = g.coords()
    v = y / g.n
    ripples = np.sin(2 * math.pi * (5 * v + ripple_warp + 0.04 * g.noise("rw2", beta=2.0, fmin=2.0)))
    ripples = np.sign(ripples) * np.abs(ripples) ** 0.7
    tone = g.noise("tone", beta=2.6, fmin=1.0)
    grain = g.noise("grain", beta=0.0, fmin=1.0)
    grain2 = g.noise("grain2", beta=0.8, fmin=10.0)
    dark = speckles(g, "dark", 1.9, 0.5)
    light = speckles(g, "light", 2.0, 0.5, beta=0.2)
    t = 0.5 + 0.10 * tone + 0.07 * grain + 0.06 * grain2 + 0.03 * ripples
    alb = ramp(t, palette)
    alb = mix(alb, rgb(dark_col), 0.6 * dark)
    alb = mix(alb, rgb(light_col), 0.5 * light)
    alb = match_mean(alb, target)
    h = 0.25 * ripples + 0.12 * tone + 0.10 * grain + 0.08 * grain2
    return Mat(alb, h, smooth=np.clip(0.16 + 0.04 * grain2 + 0.5 * light, 0, 1), f0=0.04,
               porosity=0.94, bump=1.6, pom=0.25)


def sand(g: Ctx) -> Mat:
    return sand_base(g, [(0, (192, 178, 132)), (0.5, (219, 207, 163)), (1, (238, 230, 196))],
                     (219, 207, 163), (128, 112, 86), (246, 242, 228))


def red_sand(g: Ctx) -> Mat:
    return sand_base(g, [(0, (160, 82, 26)), (0.5, (190, 102, 33)), (1, (214, 128, 56))],
                     (190, 102, 33), (98, 48, 20), (226, 168, 112))


def sandstone_layers(g: Ctx, amp=1.0):
    """Horizontal bedding with gentle cross-bedding warp (tileable: integer frequencies)."""
    x, y = g.coords()
    v = y / g.n
    warp = 0.06 * g.noise("lw", beta=3.0, fmin=1.0, elong=(3.0, 1.0))
    bed = 0.6 * np.sin(2 * math.pi * (6 * v + warp)) + 0.4 * np.sin(2 * math.pi * (13 * v + 1.7 * warp + 0.3))
    fine = g.noise("lf", beta=1.4, fmin=2.0, elong=(6.0, 1.0))
    return amp * bed, fine


def sandstone(g: Ctx) -> Mat:
    n, s = g.n, g.s
    bed, fine = sandstone_layers(g)
    grain = g.noise("grain", beta=0.3, fmin=4.0)
    erosion = sstep(0.6, 1.4, g.noise("ero", beta=2.0, fmin=3.0, elong=(4.0, 1.0)))
    t = 0.5 + 0.08 * bed + 0.10 * fine + 0.05 * grain
    alb = ramp(t, [(0, (186, 170, 122)), (0.5, (216, 203, 156)), (1, (232, 222, 182))])
    alb = mix(alb, alb * 0.82, 0.6 * erosion)
    alb = match_mean(alb, (216, 203, 156))
    h = 0.22 * bed + 0.15 * fine + 0.06 * grain - 0.35 * erosion
    return Mat(alb, h, smooth=np.clip(0.22 + 0.04 * fine - 0.08 * erosion, 0, 1), f0=0.04,
               porosity=0.78, bump=2.8, pom=0.35)


def sandstone_top(g: Ctx) -> Mat:
    big = g.noise("big", beta=2.8, fmin=1.0)
    grain = g.noise("grain", beta=0.3, fmin=4.0)
    pits = speckles(g, "pits", 2.1, 0.6, beta=0.8)
    t = 0.5 + 0.10 * big + 0.05 * grain
    alb = ramp(t, [(0, (204, 192, 148)), (0.5, (224, 214, 170)), (1, (238, 230, 194))])
    alb = mix(alb, alb * 0.8, 0.5 * pits)
    alb = match_mean(alb, (224, 214, 170))
    h = 0.10 * big + 0.05 * grain - 0.3 * pits
    return Mat(alb, h, smooth=0.28 + 0.03 * big, f0=0.04, porosity=0.7, bump=1.6, pom=0.2)


def sandstone_bottom(g: Ctx) -> Mat:
    big = g.noise("big", beta=2.2, fmin=1.0)
    mid = g.noise("mid", beta=1.4, fmin=5.0)
    grain = g.noise("grain", beta=0.0, fmin=1.0)
    pits = speckles(g, "pits", 1.7, 0.7, beta=1.0)
    t = 0.5 + 0.10 * big + 0.08 * mid + 0.06 * grain
    alb = ramp(t, [(0, (180, 166, 120)), (0.5, (214, 203, 156)), (1, (232, 222, 184))])
    alb = mix(alb, alb * 0.72, 0.6 * pits)
    alb = match_mean(alb, (216, 206, 158))
    h = 0.15 * big + 0.12 * mid + 0.06 * grain - 0.4 * pits
    return Mat(alb, h, smooth=0.18 + 0.03 * mid, f0=0.04, porosity=0.85, bump=3.0, pom=0.35)


def clay(g: Ctx) -> Mat:
    big = g.noise("big", beta=3.0, fmin=1.0)
    mid = g.noise("mid", beta=1.8, fmin=4.0)
    silt = speckles(g, "silt", 1.9, 0.6, beta=0.5)
    pits = speckles(g, "pits", 2.4, 0.5, beta=0.0)
    t = 0.5 + 0.10 * big + 0.06 * mid
    alb = ramp(t, [(0, (142, 147, 162)), (0.5, (161, 166, 180)), (1, (178, 183, 195))])
    alb = mix(alb, rgb((190, 194, 202)), 0.4 * silt)
    alb = mix(alb, rgb((112, 116, 128)), 0.5 * pits)
    alb = match_mean(alb, (161, 166, 180))
    h = 0.15 * big + 0.08 * mid - 0.3 * pits
    return Mat(alb, h, smooth=np.clip(0.40 + 0.06 * big - 0.2 * pits, 0, 1), f0=0.035,
               porosity=0.65, bump=1.8, pom=0.2)


def terracotta(g: Ctx) -> Mat:
    """Fired, unglazed clay: fine mottling, grog specks, tiny pores."""
    big = g.noise("big", beta=2.8, fmin=1.0)
    mid = g.noise("mid", beta=1.5, fmin=5.0)
    grog = speckles(g, "grog", 2.0, 0.5, beta=0.4)
    pores = speckles(g, "pores", 2.3, 0.5)
    t = 0.5 + 0.10 * big + 0.06 * mid
    alb = ramp(t, [(0, (132, 80, 56)), (0.5, (152, 94, 68)), (1, (170, 110, 82))])
    alb = mix(alb, rgb((186, 140, 110)), 0.45 * grog)
    alb = mix(alb, rgb((96, 58, 42)), 0.5 * pores)
    alb = match_mean(alb, (152, 94, 68))
    h = 0.12 * big + 0.06 * mid + 0.08 * grog - 0.35 * pores
    return Mat(alb, h, smooth=np.clip(0.30 + 0.04 * big - 0.15 * pores, 0, 1), f0=0.04,
               porosity=0.5, bump=1.8, pom=0.2)


def snow(g: Ctx) -> Mat:
    """Wind-packed snow: soft drifts, ice-grain sparkle, subsurface scattering."""
    drift = g.noise("drift", beta=3.0, fmin=1.0)
    mid = g.noise("mid", beta=1.6, fmin=4.0)
    grain = g.noise("grain", beta=0.0, fmin=1.0)
    sparkle = speckles(g, "spark", 2.3, 0.3)
    t = 0.5 + 0.18 * drift + 0.08 * mid + 0.05 * grain
    alb = ramp(t, [(0, (214, 224, 236)), (0.5, (238, 243, 248)), (1, (252, 253, 255))])
    alb = mix(alb, rgb((255, 255, 255)), 0.6 * sparkle)
    alb = match_mean(alb, (243, 247, 250))
    h = 0.25 * drift + 0.10 * mid + 0.05 * grain
    return Mat(alb, h, smooth=np.clip(0.28 + 0.04 * mid + 0.65 * sparkle, 0, 1), f0=0.02,
               sss=0.29, bump=2.2, pom=0.25, ao=0.5)


# =============================================================================
#  ICE & GLASS
# =============================================================================
def ice(g: Ctx) -> Mat:
    """Clear lake ice (translucent, like vanilla): fracture planes and trapped bubbles."""
    n, s = g.n, g.s
    cracks = crack_field(g, "crack", cells=7, width=0.8, coverage=0.65, warp=0.03)
    fine = crack_field(g, "fine", cells=18, width=0.55, coverage=0.3, warp=0.05)
    bub_m, bub_d, _ = pebble_layer(g, "bub", 26, 0.5, 1.3, [(255, 255, 255)])
    cloud = g.noise("cloud", beta=3.0, fmin=1.0)
    t = 0.5 + 0.15 * cloud
    alb = ramp(t, [(0, (128, 168, 226)), (0.5, (150, 188, 240)), (1, (176, 206, 248))])
    whit = np.clip(cracks + 0.6 * fine + 0.7 * bub_m, 0, 1)
    alb = mix(alb, rgb((222, 236, 252)), whit)
    alb = match_mean(alb, (150, 188, 240))
    alpha = np.clip(0.66 + 0.05 * cloud + 0.25 * whit, 0, 1)
    h = 0.05 * cloud - 0.5 * cracks - 0.25 * fine + 0.1 * bub_d
    return Mat(alb, h, smooth=np.clip(0.94 - 0.2 * cracks - 0.1 * fine, 0, 1), f0=0.02,
               porosity=0.0, alpha=alpha, bump=1.0, pom=0.08, ao=0.3)


def packed_ice(g: Ctx) -> Mat:
    """Glacier ice: compressed, frosty, dense fracture network, opaque, light SSS."""
    n, s = g.n, g.s
    cracks = crack_field(g, "crack", cells=12, width=0.9, coverage=0.75, warp=0.04)
    fine = crack_field(g, "fine", cells=30, width=0.6, coverage=0.5, warp=0.05)
    bub_m, bub_d, _ = pebble_layer(g, "bub", 60, 0.4, 1.0, [(255, 255, 255)])
    cloud = g.noise("cloud", beta=2.6, fmin=1.0)
    frost = g.noise("frost", beta=0.6, fmin=8.0)
    t = 0.5 + 0.2 * cloud + 0.06 * frost
    alb = ramp(t, [(0, (118, 156, 216)), (0.5, (145, 180, 234)), (1, (184, 210, 246))])
    whit = np.clip(cracks + 0.6 * fine + 0.6 * bub_m, 0, 1)
    alb = mix(alb, rgb((215, 230, 250)), 0.85 * whit)
    alb = match_mean(alb, (145, 180, 232))
    h = 0.12 * cloud + 0.04 * frost - 0.5 * cracks - 0.25 * fine
    return Mat(alb, h, smooth=np.clip(0.78 + 0.05 * frost - 0.25 * cracks, 0, 1), f0=0.02,
               sss=0.35, bump=1.6, pom=0.12, ao=0.4)


def glass(g: Ctx) -> Mat:
    """Clear pane with a solid bevelled frame (cutout: alpha is 0 or 255 only)."""
    n, s = g.n, g.s
    x, y = g.coords()
    e = np.minimum(np.minimum(x, n - x), np.minimum(y, n - y))
    fw = 2.0 * s
    frame = e < fw
    # tiny reflection glints in the upper-left corner, like a real pane catching light
    glint = (np.abs((x - y)) < 0.8 * s) & (x > 4 * s) & (x < 9 * s) & (y > 4 * s) & (y < 9 * s)
    glint |= (np.abs((x - y) - 3 * s) < 0.6 * s) & (x > 7 * s) & (x < 10 * s) & (y > 4 * s)
    bev = np.clip(e / fw, 0, 1)
    shade = np.where(x + y < n, 1.0, 0.86)          # lit/shadowed frame halves
    tone = 0.04 * g.noise("tone", beta=1.0, fmin=4.0)
    alb = rgb((196, 222, 228))[None, None, :] * (shade * (0.88 + 0.12 * bev) + tone)[..., None]
    alb = np.where(glint[..., None], rgb((238, 248, 250)), alb)
    alb = np.clip(alb, 0, 1)
    alpha = (frame | glint).astype(float)
    h = np.where(frame, 0.4 + 0.6 * bev, 1.0)
    return Mat(alb, h, smooth=np.where(frame, 0.90, 0.96), f0=0.04, porosity=0.0,
               alpha=alpha, bump=2.0, pom=0.1, ao=0.3)


# =============================================================================
#  REFINED STONE: quartz, concrete
# =============================================================================
def quartz(g: Ctx, face="side") -> Mat:
    """Polished quartz block: milky white, faint veining, honed bevel on the block edge."""
    big = g.noise("big", beta=3.0, fmin=1.0)
    vein_w = 0.12 * g.noise("vw", beta=3.0, fmin=1.0)
    x, y = g.coords()
    u, v = x / g.n, y / g.n
    vein = np.exp(-(np.sin(2 * math.pi * (u + v + vein_w)) ** 2) * 60.0)
    vein2 = np.exp(-(np.sin(2 * math.pi * (2 * u - v + 1.3 * vein_w + 0.2)) ** 2) * 90.0)
    grain = g.noise("grain", beta=0.8, fmin=8.0)
    bevel, _ = frame_bevel(g, 2.0 if face == "side" else 3.0)
    t = 0.5 + 0.10 * big + 0.04 * grain
    alb = ramp(t, [(0, (222, 214, 206)), (0.5, (236, 230, 224)), (1, (246, 243, 238))])
    alb = mix(alb, rgb((206, 198, 192)), 0.35 * vein + 0.2 * vein2)
    if face == "top":
        # inset panel line like a dressed quartz pillar cap
        inner, ie = frame_bevel(g, 2.0)
        panel = (np.abs(ie - 7.0 * g.s) < 0.8 * g.s)
        alb = mix(alb, alb * 0.86, panel.astype(float))
        bevel = bevel * (1 - 0.4 * panel)
    alb = mix(alb, alb * 0.84, (1 - bevel) * 0.8)
    alb = match_mean(alb, (236, 230, 224))
    h = 0.9 * bevel + 0.03 * big + 0.01 * grain
    return Mat(alb, h, smooth=np.clip(0.74 + 0.03 * big - 0.2 * (1 - bevel), 0, 1), f0=0.045,
               porosity=0.04, bump=2.0, pom=0.1, ao=0.5)


def white_concrete(g: Ctx) -> Mat:
    big = g.noise("big", beta=2.8, fmin=1.0)
    mid = g.noise("mid", beta=1.4, fmin=6.0)
    agg = speckles(g, "agg", 2.0, 0.6, beta=0.6)
    pores = speckles(g, "pores", 2.4, 0.4)
    t = 0.5 + 0.08 * big + 0.05 * mid
    alb = ramp(t, [(0, (194, 200, 202)), (0.5, (207, 213, 214)), (1, (218, 224, 225))])
    alb = mix(alb, rgb((186, 188, 186)), 0.3 * agg)
    alb = mix(alb, rgb((140, 146, 148)), 0.6 * pores)
    alb = match_mean(alb, (207, 213, 214))
    h = 0.10 * big + 0.05 * mid - 0.4 * pores
    return Mat(alb, h, smooth=np.clip(0.38 + 0.04 * big - 0.2 * pores, 0, 1), f0=0.04,
               porosity=0.35, bump=1.4, pom=0.15)


# =============================================================================
#  WOOD FAMILY: planks, log bark, log end grain
# =============================================================================
WOOD = {
    #            mean colour         earlywood         latewood         ring-porous  knots
    "oak":      dict(target=(162, 131, 79), early=(188, 154, 98), late=(132, 98, 56), pores=True, knots=1,
                     bark=((48, 36, 24), (104, 80, 52), (138, 122, 98)), bark_target=(109, 86, 51),
                     top_target=(151, 122, 73), heart=(128, 94, 52), rings=7),
    "spruce":   dict(target=(115, 85, 49), early=(134, 100, 60), late=(90, 64, 36), pores=False, knots=2,
                     bark=((30, 19, 10), (64, 42, 22), (92, 68, 46)), bark_target=(59, 38, 17),
                     top_target=(109, 81, 47), heart=(98, 70, 40), rings=9),
    "birch":    dict(target=(192, 175, 121), early=(204, 188, 134), late=(172, 152, 102), pores=False, knots=0,
                     bark=None, bark_target=(217, 215, 210),
                     top_target=(193, 180, 133), heart=(184, 168, 118), rings=6),
    "dark_oak": dict(target=(67, 43, 20), early=(80, 54, 28), late=(50, 31, 14), pores=True, knots=1,
                     bark=((26, 18, 10), (60, 44, 26), (84, 68, 48)), bark_target=(60, 47, 29),
                     top_target=(72, 53, 32), heart=(58, 40, 22), rings=8),
}


def planks(g: Ctx, wood: str) -> Mat:
    """Four horizontal sawn boards (Minecraft layout), each with one butt joint,
    flat-sawn 'cathedral' grain, fibre streaks, (ring-porous) pores, knots and nails."""
    n, s = g.n, g.s
    W = WOOD[wood]
    x, y = g.coords()
    rng = g.rng("boards")
    boards = 4
    bh = n / boards
    row = np.clip(np.floor(y / bh).astype(int), 0, boards - 1)
    lv = (y - row * bh) / bh
    seams = (rng.permutation([0.10, 0.36, 0.62, 0.86]) + rng.uniform(-0.04, 0.04, boards)) % 1.0
    sb = (x / n - seams[row]) % 1.0                          # 0..1 along each board
    cnt = rng.uniform(2.2, 4.0, boards)[row]
    arch_c = rng.uniform(0.3, 0.7, boards)[row]
    arch_a = rng.uniform(1.0, 3.0, boards)[row]
    phase = rng.random(boards)[row]
    warp = g.noise("gw", beta=2.6, fmin=1.0, elong=(5.0, 1.0))
    t = lv * cnt + arch_a * (sb - arch_c) ** 2 + 0.22 * warp + phase
    # knots: grain flows around them
    knot_core = np.zeros((n, n))
    for k in range(W["knots"]):
        kx, ky = rng.random() * n, (rng.integers(0, boards) + rng.uniform(0.35, 0.65)) * bh
        dx = (x - kx + n / 2) % n - n / 2
        dy = (y - ky + n / 2) % n - n / 2
        d = np.hypot(dx / 1.6, dy)
        t = t + 1.3 * np.exp(-(d / (4.5 * s)) ** 2) * np.sign(dy + 1e-3) * 0.5
        knot_core = np.maximum(knot_core, 1.0 - sstep(1.0 * s, 2.2 * s, d))
    late = (0.5 + 0.5 * np.cos(2 * math.pi * t)) ** 3
    fibre = g.noise("fib", beta=0.8, fmin=2.0, elong=(10.0, 1.0))
    fibre2 = g.noise("fib2", beta=1.6, fmin=1.0, elong=(6.0, 1.0))
    pores = sstep(1.8, 2.4, g.noise("pores", beta=0.0, fmin=1.0, elong=(5.0, 1.0))) if W["pores"] else 0.0
    tone = rng.uniform(-0.07, 0.07, boards)[row]
    alb = mix(rgb(W["early"]), rgb(W["late"]), 0.85 * late)
    alb = alb * (1 + tone + 0.05 * fibre + 0.04 * fibre2)[..., None]
    alb = mix(alb, alb * 0.6, 0.6 * pores * (1 - late))
    alb = mix(alb, rgb(W["late"]) * 0.55, knot_core)
    # board edges: groove between boards, butt joint, slight edge darkening
    gy = np.minimum(lv, 1 - lv) * bh
    groove = 1.0 - sstep(0.2 * s, 1.0 * s, gy)
    gx = np.minimum(sb, 1 - sb) * n
    joint = 1.0 - sstep(0.15 * s, 0.85 * s, gx)
    edge_dark = 1.0 - sstep(0.0, 3.0 * s, np.minimum(gy, gx))
    nails = np.zeros((n, n))
    for end in (3.2 * s, n - 3.2 * s):
        for vv in (0.3, 0.7):
            d = np.hypot(sb * n - end, (lv - vv) * bh)
            nails = np.maximum(nails, 1.0 - sstep(0.5 * s, 1.0 * s, d))
    alb = alb * (1 - 0.12 * edge_dark)[..., None]
    alb = mix(alb, alb * 0.45, np.maximum(groove, joint))
    alb = mix(alb, rgb((58, 54, 52)), 0.8 * nails)
    alb = match_mean(alb, W["target"])
    h = (0.6 + 0.06 * late + 0.04 * fibre - 0.12 * edge_dark - 0.75 * np.maximum(groove, joint)
         - 0.06 * pores - 0.1 * nails)
    return Mat(alb, h, smooth=np.clip(0.40 + 0.06 * late + 0.03 * fibre - 0.25 * groove + 0.2 * nails, 0, 1),
               f0=0.035, metal=np.where(nails > 0.5, 230, 0),
               porosity=np.where(nails > 0.5, 0.0, 0.55 - 0.15 * late), bump=3.0, pom=0.3)


def bark(g: Ctx, wood: str) -> Mat:
    """Log side: species-specific bark (oak/dark oak furrows, spruce scales, birch)."""
    n, s = g.n, g.s
    W = WOOD[wood]
    if wood == "birch":
        return birch_bark(g)
    if wood == "spruce":
        rng = g.rng("scales")
        pts = jitter_grid(rng, 5, 8, 0.9)
        vor = voronoi(n, pts, warp=warp_field(g, "w", 0.02, fmin=2.0), stretch=(1.0, 0.62))
        e = np.clip(vor.edge * n / (3.0 * s), 0, 1)
        plates = np.sqrt(1 - (1 - e) ** 2)
        k = len(pts)
        tilt = rng.uniform(0.2, 0.6, k)[vor.idx]
        x, y = g.coords()
        cy = (pts[:, 1] * n)[vor.idx]
        lip = np.clip(((y - cy + n / 2) % n - n / 2) / (6 * s), -1, 1)  # scales lift at bottom
        rough = g.noise("rough", beta=1.0, fmin=6.0)
        h = 0.7 * plates + tilt * 0.25 * lip * plates + 0.07 * rough
        t = 0.25 + 0.55 * plates + 0.08 * rough + 0.08 * rng.uniform(-1, 1, k)[vor.idx]
    else:
        fur = g.noise("fur", beta=2.8, fmin=3.0, elong=(1.0, 6.0))      # long vertical ridges
        fur2 = g.noise("fur2", beta=1.8, fmin=5.0, elong=(1.0, 4.0))
        v = 0.75 * fur + 0.25 * fur2
        brk = sstep(1.3, 1.9, g.noise("brk", beta=1.8, fmin=3.0, elong=(4.0, 1.0)))
        plates = sstep(-0.55, 0.45, v) * (1 - 0.6 * brk)
        rough = g.noise("rough", beta=1.4, fmin=6.0)
        strands = g.noise("str", beta=1.2, fmin=6.0, elong=(1.0, 5.0))
        h = 0.8 * plates + 0.04 * rough + 0.05 * strands + 0.08 * fur2
        t = 0.22 + 0.55 * plates + 0.06 * rough + 0.06 * strands + 0.05 * fur2
    c0, c1, c2 = W["bark"]
    alb = ramp(t, [(0, c0), (0.6, c1), (1, c2)])
    lichen = sstep(1.1, 1.8, g.noise("lichen", beta=2.2, fmin=2.0)) * sstep(0.4, 0.8, t)
    alb = mix(alb, rgb((118, 124, 98)) * (np.mean(c1) / 80.0), 0.35 * lichen)
    alb = match_mean(alb, W["bark_target"])
    return Mat(alb, h, smooth=np.clip(0.12 + 0.10 * t, 0, 1), f0=0.035, porosity=0.75,
               bump=5.0, pom=0.55)


def birch_bark(g: Ctx) -> Mat:
    """Papery white birch bark: horizontal lenticel dashes, black chevron scars, peeling strips."""
    n, s = g.n, g.s
    rng = g.rng("marks")
    paper = g.noise("paper", beta=2.4, fmin=2.0, elong=(3.0, 1.0))
    fine = g.noise("fine", beta=1.0, fmin=6.0, elong=(4.0, 1.0))
    lent = np.zeros((n, n))
    scars = np.zeros((n, n))
    peel = np.zeros((n, n))
    for _ in range(46):                                    # lenticels: thin horizontal dashes
        cx, cy = rng.random(2) * n
        L = rng.uniform(1.5, 5.0) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, 0.8 * s, rng.uniform(-0.08, 0.08))
        m = (np.abs(a) <= L) & (np.abs(b) <= 0.5 * s * (1.2 - np.abs(a) / L))
        lent[rows[m], cols[m]] = 1.0
    sr = g.noise("sr", beta=1.2, fmin=6.0)
    for _ in range(6):                                     # black scars around old branches
        cx, cy = rng.random(2) * n
        L = rng.uniform(3.0, 7.0) * s
        W = rng.uniform(1.2, 2.6) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, W, rng.uniform(-0.15, 0.15))
        # chevron: the shape bends down at its ends
        bb = b - 0.35 * np.abs(a) ** 1.3 / max(L, 1e-6) ** 0.3
        d = (a / L) ** 2 + (bb / W) ** 2 + 0.25 * sr[rows, cols]
        m = d <= 1.0
        scars[rows[m], cols[m]] = 1.0
    for _ in range(5):                                     # peeling curls (lighter, raised)
        cx, cy = rng.random(2) * n
        L = rng.uniform(4.0, 9.0) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, 1.2 * s, rng.uniform(-0.05, 0.05))
        m = (np.abs(a) <= L) & (np.abs(b) <= 0.9 * s)
        peel[rows[m], cols[m]] = 1.0
    t = 0.5 + 0.12 * paper + 0.05 * fine
    alb = ramp(t, [(0, (196, 192, 184)), (0.5, (222, 220, 214)), (1, (238, 236, 230))])
    alb = mix(alb, rgb((214, 196, 178)), 0.45 * peel)       # warm inner layer
    alb = mix(alb, rgb((46, 40, 38)), 0.9 * lent)
    alb = mix(alb, rgb((30, 27, 26)) * (1 + 0.25 * sr)[..., None], scars)
    alb = match_mean(alb, (217, 215, 210))
    h = 0.15 * paper + 0.05 * fine - 0.35 * lent + scars * (-0.25 + 0.12 * sr) + 0.15 * peel
    return Mat(alb, h, smooth=np.clip(0.42 - 0.25 * scars - 0.1 * lent + 0.03 * fine, 0, 1), f0=0.038,
               porosity=0.45 + 0.3 * scars, bump=2.5, pom=0.3)


def log_top(g: Ctx, wood: str) -> Mat:
    """End grain: rounded-square growth rings (blocks are square), heartwood, radial
    drying checks, pith, bark rim on all four edges (designed per block, not tiled)."""
    n, s = g.n, g.s
    W = WOOD[wood]
    rng = g.rng("rings")
    x, y = g.coords()
    cx = n / 2 + rng.uniform(-0.04, 0.04) * n
    cy = n / 2 + rng.uniform(-0.04, 0.04) * n
    dx, dy = (x - cx) / n, (y - cy) / n
    p = 2.6
    r = (np.abs(dx) ** p + np.abs(dy) ** p) ** (1 / p)
    r_w = np.maximum(r + 0.010 * g.noise("rw", beta=2.4, fmin=2.0) + 0.004 * g.noise("rw2", beta=1.0, fmin=6.0), 0.0)
    rings = r_w * W["rings"] * 2
    # rings get slightly narrower outward (slower growth of an older tree)
    rings = rings + 0.15 * rings ** 1.4 / W["rings"]
    late = (0.5 + 0.5 * np.cos(2 * math.pi * rings)) ** 2.5
    heart = 1.0 - sstep(0.22, 0.30, r_w)
    alb = mix(rgb(W["early"]), rgb(W["late"]), 0.8 * late)
    alb = mix(alb, alb * (rgb(W["heart"]) / rgb(W["early"])), 0.7 * heart)
    saw = g.noise("saw", beta=0.8, fmin=4.0, angle=0.6, elong=(1.0, 6.0))
    alb = alb * (1 + 0.04 * saw)[..., None]
    # radial checks
    ang = np.arctan2(dy, dx)
    checks = np.zeros((n, n))
    for a0 in rng.uniform(-math.pi, math.pi, 2):
        da = np.angle(np.exp(1j * (ang - a0)))
        dist = np.abs(da) * r * n
        checks = np.maximum(checks, (1 - sstep(0.3 * s, 0.9 * s, dist)) * sstep(0.04, 0.10, r) *
                            (1 - sstep(0.22, 0.34, r)) * (1 - 0.6 * np.abs(da) / 0.1))
    checks = np.clip(checks, 0, 1)
    pith = 1 - sstep(0.6 * s, 1.6 * s, r * n)
    alb = mix(alb, alb * 0.45, checks)
    alb = mix(alb, rgb(W["late"]) * 0.7, pith)
    # bark rim
    e = np.minimum(np.minimum(x, n - x), np.minimum(y, n - y))
    bw = 2.6 * s * (1 + 0.3 * g.noise("bw", beta=2.4, fmin=2.0))
    rim = e < bw
    cambium = (1 - sstep(0.0, 1.2 * s, np.abs(e - bw))) * (~rim)
    if W["bark"] is None:      # birch: white bark rim with dark lenticel flecks
        bcol = ramp(0.5 + 0.2 * g.noise("bc", beta=1.0, fmin=4.0), [(0, (190, 186, 178)), (1, (232, 230, 224))])
        bcol = mix(bcol, rgb((40, 36, 34)), speckles(g, "bfl", 1.5, 0.5))
    else:
        c0, c1, c2 = W["bark"]
        bcol = ramp(0.45 + 0.25 * g.noise("bc", beta=2.0, fmin=4.0, elong=(1.0, 2.0)), [(0, c0), (0.6, c1), (1, c2)])
    alb = mix(alb, alb * 1.08, 0.5 * cambium)
    alb = np.where(rim[..., None], bcol, alb)
    alb_wood = match_mean(alb, W["top_target"])
    h = np.where(rim, 0.55 + 0.25 * g.noise("brough", beta=1.0, fmin=6.0) * 0.5,
                 0.75 + 0.05 * late + 0.02 * saw - 0.5 * checks - 0.2 * pith)
    return Mat(alb_wood, h, smooth=np.where(rim, 0.15, np.clip(0.32 + 0.06 * late - 0.2 * checks, 0, 1)),
               f0=0.035, porosity=np.where(rim, 0.75, 0.6), bump=3.0, pom=0.3)


# =============================================================================
#  VEGETATION (biome-tinted -> GRAYSCALE): leaves, grass, fern
# =============================================================================
LEAVES = {
    #          shape     half-len  half-wid  coverage  mean   smooth  sss
    "oak":      dict(kind="broad", L=(4.0, 5.4), W=(2.3, 3.0), cover=0.78, mean=0.56, smooth=0.40, sss=0.72, twigs=5),
    "birch":    dict(kind="broad", L=(2.8, 3.8), W=(1.8, 2.4), cover=0.74, mean=0.58, smooth=0.42, sss=0.74, twigs=6),
    "jungle":   dict(kind="broad", L=(6.0, 8.0), W=(3.0, 3.8), cover=0.82, mean=0.55, smooth=0.48, sss=0.66, twigs=3),
    "dark_oak": dict(kind="broad", L=(4.4, 5.8), W=(2.6, 3.3), cover=0.84, mean=0.52, smooth=0.40, sss=0.68, twigs=4),
    "acacia":   dict(kind="broad", L=(2.2, 3.0), W=(1.1, 1.5), cover=0.70, mean=0.56, smooth=0.38, sss=0.72, twigs=8),
    "spruce":   dict(kind="needle", cover=0.72, mean=0.50, smooth=0.34, sss=0.62, twigs=11),
}


def _draw_twigs(g: Ctx, lum, h, cov, count, rng, depth=0.1):
    n, s = g.n, g.s
    for _ in range(count):
        x0, y0 = rng.random(2) * n
        ang = rng.random() * 2 * math.pi
        L = rng.uniform(0.35, 0.6) * n
        bend = rng.uniform(-0.6, 0.6)
        steps = int(L / (0.5 * s))
        for i in range(steps):
            tt = i / steps
            a = ang + bend * tt
            px = x0 + math.cos(a) * L * tt
            py = y0 + math.sin(a) * L * tt
            w = (1.3 - 0.6 * tt) * s
            rows, cols, aa, bb, _ = stamp(n, px, py, w, w, 0.0)
            m = aa ** 2 + bb ** 2 <= w * w
            lum[rows[m], cols[m]] = 0.30
            h[rows[m], cols[m]] = depth
            cov[rows[m], cols[m]] = True


def leaves(g: Ctx, species: str) -> Mat:
    """Cutout foliage drawn back-to-front: deeper leaves darker & lower, front
    leaves brighter with domed blades, midribs and tilt.  Grayscale (tinted)."""
    n, s = g.n, g.s
    P = LEAVES[species]
    rng = g.rng("leaves")
    lum = np.full((n, n), 0.18)          # colour of 'holes' when rendered opaque (Fast graphics)
    h = np.zeros((n, n))
    thick = np.zeros((n, n))
    cov = np.zeros((n, n), bool)
    density = g.noise("clump", beta=2.6, fmin=1.0)
    _draw_twigs(g, lum, h, cov, P["twigs"], g.rng("twigs"))
    max_items = 2500
    i = 0
    while cov.mean() < P["cover"] and i < max_items:
        i += 1
        cx, cy = rng.random(2) * n
        if rng.random() > 0.35 + 0.65 * sstep(-1.2, 0.8, density[int(cy) % n, int(cx) % n]):
            continue
        depth = min(1.0, cov.mean() / P["cover"])
        tone = rng.uniform(0.85, 1.12)
        if P["kind"] == "needle":
            # a sprig: short axis with needles on both sides
            ang = rng.random() * 2 * math.pi
            for j in range(7):
                px = cx + math.cos(ang) * j * 1.3 * s
                py = cy + math.sin(ang) * j * 1.3 * s
                for side in (-1, 1):
                    na = ang + side * rng.uniform(0.7, 1.0)
                    L = rng.uniform(2.4, 3.4) * s
                    qx = px + math.cos(na) * L
                    qy = py + math.sin(na) * L
                    rows, cols, a, b, _ = stamp(n, qx, qy, L, 0.7 * s, na)
                    inside = (np.abs(a) <= L) & (np.abs(b) <= 0.62 * s * (1 - 0.5 * np.clip(a / L, 0, 1)))
                    tcoord = a[inside] / L
                    val = tone * (0.42 + 0.48 * depth) * (0.92 + 0.12 * tcoord)
                    lum[rows[inside], cols[inside]] = val
                    h[rows[inside], cols[inside]] = 0.2 + 0.7 * depth + 0.05 * tcoord
                    thick[rows[inside], cols[inside]] = 0.9
                    cov[rows[inside], cols[inside]] = True
            continue
        L = rng.uniform(*P["L"]) * s
        W = rng.uniform(*P["W"]) * s
        ang = rng.random() * 2 * math.pi
        rows, cols, a, b, _ = stamp(n, cx, cy, L, W, ang)
        inside, t, q = leaf_shape(a, b, L, W)
        tilt = rng.uniform(-0.35, 0.35)
        dome = 1.0 - q[inside] ** 2
        midrib = np.abs(b[inside]) < 0.45 * s
        val = tone * (0.40 + 0.52 * depth) * (0.86 + 0.14 * dome) + 0.10 * tilt * t[inside]
        val = np.where(midrib, val * 1.10, val)
        lum[rows[inside], cols[inside]] = val
        h[rows[inside], cols[inside]] = 0.15 + 0.6 * depth + 0.18 * dome + 0.18 * tilt * t[inside] - 0.05 * midrib
        thick[rows[inside], cols[inside]] = 0.6 + 0.4 * dome
        cov[rows[inside], cols[inside]] = True
    vein = g.noise("vein", beta=0.6, fmin=8.0)
    lum = np.where(cov, lum * (1 + 0.05 * vein), lum)
    m = cov.mean()
    lum = np.where(cov, lum * P["mean"] / max(lum[cov].mean(), 1e-3), lum)
    lum = np.clip(lum, 0, 1)
    alb = gray(lum)
    alpha = cov.astype(float)
    return Mat(alb, np.where(cov, h, 0.0), smooth=P["smooth"] + 0.06 * thick, f0=0.04,
               sss=np.where(cov, P["sss"] + 0.08 * (thick - 0.7), 0.0), alpha=alpha,
               bump=2.6, pom=0.4, ao=1.2)


def grass_block_top(g: Ctx) -> Mat:
    """Dense turf seen from above: thatch underlayer + hundreds of blades (grayscale)."""
    n, s = g.n, g.s
    rng = g.rng("blades")
    clump = g.noise("clump", beta=2.6, fmin=1.0)
    under = 0.30 + 0.05 * g.noise("under", beta=1.0, fmin=6.0)
    lum = under.copy()
    h = np.zeros((n, n))
    count = 1100
    for i in range(count):
        depth = i / count
        cx, cy = rng.random(2) * n
        ang = rng.random() * math.pi * 2
        L = rng.uniform(2.2, 4.4) * s
        W = rng.uniform(0.55, 0.85) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, W, ang)
        inside, t, q = leaf_shape(a, b, L, W, base_bias=-0.3, power=0.35)
        c = clump[int(cy) % n, int(cx) % n]
        val = rng.uniform(0.9, 1.1) * (0.42 + 0.40 * depth) * (1 + 0.10 * c) * (0.92 + 0.12 * t[inside])
        lum[rows[inside], cols[inside]] = val
        h[rows[inside], cols[inside]] = 0.2 + 0.7 * depth + 0.1 * (1 - q[inside] ** 2)
    lum = lum * (1 + 0.06 * clump)
    lum = np.clip(lum * 0.58 / lum.mean(), 0, 1)
    return Mat(gray(lum), h, smooth=0.30 + 0.12 * nrm(h), f0=0.04, sss=0.45 + 0.15 * nrm(h),
               bump=2.6, pom=0.4, ao=1.2)


def grass_fringe(g: Ctx):
    """Grass hanging over the top edge of a block side.  Shared by
    grass_block_side (to shade the dirt underneath) and the tinted overlay."""
    n, s = g.n, g.s
    x, y = g.coords()
    rng = g.rng("fringe")
    prof = g.noise("prof", beta=2.0, fmin=1.0)[0]
    depth = n * (0.15 + 0.035 * prof)
    cover = y < depth[None, :]
    streak = g.noise("streak", beta=1.0, fmin=3.0, elong=(1.0, 5.0))
    lum = np.where(cover, 0.52 + 0.08 * streak, 0.0)
    h = np.where(cover, 0.5 + 0.1 * streak, 0.0)
    # blades hanging down past the fringe line (jagged edge) and blades within it
    for i in range(150):
        cx = rng.random() * n
        hang = i < 80
        base_y = depth[int(cx) % n]
        cy = base_y + rng.uniform(-1.0, 2.5) * s if hang else rng.uniform(2.0 * s, max(base_y - 1.0 * s, 2.5 * s))
        L = rng.uniform(2.5, 5.5) * s
        W = rng.uniform(0.6, 0.95) * s
        ang = math.pi / 2 + rng.uniform(-0.45, 0.45)
        cy = max(cy, L + 1)
        rows, cols, a, b, valid = stamp(n, cx, cy, L, W, ang, wrap="x")
        inside, t, q = leaf_shape(a, b, L, W, base_bias=-0.3, power=0.35)
        inside &= valid
        val = rng.uniform(0.5, 0.75) * (0.95 + 0.1 * t[inside])
        lum[rows[inside], cols[inside]] = val
        h[rows[inside], cols[inside]] = 0.6 + 0.3 * (1 - q[inside] ** 2) + 0.1 * rng.random()
        cover[rows[inside], cols[inside]] = True
    return cover, lum, h


def grass_block_side_overlay(g: Ctx) -> Mat:
    cover, lum, h = grass_fringe(g.child("grass_fringe"))
    lum = np.where(cover, lum * 0.58 / lum[cover].mean(), 0.0)
    return Mat(gray(np.clip(lum, 0, 1)), h, smooth=0.32, f0=0.04, sss=np.where(cover, 0.5, 0.0),
               alpha=cover.astype(float), bump=2.4, pom=0.3)


def grass_block_side(g: Ctx) -> Mat:
    """Dirt side (NOT tinted); the top band under the fringe is darker, rooty soil."""
    n, s = g.n, g.s
    d = dirt_base(g.child("dirt"))
    cover, _, _ = grass_fringe(g.child("grass_fringe"))
    x, y = g.coords()
    shade = blur(cover.astype(float), 1.5 * s)
    roots = sstep(1.2, 1.8, g.noise("roots", beta=1.0, fmin=3.0, elong=(1.0, 4.0))) * (1 - sstep(0.18 * n, 0.32 * n, y))
    alb = mix(d["alb"], d["alb"] * 0.55, np.clip(shade, 0, 1))
    alb = mix(alb, rgb((150, 128, 96)), 0.5 * roots)
    alb = match_mean(alb, (134, 96, 67))
    return Mat(alb, d["h"] - 0.3 * shade, smooth=d["sm"], f0=0.032, porosity=d["por"], bump=3.2, pom=0.35)


def short_grass(g: Ctx) -> Mat:
    """Cross-model tuft sprite: curved tapering blades from the bottom edge (cutout, grayscale)."""
    n, s = g.n, g.s
    rng = g.rng("tuft")
    lum = np.zeros((n, n))
    h = np.zeros((n, n))
    cov = np.zeros((n, n), bool)
    for i in range(16):
        x0 = rng.uniform(0.18, 0.82) * n
        H = rng.uniform(0.45, 0.95) * n
        lean = rng.uniform(-0.28, 0.28) * n
        w0 = rng.uniform(1.4, 2.2) * s
        tone = rng.uniform(0.85, 1.1)
        steps = int(H / (0.35 * s))
        for k in range(steps):
            tt = k / steps
            px = x0 + lean * tt ** 1.8
            py = n - 0.5 - H * tt
            w = w0 * (1 - tt) ** 0.8 + 0.25 * s
            rows, cols, a, b, valid = stamp(n, px, py, w, w, 0.0, wrap=False)
            m = valid & (np.abs(a) <= w) & (np.abs(b) <= 0.6 * s)
            v = tone * (0.45 + 0.45 * tt ** 0.7) * (1 - 0.15 * np.abs(a[m]) / w)
            lum[rows[m], cols[m]] = v
            h[rows[m], cols[m]] = 0.5 + 0.5 * (1 - np.abs(a[m]) / w)
            cov[rows[m], cols[m]] = True
    lum = np.where(cov, lum * 0.58 / lum[cov].mean(), 0.0)
    return Mat(gray(np.clip(lum, 0, 1)), h, smooth=0.32, f0=0.04, sss=np.where(cov, 0.62, 0.0),
               alpha=cov.astype(float), bump=1.8, pom=0.2)


def fern(g: Ctx) -> Mat:
    """Cross-model fern sprite: arching fronds with alternating pinnae (cutout, grayscale)."""
    n, s = g.n, g.s
    rng = g.rng("fern")
    lum = np.zeros((n, n))
    h = np.zeros((n, n))
    cov = np.zeros((n, n), bool)
    for f in range(5):
        ang0 = -math.pi / 2 + rng.uniform(-0.9, 0.9)          # up, spread sideways
        curl = rng.uniform(0.6, 1.2) * (1 if ang0 > -math.pi / 2 else -1)
        L = rng.uniform(0.55, 0.85) * n
        x0 = n / 2 + rng.uniform(-3, 3) * s
        steps = int(L / (0.6 * s))
        px, py = x0, n - 0.5
        a = ang0
        for k in range(steps):
            tt = k / steps
            a = ang0 + curl * tt ** 2
            px += math.cos(a) * 0.6 * s
            py += math.sin(a) * 0.6 * s
            rows, cols, aa, bb, valid = stamp(n, px, py, 0.7 * s, 0.7 * s, 0.0, wrap=False)
            m = valid & (aa ** 2 + bb ** 2 <= (0.6 * s) ** 2)
            lum[rows[m], cols[m]] = 0.35
            h[rows[m], cols[m]] = 0.6
            cov[rows[m], cols[m]] = True
            if k % 3 == 0 and tt > 0.12:
                for side in (-1, 1):
                    pl = (1 - tt) ** 0.7 * 5.5 * s + 1.0 * s
                    pa = a + side * 1.1
                    qx, qy = px + math.cos(pa) * pl, py + math.sin(pa) * pl
                    rows, cols, aa, bb, valid = stamp(n, qx, qy, pl, pl * 0.35, pa, wrap=False)
                    inside, t, q = leaf_shape(aa, bb, pl, pl * 0.35)
                    inside &= valid
                    v = (0.55 + 0.35 * (1 - tt)) * (0.9 + 0.12 * t[inside]) * rng.uniform(0.9, 1.1)
                    lum[rows[inside], cols[inside]] = v
                    h[rows[inside], cols[inside]] = 0.4 + 0.4 * (1 - q[inside] ** 2)
                    cov[rows[inside], cols[inside]] = True
    lum = np.where(cov, lum * 0.56 / lum[cov].mean(), 0.0)
    return Mat(gray(np.clip(lum, 0, 1)), h, smooth=0.36, f0=0.04, sss=np.where(cov, 0.62, 0.0),
               alpha=cov.astype(float), bump=1.8, pom=0.2)


# =============================================================================
#  ORES: host rock (stone / deepslate) + mineral grain clusters
# =============================================================================
ORES = {
    # c0/c1: dark/bright grain colour.  f0: linear dielectric F0, metal: LabPBR id
    "coal":     dict(c0=(20, 20, 22), c1=(62, 60, 62), smooth=0.55, f0=0.045, metal=0, clusters=4,
                     grains=(6, 10), r=(1.4, 2.6), stain=None, emis=0.0),
    "iron":     dict(c0=(168, 118, 88), c1=(226, 188, 156), smooth=0.46, f0=0.07, metal=0, clusters=4,
                     grains=(5, 9), r=(1.2, 2.3), stain=(150, 96, 62), emis=0.0),
    "gold":     dict(c0=(190, 134, 28), c1=(252, 222, 96), smooth=0.80, f0=0.04, metal=231, clusters=4,
                     grains=(5, 8), r=(1.0, 2.0), stain=(150, 118, 70), emis=0.0),
    "copper":   dict(c0=(150, 74, 44), c1=(226, 140, 92), smooth=0.62, f0=0.04, metal=234, clusters=4,
                     grains=(5, 9), r=(1.1, 2.2), stain=(96, 128, 100), emis=0.0,
                     second=dict(c0=(44, 118, 88), c1=(104, 178, 142), frac=0.35, smooth=0.35, f0=0.05)),
    "diamond":  dict(c0=(52, 178, 172), c1=(196, 252, 248), smooth=0.93, f0=0.173, metal=0, clusters=3,
                     grains=(4, 7), r=(1.2, 2.2), stain=None, emis=0.0),
    "redstone": dict(c0=(120, 6, 4), c1=(240, 50, 34), smooth=0.60, f0=0.05, metal=0, clusters=4,
                     grains=(6, 10), r=(1.0, 2.0), stain=(120, 60, 56), emis=0.30),
    "emerald":  dict(c0=(6, 104, 44), c1=(84, 228, 134), smooth=0.88, f0=0.06, metal=0, clusters=3,
                     grains=(3, 5), r=(1.4, 2.4), stain=None, emis=0.0),
    "lapis":    dict(c0=(20, 40, 126), c1=(64, 104, 210), smooth=0.42, f0=0.045, metal=0, clusters=4,
                     grains=(6, 10), r=(1.2, 2.2), stain=(80, 90, 130), emis=0.0),
}


def ore(g: Ctx, mineral: str, host: str = "stone") -> Mat:
    n, s = g.n, g.s
    P = ORES[mineral]
    H = (stone if host == "stone" else deepslate)(g.child(host))     # identical host rock
    rng = g.rng("grains")
    field = np.full((n, n), -1.0)        # -1 = host rock, >0 inside a grain
    second = np.zeros((n, n), bool)
    sec = P.get("second")
    centers = jitter_grid(rng, 2, 2, 0.7)[: P["clusters"]] if P["clusters"] <= 4 else rng.random((P["clusters"], 2))
    for c in centers:
        for _ in range(int(rng.integers(*P["grains"]) * 1.5)):
            gx = c[0] * n + rng.normal(0, 4.8 * s)
            gy = c[1] * n + rng.normal(0, 4.8 * s)
            r = rng.uniform(*P["r"]) * 1.55 * s
            asp = rng.uniform(0.55, 1.0)
            rows, cols, a, b, _ = stamp(n, gx, gy, r, r * asp, rng.random() * math.pi)
            v = 1.0 - (a / r) ** 2 - (b / (r * asp)) ** 2
            m = v > -0.15
            upd = m & (v > field[rows, cols])
            field[rows[upd], cols[upd]] = v[upd]
            if sec is not None:
                second[rows[upd], cols[upd]] = rng.random() < sec["frac"]
    rough = g.noise("rough", beta=0.8, fmin=6.0)
    fieldn = np.where(field > -0.5, field + 0.18 * rough, -1.0)
    mask = fieldn > 0.0
    core = np.clip(fieldn, 0, 1)
    hl = speckles(g, "hl", 1.6, 0.6) * mask
    col = ramp(0.25 + 0.55 * core + 0.15 * rough, [(0, P["c0"]), (1, P["c1"])])
    if sec is not None:
        col2 = ramp(0.25 + 0.55 * core + 0.15 * rough, [(0, sec["c0"]), (1, sec["c1"])])
        col = np.where(second[..., None], col2, col)
    col = mix(col, np.minimum(col * 1.35 + 0.08, 1.0), hl)
    rim = mask & (fieldn < 0.12)
    col = np.where(rim[..., None], col * 0.7, col)
    alb = H.albedo.copy()
    if P["stain"] is not None:
        halo = np.clip(blur(mask.astype(float), 2.2 * s) * 1.6, 0, 1) * (~mask)
        alb = mix(alb, alb * rgb(P["stain"]) / np.mean(rgb(P["stain"])), 0.35 * halo)
    alb = np.where(mask[..., None], col, alb)
    hh = nrm(H.height)
    h = np.where(mask, 0.55 + 0.45 * np.clip(core * 1.5, 0, 1), hh * 0.8)
    smooth = np.where(mask, P["smooth"] * (0.85 + 0.15 * core), full(H.smooth, n))
    if sec is not None:
        smooth = np.where(mask & second, sec["smooth"], smooth)
    f0 = np.where(mask, P["f0"], full(H.f0, n))
    metal = np.zeros((n, n))
    if P["metal"]:
        metal = np.where(mask & (core > 0.12) & ~second, P["metal"], 0)
        if sec is not None:
            f0 = np.where(mask & second, sec["f0"], f0)
    emis = P["emis"] * sstep(0.35, 0.9, core) * mask
    por = np.where(mask, 0.05, full(H.porosity, n))
    return Mat(alb, h, smooth=smooth, f0=f0, metal=metal, porosity=por, emission=emis,
               bump=H.bump, pom=H.pom)


# =============================================================================
#  METAL & GEM BLOCKS
# =============================================================================
def rivets(g: Ctx, centers, radius):
    x, y = g.coords()
    n = g.n
    dome = np.zeros((n, n))
    for cx, cy in centers:
        dx = (x - cx + n / 2) % n - n / 2
        dy = (y - cy + n / 2) % n - n / 2
        d = np.hypot(dx, dy) / radius
        dome = np.maximum(dome, np.sqrt(np.clip(1 - d * d, 0, 1)))
    return dome


def scratches(g: Ctx, tag, count, length=(4, 14)):
    n, s = g.n, g.s
    rng = g.rng(tag)
    out = np.zeros((n, n))
    for _ in range(count):
        cx, cy = rng.random(2) * n
        L = rng.uniform(*length) * s
        rows, cols, a, b, _ = stamp(n, cx, cy, L, 0.5 * s, rng.uniform(-0.5, 0.5) + (math.pi / 2 if rng.random() < 0.2 else 0))
        m = (np.abs(a) <= L) & (np.abs(b) <= 0.45 * s)
        out[rows[m], cols[m]] = np.maximum(out[rows[m], cols[m]], rng.uniform(0.4, 1.0) * (1 - np.abs(a[m]) / L))
    return out


def iron_block(g: Ctx) -> Mat:
    """Brushed steel: two plates with a pressed seam, bevelled edges, corner bolts."""
    n, s = g.n, g.s
    x, y = g.coords()
    bevel, e = frame_bevel(g, 2.6)
    seam_d = np.abs(y - n / 2)
    seam = 1.0 - sstep(0.4 * s, 1.6 * s, seam_d)
    m = 5.5 * s
    bolts = rivets(g, [(m, m), (n - m, m), (m, n - m), (n - m, n - m),
                       (m, n / 2 - m), (n - m, n / 2 - m), (m, n / 2 + m), (n - m, n / 2 + m)], 1.6 * s)
    brush = g.noise("brush", beta=0.5, fmin=2.0, elong=(30.0, 1.0))
    smudge = g.noise("smudge", beta=3.0, fmin=1.0)
    scr = scratches(g, "scr", 10)
    alb = gray(0.82 + 0.025 * brush + 0.03 * smudge) * rgb((250, 252, 255))
    alb = mix(alb, alb * 0.72, (1 - bevel) * 0.8 + seam * 0.6)
    alb = mix(alb, alb * 1.08, 0.5 * scr)
    alb = match_mean(alb, (220, 220, 220))
    h = 0.75 * bevel - 0.5 * seam + 0.35 * bolts + 0.01 * brush - 0.05 * scr
    sm = np.clip(0.74 + 0.05 * brush + 0.06 * smudge - 0.25 * scr - 0.2 * (1 - bevel), 0, 1)
    return Mat(alb, h, smooth=sm, metal=230, porosity=0.0, bump=2.6, pom=0.15, ao=0.6)


def gold_block(g: Ctx) -> Mat:
    """Cast & hand-planished gold: soft hammer dimples, bevelled edges."""
    n, s = g.n, g.s
    rng = g.rng("dimples")
    pts = jitter_grid(rng, 6, 6, 0.9)
    vor = voronoi(n, pts)
    dimple = (vor.f1 * n / (6.0 * s)) ** 2               # concave hammer marks
    bevel, _ = frame_bevel(g, 2.4)
    smudge = g.noise("smudge", beta=3.0, fmin=1.0)
    micro = g.noise("micro", beta=0.6, fmin=8.0)
    tone = 0.5 + 0.08 * smudge + 0.10 * (1 - np.clip(dimple, 0, 1))
    alb = ramp(tone, [(0, (206, 156, 52)), (0.5, (232, 190, 78)), (1, (250, 220, 120))])
    alb = mix(alb, alb * 0.75, (1 - bevel) * 0.8)
    alb = match_mean(alb, (235, 194, 82))
    h = 0.75 * bevel + 0.18 * np.clip(dimple, 0, 1.5) * bevel + 0.01 * micro
    sm = np.clip(0.86 + 0.04 * smudge - 0.03 * np.abs(micro) - 0.2 * (1 - bevel), 0, 1)
    return Mat(alb, h, smooth=sm, metal=231, porosity=0.0, bump=2.2, pom=0.12, ao=0.5)


def copper_block(g: Ctx) -> Mat:
    """Fresh (un-oxidised) rolled copper sheets, 2x2 panels, riveted seams."""
    n, s = g.n, g.s
    x, y = g.coords()
    q = n / 2
    ex = np.minimum(x % q, q - x % q)
    ey = np.minimum(y % q, q - y % q)
    e = np.minimum(ex, ey)
    seam = 1.0 - sstep(0.4 * s, 1.5 * s, e)
    panel = sstep(0.4 * s, 2.6 * s, e)
    rv = []
    for cx in (q / 2, q * 1.5):
        for cy in (0, q):
            rv += [(cx, cy + 3.0 * s), (cx, cy - 3.0 * s)]
    for cy in (q / 2, q * 1.5):
        for cx in (0, q):
            rv += [(cx + 3.0 * s, cy), (cx - 3.0 * s, cy)]
    bolts = rivets(g, rv, 1.3 * s)
    roll = g.noise("roll", beta=0.7, fmin=2.0, elong=(24.0, 1.0))
    tarn = g.noise("tarn", beta=2.8, fmin=1.0)
    finger = sstep(1.0, 1.8, g.noise("fing", beta=2.0, fmin=3.0))
    t = 0.5 + 0.12 * tarn + 0.04 * roll
    alb = ramp(t, [(0, (160, 84, 58)), (0.5, (194, 110, 80)), (1, (222, 140, 104))])
    alb = mix(alb, rgb((128, 72, 52)), 0.35 * finger)
    alb = mix(alb, alb * 0.7, (1 - panel) * 0.8)
    alb = match_mean(alb, (192, 108, 80))
    h = 0.75 * panel + 0.3 * bolts + 0.01 * roll
    sm = np.clip(0.74 + 0.04 * roll + 0.05 * tarn - 0.15 * finger - 0.25 * (1 - panel), 0, 1)
    return Mat(alb, h, smooth=sm, metal=234, porosity=0.0, bump=2.4, pom=0.15, ao=0.6)


def diamond_block(g: Ctx) -> Mat:
    """2x2 princess-cut gems in a pale setting: planar facets, sparkle (dielectric F0 0.17)."""
    n, s = g.n, g.s
    x, y = g.coords()
    q = n / 2
    lu = (x % q) / q - 0.5
    lv = (y % q) / q - 0.5
    gem = (np.floor(x / q) + 2 * np.floor(y / q)).astype(int)
    ax, ay = np.abs(lu), np.abs(lv)
    crown = np.maximum(np.maximum(ax, ay), 0.78 * (ax + ay))          # 8 planar facets
    table = crown < 0.16
    h = np.where(table, 1.0, 1.0 - 1.6 * (crown - 0.16))
    e_px = (0.5 - np.maximum(ax, ay)) * q
    setting = e_px < 1.3 * s
    # facet id -> brightness (internal reflections), different per gem
    facet = (np.arctan2(lv, lu) / (math.pi / 4)).round().astype(int) % 8
    rng = g.rng("facets")
    fb = rng.uniform(-1, 1, (4, 8))
    bright = np.where(table, 0.25, fb[gem, facet])
    inner = g.noise("inner", beta=1.6, fmin=4.0)
    t = 0.5 + 0.22 * bright + 0.06 * inner
    alb = ramp(t, [(0, (40, 150, 150)), (0.45, (92, 216, 210)), (0.8, (160, 240, 236)), (1, (226, 252, 250))])
    spark = speckles(g, "spark", 2.3, 0.3) * (~setting)
    alb = mix(alb, rgb((240, 255, 255)), spark)
    alb = np.where(setting[..., None], gray(0.62 + 0.04 * inner) * rgb((228, 240, 240)), alb)
    alb = match_mean(alb, (100, 225, 220))
    h = np.where(setting, 0.0, 0.25 + 0.75 * np.clip(h, 0, 1))
    return Mat(alb, h, smooth=np.where(setting, 0.55, 0.95), f0=np.where(setting, 0.04, 0.173),
               porosity=0.0, bump=3.0, pom=0.25, ao=0.5)


# =============================================================================
#  EMISSIVE: glowstone, shroomlight
# =============================================================================
def glowstone(g: Ctx) -> Mat:
    """Clustered glowing crystals in an amber matrix; emission follows crystal brightness."""
    n, s = g.n, g.s
    rng = g.rng("cells")
    k = 44
    pts = rng.random((k, 2))
    vor = voronoi(n, pts, warp=warp_field(g, "w", 0.02, fmin=3.0))
    edge_px = vor.edge * n
    cell_b = rng.uniform(0.35, 1.0, k)[vor.idx]
    crystal = sstep(0.4 * s, 1.6 * s, edge_px)
    core = 1.0 - np.clip(vor.f1 * n / (5.0 * s), 0, 1)
    fine = g.noise("fine", beta=0.8, fmin=8.0)
    b = np.clip(cell_b * (0.55 + 0.45 * core) + 0.08 * fine, 0, 1) * crystal
    alb = ramp(b, [(0, (92, 60, 30)), (0.35, (168, 118, 62)), (0.7, (226, 182, 108)), (1, (255, 240, 196))])
    alb = match_mean(alb, (172, 131, 84))
    em = np.clip(0.12 + 0.88 * b ** 1.6, 0, 1) * (0.25 + 0.75 * crystal)
    h = 0.2 + 0.6 * crystal * (0.5 + 0.5 * core) + 0.04 * fine
    return Mat(alb, h, smooth=np.clip(0.30 + 0.35 * crystal * core, 0, 1), f0=0.04, porosity=0.1,
               emission=em, bump=3.0, pom=0.35)


def shroomlight(g: Ctx) -> Mat:
    """Glowing fungal tissue: soft spongy lumps with bright pores."""
    n, s = g.n, g.s
    rng = g.rng("cells")
    pts = jitter_grid(rng, 6, 6, 0.9)
    vor = voronoi(n, pts, warp=warp_field(g, "w", 0.03, fmin=2.0))
    lump = np.sqrt(np.clip(vor.edge * n / (4.0 * s), 0, 1))
    pores = speckles(g, "pores", 1.6, 0.6, beta=0.8)
    fine = g.noise("fine", beta=1.0, fmin=6.0)
    b = np.clip(0.35 + 0.45 * lump + 0.1 * fine + 0.35 * pores, 0, 1)
    alb = ramp(b, [(0, (150, 70, 30)), (0.5, (236, 140, 66)), (1, (255, 214, 140))])
    alb = match_mean(alb, (240, 146, 70))
    em = np.clip(0.25 + 0.75 * b ** 2, 0, 1)
    return Mat(alb, lump + 0.1 * fine - 0.3 * pores, smooth=0.30, f0=0.04, sss=0.4,
               emission=em, bump=3.0, pom=0.35)


# =============================================================================
#  REGISTRY  (exact Minecraft Java 1.21.11 block texture names)
# =============================================================================
def _reg():
    R: dict[str, Callable[[Ctx], Mat]] = {}
    # natural stone
    R["stone"] = stone
    R["cobblestone"] = cobblestone
    R["mossy_cobblestone"] = mossy_cobblestone
    R["andesite"] = andesite
    R["granite"] = granite
    R["diorite"] = diorite
    R["polished_andesite"] = lambda g: polished(g, "andesite")
    R["polished_granite"] = lambda g: polished(g, "granite")
    R["polished_diorite"] = lambda g: polished(g, "diorite")
    R["smooth_stone"] = smooth_stone
    R["deepslate"] = deepslate
    R["deepslate_top"] = deepslate_top
    R["cobbled_deepslate"] = cobbled_deepslate
    R["obsidian"] = obsidian
    # masonry & refined
    R["stone_bricks"] = stone_bricks
    R["bricks"] = bricks
    R["mud_bricks"] = mud_bricks
    R["terracotta"] = terracotta
    R["white_concrete"] = white_concrete
    R["quartz_block_side"] = lambda g: quartz(g, "side")
    R["quartz_block_top"] = lambda g: quartz(g, "top")
    R["quartz_block_bottom"] = lambda g: quartz(g, "top")
    # soils & sediments
    R["dirt"] = dirt
    R["coarse_dirt"] = coarse_dirt
    R["grass_block_top"] = grass_block_top
    R["grass_block_side"] = grass_block_side
    R["grass_block_side_overlay"] = grass_block_side_overlay
    R["sand"] = sand
    R["red_sand"] = red_sand
    R["sandstone"] = sandstone
    R["sandstone_top"] = sandstone_top
    R["sandstone_bottom"] = sandstone_bottom
    R["gravel"] = gravel
    R["clay"] = clay
    R["snow"] = snow
    R["ice"] = ice
    R["packed_ice"] = packed_ice
    # wood
    for w in ("oak", "spruce", "birch", "dark_oak"):
        R[f"{w}_planks"] = (lambda ww: lambda g: planks(g, ww))(w)
    for w in ("oak", "spruce", "birch", "dark_oak"):
        R[f"{w}_log"] = (lambda ww: lambda g: bark(g, ww))(w)
        R[f"{w}_log_top"] = (lambda ww: lambda g: log_top(g, ww))(w)
    # foliage (tinted, grayscale)
    for sp in ("oak", "spruce", "birch", "jungle", "acacia", "dark_oak"):
        R[f"{sp}_leaves"] = (lambda ss: lambda g: leaves(g, ss))(sp)
    R["short_grass"] = short_grass
    R["fern"] = fern
    # glass, metals, gems
    R["glass"] = glass
    R["iron_block"] = iron_block
    R["gold_block"] = gold_block
    R["copper_block"] = copper_block
    R["diamond_block"] = diamond_block
    # ores
    for m in ("coal", "iron", "copper", "gold", "redstone", "lapis", "diamond", "emerald"):
        R[f"{m}_ore"] = (lambda mm: lambda g: ore(g, mm, "stone"))(m)
    for m in ("coal", "iron", "copper", "gold", "redstone", "lapis", "diamond", "emerald"):
        R[f"deepslate_{m}_ore"] = (lambda mm: lambda g: ore(g, mm, "deepslate"))(m)
    # light sources
    R["glowstone"] = glowstone
    R["shroomlight"] = shroomlight
    return R


MATERIALS = _reg()

# biome-tinted textures: albedo must be grayscale (the game multiplies the biome colour)
TINTED = {"grass_block_top", "grass_block_side_overlay", "short_grass", "fern",
          "oak_leaves", "spruce_leaves", "birch_leaves", "jungle_leaves", "acacia_leaves", "dark_oak_leaves"}
# preview tints (plains-like) used only for the contact sheet / pack icon
PREVIEW_TINT = {"grass_block_top": (145, 189, 89), "grass_block_side_overlay": (145, 189, 89),
                "short_grass": (145, 189, 89), "fern": (145, 189, 89),
                "oak_leaves": (119, 171, 47), "jungle_leaves": (48, 187, 11), "acacia_leaves": (174, 164, 42),
                "dark_oak_leaves": (89, 174, 48), "spruce_leaves": (97, 153, 97), "birch_leaves": (128, 167, 85)}


# =============================================================================
#  PREVIEWS
# =============================================================================
def _srgb_to_lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def lit_preview(base, nmap, smap, tint=None):
    """Tiny software shading of the encoded maps (decodes exactly what a LabPBR
    shader would): sun from the upper-left, GGX highlight, AO, emission."""
    alb = base[..., :3] / 255.0
    if tint is not None:
        alb = alb * rgb(tint)
    alb_l = _srgb_to_lin(alb)
    x = nmap[..., 0] / 255.0 * 2 - 1
    y_dx = nmap[..., 1] / 255.0 * 2 - 1
    y_up = -y_dx                                     # DirectX -> Y up
    z = np.sqrt(np.clip(1 - x * x - y_up * y_up, 0, 1))
    ao = nmap[..., 2] / 255.0
    L = np.array([-0.55, 0.55, 0.63])
    L /= np.linalg.norm(L)
    ndl = np.clip(x * L[0] + y_up * L[1] + z * L[2], 0, 1)
    smooth = smap[..., 0] / 255.0
    rough = np.maximum((1 - smooth) ** 2, 0.02)
    gch = smap[..., 1].astype(np.float64)
    metal = gch >= 230
    f0 = np.where(metal[..., None], alb_l, (np.minimum(gch, 229) / 255.0)[..., None])
    Hv = L + np.array([0, 0, 1.0])
    Hv /= np.linalg.norm(Hv)
    ndh = np.clip(x * Hv[0] + y_up * Hv[1] + z * Hv[2], 0, 1)
    a2 = rough ** 4
    D = a2 / (math.pi * (ndh ** 2 * (a2 - 1) + 1) ** 2)
    spec = f0 * (D * ndl * 0.25)[..., None]
    diff = np.where(metal[..., None], 0.0, alb_l)
    env = f0 * (0.20 + 0.45 * smooth)[..., None] * ao[..., None]
    col = diff * (0.22 * ao + 1.05 * ndl * np.sqrt(ao))[..., None] + spec * 0.8 + env
    em = smap[..., 3].astype(np.float64)
    col = col + alb_l * np.where(em < 255, em / 254.0, 0.0)[..., None] * 1.2
    col = col / (1 + col * 0.25)
    out = np.empty_like(base)
    out[..., :3] = np.round(_lin_to_srgb(col) * 255).astype(np.uint8)
    out[..., 3] = base[..., 3]
    return out


def _checker(size, cell=8):
    y, x = np.mgrid[0:size, 0:size]
    v = np.where(((x // cell) + (y // cell)) % 2 == 0, 200, 150).astype(np.uint8)
    return Image.fromarray(np.stack([v, v, v], -1), "RGB")


def _show(arr, D, tiles=1, tint=None, rgb_only=False):
    a = arr.copy()
    if tint is not None:
        a[..., :3] = np.round(a[..., :3] * rgb(tint)).astype(np.uint8)
    if tiles > 1:
        a = np.tile(a, (tiles, tiles, 1))
    img = Image.fromarray(a, "RGBA")
    img = img.resize((D, D), Image.NEAREST)
    if rgb_only:
        return img.convert("RGB")
    bg = _checker(D)
    bg.paste(img, (0, 0), img)
    return bg


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:          # very old Pillow
        return ImageFont.load_default()


def contact_sheet(results, path, D=128, per_row=3):
    """albedo | normal (_n RGB) | specular (_s RGB) | lit 2x2 tiling, per material."""
    names = list(results)
    gap, lab = 4, 18
    cell_w = 4 * D + 3 * gap
    cell_h = D + lab
    head = 46
    rows = math.ceil(len(names) / per_row)
    W = per_row * cell_w + (per_row + 1) * 14
    H = head + rows * (cell_h + 12) + 10
    sheet = Image.new("RGB", (W, H), (28, 30, 34))
    dr = ImageDraw.Draw(sheet)
    f_big, f = _font(18), _font(13)
    n = next(iter(results.values()))[0].shape[0]
    dr.text((14, 8), f"Aurora Realism PBR - LabPBR 1.3 materials ({n}x{n}).  Columns per material: "
                     "albedo | normal (_n RGB: X, Y-down, AO) | specular (_s RGB: smooth, F0, por/SSS) | lit 2x2 tile",
            fill=(230, 230, 230), font=f)
    dr.text((14, 26), "Biome-tinted textures are shown with a plains tint; transparent texels over a checkerboard.",
            fill=(160, 160, 160), font=f)
    for i, name in enumerate(names):
        base, nm, sp = results[name]
        r, c = divmod(i, per_row)
        x0 = 14 + c * (cell_w + 14)
        y0 = head + r * (cell_h + 12)
        tint = PREVIEW_TINT.get(name)
        dr.text((x0, y0), name, fill=(240, 240, 240), font=f)
        sheet.paste(_show(base, D, tint=tint), (x0, y0 + lab))
        sheet.paste(_show(nm, D, rgb_only=True), (x0 + D + gap, y0 + lab))
        sheet.paste(_show(sp, D, rgb_only=True), (x0 + 2 * (D + gap), y0 + lab))
        lit = lit_preview(base, nm, sp, tint)
        sheet.paste(_show(lit, D, tiles=2), (x0 + 3 * (D + gap), y0 + lab))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sheet.save(path, optimize=True)


def pack_icon(results, path):
    """128x128 original icon: an aurora over a lit grass block rendered from the
    freshly generated textures (supersampled isometric projection)."""
    S, SS = 128, 4
    N = S * SS
    rng = np.random.default_rng(zlib.crc32(b"pack_icon"))
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float64) / N
    sky = mix(rgb((10, 14, 34)), rgb((26, 40, 70)), yy)
    curtain_x = np.sin(2 * math.pi * (xx * 1.3 + 0.15)) * 0.08 + 0.33
    band = np.exp(-((yy - curtain_x) / 0.10) ** 2)
    rays = 0.6 + 0.4 * np.sin(2 * math.pi * xx * 9 + 2 * np.sin(2 * math.pi * xx * 2))
    aur = band * rays * sstep(0.05, 0.25, yy)
    sky = sky + aur[..., None] * rgb((60, 230, 150)) * 0.9
    sky = sky + (np.exp(-((yy - curtain_x + 0.16) / 0.08) ** 2) * rays * 0.5)[..., None] * rgb((150, 80, 220))
    stars = rng.random((N, N)) > 0.9993
    sky = np.where(stars[..., None], 1.0, sky)
    img = np.clip(sky, 0, 1)

    def tex(name, tint=None):
        b = results[name][0][..., :4].astype(np.float64) / 255.0
        c = b[..., :3] * (rgb(tint) if tint else 1.0)
        return c, b[..., 3]

    top, _ = tex("grass_block_top", PREVIEW_TINT["grass_block_top"])
    side, _ = tex("grass_block_side")
    ov, ova = tex("grass_block_side_overlay", PREVIEW_TINT["grass_block_side_overlay"])
    side = mix(side, ov, ova)
    n = top.shape[0]
    F = np.array([64.0, 120.0]) * SS                      # front-bottom vertex
    ex = np.array([46.0, -25.0]) * SS                     # right edge
    ez = np.array([-46.0, -25.0]) * SS                    # left edge
    ey = np.array([0.0, -52.0]) * SS                      # up
    P = np.stack([xx * N, yy * N], -1)

    def face(o, e1, e2, texc, shade, flip_v=False):
        M = np.array([[e1[0], e2[0]], [e1[1], e2[1]]])
        inv = np.linalg.inv(M)
        d = P - o
        a = d[..., 0] * inv[0, 0] + d[..., 1] * inv[0, 1]
        b = d[..., 0] * inv[1, 0] + d[..., 1] * inv[1, 1]
        inside = (a >= 0) & (a < 1) & (b >= 0) & (b < 1)
        u = np.clip((a * n).astype(int), 0, n - 1)
        v = np.clip(((1 - b if flip_v else b) * n).astype(int), 0, n - 1)
        return inside, texc[v, u] * shade

    m, c = face(F, ex, ey, side, 0.62, flip_v=True)                 # right face
    img = np.where(m[..., None], c, img)
    m, c = face(F + ez, -ez, ey, side, 0.82, flip_v=True)           # left face (a: left->front)
    img = np.where(m[..., None], c, img)
    m, c = face(F + ey, ex, ez, top, 1.0)                           # top face
    img = np.where(m[..., None], c, img)
    out = Image.fromarray(np.round(np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB")
    out = out.resize((S, S), Image.LANCZOS)
    out.save(path, optimize=True)


# =============================================================================
#  MAIN
# =============================================================================
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", type=int, default=64, help="texture resolution (power of two, default 64)")
    ap.add_argument("--out", default=os.path.join(ROOT, "resourcepack"), help="resource pack root")
    ap.add_argument("--only", default="", help="comma separated subset of material names")
    ap.add_argument("--preview", default=os.path.join(ROOT, "documentation", "resourcepack_preview.png"),
                    help="contact sheet output path")
    ap.add_argument("--no-preview", action="store_true", help="skip contact sheet and pack icon")
    ap.add_argument("--list", action="store_true", help="list material names and exit")
    args = ap.parse_args(argv)

    if args.list:
        print("\n".join(MATERIALS))
        return 0
    n = args.size
    if n < 16 or n & (n - 1):
        ap.error("--size must be a power of two >= 16")
    names = [x.strip() for x in args.only.split(",") if x.strip()] or list(MATERIALS)
    unknown = [x for x in names if x not in MATERIALS]
    if unknown:
        ap.error(f"unknown material(s): {', '.join(unknown)}")
    outdir = os.path.join(args.out, BLOCK_DIR)
    os.makedirs(outdir, exist_ok=True)
    results = {}
    t0 = time.time()
    for name in names:
        t1 = time.time()
        mat = MATERIALS[name](Ctx(name, n))
        base, nm, sp = encode(mat, n)
        if name in TINTED:   # guarantee exact grayscale
            gv = base[..., :3].astype(np.float64).mean(-1).round().astype(np.uint8)
            base[..., 0] = base[..., 1] = base[..., 2] = gv
        Image.fromarray(base, "RGBA").save(os.path.join(outdir, f"{name}.png"), optimize=True)
        Image.fromarray(nm, "RGBA").save(os.path.join(outdir, f"{name}_n.png"), optimize=True)
        Image.fromarray(sp, "RGBA").save(os.path.join(outdir, f"{name}_s.png"), optimize=True)
        results[name] = (base, nm, sp)
        print(f"  {name:28s} {time.time() - t1:5.2f}s")
    if not args.no_preview and not args.only:
        contact_sheet(results, args.preview)
        pack_icon(results, os.path.join(args.out, "pack.png"))
        print(f"preview -> {args.preview}")
    print(f"generated {len(results)} materials x 3 maps at {n}x{n} in {time.time() - t0:.1f}s -> {outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
