/*
 * Aurora Realism — translucent terrain (water, stained glass, ice, slime, honey, portals).
 *
 * Nothing is shaded here: the composite pass needs the opaque scene behind the surface for refraction
 * and absorption, so this program only records
 *     colortex4 = translucent albedo + opacity (blended as usual)
 *     colortex5 = octahedral surface normal (xy), packed id/lightmap (z), 1 (w)
 */
#include "/lib/common.glsl"

#ifdef VSH /* =========================================================================== VERTEX */

in vec4 mc_Entity;
in vec4 at_tangent;

out vec2 texcoord;
out vec2 lmcoord;
out vec4 glcolor;
out vec3 worldNormal;
out vec3 worldTangent;
out vec3 worldBinormal;
out vec3 playerPos;
flat out int materialId;

#ifdef WATER_DISPLACEMENT
#include "/lib/waves.glsl"
#endif

void main() {
    texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
    lmcoord  = saturate(((gl_TextureMatrix[1] * gl_MultiTexCoord1).xy * 33.05 / 32.0) - (1.05 / 32.0));
    glcolor  = gl_Color;

    vec3 viewPos = (gl_ModelViewMatrix * gl_Vertex).xyz;
    playerPos = viewToPlayer(viewPos);
    worldNormal = mat3(gbufferModelViewInverse) * normalize(gl_NormalMatrix * gl_Normal);
    worldTangent = mat3(gbufferModelViewInverse) * normalize(gl_NormalMatrix * at_tangent.xyz);
    worldBinormal = mat3(gbufferModelViewInverse) * normalize(gl_NormalMatrix * cross(at_tangent.xyz, gl_Normal.xyz) * at_tangent.w);

    int blockId = int(mc_Entity.x + 0.5);
    materialId = MAT_TRANSLUCENT;
    if      (blockId == BLOCK_WATER)  materialId = MAT_WATER;
    else if (blockId == BLOCK_GLASS)  materialId = MAT_GLASS;
    else if (blockId == BLOCK_ICE)    materialId = MAT_ICE;
    else if (blockId == BLOCK_PORTAL) materialId = MAT_PORTAL;

    #ifdef WATER_DISPLACEMENT
    if (materialId == MAT_WATER && worldNormal.y > 0.9) {
        vec3 wp = playerPos + cameraPosition;
        /* Mostly lowers the surface so it never pokes through blocks above; faded out with distance. */
        float h = waterHeight(wp.xz);
        float fade = saturate(1.0 - length(playerPos) / 96.0);
        playerPos.y += clamp(h * 0.45 - 0.12 * WATER_WAVE_HEIGHT, -0.3, 0.04) * fade;
        viewPos = playerToView(playerPos);
    }
    #endif

    gl_Position = applyJitter(gl_ProjectionMatrix * vec4(viewPos, 1.0));
}

#endif /* VSH */

#ifdef FSH /* =========================================================================== FRAGMENT */

uniform sampler2D gtexture;
uniform sampler2D normals;
uniform sampler2D noisetex;

in vec2 texcoord;
in vec2 lmcoord;
in vec4 glcolor;
in vec3 worldNormal;
in vec3 worldTangent;
in vec3 worldBinormal;
in vec3 playerPos;
flat in int materialId;

layout(location = 0) out vec4 outAlbedo;   // -> colortex4
layout(location = 1) out vec4 outData;     // -> colortex5

#define NOISE_SAMPLER noisetex
#include "/lib/waves.glsl"

void main() {
    vec4 albedo = texture(gtexture, texcoord) * glcolor;
    vec3 N = normalize(worldNormal);

    if (materialId == MAT_WATER) {
        /* Water: replace the vanilla texture with the biome tint only; the look comes from the composite pass */
        albedo = vec4(glcolor.rgb, 1.0);
        if (N.y > 0.5) {
            vec3 wp = playerPos + cameraPosition;
            float footprint = length(playerPos) * 2.0 / viewHeight;   // metres per pixel (approx.)
            N = waterNormal(wp.xz, footprint);
        } else {
            /* waterfall / side faces: animated vertical ripples */
            vec3 wp = playerPos + cameraPosition;
            float t = frameTimeCounter;
            vec2 p = vec2(dot(wp.xz, vec2(-N.z, N.x)), wp.y + t * 2.0);
            float n1 = texture(noisetex, p * vec2(0.35, 0.12)).b - 0.5;
            float n2 = texture(noisetex, p * vec2(0.8, 0.3) + 0.5).b - 0.5;
            vec3 T = normalize(vec3(-N.z, 0.0, N.x));
            N = normalize(N + T * (n1 + n2 * 0.5) * 0.5 + vec3(0.0, 1.0, 0.0) * n2 * 0.3);
        }
    } else {
        if (albedo.a < 0.02) discard;
        #ifdef NORMAL_MAPPING
        vec4 nTex = texture(normals, texcoord);
        if (dot(nTex.xy, nTex.xy) > 1e-4) {
            vec2 nxy = (nTex.xy * 2.0 - 1.0) * NORMAL_STRENGTH;
            mat3 tbn = mat3(normalize(worldTangent), normalize(worldBinormal), N);
            N = normalize(tbn * vec3(nxy, sqrt(saturate(1.0 - dot(nxy, nxy)))));
        }
        #endif
    }

    outAlbedo = vec4(albedo.rgb, albedo.a);
    outData   = vec4(encodeNormal(N), packIdLight(materialId, lmcoord), 1.0);
}

#endif /* FSH */
