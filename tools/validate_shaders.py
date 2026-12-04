#!/usr/bin/env python3
"""Static + driver-level validation of the Aurora Realism shaderpack.

What it does
  1. Parses lib/settings.glsl options and shaders.properties (profiles, screens, sliders, program toggles).
  2. Checks consistency: every profile/screen/slider entry names a real option, every option is reachable
     from the menu, every option has a lang entry, RENDERTARGETS match the declared outputs, only known
     Iris program names are used, every sampler/uniform belongs to the documented Iris set.
  3. For every configuration (each profile + "all features on" + "all features off" + defaults) and every
     program, resolves #include the way Iris does (absolute paths from shaders/), applies the option values
     and compiles:
       * with glslangValidator (Khronos reference front-end), and
       * with Mesa (llvmpipe, OpenGL 4.6 compatibility profile) — real driver compile + vertex/fragment link —
         when run under Xvfb (`xvfb-run -a python3 tools/validate_shaders.py`).
Exit status is non-zero on any failure. A JSON summary is written to tests/results/shader_validation.json.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHADERS = ROOT / "shaderpack" / "shaders"
RESULTS = ROOT / "tests" / "results"

# Iris program names (subset relevant here) – https://shaders.properties/current/reference/programs/overview/
KNOWN_PROGRAMS = {
    "shadow", "prepare", "deferred", "final",
    "gbuffers_basic", "gbuffers_line", "gbuffers_textured", "gbuffers_textured_lit", "gbuffers_skybasic",
    "gbuffers_skytextured", "gbuffers_clouds", "gbuffers_terrain", "gbuffers_damagedblock", "gbuffers_block",
    "gbuffers_block_translucent", "gbuffers_beaconbeam", "gbuffers_entities", "gbuffers_entities_translucent",
    "gbuffers_entities_glowing", "gbuffers_armor_glint", "gbuffers_spidereyes", "gbuffers_hand",
    "gbuffers_weather", "gbuffers_water", "gbuffers_hand_water",
} | {f"composite{i if i else ''}" for i in range(0, 100)} | {f"deferred{i}" for i in range(1, 100)} \
  | {f"prepare{i}" for i in range(1, 100)}

# Uniforms/samplers this pack is allowed to use (OptiFine/Iris standard set + Iris extensions).
KNOWN_UNIFORMS = {
    "gbufferModelView", "gbufferModelViewInverse", "gbufferProjection", "gbufferProjectionInverse",
    "gbufferPreviousModelView", "gbufferPreviousProjection", "shadowModelView", "shadowModelViewInverse",
    "shadowProjection", "shadowProjectionInverse", "cameraPosition", "previousCameraPosition", "sunPosition",
    "moonPosition", "shadowLightPosition", "upPosition", "fogColor", "skyColor", "sunAngle", "frameTimeCounter",
    "frameTime", "rainStrength", "wetness", "viewWidth", "viewHeight", "aspectRatio", "near", "far",
    "nightVision", "blindness", "darknessFactor", "centerDepthSmooth", "eyeAltitude", "frameCounter",
    "worldTime", "moonPhase", "isEyeInWater", "heldBlockLightValue", "heldBlockLightValue2",
    "eyeBrightnessSmooth", "hasSkylight", "hasCeiling", "entityColor",
    "gtexture", "normals", "specular", "lightmap", "noisetex", "depthtex0", "depthtex1", "depthtex2",
    "shadowtex0", "shadowtex1", "shadowcolor0", "shadowcolor1",
} | {f"colortex{i}" for i in range(16)}

OPTION_DEFINE = re.compile(r"^(\s*)(//)?\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+([^\s/]+))?\s*(//.*)?$")
CONST_OPTION = re.compile(r"^\s*const\s+(int|float|bool)\s+(\w+)\s*=\s*([^;]+);\s*//\s*\[([^\]]+)\]")


# --------------------------------------------------------------------------------------------- options
def parse_options():
    opts = {}
    text = (SHADERS / "lib" / "settings.glsl").read_text()
    for line in text.splitlines():
        m = CONST_OPTION.match(line)
        if m:
            opts[m.group(2)] = {"kind": "const", "default": m.group(3).strip(), "values": m.group(4).split()}
            continue
        m = OPTION_DEFINE.match(line)
        if not m or m.group(3).startswith("AURORA_"):
            continue
        commented, name, value, comment = m.group(2), m.group(3), m.group(4), m.group(5) or ""
        vals = re.search(r"\[([^\]]+)\]", comment)
        if value is None:
            opts[name] = {"kind": "bool", "default": commented is None}
        elif vals:
            opts[name] = {"kind": "value", "default": value, "values": vals.group(1).split()}
    return opts


def apply_options(settings_text, config):
    out = []
    for line in settings_text.splitlines():
        m = CONST_OPTION.match(line)
        if m and m.group(2) in config:
            line = re.sub(r"=\s*[^;]+;", f"= {config[m.group(2)]};", line, count=1)
        else:
            m = OPTION_DEFINE.match(line)
            if m and m.group(3) in config:
                name = m.group(3)
                v = config[name]
                if isinstance(v, bool):
                    line = f"#define {name}" if v else f"//#define {name}"
                else:
                    line = f"#define {name} {v}"
        out.append(line)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------------------------- properties
def read_properties(path):
    """Java-properties style reader with line continuations; keeps #if blocks verbatim as comments."""
    lines, buf = [], ""
    for raw in path.read_text().splitlines():
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
            continue
        lines.append(buf + raw)
        buf = ""
    props = {}
    for l in lines:
        s = l.strip()
        if not s or s.startswith("#"):
            continue
        k, _, v = s.partition("=")
        props[k.strip()] = v.strip()
    return props


