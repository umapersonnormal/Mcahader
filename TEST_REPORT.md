# Aurora Realism — Test Report

This report separates three kinds of evidence:

1. **Static validation:** the source, properties, menu and language file are parsed and cross-checked.
2. **Driver compilation:** every program is compiled and linked with two independent GLSL front-ends.
3. **Offline rendering:** the pack's own full-screen programs run on a real OpenGL driver over synthetic
   G-buffers.

**In-game testing inside Minecraft has not been done.** The build container has no display or GPU, and it
cannot download Minecraft, Fabric, Iris or Sodium. Every in-game item below is marked **PENDING**. Nothing in
this report says that the pack runs in Minecraft or reaches any frame rate.

Environment used:
- Ubuntu 24.04 container, Python 3, glslangValidator 15.1.0.
- Mesa 25.2.8 llvmpipe (LLVM 20.1.2), OpenGL 4.6 Compatibility Profile, via `moderngl` under Xvfb.
- `MESA_GL_VERSION_OVERRIDE=4.6COMPAT` is set so that `#version 330 compatibility` shaders (as Iris compiles
  them) are accepted.

Reproduce everything with:

```bash
xvfb-run -a python3 tools/validate_shaders.py
```

```bash
xvfb-run -a -s "-screen 0 1280x720x24" python3 tests/offline_render.py noon_lake
```

```bash
python3 tools/validate_resourcepack.py
```

```bash
python3 tools/build.py
```

---

## 1. Static validation — `tools/validate_shaders.py`  ✅ PASSED

The checks run on every invocation:

| Check | Result |
|---|---|
| Every program file is a known Iris program name, and each has both `.vsh` and `.fsh` | ✅ 29 programs |
| Each top-level `.fsh` declares `RENDERTARGETS` exactly once, with no duplicates | ✅ |
| Every `uniform` is in the known Iris/OptiFine uniform list | ✅ |
| Every option in `screen.*`, `sliders` and `profile.*` exists, and values are in each option's allowed list | ✅ |
| Every option is reachable from a menu screen; every sub-screen is defined | ✅ |
| Booleans are not sliders, and profiles set booleans without values | ✅ |
| All four profiles set the same option set | ✅ |
| **The MEDIUM profile equals the defaults**, so the default config is the MX350-oriented profile | ✅ |
| `lang/en_US.lang` has a name for every option and every screen | ✅ |
| `texture.noise` exists | ✅ |
| **Every option changes compiled code** (see below) | ✅ 95/95 |

**Option-effect check (no decorative options).** Each option is flipped to another allowed value on top of
two base configurations (defaults and all-features-on). Every program is then preprocessed with
`glslangValidator -E`, and the run fails unless at least one program's preprocessed code changes. There are
two exceptions:
- Options that only drive `shaders.properties`, such as `VOLUMETRIC_LIGHT` or `BLOOM`, which disable passes,
  and `VL_RESOLUTION`, which sets `scale.composite1`.
- Iris-read constants: `shadowMapResolution`, `shadowDistance` and `sunPathRotation`.

The per-option result, naming which program changes, is stored under `option_effect` in
`tests/results/shader_validation.json`. This proves that each option reaches shader code. It does **not**
prove that the visual effect is correct; that is what the offline renders and in-game tests are for.

## 2. Driver compilation  ✅ 1305 / 1305 PASSED

Each of the 29 programs is compiled with **glslangValidator** (vertex + fragment) and compiled **and linked**
with **Mesa** (a production OpenGL driver), under 15 configurations:

`defaults, profile_LOW, profile_MEDIUM, profile_HIGH, profile_ULTRA, all_on, all_off, debug_1, debug_2,
debug_5, debug_7, tonemap_1, tonemap_2, tonemap_3, clouds_planar`

That is 15 × 29 × 3 = **1305 checks: 1305 passed, 0 errors, 0 warnings.** Full results are in
`tests/results/shader_validation.json`.

