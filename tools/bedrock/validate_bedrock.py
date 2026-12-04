#!/usr/bin/env python3
"""
Aurora Realism - static validator for the Bedrock packs (bedrock/vv_pack, bedrock/pbr_pack).

Rules come from Microsoft's Minecraft Creator documentation (Vibrant Visuals: resource packs, lighting,
atmospherics, colour grading, water, fog, shadows, texture sets). This is a static check: it cannot prove the
game accepts the packs. In-game testing is still required (TEST_REPORT.md).

Exit status 1 on any error. Writes tests/results/bedrock_validation.json.
"""
from __future__ import annotations

import json
import os
import re
import sys
import uuid

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VV = os.path.join(ROOT, "bedrock", "vv_pack")
PBR = os.path.join(ROOT, "bedrock", "pbr_pack")
FIX = os.path.join(ROOT, "tests", "bedrock")

errors: list[str] = []
warnings: list[str] = []
stats: dict = {}


def err(m):
    errors.append(m)


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)            # strict JSON (no comments) so any parser accepts it
    except Exception as e:
        err(f"{os.path.relpath(path, ROOT)}: invalid JSON: {e}")
        return None


def ver(s):
    return tuple(int(x) for x in s.split("."))


# ------------------------------------------------------------------------------------------- value checks
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def is_color(v, n=3):
    if isinstance(v, str):
        return bool(HEX.match(v)) and n == 3
    return isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) and 0 <= x <= 255 for x in v)


def keyframes(where, v, check):
    """A value that may be a keyframe object {"0.0": value, ...}; keys must be times in [0, 1]."""
    if isinstance(v, dict):
        if not v:
            err(f"{where}: empty keyframe set")
        for k, x in v.items():
            try:
                t = float(k)
            except ValueError:
                err(f"{where}: keyframe key {k!r} is not a number")
                continue
            if not 0.0 <= t <= 1.0:
                err(f"{where}: keyframe time {k} outside [0, 1]")
            if not check(x):
                err(f"{where}: keyframe {k} has invalid value {x!r}")
        return len(v)
    if not check(v):
        err(f"{where}: invalid value {v!r}")
    return 1


def rng(lo, hi):
    return lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= x <= hi


def vec3(lo, hi):
    return lambda x: isinstance(x, list) and len(x) == 3 and all(rng(lo, hi)(e) for e in x)


def only_keys(where, obj, allowed):
    for k in obj:
        if k not in allowed:
            err(f"{where}: unknown key {k!r}")


# ------------------------------------------------------------------------------------------- manifests
def check_manifest(pack, seen_uuids):
    m = load_json(os.path.join(pack, "manifest.json"))
    name = os.path.basename(pack)
    if m is None:
        return
    if m.get("format_version") != 2:
        err(f"{name}/manifest.json: format_version must be 2")
    h = m.get("header", {})
    for k in ("name", "description", "uuid", "version", "min_engine_version"):
        if k not in h:
            err(f"{name}/manifest.json: header.{k} missing")
    if tuple(h.get("min_engine_version", [0, 0, 0])) < (1, 21, 120):
        err(f"{name}/manifest.json: Vibrant Visuals packs need min_engine_version >= 1.21.120")
    ids = [h.get("uuid")] + [mod.get("uuid") for mod in m.get("modules", [])]
    for u in ids:
        try:
            uuid.UUID(str(u))
        except ValueError:
            err(f"{name}/manifest.json: invalid uuid {u!r}")
        if u in seen_uuids:
            err(f"{name}/manifest.json: uuid {u} reused")
        seen_uuids.add(u)
    for mod in m.get("modules", []):
        if mod.get("type") != "resources":
            err(f"{name}/manifest.json: module type must be 'resources'")
        if not (isinstance(mod.get("version"), list) and len(mod["version"]) == 3):
            err(f"{name}/manifest.json: module version must be [major, minor, patch]")
    if "pbr" not in m.get("capabilities", []):
        err(f"{name}/manifest.json: 'pbr' capability missing (Vibrant Visuals would ignore the pack's PBR data)")
    icon = os.path.join(pack, "pack_icon.png")
    if not os.path.exists(icon):
        err(f"{name}: pack_icon.png missing")
    else:
        w, hh = Image.open(icon).size
        if w != hh:
            err(f"{name}: pack_icon.png must be square")