def parse_profiles(props, opts):
    profiles = {}
    for k, v in props.items():
        if not k.startswith("profile."):
            continue
        cfg = {}
        for tok in v.split():
            if "=" in tok:
                n, val = tok.split("=", 1)
                cfg[n] = val
            elif tok.startswith("!"):
                cfg[tok[1:]] = False
            else:
                cfg[tok] = True
        profiles[k.split(".", 1)[1]] = cfg
    return profiles


# --------------------------------------------------------------------------------------------- includes
def resolve(path, seen=None, depth=0):
    if depth > 32:
        raise RuntimeError("include depth exceeded")
    text = path.read_text()
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        m = re.match(r'^\s*#include\s+"([^"]+)"', line)
        if m:
            inc = m.group(1)
            target = SHADERS / inc.lstrip("/") if inc.startswith("/") else path.parent / inc
            if not target.exists():
                raise FileNotFoundError(f"{path.name}:{i}: include not found: {inc}")
            out.append(resolve(target, seen, depth + 1))
        else:
            out.append(line)
    return "\n".join(out)


def build_source(program_file, settings_override):
    src = resolve(program_file)
    settings_orig = resolve(SHADERS / "lib" / "settings.glsl")
    if settings_override is not None:
        src = src.replace(settings_orig, settings_override, 1)
    # Iris-provided macros (after the #version line)
    lines = src.splitlines()
    assert lines[0].startswith("#version"), f"{program_file.name}: #version must be the first line"
    stage = "MC_VERTEX_SHADER" if program_file.suffix == ".vsh" else "MC_FRAGMENT_SHADER"
    macros = ["#define MC_VERSION 12111", "#define MC_GL_VERSION 460", "#define MC_GLSL_VERSION 460",
              "#define IRIS_VERSION 11008", "#define MC_OS_WINDOWS", f"#define {stage}",
              "#define MC_RENDER_QUALITY 1.0", "#define MC_SHADOW_QUALITY 1.0"]
    return "\n".join([lines[0]] + macros + lines[1:]) + "\n"


