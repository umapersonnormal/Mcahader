# Aurora Realism PBR — resource pack

Original, procedurally generated **LabPBR 1.3** materials for Minecraft Java **1.21.11**
(resource pack format 75). Every texture is produced by `tools/gen_textures.py`
(numpy + Pillow only, deterministic seeds derived from the texture name). Nothing is copied,
traced or derived from Mojang's textures or any other pack.

![contact sheet](resourcepack_preview.png)

The contact sheet shows, per material: albedo | `_n` RGB (X, Y-down, AO) | `_s` RGB
(smoothness, F0, porosity/SSS) | a software-lit 2×2 tiling decoded from the files exactly as a
LabPBR shader would (sun from the upper left). Tinted textures are shown with a plains tint.

## Layout

```
resourcepack/
  pack.mcmeta                                  min_format/max_format [75,0], pack_format 75
  pack.png                                     128×128 procedural icon
  texture.properties                           copy of the file below (some tools look here)
  README.txt                                   install notes + licence (CC BY 4.0)
  assets/minecraft/optifine/texture.properties format=lab-pbr/1.3   (the location Iris/OptiFine read)
  assets/minecraft/textures/block/<name>.png, <name>_n.png, <name>_s.png
```

## Regenerating

```bash
python3 tools/gen_textures.py --size 64        # default; writes resourcepack/, pack.png and the contact sheet
python3 tools/gen_textures.py --size 128       # sharper, 4× the VRAM
python3 tools/gen_textures.py --only stone,bricks --no-preview   # iterate on a few materials
python3 tools/gen_textures.py --list           # all material names
python3 tools/validate_resourcepack.py         # must print RESULT: PASSED (exit code 0)
```

A full 64 px run takes ~10 s on one CPU core, 128 px ~13 s. Output is byte-identical between runs.

### Resolution trade-off

64×64 is the default because the target machine has a 2 GB GeForce MX350: with three RGBA8
maps per texture, 64 px textures cost 16× the atlas memory of vanilla 16 px (×3 atlases ≈ 48×),
which is still small, while 128 px multiplies that by four again and starts competing with the
shadow map and G-buffers for VRAM; POM sampling cost also scales with texel density.
All generator parameters are expressed in tile units (pixel widths scale with `size/64`), so
`--size 128` gives the same look with finer detail; 32 px and 256 px also work.

## Encoding (LabPBR 1.3)

| Map | Channel | Content |
|-----|---------|---------|
| `_n` | R, G | tangent-space normal X, Y in **DirectX convention (Y points down the image)**, `n*0.5+0.5`; normalised, z > 0 (tilt limited so z ≥ 0.15) |
| `_n` | B | material AO from height cavities (blurred height − height), 255 = unoccluded |
| `_n` | A | height, 255 = top; ≥ 1 everywhere; each material uses a fraction (`pom`) of the range |
| `_s` | R | perceptual smoothness (roughness = (1 − R/255)²) |
| `_s` | G | 0–229 linear F0 × 255 for dielectrics; 230 iron, 231 gold, 234 copper (hardcoded metals) |
| `_s` | B | 0–64 porosity, 65–255 subsurface scattering |
| `_s` | A | emission 0–254; **255 = no emission** (all non-emissive texels are 255) |

Normals are computed from the height map with a wrap-around Sobel filter. Sign derivation
(also in `height_to_normal()`): the OpenGL normal is `(-dh/dx, -dh/dy_up, 1)`; image rows grow
downward so `dh/dy_up = -dh/drow`; DirectX flips Y, so `n.y = -dh/drow`. On the upper slope of a
hill the stored green is therefore < 128. `validate_resourcepack.py` unit-tests that with a
synthetic hill and also checks every shipped `_n` file: the stored normals must correlate
positively with the gradient of the stored height map (column `dx` in its table, ≈ 0.5–1.0).

All noise is periodic (FFT-filtered spectral noise with integer frequencies, toroidal Voronoi,
modulo-wrapped stamps), so every texture tiles; the validator compares wrap-seam roughness with
interior roughness. Deliberately non-tiling designs: log tops (rings + bark rim), glass (frame),
grass side/overlay, short grass/fern sprites, and the bevelled "slab" blocks (polished stones,
smooth stone, quartz, metal blocks) whose bevel marks each block edge.

Albedo means are matched to typical Minecraft block colours so the pack reads correctly
without shaders; colours are kept plausible rather than saturated (e.g. gold block 235,194,82).

## Materials and PBR choices

F0 is given as the encoded G value (linear F0 × 255, so 10 ≈ 0.04). Smoothness, porosity and SSS
are mean values; all of them vary per texel with height, cracks, grain and grime.