# ------------------------------------------------------------------------------------------- VV configs
def check_lighting(path, d, offsets):
    w = os.path.relpath(path, ROOT)
    s = d.get("minecraft:lighting_settings", {})
    only_keys(w, s, {"description", "directional_lights", "emissive", "ambient", "sky"})
    dl = s.get("directional_lights", {})
    orb = dl.get("orbital")
    if orb is None:
        err(f"{w}: directional_lights.orbital missing (required since format 1.21.80)")
        return
    for body in ("sun", "moon"):
        b = orb.get(body, {})
        stats["keyframes"] = stats.get("keyframes", 0) + keyframes(f"{w}:{body}.illuminance", b.get("illuminance"), rng(0, 1e6))
        keyframes(f"{w}:{body}.color", b.get("color"), is_color)
    offsets.add(orb.get("orbital_offset_degrees", 0.0))
    if "flash" in dl:
        if not rng(0, 1e6)(dl["flash"].get("illuminance")) or not is_color(dl["flash"].get("color")):
            err(f"{w}: invalid flash")
    if not rng(0, 1)(s.get("emissive", {}).get("desaturation", 0.0)):
        err(f"{w}: emissive.desaturation outside [0, 1]")
    amb = s.get("ambient", {})
    keyframes(f"{w}:ambient.illuminance", amb.get("illuminance", 0.02), rng(0, 5))
    keyframes(f"{w}:ambient.color", amb.get("color", "#FFFFFF"), is_color)
    keyframes(f"{w}:sky.intensity", s.get("sky", {}).get("intensity", 1.0), rng(0.1, 1.0))


def check_atmos(path, d):
    w = os.path.relpath(path, ROOT)
    s = d.get("minecraft:atmosphere_settings", {})
    req = {"description", "horizon_blend_stops", "rayleigh_strength", "sun_mie_strength", "moon_mie_strength",
           "sun_glare_shape", "sky_zenith_color", "sky_horizon_color"}
    only_keys(w, s, req)
    for k in req - set(s):
        err(f"{w}: {k} missing")
    hb = s.get("horizon_blend_stops", {})
    only_keys(w + ":horizon_blend_stops", hb, {"min", "start", "mie_start", "max"})
    for k in ("min", "start", "mie_start", "max"):
        keyframes(f"{w}:horizon_blend_stops.{k}", hb.get(k), rng(0, 2))
    for k in ("rayleigh_strength", "sun_mie_strength", "moon_mie_strength", "sun_glare_shape"):
        keyframes(f"{w}:{k}", s.get(k), rng(0, 100))
    for k in ("sky_zenith_color", "sky_horizon_color"):
        keyframes(f"{w}:{k}", s.get(k), is_color)


def check_grading(path, d, operators):
    w = os.path.relpath(path, ROOT)
    s = d.get("minecraft:color_grading_settings", {})
    only_keys(w, s, {"description", "color_grading", "tone_mapping"})
    cg = s.get("color_grading", {})
    limits = {"contrast": (0, 4), "gain": (0, 10), "gamma": (0, 4), "offset": (-1, 1), "saturation": (0, 10)}
    for part in ("midtones", "highlights", "shadows"):
        if part in cg:
            for k, v in cg[part].items():
                if k in limits and not vec3(*limits[k])(v):
                    err(f"{w}: {part}.{k} = {v} outside {limits[k]}")
    t = cg.get("temperature")
    if t:
        if not rng(1000, 15000)(t.get("temperature", 6500)):
            err(f"{w}: temperature outside [1000, 15000]")
        if t.get("type", "white_balance") not in ("white_balance", "color_temperature"):
            err(f"{w}: invalid temperature type")
        if ver(d["format_version"]) < (1, 21, 90):
            err(f"{w}: temperature grading needs format_version >= 1.21.90")
    op = s.get("tone_mapping", {}).get("operator")
    if op not in ("reinhard", "reinhard_luma", "reinhard_luminance", "hable", "aces", "generic"):
        err(f"{w}: invalid tone mapping operator {op!r}")
    operators.add(op)