# --------------------------------------------------------------------------------------------- static checks
def static_checks(opts, props, errors, warnings):
    programs = sorted({p.stem for p in SHADERS.glob("*.fsh")} | {p.stem for p in SHADERS.glob("*.vsh")})
    for p in programs:
        if p not in KNOWN_PROGRAMS:
            errors.append(f"unknown Iris program name: {p}")
        for ext in (".vsh", ".fsh"):
            if not (SHADERS / (p + ext)).exists():
                errors.append(f"program {p} is missing its {ext} file")

    # RENDERTARGETS vs outputs
    for f in SHADERS.glob("*.fsh"):
        text = f.read_text()
        m = re.search(r"/\*\s*RENDERTARGETS:\s*([0-9,\s]+)\*/", text)
        full = resolve(f)
        if f.stem == "final":
            continue
        if not m:
            errors.append(f"{f.name}: no RENDERTARGETS directive")
            continue
        targets = [int(x) for x in m.group(1).replace(" ", "").split(",") if x]
        if len(set(targets)) != len(targets):
            errors.append(f"{f.name}: duplicate render targets")
        if len(re.findall(r"RENDERTARGETS:", full)) != 1:
            errors.append(f"{f.name}: RENDERTARGETS must appear exactly once (got {len(re.findall('RENDERTARGETS:', full))})")

    # uniforms / samplers
    for f in list(SHADERS.glob("*.vsh")) + list(SHADERS.glob("*.fsh")):
        for name in re.findall(r"^\s*uniform\s+\w+\s+(\w+)", resolve(f), re.M):
            if name not in KNOWN_UNIFORMS:
                errors.append(f"{f.name}: uniform '{name}' is not a known Iris uniform")

    # properties ↔ options
    screens_opts = set()
    for k, v in props.items():
        if k == "screen" or k.startswith("screen.") and k != "screen.columns":
            for tok in v.split():
                if tok.startswith("[") or tok.startswith("<"):
                    continue
                screens_opts.add(tok)
                if tok not in opts:
                    errors.append(f"{k}: unknown option {tok}")
    for tok in props.get("sliders", "").split():
        if tok not in opts:
            errors.append(f"sliders: unknown option {tok}")
        elif opts[tok]["kind"] == "bool":
            errors.append(f"sliders: boolean option {tok} cannot be a slider")
    for name in opts:
        if name not in screens_opts:
            warnings.append(f"option {name} is not reachable from any menu screen")
    screen_names = {k.split(".", 1)[1] for k in props if k.startswith("screen.") and k != "screen.columns"}
    for k, v in props.items():
        if k == "screen" or k.startswith("screen."):
            for tok in re.findall(r"\[(\w+)\]", v):
                if tok not in screen_names:
                    errors.append(f"{k}: sub-screen [{tok}] is not defined")

    profiles = parse_profiles(props, opts)
    keys = None
    for pname, cfg in profiles.items():
        for n, v in cfg.items():
            if n not in opts:
                errors.append(f"profile {pname}: unknown option {n}")
            elif opts[n]["kind"] == "bool" and not isinstance(v, bool):
                errors.append(f"profile {pname}: {n} is boolean")
            elif opts[n]["kind"] != "bool" and isinstance(v, bool):
                errors.append(f"profile {pname}: {n} needs a value")
            elif opts[n]["kind"] != "bool" and v not in opts[n]["values"]:
                errors.append(f"profile {pname}: {n}={v} not in allowed values {opts[n]['values']}")
        keys = keys or set(cfg)
        if set(cfg) != keys:
            errors.append(f"profile {pname} sets a different option set than the others: {set(cfg) ^ keys}")
    # MEDIUM must equal defaults so the menu shows MEDIUM on first load
    if "MEDIUM" in profiles:
        for n, v in profiles["MEDIUM"].items():
            if n in opts and str(opts[n]["default"]).lower() != str(v).lower():
                errors.append(f"MEDIUM profile {n}={v} differs from default {opts[n]['default']}")

    # lang
    lang = (SHADERS / "lang" / "en_US.lang")
    if lang.exists():
        lt = lang.read_text()
        for name in opts:
            if f"option.{name}=" not in lt:
                errors.append(f"lang: missing option.{name}")
        for s in screen_names:
            if f"screen.{s}=" not in lt:
                errors.append(f"lang: missing screen.{s}")
    else:
        errors.append("lang/en_US.lang missing")

    # textures referenced by properties
    for k, v in props.items():
        if k.startswith("texture."):
            if not (SHADERS / v).exists():
                errors.append(f"{k}: file {v} not found")
    return profiles


