#version 330 compatibility
/*
 * Aurora Realism — shadow map vertex shader.
 * Applies the same distortion as lib/shadows.glsl and the same plant/leaf wind as gbuffers_terrain
 * (so animated foliage casts matching shadows).
 */
#define SHADOW_PASS
#include "/lib/common.glsl"
#include "/lib/shadows.glsl"

in vec4 mc_Entity;
in vec2 mc_midTexCoord;

out vec2 texcoord;
out vec4 glcolor;
flat out int casterType;   // 0 opaque, 1 water, 2 other translucent

vec3 windOffset(vec3 worldPos, float strength) {
    float t = frameTimeCounter * 1.6;
    vec2 p = worldPos.xz;
    float gust = sin(t * 0.37 + p.x * 0.04 + p.y * 0.03) * 0.5 + 0.5;
    vec3 o;
    o.x = sin(t * 1.9 + worldPos.x * 0.7 + worldPos.y * 0.3) * 0.6 + sin(t * 3.7 + worldPos.z * 1.3) * 0.25;
    o.z = sin(t * 1.6 + worldPos.z * 0.6 + worldPos.y * 0.4) * 0.6 + sin(t * 3.1 + worldPos.x * 1.1) * 0.25;
    o.y = sin(t * 2.3 + worldPos.x + worldPos.z) * 0.15;
    return o * strength * (0.45 + 0.55 * gust) * WIND_STRENGTH * (1.0 + rainStrength);
}

void main() {
    texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
    glcolor = gl_Color;
    int blockId = int(mc_Entity.x + 0.5);
    casterType = blockId == BLOCK_WATER ? 1 : ((blockId == BLOCK_GLASS || blockId == BLOCK_ICE || blockId == BLOCK_TRANSLUCENT || blockId == BLOCK_PORTAL) ? 2 : 0);

    /* shadow-view space -> player space for the wind animation */
    vec4 shadowView = gl_ModelViewMatrix * gl_Vertex;
    vec3 playerPos = (shadowModelViewInverse * shadowView).xyz;
    vec3 worldPos = playerPos + cameraPosition;
    #ifdef WAVING_PLANTS
    if (blockId == BLOCK_PLANT) {
        float top = texcoord.y < mc_midTexCoord.y ? 1.0 : 0.0;
        playerPos += windOffset(worldPos, 0.085) * top;
    } else if (blockId == BLOCK_PLANT_UPPER) {
        playerPos += windOffset(worldPos, 0.11) * (texcoord.y < mc_midTexCoord.y ? 1.0 : 0.55);
    }
    #endif
    #ifdef WAVING_LEAVES
    if (blockId == BLOCK_LEAVES || blockId == BLOCK_HANGING) playerPos += windOffset(worldPos, 0.04);
    #endif

    vec4 clip = gl_ProjectionMatrix * (shadowModelView * vec4(playerPos, 1.0));
    clip.xyz = distortShadowClip(clip.xyz);
    gl_Position = clip;
}
