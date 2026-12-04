# Performance profiles

> **No frame rates have been measured.** The pack has not run inside Minecraft yet; see TEST_REPORT.md.
> The tables below come from the shader source and buffer formats (sample counts and memory). They are
> **estimates of relative cost**, not benchmarks. The profiles are starting points to retune once in-game
> timings exist.

## Profile contents

| Setting | LOW | **MEDIUM (default)** | HIGH | ULTRA |
|---|---|---|---|---|
| Shadow map | 1024², 64 m | 1536², 96 m | 2048², 128 m | 4096², 192 m |
| Shadow filter / taps | PCF / 4 | PCF / 8 | PCSS / 12 | PCSS / 24 |
| Contact + coloured shadows | off | on | on | on |
| Volumetric light | ¼ res, 6 steps | ½ res, 10 steps | ½ res, 16 steps | full res, 24 steps |
| Water waves | 4 | 6 | 9 | 12 |
| Water displacement / detail normals | off / on | on / on | on / on | on / on |
| Water reflections | sky only | SSR 12 steps | SSR 24 steps | SSR 48 steps |
| SSR on glossy blocks | off | on | on | on |
| Caustics | off | on | on | on |
| Ambient occlusion | vanilla only | SSAO 6 | SSAO 8 | SSAO 12 |
| Clouds | 2D | volumetric 8 / 2 light | volumetric 16 / 3 | volumetric 24 / 4 |
| Atmosphere LUT steps | 6 | 8 | 12 | 16 |
| TAA | off | on | on | on |
| POM | off | off | off | on (32 samples) |


## Where the GPU time goes (per pixel, approximate texture fetches)

| Pass | LOW | MEDIUM | ULTRA | Notes |
|---|---|---|---|---|
| Volumetric light (composite1) | 6 × 1/16 ≈ 0.4 | 10 × 1/4 = 2.5 | 24 × 1 = 24 | shadow-map fetches, which dominate on weak GPUs |
| Shadow filtering (deferred) | 4 | 8 (+ contact ≤ 10) | 24 + PCSS blocker search | only for lit, non-sky pixels |
| SSAO (deferred) | 0 | 6 | 12 | |
| Clouds (deferred, sky pixels) | 1 (2D) | 8 × (1 + 2) | 24 × (1 + 4) | only where sky is visible |
| Water SSR (composite) | 0 | ≤ 12 + 5 | ≤ 48 + 5 | only on water/glossy pixels |
| TAA + bloom + final | ~10 | ~20 | ~20 | fixed cost |

Rules of thumb that follow from this:

- **Volumetric light is the most expensive single option at high settings.** Its cost scales with
  `VL_STEPS / VL_RESOLUTION²`. On an MX350, keep `VL_RESOLUTION` at ½ or ¼.
- **Shadow resolution mostly costs memory and shadow-pass vertex work.** `shadowDistance` decides how much
  geometry is drawn into the shadow map: halving it roughly quarters the shadow-pass geometry.
- Volumetric clouds cost a lot when much of the screen is sky. Switching to 2D clouds (`CLOUDS=1`) is the
  next lever after VL.

## Video memory (estimated from buffer formats)

| Item | 1280×720 | 1920×1080 |
|---|---|---|
| 8 colour buffers (6 × 8 B + 2 × 4 B per pixel) | 51 MB | 116 MB |
| Iris ping-pong alternates (worst case: all buffers) | +51 MB | +116 MB |
| Depth buffers (3 × 4 B) | 11 MB | 25 MB |

| Shadow map | 1024² | 1536² | 2048² | 4096² |
|---|---|---|---|---|
| shadowtex0 + shadowtex1 + shadowcolor0 (≈ 12 B / texel) | 13 MB | 28 MB | 50 MB | 201 MB |

On a 2 GB card, Minecraft's chunk meshes and texture atlases also need several hundred MB. That is why ULTRA's
4096² shadow map is **not** recommended on 2 GB GPUs, and why MEDIUM uses 1536².

## Suggested first steps if MEDIUM is too slow on an MX350

1. *Volumetrics → Resolution* = ¼, or turn volumetric light off.
2. *Sky → Clouds* = 2D.
3. *Shadows → Resolution* = 1024 and *Distance* = 64.
4. *Water → Reflections* = sky only.
5. *Lighting → Ambient occlusion* = vanilla.

Keep TAA on if possible: the volumetrics, SSAO and shadow filtering use few samples per frame and rely on TAA to
accumulate them. Without TAA they look noisier.
