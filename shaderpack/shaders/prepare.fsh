#version 330 compatibility
/*
 * Aurora Realism — prepare: renders the sky-view LUT (SKY_LUT_W × SKY_LUT_H texels) into the top-right
 * corner of colortex3. The rest of colortex3 is left untouched (bloom lives in its lower-left quarter).
 */
#include "/lib/common.glsl"
#include "/lib/atmosphere.glsl"

in vec2 texcoord;

/* RENDERTARGETS: 3 */
layout(location = 0) out vec4 outLut;

void main() {
    vec2 px = gl_FragCoord.xy - skyLutOrigin();
    if (px.x < 0.0 || px.y < 0.0) discard;
    vec2 uv = px / vec2(SKY_LUT_W, SKY_LUT_H);
    vec3 dir = skyLutToDir(uv);
    vec3 sky = vec3(0.0);
    if (hasSkylight) sky = skyRadiance(dir, ATMOSPHERE_STEPS, rainStrength);
    outLut = vec4(sky, 1.0);
}
