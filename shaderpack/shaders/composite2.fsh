#version 330 compatibility
/*
 * Aurora Realism — volumetric light upsample + apply.
 * The reduced-resolution result in colortex6 is upsampled with a 4-tap bilateral filter (weights from
 * linear-depth similarity), then applied as  color = color · T + inscatter.
 */
#include "/lib/common.glsl"

uniform sampler2D colortex0;
uniform sampler2D colortex6;
uniform sampler2D depthtex0;

in vec2 texcoord;

/* RENDERTARGETS: 0 */
layout(location = 0) out vec4 outColor;

void main() {
    vec3 color = texture(colortex0, texcoord).rgb;
    #ifdef VOLUMETRIC_LIGHT
    const float scale = 1.0 / float(VL_RESOLUTION);
    vec2 lowRes = floor(vec2(viewWidth, viewHeight) * scale);
    vec2 lowPx = texcoord * lowRes - 0.5;
    vec2 base = floor(lowPx);
    vec2 f = lowPx - base;
    float centerZ = linearizeDepth(texture(depthtex0, texcoord).r);

    vec4 sum = vec4(0.0); float wsum = 0.0;
    for (int y = 0; y <= 1; y++) for (int x = 0; x <= 1; x++) {
        vec2 px = clamp(base + vec2(x, y), vec2(0.0), lowRes - 1.0);
        vec2 suv = (px + 0.5) / lowRes;                      // full-screen uv of that low-res sample
        float z = linearizeDepth(texture(depthtex0, suv).r);
        float bil = (x == 0 ? 1.0 - f.x : f.x) * (y == 0 ? 1.0 - f.y : f.y);
        float w = bil * exp(-abs(z - centerZ) / max(centerZ * 0.06, 0.05)) + 1e-4;
        sum += texelFetch(colortex6, ivec2(px), 0) * w;
        wsum += w;
    }
    vec4 vl = sum / wsum;
    #if DEBUG_VIEW == 7
    color = vl.rgb;
    #else
    color = color * vl.a + vl.rgb;
    #endif
    #endif
    outColor = vec4(color, 1.0);
}
