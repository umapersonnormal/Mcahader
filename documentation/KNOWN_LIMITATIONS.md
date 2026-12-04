# Known limitations

## Not yet verified in game

The whole pack has been compiled, statically checked and offline-rendered, but **never run inside Minecraft**
(see TEST_REPORT.md §6). Expect a first round of driver-specific fixes once it is.

## Specific issues and risks

| Item | Detail | Workaround / plan |
|---|---|---|
| Normal-map handedness | The bitangent is `cross(at_tangent.xyz, normal) · at_tangent.w`, the convention most Iris packs use. It was not checked against real terrain. | If bumps look inverted on some faces, flip the sign in `lib/gbuffers_solid.glsl` (`TBN`). |
| Sunset god rays are subtle | In the synthetic test scene, the sunset in-scatter reads as a warm glow with soft shafts rather than strong beams. | Raise *Volumetrics → Density* or *Morning fog*. |
| Puddle edges | A faint bright rim can follow puddle borders at close range. | Turn off *Materials → Rain puddles*. |
| Screen-space reflections | Only what is on screen can be reflected. Off-screen objects fall back to the sky/ground environment, which is the usual SSR limitation. | — |
| SSAO is not GI | Screen-space ambient occlusion darkens creases. It does not bounce light. | — |
| SSIL is experimental | One-bounce screen-space indirect light from last frame's image. It can lag behind fast camera motion or show screen-edge artefacts. Off by default. | Leave off unless you want to experiment. |
| No tessellation | Water silhouettes are flat at grazing angles. The waves are per-pixel normals plus a small vertex offset. | See IMPLEMENTATION_PLAN.md §5. |
| Water displacement | The surface vertex offset is clamped inside the block. Shore gaps should not appear, but this needs in-game confirmation. | Turn off *Water → Displacement*. |
| Nether / End | Code paths exist (`hasSkylight`, `hasCeiling`), but they were not render-tested. | — |
| DOF / motion blur / chromatic aberration | Compile-tested only. | Off by default. |
| No Distant Horizons support | LOD chunks are not shaded. | — |
| Volumetric clouds vs. terrain | Clouds are drawn at a fixed altitude (`CLOUD_ALTITUDE`, default 260) and do not interact with mountains above that height. | Raise the altitude. |
| Performance | No frame times have been measured. Profiles are estimates (PERFORMANCE.md). | Retune after in-game profiling. |
| Resource pack coverage | 80 common materials, not every block. Blocks without maps use the shader's defaults. | Extend `tools/gen_textures.py`. |
| Resource pack textures | Original procedural 64×64 textures. They are deliberately not copies of vanilla art, so blocks look different from vanilla. | Remove the PBR pack to keep vanilla albedo. |

## Bedrock Edition

- Bedrock cannot run this GLSL shaderpack. The Bedrock packs only configure Mojang's Vibrant Visuals renderer;
  see documentation/BEDROCK.md for the full mapping and its gaps.
- Not tested inside Bedrock. Nether/End settings are experimental.
- Air volumetric fog in the 55 vanilla biomes that define their own keeps the vanilla values; overriding them would
  also replace each biome's distance-fog colours. The other 34 (plains, forest, ocean, river...) use the pack's fog
  through `biomes_client.json` since v1.0.1.
- If Mojang adds new per-biome VV configs, biomes using them keep vanilla values until the pack is regenerated
  with an updated `tests/bedrock/vanilla_vv_identifiers.json`.

## Test-harness limitations (not pack bugs)

- The offline harness ray-casts a synthetic world in NumPy. It does not run the gbuffers or shadow
  **programs**, only the full-screen passes.
- Rendering all 12 scenes in one process can exceed the container's memory. Render scenes in separate
  processes.
