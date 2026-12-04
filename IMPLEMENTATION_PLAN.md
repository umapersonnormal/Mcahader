# Aurora Realism — Implementation Plan

Target: Minecraft Java 1.21.11 · Fabric · Iris 1.10.x · Sodium 0.8.x · OpenGL / GLSL `#version 330 compatibility` · LabPBR 1.3.

## 1. Rendering architecture (Iris pipeline)

Iris runs the programs in this order each frame (only the ones we ship are listed):

```
shadow (shadow map: terrain, entities, translucents)
prepare                                    -> sky-view LUT (atmosphere) into colortex3
gbuffers_skybasic / gbuffers_skytextured   -> discarded (sky is drawn in deferred)
gbuffers_terrain / block / entities        -> G-buffer (albedo, normal, lightmap, LabPBR specular)
gbuffers_hand, textured, basic, spidereyes,
beaconbeam, armor_glint                    -> forward-lit, flagged "already lit" in colortex1
deferred                                   -> SSAO + PBR lighting + shadows + sky + clouds  (HDR into colortex0)
gbuffers_water (all translucent terrain)   -> translucent albedo (colortex4) + normal/material (colortex5)
gbuffers_weather                           -> forward-lit rain/snow
composite                                  -> water & glass: refraction (Snell), Beer–Lambert absorption,
                                              SSR + sky fallback, Fresnel, sun specular; fog / underwater fog
composite1 (scale.composite1 = VL res)     -> volumetric light raymarch (shadow map, Rayleigh+Mie, HG phase)
composite2                                 -> depth-aware upsample + apply volumetrics
composite3                                 -> TAA (reprojection + neighbourhood clamp) -> history colortex7
composite4                                 -> optional DOF / motion blur
composite5 (scale 0.5)                     -> bloom gather from colortex0 mip chain
final                                      -> bloom combine, exposure, tonemap, grading, vignette, CA, dither
```

### Buffers

| Buffer      | Format   | Content                                                                  |
|-------------|----------|--------------------------------------------------------------------------|
| colortex0   | RGBA16F  | albedo (gbuffers) → HDR scene (deferred and later)                       |
| colortex1   | RGBA16   | octahedral normal (xy), packIdLight = id + blockLM·16 + skyLM·1024 (z), 1 (w) |
| colortex2   | RGBA8    | raw LabPBR specular (smoothness, F0/metal, porosity/SSS, emission)       |
| colortex3   | RGBA16F  | sky-view LUT 192×96 (top-right, from prepare) + half-res bloom (lower-left quarter), not cleared |
| colortex4   | RGBA8    | translucent albedo + alpha                                               |
| colortex5   | RGBA16   | translucent normal (xy), packIdLight (z), 1 (w) — blending disabled      |
| colortex6   | RGBA16F  | volumetric in-scatter (rgb) + transmittance (a) (scaled region)          |
| colortex7   | RGBA16F  | TAA history (rgb) + adapted log2 luminance for auto exposure (a), not cleared |
| shadowtex0/1| depth    | all casters / opaque casters                                             |
| shadowcolor0| RGBA8    | translucent tint (rgb), alpha 1.0 = water marker                          |

### Key techniques

* **Shadows** – distorted shadow map (`shadowDistance` + `shadowMapResolution` options), Vogel-disk PCF (per-pixel rotation)
  with optional PCSS blocker search, normal-offset + slope bias, screen-space contact shadows,
  coloured translucent shadows, water-depth-aware sunlight absorption.
* **Caustics** – derived from the analytic wave field: the sun is refracted through the wave normal at
  three nearby points and the area ratio of the refracted triangle gives the focusing factor (stable, no flicker).
* **Water** – sum of Gerstner waves (directions spread around a wind direction, geometric wavelength series,
  per-wave phase speed from deep-water dispersion ω = √(g·k)), analytic normals + detail noise;
  small vertex displacement on surface vertices. Snell refraction, Beer–Lambert absorption + in-scatter,
  Schlick Fresnel (n = 1.333), SSR with binary refinement and sky fallback occluded by skylight.
* **Atmosphere** – single-scattering Rayleigh + Mie integration with analytic (Chapman-approx.)
  optical depth toward the sun; sun disc with limb darkening; moon with phase; stars; 2D/volumetric clouds.
* **Volumetric light** – raymarch from camera to surface in world space, sampling the shadow map at every
  step (dithered + TAA-accumulated), Rayleigh + Henyey-Greenstein Mie phase, height-based density,
  water-specific coefficients underwater.
