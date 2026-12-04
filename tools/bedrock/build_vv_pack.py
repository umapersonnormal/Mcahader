#!/usr/bin/env python3
"""
Aurora Realism -> Bedrock Vibrant Visuals "shader" pack generator.

Bedrock Edition cannot load GLSL shaderpacks (its renderer only loads Mojang's compiled materials). The
supported way to change how Bedrock renders is a Vibrant Visuals resource pack: data-driven JSON for the
sun/moon lights, the atmosphere, colour grading/tone mapping, water, volumetric fog, shadows and local
lights. This script translates the Aurora Realism shaderpack into those files:

  * Sun/moon colour and illuminance keyframes, and sky zenith/horizon colours, are computed by RUNNING the
    shaderpack's own atmosphere code (shaderpack/shaders/lib/atmosphere.glsl, via tools/bedrock/bake_sky.fsh)
    on Mesa for a full day. They are not hand-picked.
  * Water waves/caustics/absorption, fog media coefficients, Mie phase g, white balance, block light colour
    and material fallbacks are converted from the shaderpack's default options (lib/settings.glsl, MEDIUM).

Every vanilla Vibrant Visuals config file is overridden at the same path with the same identifier, so all
vanilla biomes (which reference those identifiers) pick up Aurora's values. The list of vanilla paths and
identifiers is in tests/bedrock/vanilla_vv_identifiers.json (names only; no vanilla values are used).

Usage:  xvfb-run -a python3 tools/bedrock/build_vv_pack.py [--out bedrock/vv_pack]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("MESA_GL_VERSION_OVERRIDE", "4.6COMPAT")

import validate_shaders as vs  # noqa: E402  (include resolver + Iris macro injection)

NS = "minecraft"                       # vanilla identifiers are overridden in place
TILT_DEG = 20.0                        # Bedrock orbital_offset_degrees (Aurora sunPathRotation, softened)
SAMPLES = 193                          # time samples over one day (step 1/192 day = 7.5 min)
BEDROCK_LIGHT_SCALE = 6.0              # Aurora HDR units -> Bedrock vanilla-scale illuminance (noon sun ~ 90)
SKY_SAT = 1.0                          # sky colour saturation relative to the raw Rayleigh/Mie result
SKY_DAY_BRIGHTNESS = 0.78              # cap of the sky colour value (v1.0.0 used 1.0: sky too bright and white)
# v1.0.0 used "aces": in game the image was reported as far too bright and white. "generic" is Mojang's tuned
# filmic curve, documented as keeping more saturation in bright areas. (AgX, Aurora's default, does not exist.)
TONEMAP = "generic"
GRADE_GAIN = 0.82                      # overall exposure trim (~ -0.3 EV)
GRADE_CONTRAST = 1.10                  # multiplies each climate contrast (Aurora AgX look is contrasty)
GRADE_SATURATION = 1.12                # multiplies each climate saturation (user reported washed-out colours)
WATER_FMT, LIGHT_FMT, ATMOS_FMT, GRADE_FMT = "1.26.0", "1.26.0", "1.21.40", "1.21.90"


# ------------------------------------------------------------------------------------------- settings
def aurora_defaults():
    opts = vs.parse_options()
    out = {}
    for k, o in opts.items():
        v = o["default"]
        if o["kind"] in ("value", "const"):
            try:
                v = float(v)
            except ValueError:
                pass
        out[k] = v
    return out


# ------------------------------------------------------------------------------------------- GPU bake
def bake_sky(opts):
    import moderngl
    src_f = vs.build_source(vs.Path(ROOT) / "tools" / "bedrock" / "bake_sky.fsh", None)
    vsrc = "#version 330 compatibility\nvoid main(){ vec2 p = vec2((gl_VertexID & 1) * 4 - 1, (gl_VertexID >> 1) * 4 - 1);" \
           " gl_Position = vec4(p, 0.0, 1.0); }\n"
    ctx = moderngl.create_standalone_context()
    prog = ctx.program(vertex_shader=vsrc, fragment_shader=src_f)
    for name, val in (("tiltDeg", TILT_DEG), ("samples", SAMPLES), ("eyeAltitude", 63.0)):
        if name in prog:
            prog[name].value = val
    tex = ctx.texture((SAMPLES, 6), 4, dtype="f4")
    fbo = ctx.framebuffer(color_attachments=[tex])
    fbo.use()
    ctx.viewport = (0, 0, SAMPLES, 6)
    ctx.vertex_array(prog, []).render(moderngl.TRIANGLES, vertices=3)
    data = np.frombuffer(tex.read(), dtype="f4").reshape(6, SAMPLES, 4).copy()
    renderer = ctx.info["GL_RENDERER"]
    ctx.release()
    if not np.all(np.isfinite(data)):
        sys.exit("bake produced non-finite values")
    return data, renderer


# ------------------------------------------------------------------------------------------- helpers
def lum(c):
    return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def rgb255(c, scale=1.0, sat=1.0):
    c = np.asarray(c[:3], dtype=np.float64)
    if sat != 1.0:                       # pull toward neutral (Aurora's AgX desaturates bright skies)
        c = lum(c) + (c - lum(c)) * sat
    m = max(float(np.max(c)), 1e-12)
    return [int(round(min(255.0, max(0.0, x / m * 255.0 * scale)))) for x in c[:3]]


def key_times():
    """Keyframe sample indices: every 1/24 day, plus every sample (7.5 min) through dusk and dawn."""
    idx = set(range(0, SAMPLES, 8))
    for i in range(SAMPLES):
        t = i / (SAMPLES - 1)
        if 0.20 <= t <= 0.32 or 0.68 <= t <= 0.80:
            idx.add(i)
    idx.add(SAMPLES - 1)
    return sorted(idx)


def kf(values_by_index, fmt=lambda v: v):
    return {f"{i / (SAMPLES - 1):.6f}": fmt(v) for i, v in values_by_index}


def blackbody_srgb(kelvin):
    """Same Tanner-Helland fit as lib/common.glsl blackbody(), before its sRGB->linear step."""
    t = kelvin / 100.0
    r = 1.0 if t <= 66 else min(1.0, 1.29293618606 * (t - 60) ** -0.1332047592)
    g = (0.39008157876 * math.log(t) - 0.63184144378) if t <= 66 else 1.12989086089 * (t - 60) ** -0.0755148492
    b = 1.0 if t >= 66 else (0.0 if t <= 19 else 0.54320678911 * math.log(t - 10) - 1.19625408914)
    return [int(round(255 * min(1.0, max(0.0, x)))) for x in (r, g, b)]


def hexc(c):
    return "#%02X%02X%02X" % tuple(c)


# ------------------------------------------------------------------------------------------- biome flavours
# Original per-climate variations layered on Aurora's single physical model. Each vanilla config file name
# is assigned a climate; values are this pack's own choices.
CLIMATES = {
    #            haze  white_bal  saturation  contrast  gain (rgb)          ambient colour   amb lux
    "default":  (1.00, 6500, 1.00, 1.05, (1.00, 1.00, 1.00), (200, 214, 255), 0.020),
    "cold":     (0.80, 7000, 0.96, 1.05, (0.99, 1.00, 1.02), (190, 210, 255), 0.020),
    "coolish":  (0.90, 6800, 0.98, 1.05, (1.00, 1.00, 1.01), (195, 212, 255), 0.020),
    "icy":      (0.75, 7200, 0.94, 1.08, (0.99, 1.00, 1.03), (190, 214, 255), 0.022),
    "warmish":  (1.10, 6250, 1.02, 1.05, (1.01, 1.00, 0.99), (214, 210, 240), 0.020),
    "hot":      (1.30, 6000, 1.03, 1.06, (1.02, 1.00, 0.97), (225, 210, 225), 0.020),
    "desert":   (1.45, 5850, 1.00, 1.08, (1.03, 1.00, 0.96), (232, 214, 220), 0.022),
    "mesa":     (1.40, 5750, 1.05, 1.08, (1.04, 0.99, 0.95), (236, 206, 210), 0.022),
    "humid":    (1.60, 6400, 0.90, 1.02, (0.99, 1.01, 0.97), (196, 216, 214), 0.020),
    "forest":   (1.25, 6400, 0.95, 1.04, (0.99, 1.01, 0.98), (198, 220, 212), 0.020),
    "pale":     (1.50, 7000, 0.55, 1.00, (1.00, 1.00, 1.01), (210, 214, 220), 0.022),
    "mushroom": (1.15, 6400, 1.10, 1.05, (1.01, 0.99, 1.01), (220, 205, 235), 0.020),
    "lush":     (1.00, 6400, 1.08, 1.04, (0.99, 1.02, 0.99), (205, 235, 215), 0.026),
}
FILE_CLIMATE = {
    "default": "default", "global": "default", "atmospherics": "default", "color_grading": "default",
    "cold": "cold", "coolish": "coolish", "ice_plains_spikes": "icy", "warmish": "warmish", "hot": "hot",
    "desert": "desert", "mesa": "mesa", "swampland": "humid", "mangrove_swamp": "humid",
    "roofed_forest": "forest", "pale_garden": "pale", "mushroom_island": "mushroom", "lush_caves": "lush",
}
# Nether biomes: no sky in Aurora (hasSkylight = false): dim warm fill, coloured haze per biome.
NETHER = {
    "hell": ((150, 52, 28), (92, 26, 14)), "crimson_forest": ((156, 40, 36), (88, 18, 20)),
    "warped_forest": ((36, 118, 116), (14, 58, 64)), "soulsand_valley": ((70, 110, 126), (30, 52, 66)),
    "basalt_deltas": ((112, 104, 112), (54, 50, 58)),
}


def stem(path, kind):
    s = os.path.splitext(os.path.basename(path))[0]
    for suf in ("_" + kind, "_lighting", "_atmospherics", "_color_grading"):
        if s.endswith(suf) and s != suf.strip("_"):
            s = s[: -len(suf)]
    return s


# ------------------------------------------------------------------------------------------- builders
def build_lighting(data, opts, ident, climate, keys):
    haze, wb, sat, con, gain, amb_col, amb_lux = CLIMATES[climate]
    sun = data[0]
    moon = data[1]
    sun_scale = BEDROCK_LIGHT_SCALE * opts["SUN_INTENSITY"]
    moon_scale = BEDROCK_LIGHT_SCALE * opts["MOON_INTENSITY"]
    last_sun = last_moon = None
    sun_il, sun_col, moon_il, moon_col = [], [], [], []
    for i in keys:
        s = sun[i, :3]
        m = moon[i, :3]
        sun_il.append((i, round(lum(s) * sun_scale, 4)))
        moon_il.append((i, round(lum(m) * moon_scale, 5)))
        if lum(s) > 1e-6:
            last_sun = rgb255(s)
        if lum(m) > 1e-9:
            last_moon = rgb255(m)
        sun_col.append((i, s))
        moon_col.append((i, m))
    # colours where the light is below the horizon: hold the nearest valid colour (illuminance is 0 there)
    def colour_track(track, fallback):
        out, prev = [], fallback
        for i, c in track:
            if lum(c) > 1e-9:
                prev = rgb255(c)
            out.append((i, prev))
        return out
    min_light = opts["MIN_LIGHT"]
    return {
        "format_version": LIGHT_FMT,
        "minecraft:lighting_settings": {
            "description": {"identifier": ident},
            "directional_lights": {
                "orbital": {
                    "sun": {"illuminance": kf(sun_il), "color": kf(colour_track(sun_col, last_sun))},
                    "moon": {"illuminance": kf(moon_il), "color": kf(colour_track(moon_col, last_moon))},
                    "orbital_offset_degrees": TILT_DEG,
                },
                "flash": {"illuminance": 6.0, "color": [196, 150, 255]},
            },
            "emissive": {"desaturation": 0.05},
            # Aurora MIN_LIGHT (cave ambient floor, default 0.6) -> lux; climate tints the colour
            "ambient": {"illuminance": round(amb_lux * min_light / 0.6, 4), "color": hexc(amb_col)},
            # 0.85 x Aurora SKY_LIGHT: v1.0.0 (1.0) was reported as far too bright
            "sky": {"intensity": round(min(1.0, max(0.1, 0.85 * opts["SKY_LIGHT"])), 3)},
        },
    }


def build_lighting_dimension(ident, kind):
    if kind == "nether":
        sun, amb = (255, 150, 96), ("#FF9A6A", 0.55)
        il = 18.0
    else:  # end
        sun, amb = (178, 150, 255), ("#B9A6FF", 0.35)
        il = 10.0
    return {
        "format_version": LIGHT_FMT,
        "minecraft:lighting_settings": {
            "description": {"identifier": ident},
            "directional_lights": {
                "orbital": {
                    "sun": {"illuminance": il, "color": list(sun)},
                    "moon": {"illuminance": il, "color": list(sun)},
                    "orbital_offset_degrees": TILT_DEG,
                },
                "flash": {"illuminance": 6.0, "color": [196, 150, 255]},
            },
            "emissive": {"desaturation": 0.05},
            "ambient": {"illuminance": amb[1], "color": amb[0]},
            "sky": {"intensity": 0.5},
        },
    }


def sky_brightness(l, lo, hi):
    x = (math.log10(max(l, 1e-9)) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
    return 0.22 + 0.78 * min(1.0, max(0.0, x))


def build_atmosphere(data, opts, ident, climate, keys):
    haze = CLIMATES[climate][0]
    zen, hor, glow = data[2], data[3], data[4]
    lz = [lum(zen[i, :3]) for i in range(SAMPLES)]
    lo, hi = min(lz), max(lz)
    zc, hc, mie, mmie, glare, ray = [], [], [], [], [], []
    morning_fog = opts["VL_MORNING_FOG"]
    for i in keys:
        sun_h = float(data[0, i, 3])
        moon_h = float(data[1, i, 3])
        b = sky_brightness(lz[i], lo, hi) * SKY_DAY_BRIGHTNESS
        zc.append((i, rgb255(zen[i, :3], b, SKY_SAT)))
        h = hor[i, :3] * 0.65 + glow[i, :3] * 0.35 * (lum(hor[i, :3]) / max(lum(glow[i, :3]), 1e-9))
        hb = sky_brightness(lum(hor[i, :3]), min(lum(hor[j, :3]) for j in range(SAMPLES)),
                            max(lum(hor[j, :3]) for j in range(SAMPLES)))
        hc.append((i, rgb255(h, min(1.0, hb + 0.08) * SKY_DAY_BRIGHTNESS, SKY_SAT)))
        # Aurora composite1: mie *= 1 + VL_MORNING_FOG * 3 * exp(-h^2 * 40)  (low-sun haze boost)
        boost = 1.0 + morning_fog * 3.0 * math.exp(-sun_h * sun_h * 40.0)
        # only the low-sun part of the boost: no white Mie haze at noon (v1.0.0 had 0.25 at noon)
        mie.append((i, round(0.25 * haze * (boost - 1.0) * opts["FOG_DENSITY"] * (1.0 if sun_h > -0.1 else 0.0), 4)))
        ray.append((i, round((10.0 if sun_h > 0.05 else 5.0 + 5.0 * max(0.0, sun_h + 0.15) / 0.2) * opts["FOG_DENSITY"], 3)))
        mboost = 1.0 + morning_fog * 3.0 * math.exp(-moon_h * moon_h * 40.0)
        mmie.append((i, round(0.12 * haze * mboost * (1.0 if moon_h > -0.1 else 0.0), 4)))
        glare.append((i, round(0.07 * math.exp(-sun_h * sun_h * 40.0) * (1.0 if sun_h > -0.1 else 0.0), 4)))
    return {
        "format_version": ATMOS_FMT,
        "minecraft:atmosphere_settings": {
            "description": {"identifier": ident},
            "horizon_blend_stops": {"min": 0.0, "start": round(0.42 / haze, 3), "mie_start": 0.65, "max": 0.25},
            # v1.0.0 used a constant 6 (too little blue: white, washed-out sky). Full strength while the sun is up,
            # half at night.
            "rayleigh_strength": kf(ray),
            "sun_mie_strength": kf(mie),
            "moon_mie_strength": kf(mmie),
            "sun_glare_shape": kf(glare),
            "sky_zenith_color": kf(zc),
            "sky_horizon_color": kf(hc),
        },
    }


def build_atmosphere_nether(ident, biome):
    hor, zen = NETHER.get(biome, NETHER["hell"])
    return {
        "format_version": ATMOS_FMT,
        "minecraft:atmosphere_settings": {
            "description": {"identifier": ident},
            "horizon_blend_stops": {"min": 0.0, "start": 0.3, "mie_start": 0.6, "max": 0.25},
            "rayleigh_strength": 0.5, "sun_mie_strength": 0.6, "moon_mie_strength": 0.0, "sun_glare_shape": 0.0,
            "sky_zenith_color": list(zen), "sky_horizon_color": list(hor),
        },
    }


def build_atmosphere_end(ident):
    return {
        "format_version": ATMOS_FMT,
        "minecraft:atmosphere_settings": {
            "description": {"identifier": ident},
            "horizon_blend_stops": {"min": 0.0, "start": 0.3, "mie_start": 0.6, "max": 0.25},
            "rayleigh_strength": 0.3, "sun_mie_strength": 0.3, "moon_mie_strength": 0.0, "sun_glare_shape": 0.0,
            "sky_zenith_color": [14, 8, 26], "sky_horizon_color": [52, 38, 74],
        },
    }


def build_grading(opts, ident, climate):
    _, wb, sat, con, gain, _, _ = CLIMATES[climate]
    s = sat * opts["SATURATION"]
    c = con * opts["CONTRAST"]
    # Aurora WHITE_BALANCE (default 6500 K) shifts every climate's white point by the same amount
    temp = wb + (opts["WHITE_BALANCE"] - 6500.0)
    return {
        "format_version": GRADE_FMT,
        "minecraft:color_grading_settings": {
            "description": {"identifier": ident},
            "color_grading": {
                "midtones": {
                    "contrast": [round(c * GRADE_CONTRAST, 3)] * 3,
                    "gain": [round(g * GRADE_GAIN * 2.0 ** opts["EXPOSURE"], 3) for g in gain],
                    "gamma": [2.2, 2.2, 2.2],
                    "offset": [0.0, 0.0, 0.0],
                    "saturation": [round(min(10.0, s * GRADE_SATURATION), 3)] * 3,
                },
                "temperature": {"enabled": True, "temperature": float(round(temp)), "type": "white_balance"},
            },
            "tone_mapping": {"operator": TONEMAP},
        },
    }


def build_water(opts, ident):
    # Aurora lib/waves.glsl: wavelength 11.35 m shrinking by 0.71 per wave, deep-water dispersion
    # (phase speed ~ sqrt(lambda) -> speed scale sqrt(0.71) per octave), directions spread +-60 deg
    # around the wind with a golden-ratio sequence (~74 deg step).
    octaves = {0.0: 4, 1.0: 6, 2.0: 9, 3.0: 12}[opts["WATER_QUALITY"]] + 4
    return {
        "format_version": WATER_FMT,
        "minecraft:water_settings": {
            "description": {"identifier": ident},
            # Aurora WATER_ABSORPTION r/g/b = 0.36/0.07/0.045 per block (clear, blue-green water)
            # v1.0.0 (0.4 / 0.6 / 0.3) was reported as far too blue; Aurora's water reads teal-green
            "particle_concentrations": {"chlorophyll": 1.2, "suspended_sediment": round(1.5 * opts["WATER_TURBIDITY"], 3),
                                        "cdom": 0.8},
            "waves": {
                "enabled": opts["WATER_WAVE_HEIGHT"] > 0.0,
                "depth": round(min(3.0, 0.5 * opts["WATER_WAVE_HEIGHT"]), 3),
                "direction_increment": 74.0,     # Aurora's golden-ratio spread around the wind
                "frequency": 0.9,
                "frequency_scaling": 1.18,       # gentle: few fine octaves, no "normal map" look
                "mix": 0.25,
                "octaves": octaves,
                "pull": 0.25,
                "sampleWidth": 0.9,              # smoother waves (v1.0.0: 0.5, chaotic)
                "shape": 1.6,                    # exp(sin - 1) crest profile: a little sharper than a sine
                "speed": round(2.2 * opts["WATER_WAVE_SPEED"], 3),
                "speed_scaling": 1.04,           # v1.0.0 slowed every octave (0.84): water looked frozen
            },
            "caustics": {"enabled": True, "frame_length": 0.06,
                         "power": int(max(1, min(6, round(2 * opts["CAUSTICS_STRENGTH"])))), "scale": 0.6},
            # v1.0.0 used 0.35: mixes the vivid vanilla biome blue into the water, far too blue
            "biome_water_color_contribution": round(0.3 * opts["WATER_VANILLA_TINT"], 3),
        },
    }


def build_default_fog(opts):
    a = [opts["WATER_ABSORPTION_R"], opts["WATER_ABSORPTION_G"], opts["WATER_ABSORPTION_B"]]
    t = opts["WATER_TURBIDITY"]
    ws = [round(x * t * 6.0, 4) for x in (0.0018, 0.0060, 0.0072)]   # Aurora composite1 underwater sigmaS
    fd = opts["FOG_DENSITY"]
    return {
        "format_version": "1.21.90",
        "minecraft:fog_settings": {
            "description": {"identifier": "minecraft:fog_default"},
            "distance": {
                "air": {"fog_start": 0.9, "fog_end": 1.0, "fog_color": "#B4CCEB", "render_distance_type": "render"},
                "weather": {"fog_start": 0.25, "fog_end": 0.75, "fog_color": "#7D8590", "render_distance_type": "render"},
                "water": {"fog_start": 0.0, "fog_end": 48.0, "fog_color": "#1F6A80", "render_distance_type": "fixed"},
                "lava": {"fog_start": 0.0, "fog_end": 0.6, "fog_color": "#A82E06", "render_distance_type": "fixed"},
                "lava_resistance": {"fog_start": 2.0, "fog_end": 4.5, "fog_color": "#A82E06", "render_distance_type": "fixed"},
            },
            "volumetric": {
                "density": {
                    # Aurora composite1: hDensity = exp(-(y - 63) * 0.008) -> densest at sea level
                    "air": {"max_density": round(0.06 * fd * opts["VL_DENSITY"], 4), "zero_density_height": 220.0,
                            "max_density_height": 63.0},
                    "weather": {"max_density": round(0.12 * fd, 4), "zero_density_height": 260.0,
                                "max_density_height": 63.0},
                    "water": {"max_density": 0.3, "uniform": True},
                },
                "media_coefficients": {
                    "air": {"scattering": [0.05, 0.055, 0.065], "absorption": [0.004, 0.004, 0.004]},
                    "water": {"scattering": ws, "absorption": [round(x, 4) for x in a]},
                },
                # Aurora VL_MIE_G for air; underwater phase mix(HG 0.82, HG 0.3, 0.3) has mean g 0.66
                # Aurora composite1 mixes Rayleigh (~28 %) with Mie g = VL_MIE_G (~72 %): effective g = 0.72 * 0.76 = 0.55.
                # v1.0.0 used 0.76 directly, which only shows shafts when looking almost straight at the sun.
                "henyey_greenstein_g": {"air": {"henyey_greenstein_g": round(0.72 * opts["VL_MIE_G"], 3)},
                                        "water": {"henyey_greenstein_g": 0.66}},
            },
        },
    }


def build_local_lighting(opts):
    warm = hexc(blackbody_srgb(opts["BLOCK_LIGHT_TEMP"]))
    point = {b: {"light_color": warm, "light_type": "point_light"}
             for b in ("minecraft:torch", "minecraft:lantern", "minecraft:candle")}
    static = {b: {"light_color": warm, "light_type": "static_light"}
              for b in ("minecraft:glowstone", "minecraft:lit_pumpkin", "minecraft:lit_redstone_lamp",
                        "minecraft:campfire", "minecraft:shroomlight")}
    return {"format_version": "1.21.120", "minecraft:local_light_settings": {**point, **static}}


def build_misc():
    shadows = {"format_version": "1.21.80", "minecraft:shadow_settings": {"shadow_style": "soft_shadows"}}
    # Aurora's fallback without a specular map: rough dielectric (smoothness 0), no emission, no SSS
    mers = [0.0, 0.0, 255.0, 0.0]
    pbr = {"format_version": "1.21.40", "minecraft:pbr_fallback_settings": {
        k: {"global_metalness_emissive_roughness_subsurface": mers} for k in ("blocks", "actors", "particles", "items")}}
    return shadows, pbr


# ------------------------------------------------------------------------------------------- main
def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "bedrock", "vv_pack"))
    a = ap.parse_args()
    opts = aurora_defaults()
    data, renderer = bake_sky(opts)
    keys = key_times()
    vanilla = json.load(open(os.path.join(ROOT, "tests", "bedrock", "vanilla_vv_identifiers.json")))["files"]

    for d in ("atmospherics", "color_grading", "lighting", "water", "fogs", "shadows", "pbr", "local_lighting"):
        shutil.rmtree(os.path.join(a.out, d), ignore_errors=True)

    count = 0
    for path, ident in sorted(vanilla.items()):
        kind = path.split("/")[0]
        s = stem(path, kind)
        if kind == "lighting":
            if s == "nether":
                obj = build_lighting_dimension(ident, "nether")
            elif s == "end":
                obj = build_lighting_dimension(ident, "end")
            else:
                obj = build_lighting(data, opts, ident, FILE_CLIMATE.get(s, "default"), keys)
        elif kind == "atmospherics":
            if s in NETHER:
                obj = build_atmosphere_nether(ident, s)
            elif s == "end":
                obj = build_atmosphere_end(ident)
            else:
                obj = build_atmosphere(data, opts, ident, FILE_CLIMATE.get(s, "default"), keys)
        elif kind == "color_grading":
            obj = build_grading(opts, ident, FILE_CLIMATE.get(s, "default"))
        elif kind == "water":
            obj = build_water(opts, ident)
        else:
            continue
        write(os.path.join(a.out, path), obj)
        count += 1

    write(os.path.join(a.out, "fogs", "default_fog_setting.json"), build_default_fog(opts))
    # Data-default fog layer (Fog in Resource Packs: "Data Default"). 34 vanilla biomes, plains and forest among
    # them, have no volumetric settings of their own and fall through to this layer; without it they used the
    # engine's built-in values and Aurora's light shafts never appeared (in-game report, v1.0.0).
    write(os.path.join(a.out, "biomes_client.json"),
          {"biomes": {"default": {"fog_identifier": "minecraft:fog_default"}}})
    write(os.path.join(a.out, "local_lighting", "local_lighting.json"), build_local_lighting(opts))
    shadows, pbr = build_misc()
    write(os.path.join(a.out, "shadows", "global.json"), shadows)
    write(os.path.join(a.out, "pbr", "global.json"), pbr)

    # bake record (for the test report / reproducibility)
    rec = {"renderer": renderer, "tilt_deg": TILT_DEG, "samples": SAMPLES,
           "noon_sun_rgb": [round(float(x), 4) for x in data[0, 0, :3]],
           "noon_sun_bedrock_lux": round(lum(data[0, 0, :3]) * BEDROCK_LIGHT_SCALE, 2),
           "midnight_moon_bedrock_lux": round(lum(data[1, (SAMPLES - 1) // 2, :3]) * BEDROCK_LIGHT_SCALE, 4),
           "sunset_sun_rgb255": rgb255(data[0, int(0.245 * (SAMPLES - 1)), :3]),
           "noon_zenith_rgb255": rgb255(data[2, 0, :3]), "keyframes_per_track": len(keys)}
    os.makedirs(os.path.join(ROOT, "tests", "results"), exist_ok=True)
    write(os.path.join(ROOT, "tests", "results", "bedrock_sky_bake.json"), rec)
    print(f"{count} vanilla VV configs overridden + fog/local lighting/shadows/pbr -> {os.path.relpath(a.out, ROOT)}")
    print("bake:", json.dumps(rec))


if __name__ == "__main__":
    main()
