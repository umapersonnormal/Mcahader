#version 330 compatibility
/*
 * Aurora Realism — shadow map fragment shader.
 * shadowcolor0: rgb = transmitted tint of translucent casters, a = 1.0 marks water
 * (water thickness is then derived from shadowtex0 vs shadowtex1 in lib/shadows.glsl).
 */
#define SHADOW_PASS
#include "/lib/common.glsl"

uniform sampler2D gtexture;

in vec2 texcoord;
in vec4 glcolor;
flat in int casterType;

/* RENDERTARGETS: 0 */
layout(location = 0) out vec4 outColor;

void main() {
    vec4 albedo = texture(gtexture, texcoord) * glcolor;
    if (casterType == 1) {
        outColor = vec4(1.0, 1.0, 1.0, 1.0);
        return;
    }
    if (albedo.a < 0.1) discard;
    if (casterType == 2) {
        /* transmitted light: a stained pane of opacity a lets (1 − a) through plus its colour filtered part */
        vec3 c = srgbToLinear(albedo.rgb);
        vec3 tint = mix(vec3(1.0), c / max(maxOf(c), 1e-3), saturate(albedo.a * 1.4)) * (1.0 - albedo.a * 0.5);
        outColor = vec4(tint, 0.5);
    } else {
        outColor = vec4(1.0, 1.0, 1.0, 0.5);
    }
}
