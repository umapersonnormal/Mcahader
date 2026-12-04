#!/usr/bin/env python3
"""
Aurora Realism - Bedrock Edition build.

  1. tools/bedrock/convert_pbr.py     LabPBR textures -> Bedrock texture sets       (bedrock/pbr_pack)
  2. tools/bedrock/build_vv_pack.py   shader parameters -> Vibrant Visuals configs  (bedrock/vv_pack, needs a GL
                                      context: run this script under xvfb-run)
  3. manifests, pack icons, READMEs
  4. tools/bedrock/validate_bedrock.py
  5. dist/AuroraRealism_Bedrock_Shader.mcpack, dist/AuroraRealism_Bedrock_PBR.mcpack,
     dist/AuroraRealism_Bedrock.mcaddon (both packs)

Usage:  xvfb-run -a python3 tools/bedrock/build_bedrock.py [--skip-generate]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
import zipfile

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BED = os.path.join(ROOT, "bedrock")
DIST = os.path.join(ROOT, "dist")
VERSION = [1, 0, 1]          # 1.0.1: water, brightness/saturation and light-shaft fixes after the first in-game test
MIN_ENGINE = [1, 26, 0]          # schema 1.26.0 features are used (keyframed sky/ambient, biome water colour)
FIXED_DATE = (2026, 1, 1, 0, 0, 0)
NAMESPACE_UUID = uuid.UUID("6f1c3c39-6a55-4f0e-9a43-5f0d3b8a7c21")   # project-specific namespace

PACKS = {
    "vv_pack": {
        "zip": "AuroraRealism_Bedrock_Shader.mcpack",
        "folder": "AuroraRealism_Shader",
        "name": "Aurora Realism - Vibrant Visuals",
        "description": "Aurora Realism lighting, sky, water and fog for Vibrant Visuals",
        "module": "Vibrant Visuals configuration generated from the Aurora Realism shaderpack",
    },
    "pbr_pack": {
        "zip": "AuroraRealism_Bedrock_PBR.mcpack",
        "folder": "AuroraRealism_PBR",
        "name": "Aurora Realism - PBR Textures",
        "description": "Original PBR texture sets (MERS + normal) for Vibrant Visuals",
        "module": "Texture sets converted from the Aurora Realism LabPBR pack",
    },
}
ADDON = "AuroraRealism_Bedrock.mcaddon"


def puuid(name):
    """Stable UUIDs: rebuilding gives the same pack identity, so Minecraft treats new builds as updates."""
    return str(uuid.uuid5(NAMESPACE_UUID, name))


def manifest(key, p):
    return {
        "format_version": 2,
        "header": {
            "name": p["name"],
            "description": p["description"],
            "uuid": puuid(key + ":header"),
            "version": VERSION,
            "min_engine_version": MIN_ENGINE,
        },
        "modules": [{
            "description": p["module"],
            "type": "resources",
            "uuid": puuid(key + ":resources"),
            "version": VERSION,
        }],
        "capabilities": ["pbr"],
        "metadata": {
            "authors": ["Aurora Realism contributors"],
            "license": "MIT (JSON/code), CC BY 4.0 (textures)",
        },
    }


def icon_vv(path):
    src = Image.open(os.path.join(ROOT, "tests", "renders", "sunset_water.png")).convert("RGB")
    w, h = src.size
    s = min(w, h)
    src.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize((256, 256), Image.LANCZOS).save(path)


def icon_pbr(path):
    Image.open(os.path.join(ROOT, "resourcepack", "pack.png")).convert("RGBA").resize((256, 256), Image.NEAREST).save(path)


README = {
    "vv_pack": """Aurora Realism - Vibrant Visuals (Minecraft Bedrock Edition)
Generated from the Aurora Realism Java shaderpack by tools/bedrock/build_vv_pack.py.
Requires Vibrant Visuals: Settings > Video > Graphics Mode > Vibrant Visuals.
Sun/moon colour and brightness and the sky colours come from running Aurora's own atmosphere shader for a
full day. Water, fog, white balance and block-light colour are converted from the shader's default options.
Bedrock cannot load GLSL shaders, so this is not the Java shader itself: see documentation/BEDROCK.md.
Licence: MIT. No Mojang files are included.
""",
    "pbr_pack": """Aurora Realism - PBR Textures (Minecraft Bedrock Edition)
84 texture sets (colour + MERS + normal) converted from the original Aurora Realism LabPBR pack.
Works in Vibrant Visuals; in Classic mode only the colour textures are used.
Licence: CC BY 4.0. All textures are original procedural work; no Mojang textures are included.
""",
}


def zip_dir(zf, src, prefix):
    n = 0
    for dp, dns, fns in os.walk(src):
        dns.sort()
        for fn in sorted(fns):
            full = os.path.join(dp, fn)
            info = zipfile.ZipInfo(prefix + os.path.relpath(full, src).replace(os.sep, "/"), FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, open(full, "rb").read())
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-generate", action="store_true", help="reuse bedrock/*_pack contents")
    a = ap.parse_args()
    py = sys.executable
    if not a.skip_generate:
        subprocess.run([py, os.path.join(ROOT, "tools", "bedrock", "convert_pbr.py"),
                        "--check-names", os.path.join(ROOT, "tests", "bedrock", "vanilla_block_texture_names.txt")],
                       check=True)
        subprocess.run([py, os.path.join(ROOT, "tools", "bedrock", "build_vv_pack.py")], check=True)

    for key, p in PACKS.items():
        d = os.path.join(BED, key)
        with open(os.path.join(d, "manifest.json"), "w") as f:
            json.dump(manifest(key, p), f, indent=2)
            f.write("\n")
        (icon_vv if key == "vv_pack" else icon_pbr)(os.path.join(d, "pack_icon.png"))
        with open(os.path.join(d, "README.txt"), "w") as f:
            f.write(README[key])
        with open(os.path.join(d, "LICENSE.txt"), "w") as f:
            f.write(open(os.path.join(ROOT, "LICENSE")).read())

    r = subprocess.run([py, os.path.join(ROOT, "tools", "bedrock", "validate_bedrock.py")])
    if r.returncode != 0:
        sys.exit("validation failed: no packages written")

    os.makedirs(DIST, exist_ok=True)
    for key, p in PACKS.items():
        out = os.path.join(DIST, p["zip"])
        with zipfile.ZipFile(out, "w") as zf:
            n = zip_dir(zf, os.path.join(BED, key), "")
        print(f"{p['zip']:40s} {n:4d} files  {os.path.getsize(out) / 1024:8.1f} KiB")
    out = os.path.join(DIST, ADDON)
    with zipfile.ZipFile(out, "w") as zf:
        n = sum(zip_dir(zf, os.path.join(BED, k), p["folder"] + "/") for k, p in PACKS.items())
    print(f"{ADDON:40s} {n:4d} files  {os.path.getsize(out) / 1024:8.1f} KiB")

    # structure check of what was written
    for name in [p["zip"] for p in PACKS.values()]:
        with zipfile.ZipFile(os.path.join(DIST, name)) as zf:
            assert "manifest.json" in zf.namelist() and "pack_icon.png" in zf.namelist(), name
            assert zf.testzip() is None, name
    with zipfile.ZipFile(out) as zf:
        roots = {n.split("/")[0] for n in zf.namelist()}
        assert roots == {p["folder"] for p in PACKS.values()}, roots
        for p in PACKS.values():
            assert p["folder"] + "/manifest.json" in zf.namelist()
        assert zf.testzip() is None
    print("package structure: OK")


if __name__ == "__main__":
    main()
