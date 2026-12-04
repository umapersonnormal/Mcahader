/*
 * Aurora Realism — render target declarations (parsed by Iris from this comment block).
 *
const int colortex0Format = RGBA16F;
const int colortex1Format = RGBA16;
const int colortex2Format = RGBA8;
const int colortex3Format = RGBA16F;
const int colortex4Format = RGBA8;
const int colortex5Format = RGBA16;
const int colortex6Format = RGBA16F;
const int colortex7Format = RGBA16F;
const int shadowcolor0Format = RGBA8;

const vec4 colortex0ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
const vec4 colortex1ClearColor = vec4(0.0, 0.0, 0.0, 0.0);
const bool colortex3Clear = false;
const bool colortex7Clear = false;
 *
 * colortex0  albedo (gbuffers) -> HDR scene radiance (deferred onwards)
 * colortex1  octahedral normal xy, packed material id + lightmap, 1
 * colortex2  LabPBR specular (raw)
 * colortex3  sky-view LUT (top-right 192x96 texels, prepare) + half-res bloom (lower-left quarter)
 * colortex4  translucent albedo + opacity
 * colortex5  translucent normal xy, packed id + lightmap, 1
 * colortex6  volumetric light in-scatter (rgb) + transmittance (a), reduced resolution region
 * colortex7  TAA history (rgb) + adapted log2 luminance (a); persistent
 */