def check_water(path, d):
    w = os.path.relpath(path, ROOT)
    s = d.get("minecraft:water_settings", {})
    only_keys(w, s, {"description", "particle_concentrations", "waves", "caustics", "biome_water_color_contribution"})
    pc = s.get("particle_concentrations", {})
    for k, (lo, hi) in {"cdom": (0, 15), "chlorophyll": (0, 10), "suspended_sediment": (0, 300)}.items():
        if k in pc and not rng(lo, hi)(pc[k]):
            err(f"{w}: {k} outside [{lo}, {hi}]")
    lim = {"depth": (0, 3), "direction_increment": (0, 360), "frequency": (0.01, 3), "frequency_scaling": (0, 2),
           "mix": (0, 1), "octaves": (1, 30), "pull": (-1, 1), "sampleWidth": (0.01, 1), "shape": (1, 10),
           "speed": (0.01, 10), "speed_scaling": (0, 2)}
    for k, v in s.get("waves", {}).items():
        if k == "enabled":
            continue
        if k not in lim:
            err(f"{w}: unknown waves.{k}")
        elif not rng(*lim[k])(v):
            err(f"{w}: waves.{k} = {v} outside {lim[k]}")
    if not isinstance(s.get("waves", {}).get("octaves", 1), int):
        err(f"{w}: waves.octaves must be an integer")
    c = s.get("caustics", {})
    for k, (lo, hi) in {"frame_length": (0.01, 5), "power": (1, 6), "scale": (0.1, 5)}.items():
        if k in c and not rng(lo, hi)(c[k]):
            err(f"{w}: caustics.{k} outside [{lo}, {hi}]")
    if "biome_water_color_contribution" in s:
        if not rng(0, 1)(s["biome_water_color_contribution"]):
            err(f"{w}: biome_water_color_contribution outside [0, 1]")
        if ver(d["format_version"]) < (1, 26, 0):
            err(f"{w}: biome_water_color_contribution needs format_version >= 1.26.0")


def check_fog(path, d):
    w = os.path.relpath(path, ROOT)
    s = d.get("minecraft:fog_settings", {})
    for medium, v in s.get("distance", {}).items():
        if medium not in ("air", "weather", "water", "lava", "lava_resistance"):
            err(f"{w}: unknown distance medium {medium}")
        if not is_color(v.get("fog_color")):
            err(f"{w}: {medium}.fog_color invalid")
        if v.get("render_distance_type") not in ("render", "fixed"):
            err(f"{w}: {medium}.render_distance_type invalid")
    vol = s.get("volumetric", {})
    for medium, v in vol.get("density", {}).items():
        if not rng(0, 1)(v.get("max_density")):
            err(f"{w}: density.{medium}.max_density outside [0, 1]")
        if v.get("uniform") and ("zero_density_height" in v or "max_density_height" in v):
            err(f"{w}: density.{medium}: heights are only allowed when uniform is false")
    for medium, v in vol.get("media_coefficients", {}).items():
        for k in ("scattering", "absorption"):
            if k in v and not (vec3(0, 1)(v[k]) or is_color(v[k])):
                err(f"{w}: media_coefficients.{medium}.{k} must be 3 values in [0, 1]")
    hg = vol.get("henyey_greenstein_g")
    if hg:
        if ver(d["format_version"]) < (1, 21, 90):
            err(f"{w}: henyey_greenstein_g needs format_version >= 1.21.90")
        for medium, v in hg.items():
            if medium not in ("air", "water") or not rng(-1, 1)(v.get("henyey_greenstein_g")):
                err(f"{w}: henyey_greenstein_g.{medium} invalid")