Iris-provided macros (`MC_VERSION 12111`, `IRIS_VERSION 11008`, `MC_OS_WINDOWS`, the stage macro, etc.) are
injected the way Iris does.

What this does **not** cover:
- NVIDIA, AMD and Intel Windows drivers each have their own GLSL compiler. NVIDIA is usually more permissive
  than Mesa and AMD is sometimes stricter.
- Iris's own source transformations (its "patcher").
- Shader size and register limits on real GPUs.

## 3. Offline render harness — `tests/offline_render.py`  ✅ 12 / 12 scenes rendered, no NaN/Inf

The harness ray-casts a synthetic block world (grass terrain, a 6-block-deep pool, stone pillars, a leaf canopy
with gaps and a polished iron block) to produce G-buffers and a distorted shadow map. Their layouts match what
the gbuffers and shadow programs write. The harness then runs the pack's **real** programs on Mesa:
- prepare,
- deferred,
- composite,
- composite1 (scaled),
- composite2,
- composite3 (TAA, over several frames),
- composite5 (bloom, mipmapped),
- final.

Water normals come from running `lib/waves.glsl` on the GPU.

![renders](documentation/offline_renders.png)

| Scene | What it exercises | mean (8-bit) | HDR mean | NaN/Inf | Visual check |
|---|---|---|---|---|---|
| noon_lake | sky LUT, volumetric clouds, water SSR, refraction, absorption, caustics, metal block | 109.5 | 0.644 | 0/0 | ✅ plausible sky gradient, reflections of the pillars, refracted pool floor |
| afternoon_forest | sun shadows through the canopy, PCF, SSAO, foliage SSS | 92.0 | 0.554 | 0/0 | ✅ crisp shadows, soft edges |
| sunset_godrays | volumetric light behind the trees at sun elevation 6° | 85.9 | 0.693 | 0/0 | ⚠️ warm in-scatter and shadowed trunks read correctly, but the shafts are **subtle**: the scene reads more as a glow than as distinct beams |
| sunset_water | low-sun specular glint, warm atmosphere | 97.0 | 1.341 | 0/0 | ✅ |
| underwater | Snell's window, underwater fog/absorption, underwater shafts | 100.5 | 0.435 | 0/0 | ✅ |
| night_moon | moonlight, stars, night exposure | 33.0 | 0.002 | 0/0 | ✅ dark but readable |
| rain | rain fog, sun dimming, wetness, puddles | 110.8 | 0.179 | 0/0 | ⚠️ puddles visible in the distance; a faint bright rim follows the puddle edges in the foreground |
| dbg_norefl | `WATER_REFLECTIONS=0` (sky-only reflections) | 109.5 | 0.647 | 0/0 | ✅ differs from noon_lake: no pillar reflections |
| dbg_norefr | `WATER_REFRACTION` off | 110.4 | 0.640 | 0/0 | ✅ differs: undistorted pool floor |
| dbg_nossr_opaque | `SSR_OPAQUE` off | 109.4 | 0.642 | 0/0 | ✅ metal uses environment fallback |
| noon_lake_LOW | LOW profile | 110.4 | 0.568 | 0/0 | ✅ planar clouds, fewer waves, sky-only reflections |
| noon_lake_ULTRA | ULTRA profile | 110.3 | 0.683 | 0/0 | ✅ |

Metrics are in `tests/results/offline_render_metrics.json` and images in `tests/renders/`. "Visual check" means
the images were inspected by eye during development.

Bugs this harness found and fixed:
- a dark full moon from a wrong phase formula;
- a shadow penumbra mis-scaled by the distortion (it now uses distort²/(1−D));
- speckled water SSR from hits behind other translucents;
- black metal sides from the below-horizon LUT (fixed with a ground-radiance environment);
- overly dense rain fog;
- blocky puddles;
- a GGX contour at puddle edges.