# --------------------------------------------------------------------------------------------- compilers
def glslang_compile(src, stage):
    with tempfile.NamedTemporaryFile("w", suffix="." + stage, delete=False) as fh:
        fh.write(src)
        name = fh.name
    try:
        r = subprocess.run(["glslangValidator", "-S", stage, name], capture_output=True, text=True)
        ok = r.returncode == 0
        msg = (r.stdout + r.stderr).replace(name, "<src>")
        return ok, msg
    finally:
        os.unlink(name)


class MesaCompiler:
    def __init__(self):
        os.environ.setdefault("MESA_GL_VERSION_OVERRIDE", "4.6COMPAT")   # Iris uses compatibility-profile GLSL
        import moderngl  # noqa
        self.ctx = moderngl.create_standalone_context()
        self.renderer = self.ctx.info["GL_RENDERER"] + " / " + self.ctx.info["GL_VERSION"]

    def link(self, vsrc, fsrc):
        try:
            prog = self.ctx.program(vertex_shader=vsrc, fragment_shader=fsrc)
            prog.release()
            return True, ""
        except Exception as e:  # moderngl raises with the driver log
            return False, str(e)


# --------------------------------------------------------------------------------------------- option effect
IRIS_CONSTS = {"shadowMapResolution", "shadowDistance", "shadowDistanceRenderMul", "shadowIntervalSize",
               "sunPathRotation", "shadowHardwareFiltering", "noiseTextureResolution"}


def preprocess(src, stage):
    with tempfile.NamedTemporaryFile("w", suffix="." + stage, delete=False) as fh:
        fh.write(src)
        name = fh.name
    try:
        r = subprocess.run(["glslangValidator", "-E", "-S", stage, name], capture_output=True, text=True)
        # drop blank lines / #line markers so only real code is compared
        return "\n".join(l for l in r.stdout.splitlines() if l.strip() and not l.startswith("#line"))
    finally:
        os.unlink(name)


def option_effect_checks(opts, props_text, settings_text, base_configs, errors):
    """Every menu option must change the compiled code of at least one program (or be consumed by Iris /
    shaders.properties). An option is flipped to another allowed value on top of each base configuration and
    the preprocessed sources of all programs are compared."""
    files = sorted(list(SHADERS.glob("*.fsh")) + list(SHADERS.glob("*.vsh")))
    cache = {}

    def pp_all(cfg_key, cfg):
        if cfg_key not in cache:
            st = apply_options(settings_text, cfg)
            cache[cfg_key] = {f: preprocess(build_source(f, st), "vert" if f.suffix == ".vsh" else "frag")
                              for f in files}
        return cache[cfg_key]

    report = {}
    for name, o in sorted(opts.items()):
        if o["kind"] == "const":
            used = name in IRIS_CONSTS or any(name in f.read_text() for f in files)
            report[name] = "iris-const" if name in IRIS_CONSTS else ("used" if used else "UNUSED")
            if not used:
                errors.append(f"option {name} has no effect (const not read by Iris and not used in code)")
            continue
        if re.search(r"#\s*(if|ifdef|ifndef|elif)[^\n]*\b%s\b" % re.escape(name), props_text):
            report[name] = "shaders.properties"
            continue
        if o["kind"] == "bool":
            alt = not o["default"]
        else:
            alt = next(v for v in o["values"] if v != o["default"])
        found = False
        for bname, bcfg in base_configs.items():
            base = pp_all(bname, bcfg)
            flipped_cfg = dict(bcfg)
            cur = bcfg.get(name, o["default"])
            if o["kind"] == "bool":
                flipped_cfg[name] = not cur
            else:
                flipped_cfg[name] = alt if str(cur) != str(alt) else o["default"]
            st = apply_options(settings_text, flipped_cfg)
            for f in files:
                if preprocess(build_source(f, st), "vert" if f.suffix == ".vsh" else "frag") != base[f]:
                    report[name] = f"changes {f.name} ({bname})"
                    found = True
                    break
            if found:
                break
        if not found:
            report[name] = "UNUSED"
            errors.append(f"option {name} has no effect: flipping it changes no program's preprocessed code")
    return report


