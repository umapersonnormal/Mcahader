# Aurora Realism — Implementation Plan

Target: Minecraft Java 1.21.11 · Fabric · Iris 1.10.x · Sodium 0.8.x · OpenGL / GLSL `#version 330 compatibility` · LabPBR 1.3.

## 1. Rendering architecture (Iris pipeline)

Iris runs the programs in this order each frame (only the ones we ship are listed):

```
shadow (shadow map: terrain, entities, translucents)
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
| colortex1   | RGBA16   | octahedral normal (xy), packed lightmap (z), material id (w)             |
| colortex2   | RGBA8    | raw LabPBR specular (smoothness, F0/metal, porosity/SSS, emission)       |
| colortex3   | RGBA16F  | bloom (half-res region)                                                  |
| colortex4   | RGBA8    | translucent albedo + alpha                                               |
| colortex5   | RGBA16   | translucent normal (xy), material id (z), packed lightmap (w)            |
| colortex6   | RGBA16F  | volumetric in-scatter (rgb) + transmittance (a) (scaled region)          |
| colortex7   | RGBA16F  | TAA history (not cleared)                                                |
| shadowtex0/1| depth    | all casters / opaque casters                                             |
| shadowcolor0| RGBA8    | translucent tint (rgb), alpha 1.0 = water marker                          |

### Key techniques

* **Shadows** – distorted shadow map (`shadowDistance` + `shadowMapResolution` options), rotated Poisson PCF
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
* **Post** – TAA, bloom from mip chain, AgX / ACES / Lottes tonemapping, exposure (manual + eye-adaptation),
  colour grading, vignette, optional DOF / motion blur / chromatic aberration.

## 2. Files

* `shaderpack/shaders/lib/` — `settings.glsl` (all options), `common.glsl`, `uniforms.glsl`, `encoding.glsl`,
  `noise.glsl`, `atmosphere.glsl`, `clouds.glsl`, `waves.glsl`, `pbr.glsl`, `shadows.glsl`, `lighting.glsl`,
  `ssr.glsl`, `gbuffers_main.glsl` (shared gbuffers vertex/fragment code via defines)
* thin program files `gbuffers_*.vsh/.fsh`, `shadow.*`, `deferred.*`, `composite*.*`, `final.*`
* `shaders.properties`, `block.properties`, `lang/en_US.lang`, `textures/noise.png`

## 3. Validation strategy

1. `tools/validate_shaders.py` — resolves `#include`, emulates Iris macros, compiles every program
   under every profile with **glslangValidator** *and* with the **Mesa** OpenGL 4.6 compatibility driver
   (real driver compiler + linker via Xvfb/llvmpipe).
2. `tests/offline_render.py` — runs the full-screen passes (deferred sky, water composite, VL, final)
   on Mesa with synthetic G-buffers to produce preview images for visual sanity checks.
3. `tools/validate_resourcepack.py` — sizes, names, LabPBR channel ranges.
4. In-game runtime testing — **requires the user's Windows machine** (Mojang/Modrinth hosts are not reachable
   from the build container).

## 4. Profiles

LOW / MEDIUM (default, tuned for MX350) / HIGH / ULTRA — see `documentation/PERFORMANCE.md`.
