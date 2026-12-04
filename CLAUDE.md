# CLAUDE.md — working on Aurora Realism

Guidance for anyone (human or AI agent) changing this repository.

## What this is

- `shaderpack/shaders/` is an Iris shaderpack for Minecraft Java 1.21.11 (Fabric + Iris + Sodium).
- `resourcepack/` is a generated LabPBR 1.3 resource pack.
- Release zips are built into `dist/` by `tools/build.py`.

## Hard rules

1. **Fabric + Iris + Sodium only.** Do not add OptiFine-only features (`uniform.*` expressions, `world-1/`
   folders), and do not target Forge, NeoForge, Oculus, Rubidium or Embeddium.
2. **Every option must do something.** `tools/validate_shaders.py` fails if flipping an option changes no
   program's preprocessed code. When you add an option, also:
   - add it to a `screen.*`;
   - add it to `sliders` if it is numeric;
   - add it to all four `profile.*` lines if it is a quality knob, keeping MEDIUM equal to the default;
   - regenerate the language file with `python3 tools/gen_lang.py`, after adding its text there.
3. **MEDIUM = defaults.** `lib/settings.glsl` defaults must equal `profile.MEDIUM`. This is the GeForce MX350
   2 GB target, and the validator enforces it.
4. **Honest reporting.** Never claim in-game behaviour or FPS that was not measured. Keep the in-game section of
   TEST_REPORT.md as PENDING until someone runs the pack in Minecraft. SSAO is *not* GI.
5. **Original assets only.** No vanilla or third-party textures. Textures come from `tools/gen_textures.py` and
   `tools/gen_noise.py`.

## Shader conventions

- Every program starts with `#version 330 compatibility` and includes `/lib/common.glsl`, which pulls in
  `settings.glsl` and `buffers.glsl`.
- `/* RENDERTARGETS: … */` goes **only in top-level `.fsh` files**, exactly once each, never in `lib/`.
- G-buffer encoding:
  - colortex1/5 `z` = `packIdLight(id, blockLM, skyLM)`, decoded with `unpackIdLight`;
  - normals are octahedral (`encodeNormal`/`decodeNormal`);
  - `w` is always 1 so blending cannot corrupt it.
- Material ids are the `MAT_*` constants in `lib/common.glsl`. Block ids are the `BLOCK_*` constants and must
  match `block.properties`.
- Forward-lit programs (hand, particles, translucent entities) output **lit** colour and flag `MAT_FORWARD` or
  `MAT_HAND`; `deferred.fsh` passes them through.
- Water and glass write colortex4/5 only. All their shading happens in `composite.fsh`.
- colortex3 holds the sky-view LUT (top-right, 192×96) **and** half-res bloom (lower-left quarter). Do not
  clear it.
- colortex7 is TAA history (rgb) plus adapted log-luminance (a). Do not clear it.
- Scaled passes: composite1 (`VL_RESOLUTION`) and composite5 (0.5) render into the lower-left part of their
  target. Readers must rescale UVs.
- Use `#ifdef`/`#if` on options. A float option cannot be used in `#if`; use a runtime `if`.

## Validate before committing

```bash
xvfb-run -a python3 tools/validate_shaders.py
```

This runs the static checks, the option-effect check, and glslang + Mesa compilation over 15 configs. It must
pass with 0 errors.

```bash
xvfb-run -a -s "-screen 0 1280x720x24" python3 tests/offline_render.py noon_lake underwater
```

Render a few scenes, one process for at most about 6 scenes, then inspect `tests/renders/*.png`.

```bash
python3 tools/validate_resourcepack.py
```

Run this after changing the resource pack.

```bash
python3 tools/build.py
```

This rebuilds both zips into `dist/` and verifies their structure.

Then update TEST_REPORT.md and PROGRESS.md with what actually changed and what was tested.

## Bedrock Edition

- `bedrock/` is **generated**: never edit it by hand. Change `tools/bedrock/*.py` or the shader/settings, then
  run `xvfb-run -a python3 tools/bedrock/build_bedrock.py`, which also runs `validate_bedrock.py` and refuses to
  package on any error.
- Keep every vanilla Vibrant Visuals config path and identifier overridden. The list is
  `tests/bedrock/vanilla_vv_identifiers.json`, which holds names only. Never copy Mojang values into the repo.
- All lighting files must share `orbital_offset_degrees`, and all colour-grading files the tone-mapping
  operator. The validator enforces both.
- Texture sets: Bedrock normals are DirectX (Y-down) with Z in blue; MERS = metal, emissive, roughness,
  subsurface.

## Where things live

| Topic | File |
|---|---|
| All options and defaults | `shaderpack/shaders/lib/settings.glsl` |
| Menu, profiles, pass toggles, buffer scale | `shaderpack/shaders/shaders.properties` |
| Atmosphere / sky LUT / sun, moon, stars | `lib/atmosphere.glsl`, `prepare.fsh` |
| Water waves, normals, caustics | `lib/waves.glsl`, `lib/gbuffers_translucent.glsl`, `composite.fsh` |
| PBR decode and BRDF | `lib/pbr.glsl` |
| Shadow distortion and filtering | `lib/shadows.glsl` (must match `shadow.vsh`) |
| Lighting model | `lib/lighting.glsl`, `deferred.fsh` |
| Volumetric light | `composite1.fsh` → `composite2.fsh` |
| TAA and exposure | `composite3.fsh`; tonemapping and grading in `final.fsh` |
