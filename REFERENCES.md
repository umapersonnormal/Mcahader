# References

Techniques and constants used in Aurora Realism, and where they come from. All code in this repository was
written for this project; no code was copied from other shaderpacks.

Where a constant was reproduced from memory of the cited source rather than checked against it during
development, it is marked *(from memory, to verify)*. The build container had only limited web access.

## Platform and formats

- **Iris shader documentation and the OptiFine-compatible format:** program names, `RENDERTARGETS`, buffer
  directives, `scale.*`, `separateAo`, uniforms such as `hasSkylight`/`hasCeiling`.
  Sources: https://shaders.properties/ and https://github.com/IrisShaders/ShaderDoc
- **LabPBR 1.3 material standard:** channel layout, DirectX normal convention, F0 range 0–229, hard-coded metal
  ids 230–237 and 255, porosity/SSS split at 64/65, emission 255 = none.
  Source: https://shaderlabs.org/wiki/LabPBR_Material_Standard
- **LabPBR hard-coded metal N/K values** (iron, gold, aluminium, chrome, copper, lead, platinum, silver), in
  `lib/pbr.glsl` *(from memory of the LabPBR table, to verify)*.
- **Minecraft 1.21.11 resource pack format 75** with `min_format`/`max_format`, researched via web search.
  Source: https://minecraft.wiki/w/Pack_format
- **Iris, Sodium and Fabric versions:** see IMPLEMENTATION_PLAN.md §6. Sources: https://modrinth.com/mod/iris,
  https://modrinth.com/mod/sodium and https://fabricmc.net/use/installer/

## Atmosphere and sky

- Bruneton & Neyret, "Precomputed Atmospheric Scattering", EGSR 2008: Rayleigh/Mie/ozone coefficients and
  the planet model.
- Hillaire, "A Scalable and Production Ready Sky and Atmosphere Rendering Technique", EGSR 2020: the sky-view
  LUT parametrisation and the idea of a coarse multiple-scattering term.
- Schüler, "An Approximation to the Chapman Grazing-Incidence Function for Atmospheric Scattering",
  GPU Pro 3, 2012: the Chapman approximation for optical depth.
- Cornette & Shanks, 1992 phase function; Henyey & Greenstein, 1941 phase function.
- Neckel & Labs, 1994: solar limb darkening. A per-channel power law μ^α (α = 0.397/0.503/0.652) approximates it
  *(exponents from memory, to verify)*.

## Clouds

- Schneider & Vos, "The Real-Time Volumetric Cloudscapes of Horizon Zero Dawn", SIGGRAPH 2015: coverage and
  erosion shaping, the "powder" term and dual-lobe HG.
- Hillaire, "Physically Based Sky, Atmosphere and Cloud Rendering in Frostbite", SIGGRAPH 2016: Beer–Lambert
  light marching and energy-conserving integration of the in-scatter over a step.

## Water

- Tessendorf, "Simulating Ocean Water", SIGGRAPH course notes 2001: deep-water dispersion ω = √(g·k).
- Fréchot / GPU Gems 1 ch. 1 (Finch, "Effective Water Simulation from Physical Models"): the Gerstner wave
  sum and analytic normals.
- Evan Wallace, "Rendering Realtime Caustics in WebGL", 2016: caustic intensity from the area ratio of
  refracted triangles.
- Pure-water absorption, Pope & Fry 1997: the red ≫ green > blue ordering of the default absorption
  coefficients. The values were tuned artistically for Minecraft scale.

## Shading

- Walter et al., "Microfacet Models for Refraction through Rough Surfaces", EGSR 2007: the GGX distribution.
- Heitz, "Understanding the Masking-Shadowing Function in Microfacet-Based BRDFs", JCGT 2014: height-correlated
  Smith visibility.
- Karis, "Real Shading in Unreal Engine 4", SIGGRAPH 2013: the split-sum ambient specular.
- Lazarov, "Getting More Physical in Call of Duty: Black Ops II", 2013: the analytic environment BRDF
  approximation `envBRDFApprox`.
- Fresnel for conductors with complex IOR: the standard (n, k) formulation.

## Shadows and AO

- "Percentage-Closer Soft Shadows", Fernando, NVIDIA 2005.
- Vogel / golden-angle spiral sampling for the PCF and SSAO kernels.
- Normal-oriented hemisphere SSAO in view space, with a range check (the classic Crytek/Bavoil SSAO lineage).
- Jimenez, "Next Generation Post Processing in Call of Duty: Advanced Warfare", 2014: interleaved gradient noise.

## Anti-aliasing and post

- Karis, "High Quality Temporal Supersampling", SIGGRAPH 2014: TAA with variance/YCoCg neighbourhood clipping.
- Salvi, "An Excursion in Temporal Supersampling", GDC 2016: variance clipping.
- Catmull-Rom 5-tap history filtering (Jimenez / Drobot).
- AMD FidelityFX CAS: the contrast-adaptive sharpening weight shape (reimplemented, simplified).
- **AgX:** Troy Sobotka's AgX; inset/outset matrices and log2 range [−12.47393, 4.026069]. Sigmoid polynomial
  from Benjamin Wrensch, "Minimal AgX Implementation", 2023 *(from memory, to verify)*.
- **ACES fitted:** Stephen Hill's RRT+ODT fit (the "BakingLab" matrices and rational fit)
  *(from memory, to verify)*.
- **Lottes:** Timothy Lottes, "Advanced Techniques and Optimization of HDR Color Pipelines", GDC 2016
  (a=1.6, d=0.977, hdrMax=8, midIn=0.18, midOut=0.267).
- Reinhard et al. 2002, with Jodie's luminance/RGB blend variant.
- Blackbody colour temperature: Tanner Helland's curve fit of blackbody RGB, 2012 ("How to Convert Temperature
  (K) to RGB"); the coefficients are in `lib/common.glsl` *(from memory, to verify)*.

## Bedrock Edition (Vibrant Visuals)

- Microsoft, Minecraft Creator documentation (source: https://github.com/MicrosoftDocs/minecraft-creator):
  - Vibrant Visuals Resource Packs (manifest `pbr` capability, `min_engine_version`);
  - Light Sources (`lighting/global.json`, `local_lighting`, `pbr/global.json`);
  - Atmospheric Effects;
  - Color Grading and Tone Mapping;
  - Water Effects;
  - Volumetric Fog and Light Shafts, and Fog in Resource Packs (`henyey_greenstein_g`, fog stack);
  - Shadows;
  - Subsurface Scattering;
  - Biome Customization (vanilla per-biome precedence since 1.21.90, non-blendable values);
  - Key Frame JSON Syntax;
  - Texture Set JSON (layers, invalid-texture-set rules).
- Mojang, bedrock-samples (https://github.com/Mojang/bedrock-samples) @ 15701fa9c13923f12662984c32c124327e40e3d3.
  Only **names** were used: VV config paths, their identifiers, client-biome references and block texture
  paths (`tests/bedrock/*`). No values or files were copied (the repository is "all rights reserved").
- CubeIR, Vanilla RTX (https://github.com/CubeIR/Vanilla-RTX). Its heightmaps and hand-made normal maps were
  analysed locally to measure the Bedrock normal-map convention (DirectX). None of its files are included.
- Tanner Helland, blackbody RGB fit: the same curve as `lib/common.glsl`, used for block-light colour.