def check_vv():
    vanilla = json.load(open(os.path.join(FIX, "vanilla_vv_identifiers.json")))
    defined = {}
    offsets, operators = set(), set()
    n = 0
    for dp, _, fns in os.walk(VV):
        for fn in sorted(fns):
            if not fn.endswith(".json") or fn in ("manifest.json", "biomes_client.json"):
                continue
            path = os.path.join(dp, fn)
            d = load_json(path)
            if d is None:
                continue
            n += 1
            rel = os.path.relpath(path, VV).replace(os.sep, "/")
            kind = rel.split("/")[0]
            root_key = [k for k in d if k.startswith("minecraft:")]
            if "format_version" not in d or len(root_key) != 1:
                err(f"{rel}: needs format_version and exactly one minecraft:* object")
                continue
            body = d[root_key[0]]
            ident = body.get("description", {}).get("identifier") if isinstance(body, dict) else None
            if kind in ("lighting", "atmospherics", "color_grading", "water", "fogs"):
                if not ident or ":" not in ident:
                    err(f"{rel}: identifier must include a namespace")
                if ident in defined.get(kind, {}):
                    err(f"{rel}: duplicate identifier {ident}")
                defined.setdefault(kind, {})[ident] = rel
            if kind == "lighting":
                check_lighting(path, d, offsets)
            elif kind == "atmospherics":
                check_atmos(path, d)
            elif kind == "color_grading":
                check_grading(path, d, operators)
            elif kind == "water":
                check_water(path, d)
            elif kind == "fogs":
                check_fog(path, d)
            elif kind == "shadows":
                st = body.get("shadow_style")
                if st not in ("blocky_shadows", "soft_shadows"):
                    err(f"{rel}: invalid shadow_style")
            elif kind == "pbr":
                for k, v in body.items():
                    if not is_color(v.get("global_metalness_emissive_roughness_subsurface"), 4):
                        err(f"{rel}: {k} MERS must be 4 values in [0, 255]")
            elif kind == "local_lighting":
                for blk, v in body.items():
                    if not blk.startswith("minecraft:"):
                        err(f"{rel}: block id {blk} must be namespaced")
                    if v.get("light_type") not in ("static_light", "point_light"):
                        err(f"{rel}: {blk}.light_type invalid")
                    if "light_color" in v and not is_color(v["light_color"]):
                        err(f"{rel}: {blk}.light_color invalid")
            else:
                err(f"{rel}: unexpected folder {kind}")
    # documented blending limitations: values that must agree across all files of a pack
    if len(offsets) > 1:
        err(f"orbital_offset_degrees differs between lighting files: {offsets} (cannot be blended between biomes)")
    if len(operators) > 1:
        err(f"tone mapping operators differ between colour grading files: {operators} (cannot be blended)")
    # coverage: every vanilla VV file is overridden with the same identifier, every biome reference is defined
    for path, ident in vanilla["files"].items():
        ours = os.path.join(VV, path)
        if not os.path.exists(ours):
            err(f"vanilla config {path} is not overridden (biomes using {ident} keep vanilla values)")
        else:
            d = load_json(ours)
            body = d[[k for k in d if k.startswith("minecraft:")][0]]
            if body["description"]["identifier"] != ident:
                err(f"{path}: identifier must stay {ident} to replace the vanilla definition")
    kind_of = {"atmosphere_identifier": "atmospherics", "color_grading_identifier": "color_grading",
               "lighting_identifier": "lighting", "water_identifier": "water"}
    missing = [(k, i) for k, ids in vanilla["biome_references"].items() for i in ids
               if i not in defined.get(kind_of[k], {})]
    for k, i in missing:
        err(f"vanilla biomes reference {i} ({k}) but the pack does not define it")
    if not os.path.exists(os.path.join(VV, "fogs", "default_fog_setting.json")):
        err("fogs/default_fog_setting.json missing")
    bc = os.path.join(VV, "biomes_client.json")
    if not os.path.exists(bc):
        err("biomes_client.json missing: biomes without their own volumetric fog would ignore the pack's fog")
    else:
        d = load_json(bc)
        dflt = (d or {}).get("biomes", {}).get("default", {})
        if set((d or {}).get("biomes", {})) != {"default"}:
            err("biomes_client.json must only set the 'default' entry (other entries would override vanilla biomes)")
        fid = dflt.get("fog_identifier")
        if fid not in defined.get("fogs", {}):
            err(f"biomes_client.json default fog {fid!r} is not defined by the pack")
    stats["vv_json_files"] = n
    stats["vanilla_configs_overridden"] = len(vanilla["files"])
    stats["biome_references_covered"] = sum(len(v) for v in vanilla["biome_references"].values()) - len(missing)
    stats["tone_mapping"] = sorted(operators)