| Material(s) | Construction | Smooth | F0 (G) | B channel |
|---|---|---|---|---|
| stone | broad mottling, mineral speckles (smoother, slightly higher F0), hairline cracks | 0.30 | 10–11 | porosity 0.43 (cracks more) |
| andesite, granite, diorite | toroidal Voronoi crystal grains, one mineral per grain (feldspar, quartz, biotite/hornblende…) with per-mineral smoothness and F0 | 0.30–0.44 | 10–13 | porosity ~0.42 |
| polished_andesite/granite/diorite | identical grain pattern, honed flat, bevelled block edge | 0.73–0.80 | 10–11 | porosity 0.09 |
| smooth_stone | honed limestone slab, fossil specks, bevel | 0.45 | 10 | porosity 0.25 |
| deepslate / deepslate_top | vertical foliation + mica glints / isotropic cross-section with fractures | 0.33–0.35 | 10 | porosity 0.22 |
| cobblestone, cobbled_deepslate | Poisson-disk toroidal Voronoi stones, rounded (cobble) or flat angular (deepslate) domes, recessed dark mortar (AO + height) | 0.29–0.32 | 10 | stones 0.40, mortar 0.85 |
| mossy_cobblestone | same stones; moss grows from the joints (height-driven) and in patches | 0.27 | 10 | moss porosity 0.9 |
| gravel | ~70 Poisson-disk pebbles of mixed lithology, dark voids | 0.31 | 10 | 0.45–0.9 |
| obsidian | conchoidal fracture facets (ripples + tilted planes), purple sheen | 0.84 | 12 | 0 |
| bricks | 4 courses running bond, per-brick clay colour/tilt, burnt ends, pits, recessed lime mortar | 0.25 | 10 | bricks 0.55, mortar 0.8 |
| stone_bricks | 2 courses, stone surface per block, chipped arrises, rare cracks, thin dark joints | 0.30 | 10 | 0.40 / 0.8 |
| mud_bricks | adobe with straw fibres, eroded arrises | 0.14 | 9 | 0.85 |
| terracotta, white_concrete, clay | fired-clay mottling + grog / aggregate + pores / smooth silt | 0.30–0.40 | 9–10 | 0.34–0.66 |
| quartz_block_side/top/bottom | milky quartz with faint veins, bevel; top/bottom with an inset panel line | 0.71–0.73 | 11 | 0.05 |
| dirt, coarse_dirt | clods, organic specks, desiccation cracks, stamped pebbles (coarse: many) | 0.11–0.13 | 8 | 0.82–0.87 (pebbles 0.35) |
| grass_block_top | **grayscale**; thatch underlayer + 1100 blades drawn back-to-front | 0.38 | 10 | SSS 0.55 |
| grass_block_side | dirt (same pattern as `dirt`), darker rooty soil under the fringe; not tinted | 0.11 | 8 | porosity 0.87 |
| grass_block_side_overlay | **grayscale**, alpha-cutout hanging fringe with jagged blades | 0.32 | 10 | SSS 0.50 |
| sand, red_sand | wind ripples, grain noise, dark mineral and bright quartz grains (sparkle smoothness) | 0.17 | 10 | 0.94 |
| sandstone / _top / _bottom | cross-bedded strata with erosion / honed top / pitted rough bottom | 0.18–0.28 | 10 | 0.70–0.84 |
| snow | soft drifts, ice-grain sparkle | 0.28 | 5 | SSS 0.29 (B≈120) |
| ice | **translucent like vanilla** (alpha 0.66–0.9): fracture planes, bubbles | 0.93 | 5 | 0 (no porosity, no SSS) |
| packed_ice | opaque glacier ice, dense fractures, frost | 0.77 | 5 | SSS 0.35 |
| oak/spruce/birch/dark_oak_planks | 4 boards (Minecraft layout), one butt joint each, flat-sawn cathedral grain, fibre streaks, ring-porous pores (oak/dark oak), knots, steel nails (metal 230) | 0.40 | 9 | 0.50 (nails 0) |
| oak/dark_oak_log | long vertical bark ridges, horizontal breaks, lichen | 0.17 | 9 | 0.75 |
| spruce_log | scaly bark plates lifting at the bottom edge | 0.19 | 9 | 0.75 |
| birch_log | papery white bark, horizontal lenticel dashes, black chevron scars, peeling strips | 0.41 | 10 | 0.46 |
| *_log_top | rounded-square growth rings, heartwood, pith, radial drying checks, bark rim | 0.31 | 9 | 0.62 |
| oak/spruce/birch/jungle/acacia/dark_oak_leaves | **grayscale**, alpha cutout (0/255), leaves (or spruce needle sprigs) stamped back-to-front in clumps over twigs; deeper = darker & lower; transparent texels dark for Fast graphics | 0.39–0.53 | 10 | SSS 0.63–0.75 (B≈185–207) |
| short_grass, fern | **grayscale** cutout sprites: tapering curved blades / arching fronds with pinnae | 0.32–0.36 | 10 | SSS 0.62 |
| glass | cutout: solid bevelled frame, transparent pane, two small glints | 0.90 (frame) / 0.96 | 10 | 0 |
| iron_block | brushed steel, two plates, pressed seam, 8 bolts, scratches | 0.72 | **230** (iron) | 0 |
| gold_block | cast & planished gold, hammer dimples | 0.82 | **231** (gold) | 0 |
| copper_block | fresh rolled copper, 2×2 riveted sheets, light tarnish (no oxidation) | 0.68 | **234** (copper) | 0 |
| diamond_block | 2×2 princess-cut gems, planar facets, sparkle, pale setting | 0.95 gem | **44** (F0 0.17, dielectric) | 0 |
| *_ore, deepslate_*_ore | the same host rock as `stone` / `deepslate` + 4 clusters of domed mineral grains; host stain halos for iron/copper/gold/redstone/lapis | grains 0.42–0.93 | coal 11, iron 18 (dielectric hematite/siderite), lapis 11, redstone 13, emerald 15, diamond 44; gold grains **231**, native copper grains **234** + malachite 13 | grains 0.05 |
| redstone_ore (+deepslate) | as above; only the bright crystal cores emit (≤ 0.30) | | | |
| glowstone | Voronoi crystal clusters in an amber matrix; emission 0.12–1.0 following brightness | 0.36 | 10 | 0.09 |
| shroomlight | spongy fungal lumps and glowing pores; emission 0.25–1.0 | 0.30 | 10 | SSS 0.40 |

