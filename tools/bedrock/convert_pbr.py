#!/usr/bin/env python3
"""
Aurora Realism - LabPBR 1.3 (Java) -> Bedrock Vibrant Visuals texture-set converter.

Reads the ORIGINAL procedural textures of resourcepack/ (made by tools/gen_textures.py) and writes a Bedrock
resource pack in bedrock/pbr_pack/:

  textures/blocks/<bedrock_name>.png                colour (sRGB, alpha kept for cut-out / translucent blocks)
  textures/blocks/<bedrock_name>_mers.png           RGBA: R metalness, G emissive, B roughness, A subsurface
  textures/blocks/<bedrock_name>_normal.png         RGB normal map, DirectX convention (green = Y down)
  textures/blocks/<bedrock_name>.texture_set.json   format_version 1.21.30, colour + MERS + normal

Channel conversion (LabPBR 1.3 -> Bedrock MERS):
  metalness  = 255 if specular.G >= 230 (hard-coded metal or albedo metal) else 0
               Bedrock has no F0 input, so dielectric F0 values (0-229) cannot be carried over.
  emissive   = specular.A * 255/254 for A in 0..254, 0 for A = 255 ("no emission")
  roughness  = 255 * (1 - perceptual smoothness)   (both are perceptual quantities)
  subsurface = (specular.B - 65) * 255/190 for B >= 65 (LabPBR SSS range), else 0; forced to 0 on metals
  normal     = LabPBR stores X,Y in R,G and AO in B; Bedrock wants X,Y,Z in R,G,B, so Z is rebuilt as
               sqrt(1 - x^2 - y^2). Both formats use the DirectX (Y-down) green channel, so R,G are kept.
               The material AO is multiplied into the colour texture at reduced strength, because Bedrock
               has no AO input.

Bedrock names were checked against the file list of Mojang's public bedrock-samples resource pack; the
--check-names option re-checks them against a local list (one texture path per line, e.g. "deepslate/deepslate").
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
JAVA_TEX = os.path.join(ROOT, "resourcepack", "assets", "minecraft", "textures", "block")

# Java texture name -> list of Bedrock texture paths (relative to textures/blocks, no extension).
# "_opaque" leaves are used by Bedrock's Fast graphics: they get an opaque copy of the leaves.
NAME_MAP: dict[str, list[str]] = {
    "acacia_leaves": ["leaves_acacia", "leaves_acacia_opaque"],
    "andesite": ["stone_andesite"],
    "birch_leaves": ["leaves_birch", "leaves_birch_opaque"],
    "birch_log": ["log_birch"],
    "birch_log_top": ["log_birch_top"],
    "birch_planks": ["planks_birch"],
    "bricks": ["brick"],
    "clay": ["clay"],
    "coal_ore": ["coal_ore"],
    "coarse_dirt": ["coarse_dirt"],
    "cobbled_deepslate": ["deepslate/cobbled_deepslate"],
    "cobblestone": ["cobblestone"],
    "copper_block": ["copper_block"],
    "copper_ore": ["copper_ore"],
    "dark_oak_leaves": ["leaves_big_oak", "leaves_big_oak_opaque"],
    "dark_oak_log": ["log_big_oak"],
    "dark_oak_log_top": ["log_big_oak_top"],
    "dark_oak_planks": ["planks_big_oak"],
    "deepslate": ["deepslate/deepslate"],
    "deepslate_coal_ore": ["deepslate/deepslate_coal_ore"],
    "deepslate_copper_ore": ["deepslate/deepslate_copper_ore"],
    "deepslate_diamond_ore": ["deepslate/deepslate_diamond_ore"],
    "deepslate_emerald_ore": ["deepslate/deepslate_emerald_ore"],
    "deepslate_gold_ore": ["deepslate/deepslate_gold_ore"],
    "deepslate_iron_ore": ["deepslate/deepslate_iron_ore"],
    "deepslate_lapis_ore": ["deepslate/deepslate_lapis_ore"],
    "deepslate_redstone_ore": ["deepslate/deepslate_redstone_ore"],
    "deepslate_top": ["deepslate/deepslate_top"],
    "diamond_block": ["diamond_block"],
    "diamond_ore": ["diamond_ore"],
    "diorite": ["stone_diorite"],
    "dirt": ["dirt"],
    "emerald_ore": ["emerald_ore"],
    "fern": ["fern"],
    "glass": ["glass"],
    "glowstone": ["glowstone"],
    "gold_block": ["gold_block"],
    "gold_ore": ["gold_ore"],
    "granite": ["stone_granite"],
    "grass_block_top": ["grass_top"],
    "gravel": ["gravel"],
    "ice": ["ice"],
    "iron_block": ["iron_block"],
    "iron_ore": ["iron_ore"],
    "jungle_leaves": ["leaves_jungle", "leaves_jungle_opaque"],
    "lapis_ore": ["lapis_ore"],
    "mossy_cobblestone": ["cobblestone_mossy"],
    "mud_bricks": ["mud_bricks"],
    "oak_leaves": ["leaves_oak", "leaves_oak_opaque"],
    "oak_log": ["log_oak"],
    "oak_log_top": ["log_oak_top"],
    "oak_planks": ["planks_oak"],
    "obsidian": ["obsidian"],
    "packed_ice": ["ice_packed"],
    "polished_andesite": ["stone_andesite_smooth"],
    "polished_diorite": ["stone_diorite_smooth"],
    "polished_granite": ["stone_granite_smooth"],
    "quartz_block_bottom": ["quartz_block_bottom"],
    "quartz_block_side": ["quartz_block_side"],
    "quartz_block_top": ["quartz_block_top"],
    "red_sand": ["red_sand"],
    "redstone_ore": ["redstone_ore"],
    "sand": ["sand"],
    "sandstone": ["sandstone_normal"],
    "sandstone_bottom": ["sandstone_bottom"],
    "sandstone_top": ["sandstone_top"],
    "short_grass": ["tallgrass"],
    "shroomlight": ["shroomlight"],
    "smooth_stone": ["stone_slab_top"],
    "snow": ["snow"],
    "spruce_leaves": ["leaves_spruce", "leaves_spruce_opaque"],
    "spruce_log": ["log_spruce"],
    "spruce_log_top": ["log_spruce_top"],
    "spruce_planks": ["planks_spruce"],
    "stone": ["stone"],
    "stone_bricks": ["stonebrick"],
    "terracotta": ["hardened_clay"],
    "white_concrete": ["concrete_white"],
}
# Not converted, on purpose:
#   grass_block_side, grass_block_side_overlay - Bedrock builds the grass side from a differently
#   masked texture (grass_side + tint), which this pack's two-layer Java side cannot reproduce faithfully.
SKIPPED = {
    "grass_block_side": "Bedrock grass side uses a different tint-mask layout",
    "grass_block_side_overlay": "Java-only overlay layer",
}

AO_STRENGTH = 0.5          # fraction of the LabPBR material AO baked into the colour texture


def load(name, suffix=""):
    return np.asarray(Image.open(os.path.join(JAVA_TEX, name + suffix + ".png")).convert("RGBA"), dtype=np.float32)


def convert(name: str):
    col = load(name)
    nrm = load(name, "_n")
    spe = load(name, "_s")

    # ---- MERS
    metal = spe[..., 1] >= 230.0
    em = np.where(spe[..., 3] >= 255.0, 0.0, spe[..., 3] * 255.0 / 254.0)
    rough = 255.0 * (1.0 - spe[..., 0] / 255.0)
    sss = np.where(spe[..., 2] >= 65.0, (spe[..., 2] - 65.0) * 255.0 / 190.0, 0.0)
    sss = np.where(metal, 0.0, sss)
    mers = np.stack([np.where(metal, 255.0, 0.0), em, rough, sss], -1)

    # ---- normal: rebuild Z, keep DirectX-oriented X/Y
    x = nrm[..., 0] / 255.0 * 2.0 - 1.0
    y = nrm[..., 1] / 255.0 * 2.0 - 1.0
    z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
    normal = np.stack([(x * 0.5 + 0.5) * 255.0, (y * 0.5 + 0.5) * 255.0, (z * 0.5 + 0.5) * 255.0], -1)

    # ---- colour: bake part of the material AO (Bedrock has no AO channel)
    ao = nrm[..., 2] / 255.0
    rgb = col[..., :3] * (1.0 - AO_STRENGTH * (1.0 - ao))[..., None]
    color = np.concatenate([rgb, col[..., 3:4]], -1)
    return color, mers, normal


def opaque_copy(color):
    """Fast-graphics leaves: no holes; transparent texels become a darker average of the leaf colour."""
    a = color[..., 3:4] / 255.0
    mean = (color[..., :3] * a).sum((0, 1)) / max(float(a.sum()), 1.0)
    rgb = color[..., :3] * a + (mean * 0.45) * (1.0 - a)
    return np.concatenate([rgb, np.full_like(a, 255.0)], -1)


def to_img(arr, mode):
    return Image.fromarray(np.clip(np.rint(arr), 0, 255).astype(np.uint8), mode)


def texture_set(base):
    leaf = os.path.basename(base)
    return {
        "format_version": "1.21.30",
        "minecraft:texture_set": {
            "color": leaf,
            "metalness_emissive_roughness_subsurface": leaf + "_mers",
            "normal": leaf + "_normal",
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "bedrock", "pbr_pack"))
    ap.add_argument("--check-names", help="file with known Bedrock texture paths (one per line)")
    a = ap.parse_args()

    java = sorted(f[:-4] for f in os.listdir(JAVA_TEX) if f.endswith(".png") and not f.endswith(("_n.png", "_s.png")))
    missing = [j for j in java if j not in NAME_MAP and j not in SKIPPED]
    if missing:
        sys.exit("no Bedrock mapping for: " + ", ".join(missing))
    if a.check_names:
        known = {l.strip() for l in open(a.check_names) if l.strip() and not l.startswith("#")}
        bad = [b for v in NAME_MAP.values() for b in v if b not in known]
        if bad:
            sys.exit("not vanilla Bedrock texture names: " + ", ".join(bad))
        print(f"all {sum(len(v) for v in NAME_MAP.values())} Bedrock names found in the reference list")

    tex_root = os.path.join(a.out, "textures", "blocks")
    if os.path.isdir(tex_root):
        shutil.rmtree(tex_root)
    written = 0
    for jname, targets in sorted(NAME_MAP.items()):
        color, mers, normal = convert(jname)
        for t in targets:
            c = opaque_copy(color) if t.endswith("_opaque") else color
            base = os.path.join(tex_root, t)
            os.makedirs(os.path.dirname(base), exist_ok=True)
            to_img(c, "RGBA").save(base + ".png", optimize=True)
            to_img(mers, "RGBA").save(base + "_mers.png", optimize=True)
            to_img(normal, "RGB").save(base + "_normal.png", optimize=True)
            with open(base + ".texture_set.json", "w") as f:
                json.dump(texture_set(t), f, indent=2)
                f.write("\n")
            written += 1
    print(f"{written} Bedrock texture sets from {len(NAME_MAP)} Java materials "
          f"({len(SKIPPED)} skipped: {', '.join(SKIPPED)}) -> {os.path.relpath(tex_root, ROOT)}")


if __name__ == "__main__":
    main()
