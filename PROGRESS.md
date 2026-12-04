# Aurora Realism — Progress

Legend:
- ✅ implemented and verified as far as this environment allows (static, compile and offline render; see TEST_REPORT.md)
- 🧪 experimental
- ⚠️ implemented with a known issue
- ⏳ not done or pending

**Nothing has been run inside Minecraft yet.** Every ✅ below excludes in-game verification, which is pending
for the whole pack.

## Shaderpack

| Area | Status | Notes |
|---|---|---|
| Iris pipeline (shadow, prepare, gbuffers ×19, deferred, composite0–5, final) | ✅ | 29 programs, 1305/1305 compile/link checks |
| G-buffer layout and material ids (`block.properties`, 1.21.11 block names) | ✅ | |
| Sky: Rayleigh/Mie/ozone atmosphere → sky-view LUT | ✅ | |
| Sun disc (limb darkening), procedural moon with phases, stars | ✅ | |
| Clouds: volumetric (Beer–Lambert, powder, dual-lobe HG) / planar / off | ✅ | |
| Volumetric light: shadow-mapped raymarch, Rayleigh + Mie (HG / Cornette–Shanks), jitter + TAA, coloured shafts | ✅ | |
| Volumetric light: sunrise/sunset haze (`VL_MORNING_FOG`), underwater shafts, outside-shadow-map fallback | ✅ | shafts are subtle in the synthetic sunset scene; tune with `VL_DENSITY` |
| Water: Gerstner sum (4/6/9/12 waves), wind direction, deep-water dispersion, detail normals | ✅ | |
| Water: vertex displacement (clamped inside the block) | ✅ | gap-free shores need in-game confirmation |
| Water: Fresnel, SSR + sky fallback, Snell refraction, TIR, Beer–Lambert absorption + in-scatter | ✅ | |
| Water: analytic caustics (no flicker), underwater fog | ✅ | |
| Tessellation | ⏳ investigated, not used | reasons in IMPLEMENTATION_PLAN.md §5 |
| PBR: LabPBR 1.3 decode, GGX + Smith (height-correlated), conductor Fresnel for metals 230–237 | ✅ | |
| PBR: POM (height channel) | ✅ | off by default; on in ULTRA |
| Normal-map handedness (DirectX, BSL-style bitangent) | ⚠️ | correct by derivation, but **must be checked in game** (TEST_REPORT §6 #4) |
| Shadows: distorted map, hard/PCF/PCSS, coloured translucent, water-depth absorption, contact shadows | ✅ | |
| SSAO (labelled as AO, not GI) | ✅ | |
| SSIL (one-bounce screen-space indirect light) | 🧪 | off by default; uses last frame's TAA history |
| Subsurface scattering (foliage, LabPBR SSS) | ✅ | |
| Rain: wetness, puddles, rain fog, sun dimming | ⚠️ | faint bright rim at near puddle edges |
| Block light (blackbody temperature), hand-held light, emission | ✅ | |
| Nether/End handling (`hasSkylight`, `hasCeiling`) | ✅ code paths compile | not render-tested |
| TAA (Halton jitter, Catmull-Rom history, YCoCg clipping) + CAS sharpening | ✅ | temporal stability in motion not testable offline |
| Auto exposure, bloom (mip chain), AgX / ACES / Lottes / Reinhard–Jodie | ✅ | |
| White balance, saturation, contrast, vignette, film grain, dithering | ✅ | |
| DOF, motion blur, chromatic aberration | ✅ compile-tested | not render-tested offline |
| Profiles LOW / MEDIUM (= defaults, MX350 2 GB) / HIGH / ULTRA | ✅ | no FPS measured |
| Grouped menu, sliders, tooltips (en_US.lang), 8 debug views | ✅ | every option is verified to change compiled code |

## Resource pack

| Area | Status |
|---|---|
| 80 original procedural materials × (albedo, `_n`, `_s`), 64×64 | ✅ |
| LabPBR 1.3: `format=lab-pbr/1.3`, DirectX normals + AO + height, smoothness/F0/metals/porosity/SSS/emission | ✅ validated |
| pack.mcmeta format 75, pack.png, CC BY 4.0 | ✅ (in-game acceptance pending) |

## Bedrock Edition (Vibrant Visuals)

| Area | Status | Notes |
|---|---|---|
| GLSL shaderpack on Bedrock | ⏳ not possible | Bedrock only loads Mojang's compiled materials; injectors are unofficial and were not used |
| Sun/moon/sky keyframes computed by running Aurora's atmosphere GLSL | ✅ | 193 samples, 65 keyframes per track |
| 47 vanilla VV configs overridden (lighting, atmospherics, colour grading, water) with per-climate variations | ✅ static | |
| Fog (water and weather volumetrics, HG g), local light colours (3000 K), soft shadows, PBR fallback | ✅ static | 49 vanilla biome fogs keep their own *air* volumetrics |
| Nether / End lighting and atmosphere | 🧪 | undocumented engine behaviour; needs in-game tuning |
| 84 texture sets (MERS + DirectX normal) converted from the LabPBR pack | ✅ static | grass side not converted; F0, AO channel and POM have no Bedrock equivalent |
| `.mcpack` ×2 + `.mcaddon` | ✅ | v1.0.0 imported and run by the user |
| v1.0.1 fixes from the first in-game report (water colour/motion, over-bright washed-out image, missing shafts) | ⚠️ | re-test PENDING |

## Tooling and documentation

| Item | Status |
|---|---|
| `tools/validate_shaders.py`: static + option-effect + glslang + Mesa | ✅ |
| `tests/offline_render.py`: 12 scenes | ✅ |
| `tools/validate_resourcepack.py`, `tools/gen_textures.py`, `tools/gen_noise.py`, `tools/gen_lang.py` | ✅ |
| `tools/build.py`: both zips with structure verification | ✅ |
| `tools/bedrock/*`: converter, sky bake, VV generator, validator, `.mcpack`/`.mcaddon` builder | ✅ |
| README, CLAUDE, IMPLEMENTATION_PLAN, PROGRESS, TEST_REPORT, REFERENCES, documentation/* | ✅ |

## Next steps

1. Run the in-game checklist (TEST_REPORT.md §6) on Windows 11 with an MX350, and fix any driver-specific
   compile errors from Iris's log.
2. Verify normal-map handedness; flip the bitangent sign in `lib/gbuffers_solid.glsl` if bumps look inverted.
3. Measure frame times per profile and retune the defaults.
4. Strengthen sunset shafts, for example with a separate Mie density near the horizon, and remove the
   puddle-edge rim.
5. Consider tessellated water as an ULTRA-only option once profiling data exists.