What the harness does **not** cover:
- real chunk meshes, Sodium and Iris buffer management;
- the gbuffers programs' interaction with Minecraft's vertex formats and atlases;
- entity, hand and particle rendering;
- the shadow pass itself (the harness builds the shadow map in NumPy);
- composite4 (DOF and motion blur, only compile-tested);
- the Nether and the End;
- per-frame temporal stability during camera motion.

Running all 12 scenes in **one** process hit the container's memory limit after 9 scenes, so the remaining
scenes were rendered in separate processes. This is a limitation of the harness, not of the pack.

## 4. Resource pack — `tools/validate_resourcepack.py`  ✅ PASSED

80 materials passed with 0 failures and 0 warnings (output: `tests/results/resourcepack_validation.txt`).
The validator checks:
- `pack.mcmeta` format 75;
- `texture.properties` contains `format=lab-pbr/1.3`, both in `assets/minecraft/optifine/` and at the pack root;
- every base texture has `_n` and `_s` companions;
- sizes and channel ranges against LabPBR 1.3 (F0 ≤ 229 or a metal id 230–255, porosity/SSS ranges, emission
  255 = none);
- tileable seams;
- a unit test confirming the normal maps follow the **DirectX (Y-down)** convention that LabPBR specifies.

Every texture is generated procedurally (`tools/gen_textures.py`); none is copied from Minecraft or another pack.

## 5. Packaging — `tools/build.py`  ✅ PASSED

| Zip | Files | Structure check |
|---|---|---|
| `AuroraRealism_Fabric_1.21.11.zip` | 78 | `shaders/` at zip root, required files present, **every `#include` resolves inside the zip**, CRC OK |
| `AuroraRealism_PBR_1.21.11.zip` | 245 | `pack.mcmeta` and `pack.png` at root, `texture.properties` declares LabPBR 1.3, every texture has `_n`/`_s`, CRC OK |

## 6. Bedrock Edition packs — `tools/bedrock/validate_bedrock.py`  ✅ PASSED (static only)

Bedrock cannot load GLSL. The Bedrock deliverables are Vibrant Visuals resource packs generated from this shader
(documentation/BEDROCK.md). What was checked, with the rules taken from Microsoft's Creator docs:

| Check | Result |
|---|---|
| Manifests: format 2, valid and unique UUIDs, `min_engine_version` ≥ 1.21.120, `pbr` capability, square icon | ✅ |
| 51 VV JSON files: strict JSON, allowed keys, documented value ranges, keyframe times in [0, 1] | ✅ |
| Documented non-blendable values agree in every file (orbital offset, tone-mapping operator) | ✅ |
| All 47 vanilla VV config paths overridden with the same identifier; all 40 identifiers referenced by vanilla client biomes defined | ✅ |
| 84 texture sets: colour present; normal/heightmap and MER/MERS exclusive; images in the same folder; channel counts; equal sizes; no texel both metal and SSS; unit normals; name exists in vanilla Bedrock (bedrock-samples @ 15701fa) | ✅ |
| Negative test: 6 injected faults (missing capability, keyframe time 1.5, 40 wave octaves, mixed tone mappers, changed identifier, normal + heightmap) | ✅ all 6 reported |
| `.mcpack` ×2 and `.mcaddon`: manifest and icon at the pack root, one folder per pack in the add-on, CRC OK | ✅ |

The sun, moon and sky keyframes were produced by **executing** `lib/atmosphere.glsl` on Mesa for 193 times of
day (`tests/results/bedrock_sky_bake.json`, preview `documentation/bedrock_keyframes.png`).

The Bedrock normal-map convention (DirectX, green = Y down) is not documented by Microsoft. It was measured from
the community pack Vanilla RTX, whose hand-made normal maps were tested in game. Against the matching heightmaps
(stonebrick, brick, iron_block), green correlates −0.91 to −0.96 with the OpenGL expectation, and red +0.81 to
+0.99 with −∂h/∂x.

