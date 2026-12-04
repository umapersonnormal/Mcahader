#!/usr/bin/env python3
"""Draws the generated Vibrant Visuals keyframe tracks as colour strips (documentation/bedrock_keyframes.png)."""
import json, os, sys
import numpy as np
from PIL import Image, ImageDraw
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VV = os.path.join(ROOT, "bedrock", "vv_pack")

def track(d):
    ks = sorted((float(k), v) for k, v in d.items())
    return [k for k, _ in ks], [v for _, v in ks]

def sample(d, t):
    ks, vs = track(d)
    vs = np.array(vs, float)
    return np.array([np.interp(t, ks, vs[:, c]) for c in range(vs.shape[1])]) if vs.ndim == 2 else np.interp(t, ks, vs)

L = json.load(open(os.path.join(VV, "lighting", "global.json")))["minecraft:lighting_settings"]["directional_lights"]["orbital"]
A = json.load(open(os.path.join(VV, "atmospherics", "atmospherics.json")))["minecraft:atmosphere_settings"]
W, H = 960, 40
rows = [("sun colour x illuminance", lambda t: sample(L["sun"]["color"], t) * min(1, (sample(L["sun"]["illuminance"], t) / 95) ** 0.35)),
        ("moon colour x illuminance", lambda t: sample(L["moon"]["color"], t) * min(1, (sample(L["moon"]["illuminance"], t) / 0.25) ** 0.5)),
        ("sky zenith colour", lambda t: sample(A["sky_zenith_color"], t)),
        ("sky horizon colour", lambda t: sample(A["sky_horizon_color"], t))]
img = Image.new("RGB", (W, (H + 18) * len(rows) + 20), (24, 24, 28)); d = ImageDraw.Draw(img)
for r, (name, f) in enumerate(rows):
    y0 = r * (H + 18) + 16
    d.text((4, y0 - 14), name, fill=(230, 230, 230))
    for x in range(W):
        c = np.clip(f(x / (W - 1)), 0, 255).astype(int)
        d.line([(x, y0), (x, y0 + H)], fill=tuple(c))
for t, lab in ((0, "noon"), (0.25, "sunset"), (0.5, "midnight"), (0.75, "sunrise"), (1.0, "noon")):
    x = int(t * (W - 1)); d.text((min(x, W - 40), img.height - 14), lab, fill=(200, 200, 200))
out = os.path.join(ROOT, "documentation", "bedrock_keyframes.png"); img.save(out); print(out)