# ------------------------------------------------------------------------------------------- texture sets
def img_channels(p):
    return len(Image.open(p).getbands())


def check_pbr():
    tex = os.path.join(PBR, "textures", "blocks")
    known = {l.strip() for l in open(os.path.join(FIX, "vanilla_block_texture_names.txt"))
             if l.strip() and not l.startswith("#")}
    sets = 0
    for dp, _, fns in os.walk(tex):
        for fn in sorted(fns):
            if not fn.endswith(".texture_set.json"):
                continue
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, PBR)
            d = load_json(path)
            if d is None:
                continue
            sets += 1
            name = os.path.relpath(path, tex).replace(os.sep, "/")[: -len(".texture_set.json")]
            if name not in known:
                err(f"{rel}: {name} is not a vanilla Bedrock block texture (texture set would never be used)")
            ts = d.get("minecraft:texture_set", {})
            only_keys(rel, ts, {"color", "normal", "heightmap", "metalness_emissive_roughness",
                                "metalness_emissive_roughness_subsurface"})
            if "color" not in ts:
                err(f"{rel}: color layer is required")
            if "normal" in ts and "heightmap" in ts:
                err(f"{rel}: normal and heightmap are mutually exclusive")
            if "metalness_emissive_roughness" in ts and "metalness_emissive_roughness_subsurface" in ts:
                err(f"{rel}: MER and MERS are mutually exclusive")
            if "metalness_emissive_roughness_subsurface" in ts and ver(d.get("format_version", "0.0.0")) < (1, 21, 30):
                err(f"{rel}: MERS needs format_version >= 1.21.30")
            sizes = set()
            for layer, need in (("color", (3, 4)), ("normal", (3, 4)), ("metalness_emissive_roughness", (3, 4)),
                                ("metalness_emissive_roughness_subsurface", (4,)), ("heightmap", (1,))):
                ref = ts.get(layer)
                if not isinstance(ref, str):
                    continue
                img = os.path.join(dp, ref + ".png")
                if not os.path.exists(img):
                    err(f"{rel}: {layer} image {ref}.png not found in the same folder")
                    continue
                ch = img_channels(img)
                if ch not in need:
                    err(f"{rel}: {layer} has {ch} channels, needs {need}")
                sizes.add(Image.open(img).size)
                if layer == "metalness_emissive_roughness_subsurface":
                    a = np.asarray(Image.open(img), dtype=np.int32)
                    both = int(((a[..., 0] > 0) & (a[..., 3] > 0)).sum())
                    if both:
                        err(f"{rel}: {both} texels are both metallic and subsurface (Bedrock keeps only one)")
                if layer == "normal":
                    a = np.asarray(Image.open(img).convert("RGB"), dtype=np.float64) / 127.5 - 1.0
                    ln = np.linalg.norm(a, axis=-1)
                    if a[..., 2].min() < 0.0 or abs(ln.mean() - 1.0) > 0.03:
                        err(f"{rel}: normal map is not unit-length / outward facing (mean |n| = {ln.mean():.3f})")
            if len(sizes) > 1:
                err(f"{rel}: layers have different sizes {sizes}")
    stats["texture_sets"] = sets
    if sets == 0:
        err("no texture sets found")


def main():
    seen = set()
    for pack in (VV, PBR):
        check_manifest(pack, seen)
    check_vv()
    check_pbr()
    out = {"errors": errors, "warnings": warnings, "stats": stats}
    os.makedirs(os.path.join(ROOT, "tests", "results"), exist_ok=True)
    with open(os.path.join(ROOT, "tests", "results", "bedrock_validation.json"), "w") as f:
        json.dump(out, f, indent=2)
    for e in errors:
        print("ERROR:", e)
    for w in warnings:
        print("WARNING:", w)
    print(f"Bedrock validation: {len(errors)} error(s), {len(warnings)} warning(s) - {json.dumps(stats)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