**First in-game report (v1.0.0, Bedrock, Vibrant Visuals, from the user):**

| Symptom | Cause found in the generated data | Fix in v1.0.1 |
|---|---|---|
| Water far too blue | low particle concentrations, plus 35 % of the vivid vanilla biome water colour mixed in | chlorophyll 1.2, sediment 1.5, CDOM 0.8; biome colour 10.5 % |
| Water barely moves and looks like a static normal map | Aurora's world-space wavelengths copied literally: 3-block swells, a 44× finer octave stack, every octave slower (0.84) | frequency 0.9, ×1.18 per octave, 10 octaves, speed 2.2, ×1.04 per octave, smoother `sampleWidth` 0.9 |
| Image far too bright and white, colours not saturated | ACES operator, constant Rayleigh 6 (less blue), Mie haze at noon, sky colours at full value, sky light 1.0 | `generic` operator, gain 0.82, contrast ×1.10, saturation ×1.12, Rayleigh 10 by day, no Mie at noon, sky colours ×0.78, sky light 0.85 |
| No light shafts | 34 vanilla biomes (plains, forest, ocean, river…) have no volumetric fog of their own, and the pack's default fog was never activated; air phase g 0.76 is too forward-peaked | `biomes_client.json` default → `minecraft:fog_default`; density 0.06; g 0.55 (Aurora's effective Rayleigh+Mie g) |

v1.0.1 passes the same static validation, which now also checks `biomes_client.json`. **Re-test in game is
PENDING.** The fixes target the reported symptoms but are not yet confirmed visually.

**Not tested: anything else inside Bedrock.** That covers:
- pack import;
- `CONTENT_ERROR` lines in the content log;
- how the sky, water, fog, Nether and End look;
- normal-map orientation in game;
- performance.

## 7. In-game runtime tests — ⏳ PENDING (require Windows 11 + Minecraft 1.21.11)

These need the user's machine. Please report results with GPU, driver version, Iris version and the profile used.

| # | Test | Status |
|---|---|---|
| 1 | Pack appears in Iris's list and loads without a compile error popup / log error | PENDING |
| 2 | All four profiles load; switching profiles in game recompiles cleanly | PENDING |
| 3 | Each menu screen opens; every option label/tooltip shows (lang file) | PENDING |
| 4 | Normal-map handedness is correct (bumps not inverted) with the PBR pack, on all 4 face orientations | PENDING |
| 5 | Water: waves, displacement without gaps at shores, reflections, refraction, caustics, underwater fog | PENDING |
| 6 | God rays at sunrise/sunset in a forest, in a cave entrance, and underwater | PENDING |
| 7 | Shadows: no acne/peter-panning at default `SHADOW_BIAS`; contact shadows; coloured glass shadows | PENDING |
| 8 | Entities, hand, held items, particles, rain/snow, enchantment glint, beacon beam, block breaking | PENDING |
| 9 | Nether and End (`hasSkylight`/`hasCeiling` paths), lava, powder snow, blindness/darkness | PENDING |
| 10 | TAA stability while moving; no ghosting on hand/entities | PENDING |
| 11 | Frame time on GeForce MX350 2 GB for each profile (VRAM use at ULTRA 4096 shadow map) | PENDING |
| 12 | DOF / motion blur / chromatic aberration visuals (compile-tested only) | PENDING |
| 13 | Resource pack accepted by 1.21.11 without the "incompatible" warning (format 75) | PENDING |
| 14 | Bedrock: `.mcaddon` imports both packs; no `CONTENT_ERROR` in the content log with Vibrant Visuals on | PENDING |
| 15 | Bedrock: sky/sun/moon over a full day; cold, desert, swamp and pale garden biomes; Nether and End (experimental) | PENDING |
| 16 | Bedrock: texture-set normals not inverted; water waves, caustics, underwater fog and shafts | PENDING |
