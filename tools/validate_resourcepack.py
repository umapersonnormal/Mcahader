#!/usr/bin/env python3
"""
Validate the Aurora Realism LabPBR 1.3 resource pack.

  python3 tools/validate_resourcepack.py [--pack resourcepack] [--quiet]

Checks
  * pack.mcmeta is valid JSON with description + pack_format / min_format / max_format
  * texture.properties (assets/minecraft/optifine/ and pack root) declares format=lab-pbr/1.3
  * pack.png exists and is square
  * every base texture in textures/block has a _n and _s map of identical size;
    sizes are square powers of two; all maps are RGBA
  * _n: decoded normal XY satisfies x^2 + y^2 <= 1 (z reconstructable), AO channel
    sane, height (alpha) >= 1, and the stored normals agree with the stored height
    map under the DirectX (Y-down) convention (gradient/normal correlation)
  * _s: G is 0..229 (dielectric F0) or 230..237 (hardcoded metals) or 255 (albedo
    metal); A = 255 for non-emissive materials (warning otherwise); B anything
  * base: biome-tinted textures are grayscale; cutout textures only use alpha 0/255;
    opaque textures are fully opaque; no empty (fully transparent) textures
  * tileability: the wrap-around seam must not be rougher than the interior
  * a unit test of the generator's normal encoding on a synthetic hill
Exits with status 1 if any check FAILS (warnings do not fail).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_DIR = os.path.join("assets", "minecraft", "textures", "block")

TINTED = {"grass_block_top", "grass_block_side_overlay", "short_grass", "fern", "vine",
          "oak_leaves", "spruce_leaves", "birch_leaves", "jungle_leaves", "acacia_leaves",
          "dark_oak_leaves", "mangrove_leaves"}
CUTOUT = {"glass", "grass_block_side_overlay", "short_grass", "fern", "vine",
          "oak_leaves", "spruce_leaves", "birch_leaves", "jungle_leaves", "acacia_leaves",
          "dark_oak_leaves", "mangrove_leaves"}
TRANSLUCENT = {"ice"}                       # vanilla ice is a translucent block
EMISSIVE = {"glowstone", "shroomlight", "redstone_ore", "deepslate_redstone_ore", "sea_lantern",
            "magma_block"}
# textures that are deliberately not seamless (sprites, per-block designs, framed slabs)
NON_TILING = {"glass", "grass_block_side", "grass_block_side_overlay", "short_grass", "fern",
              "oak_log_top", "spruce_log_top", "birch_log_top", "dark_oak_log_top",
              "polished_andesite", "polished_granite", "polished_diorite", "smooth_stone",
              "quartz_block_side", "quartz_block_top", "quartz_block_bottom",
              "iron_block", "gold_block", "copper_block"}
METAL_IDS = {230: "iron", 231: "gold", 232: "aluminum", 233: "chrome", 234: "copper",
             235: "lead", 236: "platinum", 237: "silver", 255: "albedo-metal"}


class Report:
    def __init__(self):
        self.fails, self.warns = [], []

    def fail(self, msg):
        self.fails.append(msg)

    def warn(self, msg):
        self.warns.append(msg)


def load_rgba(path):
    im = Image.open(path)
    mode = im.mode
    return np.asarray(im.convert("RGBA")), mode


# -----------------------------------------------------------------------------
#  unit test: DirectX normal convention of the generator
# -----------------------------------------------------------------------------
def unit_test_normal_convention(rep: Report):
    """Synthesise a hill and check the encoding.

    A hill is a bright bump in the height map.  On its UPPER slope (smaller row
    index than the peak) the surface faces up the image (+Y in OpenGL terms).
    LabPBR uses DirectX normals (+Y points DOWN the image), so the encoded green
    there must be < 128; on the lower slope > 128.  On the left slope the surface
    faces left (-X), so red < 128; on the right slope red > 128.
    """
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import gen_textures as gt
    except Exception as e:                       # pragma: no cover
        rep.fail(f"unit test: cannot import tools/gen_textures.py ({e})")
        return False
    n = 32
    y, x = np.mgrid[0:n, 0:n].astype(np.float64)
    c = n // 2
    hill = 6.0 * np.exp(-((x - c) ** 2 + (y - c) ** 2) / (2 * 4.0 ** 2))
    nx, ny, nz = gt.height_to_normal(hill)
    R, G = gt.encode_unit(nx), gt.encode_unit(ny)
    ok = True
    checks = [
        ("green on upper slope < 128 (DirectX Y-down)", G[c - 4, c] < 128),
        ("green on lower slope > 128", G[c + 4, c] > 128),
        ("red on left slope < 128", R[c, c - 4] < 128),
        ("red on right slope > 128", R[c, c + 4] > 128),
        ("flat peak encodes ~(128,128)", abs(int(R[c, c]) - 128) <= 1 and abs(int(G[c, c]) - 128) <= 1),
        ("normals have z > 0 and unit length", bool(np.all(nz > 0)) and
         bool(np.allclose(nx ** 2 + ny ** 2 + nz ** 2, 1.0, atol=1e-9))),
    ]
    # full encode path: alpha must be highest on the peak
    mat = gt.Mat(albedo=np.full((n, n, 3), 0.5), height=hill, bump=1.0)
    _, nm, sp = gt.encode(mat, n)
    checks.append(("encode(): height alpha peaks at hill top (255)", nm[c, c, 3] == 255 and nm[0, 0, 3] < 255))
    checks.append(("encode(): green on upper slope < 128", nm[c - 4, c, 1] < 128))
    checks.append(("encode(): non-emissive -> specular alpha 255", bool(np.all(sp[..., 3] == 255))))
    for name, res in checks:
        if not res:
            rep.fail(f"unit test failed: {name}")
            ok = False
    return ok


# -----------------------------------------------------------------------------
#  pack-level files
# -----------------------------------------------------------------------------
def check_pack_files(pack, rep: Report):
    p = os.path.join(pack, "pack.mcmeta")
    try:
        with open(p, encoding="utf-8") as f:
            meta = json.load(f)
        pk = meta["pack"]
        if not isinstance(pk.get("description"), (str, dict, list)):
            rep.fail("pack.mcmeta: pack.description missing")

        def fmt(v):
            if isinstance(v, int):
                return (v, 0)
            if isinstance(v, list) and 1 <= len(v) <= 2 and all(isinstance(i, int) for i in v):
                return tuple(v) + ((0,) if len(v) == 1 else ())
            raise ValueError(v)
        mn, mx = fmt(pk["min_format"]), fmt(pk["max_format"])
        if mn > mx:
            rep.fail("pack.mcmeta: min_format > max_format")
        if "pack_format" in pk and not isinstance(pk["pack_format"], int):
            rep.fail("pack.mcmeta: pack_format must be an integer")
        print(f"pack.mcmeta      : OK  min_format={list(mn)} max_format={list(mx)} "
              f"pack_format={pk.get('pack_format')}")
    except Exception as e:
        rep.fail(f"pack.mcmeta invalid: {e!r}")

    for rel in (os.path.join("assets", "minecraft", "optifine", "texture.properties"), "texture.properties"):
        tp = os.path.join(pack, rel)
        if not os.path.isfile(tp):
            rep.fail(f"{rel} missing")
            continue
        lines = [l.strip() for l in open(tp, encoding="utf-8")]
        body = [l for l in lines if l and not l.startswith("#")]
        if body != ["format=lab-pbr/1.3"]:
            rep.fail(f"{rel}: expected exactly 'format=lab-pbr/1.3', got {body}")
        else:
            print(f"{rel:17s}: OK  format=lab-pbr/1.3")

    icon = os.path.join(pack, "pack.png")
    if not os.path.isfile(icon):
        rep.fail("pack.png missing")
    else:
        w, h = Image.open(icon).size
        if w != h:
            rep.fail(f"pack.png not square ({w}x{h})")
        else:
            print(f"pack.png         : OK  {w}x{h}")


# -----------------------------------------------------------------------------
#  per-texture checks
# -----------------------------------------------------------------------------
def seam_ratio(chan):
    """Seam roughness / interior roughness for columns and rows (wrap-around)."""
    out = []
    for arr in (chan, np.swapaxes(chan, 0, 1)):
        a = arr.astype(np.float64)
        inner = np.abs(np.diff(a, axis=1)).mean(axis=(0,) + tuple(range(2, a.ndim)))
        seam = np.abs(a[:, 0] - a[:, -1]).mean()
        med = max(float(np.median(inner)), 0.5)
        # a real seam is rougher than (almost) every interior column; strongly
        # directional patterns legitimately have a few rough interior columns
        p98 = float(np.percentile(inner, 98))
        out.append((seam / med, seam <= max(2.0 * med, p98) + 1.0))
    return out


def check_texture(name, d, rep: Report):
    row = dict(name=name, status="OK")
    paths = {k: os.path.join(d, f"{name}{k}.png") for k in ("", "_n", "_s")}
    for k, p in paths.items():
        if not os.path.isfile(p):
            rep.fail(f"{name}: missing {os.path.basename(p)}")
            row["status"] = "FAIL"
            return row
    base, mb = load_rgba(paths[""])
    nm, mn = load_rgba(paths["_n"])
    sp, ms = load_rgba(paths["_s"])
    fails_before = len(rep.fails)
    warns_before = len(rep.warns)
    h, w = base.shape[:2]
    row["size"] = f"{w}x{h}"
    if w != h or w & (w - 1):
        rep.fail(f"{name}: size {w}x{h} is not a square power of two")
    if nm.shape != base.shape or sp.shape != base.shape:
        rep.fail(f"{name}: _n/_s size mismatch {nm.shape[:2]} / {sp.shape[:2]} vs {base.shape[:2]}")
        row["status"] = "FAIL"
        return row
    for k, m in (("_n", mn), ("_s", ms)):
        if m != "RGBA":
            rep.fail(f"{name}{k}: image mode {m}, LabPBR maps must be RGBA")

    a = base[..., 3]
    vis = a > 0
    # ---- base colour
    if vis.mean() < 0.05:
        rep.fail(f"{name}: (almost) fully transparent base texture")
    if name in CUTOUT:
        if not np.all((a == 0) | (a == 255)):
            rep.fail(f"{name}: cutout texture uses partial alpha")
    elif name in TRANSLUCENT:
        pass
    elif not np.all(a == 255):
        rep.fail(f"{name}: opaque texture has alpha < 255")
    rgb = base[..., :3].astype(np.int32)
    if name in TINTED:
        dev = np.max(np.abs(rgb[vis] - rgb[vis][:, [1]]))
        if dev > 1:
            rep.fail(f"{name}: biome-tinted texture is not grayscale (max channel deviation {dev})")
    mean_rgb = rgb[vis].mean(axis=0)
    row["rgb"] = "{:3.0f},{:3.0f},{:3.0f}".format(*mean_rgb)

    # ---- normal map
    x = nm[..., 0] / 255.0 * 2 - 1
    y = nm[..., 1] / 255.0 * 2 - 1
    r2 = x * x + y * y
    bad = (r2 > 1.0 + 0.02) & vis
    if bad.mean() > 0.005:
        rep.fail(f"{name}_n: {bad.mean() * 100:.1f}% texels with x^2+y^2 > 1 (z not reconstructable)")
    ao = nm[..., 2][vis].astype(np.float64)
    if ao.mean() < 110:
        rep.fail(f"{name}_n: AO channel too dark (mean {ao.mean():.0f}); 255 = no occlusion")
    elif ao.mean() < 170:
        rep.warn(f"{name}_n: strong AO (mean {ao.mean():.0f})")
    hgt = nm[..., 3].astype(np.float64)
    if nm[..., 3][vis].min() < 1:
        rep.fail(f"{name}_n: height alpha contains 0")
    if hgt[vis].max() < 200:
        rep.warn(f"{name}_n: height never reaches the top (max {hgt[vis].max():.0f})")
    # DirectX consistency: stored green must correlate with -dh/drow, red with -dh/dcol
    corr = None
    if hgt[vis].std() > 2.0:
        dr = (np.roll(hgt, -1, 0) - np.roll(hgt, 1, 0)) * 0.5
        dc = (np.roll(hgt, -1, 1) - np.roll(hgt, 1, 1)) * 0.5
        m = vis & np.roll(vis, 1, 0) & np.roll(vis, -1, 0) & np.roll(vis, 1, 1) & np.roll(vis, -1, 1)
        if m.sum() > 50:
            cy = np.corrcoef((nm[..., 1][m] - 127.5), -dr[m])[0, 1]
            cx = np.corrcoef((nm[..., 0][m] - 127.5), -dc[m])[0, 1]
            corr = (cx, cy)
            if cy < 0 or cx < 0:
                rep.fail(f"{name}_n: normals disagree with height map (corr x={cx:.2f}, y={cy:.2f}); "
                         "wrong Y convention? LabPBR needs DirectX (Y-down)")
            elif min(cx, cy) < 0.2:
                rep.warn(f"{name}_n: weak normal/height correlation (x={cx:.2f}, y={cy:.2f})")
    row["dx"] = "-" if corr is None else f"{min(corr):.2f}"

    # ---- specular map
    g = sp[..., 1][vis].astype(np.int32)
    illegal = (g > 237) & (g != 255)
    if illegal.any():
        rep.fail(f"{name}_s: G uses undefined values {sorted(set(g[illegal].tolist()))[:6]} (238-254)")
    metals = sorted({int(v) for v in np.unique(g) if v >= 230})
    die = g[g < 230]
    row["f0"] = (f"{die.mean():.0f}" if die.size else "-") + ("" if not metals else
                                                             " +" + "/".join(METAL_IDS.get(m, f"?{m}") for m in metals))
    if die.size and (die.max() > 120):
        rep.warn(f"{name}_s: unusually high dielectric F0 (G max {die.max()})")
    row["smooth"] = f"{sp[..., 0][vis].mean() / 255:.2f}"
    b = sp[..., 2][vis].astype(np.int32)
    por = b[b <= 64]
    sss = b[b >= 65]
    row["por"] = f"{(por.mean() / 64):.2f}" if por.size else "-"
    row["sss"] = f"{((sss.mean() - 65) / 190):.2f}" if sss.size else "-"
    em = sp[..., 3][vis]
    em_frac = float((em < 255).mean())
    row["emis"] = f"{em_frac * 100:.0f}%"
    if name not in EMISSIVE and em_frac > 0.0:
        rep.warn(f"{name}_s: non-emissive material has A != 255 on {em_frac * 100:.1f}% of texels")
    if name in EMISSIVE and em_frac == 0.0:
        rep.warn(f"{name}_s: emissive material without emission")

    # ---- tileability
    if name not in NON_TILING:
        chan = np.concatenate([base[..., :3], nm[..., 3:4]], axis=-1)
        (rc, okc), (rr, okr) = seam_ratio(chan)
        row["seam"] = f"{rc:.1f}/{rr:.1f}"
        if not (okc and okr):
            rep.fail(f"{name}: visible tiling seam (seam/interior roughness x={rc:.1f}, y={rr:.1f})")
    else:
        row["seam"] = "n/a"

    if len(rep.fails) > fails_before:
        row["status"] = "FAIL"
    elif len(rep.warns) > warns_before:
        row["status"] = "warn"
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate the LabPBR 1.3 resource pack")
    ap.add_argument("--pack", default=os.path.join(ROOT, "resourcepack"))
    ap.add_argument("--quiet", action="store_true", help="do not print the per-texture table")
    args = ap.parse_args(argv)
    rep = Report()

    print("== unit test: normal-map convention ==")
    if unit_test_normal_convention(rep):
        print("DirectX (Y-down) hill test: OK  (upper slope G<128, lower slope G>128, left R<128, right R>128)")

    print("\n== pack files ==")
    check_pack_files(args.pack, rep)

    d = os.path.join(args.pack, BLOCK_DIR)
    if not os.path.isdir(d):
        rep.fail(f"texture folder missing: {d}")
        names = []
    else:
        files = sorted(os.listdir(d))
        for f in files:
            if not f.endswith(".png"):
                rep.warn(f"unexpected file in textures/block: {f}")
        pngs = {f[:-4] for f in files if f.endswith(".png")}
        names = sorted(p for p in pngs if not (p.endswith("_n") or p.endswith("_s")) or
                       (p[:-2] not in pngs))
        orphans = [p for p in pngs if (p.endswith("_n") or p.endswith("_s")) and p[:-2] not in pngs]
        for o in orphans:
            rep.fail(f"orphan map without base texture: {o}.png")
            names.remove(o)
    if not names:
        rep.fail("no textures found")

    rows = [check_texture(nm, d, rep) for nm in names]
    if rows and not args.quiet:
        print(f"\n== {len(rows)} materials ==")
        cols = [("name", 26), ("size", 6), ("rgb", 12), ("smooth", 6), ("f0", 14), ("por", 5), ("sss", 5),
                ("emis", 5), ("seam", 8), ("dx", 5), ("status", 6)]
        print("  ".join(f"{c:<{w}}" for c, w in cols))
        print("  ".join("-" * w for _, w in cols))
        for r in rows:
            print("  ".join(f"{str(r.get(c, '')):<{w}}" for c, w in cols))
        print("\nColumns: smooth = mean perceptual smoothness; f0 = mean dielectric G (F0*255) + metal ids;"
              "\n         por/sss = mean porosity / SSS where used; emis = emissive texels;"
              "\n         seam = wrap-seam/interior roughness (x/y); dx = normal/height correlation (DirectX)")

    print(f"\n== summary: {len(rows)} materials, {len(rep.fails)} failure(s), {len(rep.warns)} warning(s) ==")
    for w in rep.warns:
        print("  WARN ", w)
    for f in rep.fails:
        print("  FAIL ", f)
    print("RESULT:", "FAILED" if rep.fails else "PASSED")
    return 1 if rep.fails else 0


if __name__ == "__main__":
    sys.exit(main())