def number_lines(src):
    return "\n".join(f"{i:5d}  {l}" for i, l in enumerate(src.splitlines(), 1))


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    errors, warnings = [], []
    opts = parse_options()
    props = read_properties(SHADERS / "shaders.properties")
    profiles = static_checks(opts, props, errors, warnings)

    settings_text = resolve(SHADERS / "lib" / "settings.glsl")
    configs = {"defaults": {}}
    for pname, cfg in profiles.items():
        configs[f"profile_{pname}"] = cfg
    configs["all_on"] = {n: True for n, o in opts.items() if o["kind"] == "bool"}
    configs["all_on"].update({"CLOUDS": "2", "WATER_REFLECTIONS": "1", "AMBIENT_OCCLUSION": "1", "SHADOW_FILTER": "2"})
    configs["all_off"] = {n: False for n, o in opts.items() if o["kind"] == "bool"}
    configs["all_off"].update({"CLOUDS": "0", "WATER_REFLECTIONS": "0", "AMBIENT_OCCLUSION": "0", "SHADOW_FILTER": "0"})
    for dv in ("1", "2", "5", "7"):
        configs[f"debug_{dv}"] = {"DEBUG_VIEW": dv}
    for tm in ("1", "2", "3"):
        configs[f"tonemap_{tm}"] = {"TONEMAP": tm}
    configs["clouds_planar"] = {"CLOUDS": "1"}

    print("  checking that every option changes compiled code ...")
    effect = option_effect_checks(opts, (SHADERS / "shaders.properties").read_text(), settings_text,
                                  {"defaults": {}, "all_on": configs["all_on"]}, errors)
    n_unused = sum(1 for v in effect.values() if v == "UNUSED")
    print(f"  option effect: {len(effect) - n_unused}/{len(effect)} options verified to change code or Iris state")

    mesa = None
    if os.environ.get("DISPLAY"):
        try:
            mesa = MesaCompiler()
        except Exception as e:
            warnings.append(f"Mesa unavailable: {e}")
    else:
        warnings.append("No DISPLAY: skipping Mesa driver compile (run under xvfb-run)")

    programs = sorted({p.stem for p in SHADERS.glob("*.fsh")})
    summary = {"configs": {}, "mesa_renderer": mesa.renderer if mesa else None}
    total = failed = 0
    for cname, cfg in configs.items():
        settings = apply_options(settings_text, cfg) if cfg else None
        res = {}
        for prog in programs:
            entry = {}
            srcs = {}
            for ext, stage in ((".vsh", "vert"), (".fsh", "frag")):
                src = build_source(SHADERS / (prog + ext), settings)
                srcs[stage] = src
                ok, msg = glslang_compile(src, stage)
                total += 1
                entry[f"glslang_{stage}"] = ok
                if not ok:
                    failed += 1
                    errors.append(f"[{cname}] glslang {prog}{ext}:\n{msg.strip()[:2500]}")
            if mesa:
                ok, msg = mesa.link(srcs["vert"], srcs["frag"])
                total += 1
                entry["mesa_link"] = ok
                if not ok:
                    failed += 1
                    errors.append(f"[{cname}] mesa {prog}:\n{msg.strip()[:2500]}")
            res[prog] = entry
        summary["configs"][cname] = res
        status = "ok" if all(all(v for v in e.values()) for e in res.values()) else "FAIL"
        print(f"  {cname:18s} {len(res)} programs  {status}")

    summary["option_effect"] = effect
    summary["errors"] = errors
    summary["warnings"] = warnings
    summary["checks_total"] = total
    summary["checks_failed"] = failed
    (RESULTS / "shader_validation.json").write_text(json.dumps(summary, indent=2))
    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    print(f"\n{total - failed}/{total} compile/link checks passed, {len(errors)} errors, {len(warnings)} warnings"
          + (f" — driver: {mesa.renderer}" if mesa else ""))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