Notes:
* Metal ids are used only where the material is a bare metal; ore grains of iron/redstone/etc.
  are minerals (dielectric), only gold nuggets and native copper use 231/234.
* Ice is the one opaque-family exception: vanilla ice is a translucent block, so its albedo keeps
  partial alpha. Glass and all foliage are strict cutouts (alpha 0 or 255).
* `quartz_block_bottom` shares the top design (used by slabs/stairs bottoms).

## Validation

`python3 tools/validate_resourcepack.py` checks `pack.mcmeta`, both `texture.properties`,
`pack.png`, every texture triple (sizes, square power of two, RGBA), normal decodability
(x² + y² ≤ 1), AO/height sanity, DirectX consistency between stored normals and height,
G-channel legality (0–229, 230–237, 255), emission on non-emissive materials, grayscale for
tinted textures, cutout/opaque alpha rules, empty textures and tiling seams, prints a summary
table and exits non-zero on failure. Current result: 80 materials, 0 failures, 0 warnings.

## Not covered (honest list)

* **Animated textures**: water, lava, sea_lantern, magma_block, prismarine, fire, nether portal,
  etc. (they need `.mcmeta` animation strips; vanilla remains in use).
* Other wood species: jungle, acacia, mangrove, cherry, pale oak, bamboo, crimson, warped planks
  and logs; all stripped logs; doors, trapdoors, ladders. (Leaves for jungle/acacia/dark oak
  *are* included.)
* Colour families: wool, the other 15 concretes, concrete powder, coloured/glazed terracotta,
  stained glass, glass panes (`glass_pane_top`).
* Nether and End blocks: netherrack, nether bricks, basalt, blackstone, soul sand/soil, nether
  ores, ancient debris, quartz ore, end stone, purpur.
* Newer stone types and variants: tuff, calcite, dripstone, deepslate bricks/tiles/polished,
  chiseled/cut/smooth sandstone (vanilla models reuse `sandstone_top` for smooth sandstone, which
  is covered), quartz pillar/bricks/chiseled, `smooth_stone_slab_side`, oxidized/cut copper,
  raw ore blocks.
* Soil variants: `grass_block_snow`, podzol, mycelium, farmland, dirt path, mud, moss block,
  rooted dirt; plants other than short grass and fern (flowers, tall grass, vines, crops).
* Functional blocks (crafting table, furnace, chest, …), items, entities, armor, GUI.
* Texture variants for random rotation are not needed (vanilla rotates the same textures).
Untouched blocks simply use vanilla textures without PBR data; LabPBR shaders fall back to their
defaults for them.

Licence: CC BY 4.0 — all textures are original procedural works generated by
`tools/gen_textures.py`.
