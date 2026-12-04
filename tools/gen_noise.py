#!/usr/bin/env python3
"""Generate shaderpack/shaders/textures/noise.png — the tileable noise texture used by Aurora Realism.

Channels (256x256, all periodic so the texture wraps without seams):
  R  low-frequency fBm-like noise (1/f^2.6 spectrum, gaussian roll-off)  -> cloud shapes, underwater light shafts
  G  inverted cellular (Worley F1) noise              -> reserved / cloud erosion variety
  B  mid/high-frequency noise (band-passed 1/f^1.6)   -> water ripples, cloud detail
  A  white noise                                       -> dithering
Deterministic (fixed seed). Usage: python3 tools/gen_noise.py [output.png]
"""
import sys
import numpy as np
from PIL import Image

N = 256
rng = np.random.default_rng(1729)


def spectral_noise(beta, lo_cut=0.0, hi_cut=None):
    white = rng.standard_normal((N, N))
    F = np.fft.fft2(white)
    fx = np.fft.fftfreq(N)[:, None]
    fy = np.fft.fftfreq(N)[None, :]
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1.0
    amp = 1.0 / f ** (beta / 2.0)
    amp[f < lo_cut] = 0.0
    if hi_cut is not None:
        amp *= np.exp(-(f / hi_cut) ** 2)
    amp[0, 0] = 0.0
    out = np.real(np.fft.ifft2(F * amp))
    lo, hi = np.percentile(out, [0.5, 99.5])
    return np.clip((out - lo) / (hi - lo), 0.0, 1.0)


def worley(cells):
    pts = rng.random((cells, cells, 2))
    ys, xs = np.mgrid[0:N, 0:N] / N * cells
    best = np.full((N, N), 1e9)
    for cy in range(cells):
        for cx in range(cells):
            for oy in (-cells, 0, cells):
                for ox in (-cells, 0, cells):
                    px = cx + pts[cy, cx, 0] + ox
                    py = cy + pts[cy, cx, 1] + oy
                    d = (xs - px) ** 2 + (ys - py) ** 2
                    best = np.minimum(best, d)
    d = np.sqrt(best)
    d = d / d.max()
    return 1.0 - d


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "shaderpack/shaders/textures/noise.png"
    r = spectral_noise(2.6, lo_cut=1.5 / N, hi_cut=0.1)
    g = worley(8)
    b = spectral_noise(1.6, lo_cut=6.0 / N, hi_cut=0.25)
    a = rng.random((N, N))
    img = np.stack([r, g, b, a], axis=-1)
    Image.fromarray((img * 255.0 + 0.5).astype(np.uint8), "RGBA").save(out)
    # seam check: wrap-around differences must be comparable to interior differences
    for i, ch in enumerate("RGBA"[:3]):
        c = img[..., i]
        interior = np.abs(np.diff(c, axis=1)).mean()
        seam = np.abs(c[:, 0] - c[:, -1]).mean()
        print(f"{ch}: interior grad {interior:.4f}  seam grad {seam:.4f}")
    print("wrote", out)


if __name__ == "__main__":
    main()