* **PBR** – LabPBR 1.3 decode (DirectX normals, perceptual smoothness, F0 / hardcoded metals 230–237 with
  conductor Fresnel, albedo-metal 255, porosity, SSS, emission), GGX/Smith/Schlick BRDF with energy-
  conserving diffuse weighting, optional POM using the height channel.
* **Post** – TAA, bloom from mip chain, AgX / ACES (fit) / Lottes / Reinhard–Jodie tonemapping, exposure (manual + eye-adaptation),
  colour grading, vignette, optional DOF / motion blur / chromatic aberration.

## 2. Files

* `shaderpack/shaders/lib/` — `settings.glsl` (all options), `buffers.glsl` (buffer format directives),
  `common.glsl` (uniforms, encodings, noise, TAA jitter, helpers), `atmosphere.glsl`, `clouds.glsl`, `waves.glsl`,
  `pbr.glsl`, `shadows.glsl`, `lighting.glsl`, `ssr.glsl`, and the shared gbuffers bodies
  `gbuffers_solid.glsl` (terrain/block/entities), `gbuffers_translucent.glsl` (water/glass),
  `gbuffers_forward.glsl` (hand, particles, weather, emissive/overlay programs), `fullscreen.vsh.glsl`
* thin program files `gbuffers_*.vsh/.fsh` (19 programs), `shadow.*`, `prepare.*`, `deferred.*`, `composite*.*`, `final.*`
* `shaders.properties`, `block.properties`, `lang/en_US.lang` (generated by `tools/gen_lang.py`),
  `textures/noise.png` (generated by `tools/gen_noise.py`)

## 3. Validation strategy

1. `tools/validate_shaders.py` — resolves `#include`, emulates Iris macros, compiles every program
   under every profile with **glslangValidator** *and* with the **Mesa** OpenGL 4.6 compatibility driver
   (real driver compiler + linker via Xvfb/llvmpipe).
2. `tests/offline_render.py` — runs the full-screen passes (prepare, deferred, composite, composite1–3, 5, final)
   on Mesa with ray-cast synthetic G-buffers and shadow map to produce preview images for visual sanity checks.
3. `tools/validate_resourcepack.py` — sizes, names, LabPBR channel ranges.
4. In-game runtime testing — **requires the user's Windows machine** (Mojang/Modrinth hosts are not reachable
   from the build container).

## 4. Profiles

LOW / MEDIUM (default, tuned for MX350) / HIGH / ULTRA — see `documentation/PERFORMANCE.md`.

## 5. Tessellation — investigated, not used

Iris supports tessellation control/evaluation stages (`.tcs`/`.tes`). It was considered for water displacement
and rejected for this release:

* Sodium submits terrain as one quad per visible block face. Tessellating every water face to get real wave
  geometry multiplies vertex work across the whole chunk mesh. That is the opposite of what a 2 GB MX350 (the
  default target) can afford.
* Displaced geometry would also have to be matched in the shadow pass and the translucent depth buffer, or
  refraction and SSR would sample mismatched depths.
* The visual gain over per-pixel Gerstner normals is mostly in silhouettes at grazing angles.

Instead, water uses analytic Gerstner normals per pixel plus a small, clamped vertex displacement
(`WATER_DISPLACEMENT`) that keeps the surface inside its block, which is meant to avoid gaps against the shore (to be confirmed in game).
Tessellation remains a candidate for a future ULTRA-only option, to be added after in-game profiling.

## 6. Dependency versions (as researched during development)

The build container cannot reach Modrinth or Mojang, so versions were checked through web search only:

* **Iris 1.10.8** (requested): a release for 1.21.11 could not be confirmed; 1.10.7 was the newest found.
  The pack uses no feature newer than the Iris 1.7–1.10 line (custom images, compute shaders and the like are
  not used), so any 1.10.x for 1.21.11 is expected to work.
* **Sodium 0.8.14** (requested): only found as a beta (`0.8.14-beta.1`); 0.8.13 was the newest stable.
  The shaderpack does not interact with Sodium directly; Iris is the interface.
* **Fabric Loader**: use the latest stable offered by the official installer for 1.21.11 (0.18.x at the time).
* **Resource pack format**: the pack declares 75 (researched as the 1.21.11 value), with `min_format`/`max_format` and a legacy `pack_format`.
  If Minecraft shows the pack as "made for a different version", only `pack.mcmeta` needs editing.
