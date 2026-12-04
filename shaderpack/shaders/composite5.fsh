#version 330 compatibility
/*
 * Aurora Realism — bloom.
 * Rendered at half resolution (scale.composite5 = 0.5) into the lower-left quarter of colortex3.
 * Energy-conserving, threshold-free bloom: weighted sum of tent-filtered mip levels 1‥7 of colortex0.
 */
#include "/lib/common.glsl"

const bool colortex0MipmapEnabled = true;

uniform sampler2D colortex0;

in vec2 texcoord;

/* RENDERTARGETS: 3 */
layout(location = 0) out vec4 outBloom;

vec3 tentLod(vec2 uv, float lod) {
    vec2 t = exp2(lod) / vec2(viewWidth, viewHeight);
    vec3 c = textureLod(colortex0, uv, lod).rgb * 4.0;
    c += (textureLod(colortex0, uv + vec2(t.x, 0.0), lod).rgb + textureLod(colortex0, uv - vec2(t.x, 0.0), lod).rgb
        + textureLod(colortex0, uv + vec2(0.0, t.y), lod).rgb + textureLod(colortex0, uv - vec2(0.0, t.y), lod).rgb) * 2.0;
    c += textureLod(colortex0, uv + t, lod).rgb + textureLod(colortex0, uv - t, lod).rgb
       + textureLod(colortex0, uv + vec2(t.x, -t.y), lod).rgb + textureLod(colortex0, uv + vec2(-t.x, t.y), lod).rgb;
    return c / 16.0;
}

void main() {
    #ifdef BLOOM
    vec3 b = vec3(0.0); float wsum = 0.0;
    for (int i = 1; i <= 7; i++) {
        float w = 1.0 / (1.0 + float(i) * 0.35);
        b += tentLod(texcoord, float(i)) * w;
        wsum += w;
    }
    outBloom = vec4(b / wsum, 1.0);
    #else
    outBloom = vec4(0.0, 0.0, 0.0, 1.0);
    #endif
}
