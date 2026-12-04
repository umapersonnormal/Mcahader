# Compatibility

## Supported stack

| Component | Requested | What could be verified | Status |
|---|---|---|---|
| Minecraft Java | 1.21.11 | Block ids in `block.properties` use 1.21.x names; resource pack declares format 75 | in-game check PENDING |
| Fabric Loader | latest stable | Installer offers 0.18.x for 1.21.11 at the time of writing | — |
| Iris | **1.10.8** | A 1.10.8 release for 1.21.11 **could not be confirmed** by web search; 1.10.7 was the newest found | any 1.10.x for 1.21.11 is expected to work |
| Sodium | **0.8.14** | 0.8.14 was found only as **0.8.14-beta.1**; 0.8.13 was the newest stable | the pack does not talk to Sodium directly |
| Java | 21 | — | — |
| OpenGL | 3.3+ compatibility profile | Compiled and linked on Mesa 4.6 compatibility | NVIDIA, AMD and Intel Windows drivers PENDING |

The build container could not reach Modrinth or Mojang directly. Version facts were collected from web-search
results during development and may already be out of date. **Use whatever versions Modrinth lists for
1.21.11.** If a newer Iris or Sodium is available for 1.21.11, prefer it.

## Iris features used, and OptiFine-only features avoided

The pack uses only features that Iris documents. These are:
- program names;
- `RENDERTARGETS`;
- `colortexNFormat` / `Clear` directives;
- `scale.compositeN`;
- `blend.<program>.<buffer>`;
- `program.<name>.enabled`;
- `separateAo`;
- `texture.noise`;
- profiles, screens, sliders and `#if` blocks in `shaders.properties`;
- the uniforms `hasSkylight`, `hasCeiling`, `frameTime` and the standard set.

It does **not** use:
- OptiFine custom uniforms (`uniform.*=` expressions);
- the `shaders/world-1/` and `world1/` per-dimension folders, since dimensions are handled with uniforms;
- the OptiFine-only `#ifdef MC_GL_ARB_*` workarounds;
- Iris-only extensions such as custom images, compute passes or `iris.features.required`.

Avoiding those Iris-only extensions keeps the pack conservative across Iris versions.

`IRIS_VERSION` is never used to gate features.

## Not supported

- **OptiFine** and **Oculus/Forge/NeoForge**. The pack may partly work on OptiFine, but it was never designed
  or tested for it.
- **Distant Horizons / Voxy.** There are no `dh_*` programs, so LOD terrain is not shaded by the pack.
- **Rubidium / Embeddium.** These are Forge-side Sodium ports; use Sodium on Fabric.

## Other mods

The pack sets `particles.ordering=mixed`, so opaque particles are drawn before the deferred pass and translucent ones after translucent terrain (particles are lit in their own forward pass). Mods that add custom
rendering through Fabric's standard render types should work like vanilla entities. Mods that inject their own
shaders, such as some minimap or post-processing mods, may conflict with Iris itself, independently of this
pack.

## Resource packs

The shaderpack reads `normals` and `specular` atlases in **LabPBR 1.3** format. Any LabPBR 1.3 pack works.
Old-PBR or SEUS-format packs will look wrong, because their specular channels mean different things. Without a
PBR pack, the shaderpack falls back to:
- flat normals;
- a rough dielectric surface (F0 = 0.04);
- emission for blocks listed as emissive in `block.properties`, such as glowstone, lanterns and lava.

The *Materials → Default emission* option controls the emission fallback.
