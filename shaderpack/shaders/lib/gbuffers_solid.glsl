/*
 * Aurora Realism — deferred G-buffer writer (terrain, block entities, entities).
 * Define VSH or FSH, and one of PROGRAM_TERRAIN / PROGRAM_BLOCK / PROGRAM_ENTITIES before including.
 *
 * Outputs:  colortex0 = albedo (rgb) + combined AO (a)
 *           colortex1 = octahedral normal (xy), packed id/lightmap (z), 1 (w)
 *           colortex2 = raw LabPBR specular
 */
#include "/lib/common.glsl"

#ifdef VSH /* =========================================================================== VERTEX */

in vec4 mc_Entity;
in vec2 mc_midTexCoord;
in vec4 at_tangent;

out vec2 texcoord;
out vec2 lmcoord;
out vec4 glcolor;
out vec3 worldNormal;
out vec3 worldTangent;
out vec3 worldBinormal;
out vec3 playerPos;
flat out int materialId;
out vec4 tileBounds;      // xy = tile min uv, zw = tile size (for POM wrapping)

/* Gentle multi-frequency wind sway; amplitude grows with height inside the plant. */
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
    lmcoord  = (gl_TextureMatrix[1] * gl_MultiTexCoord1).xy;
    lmcoord  = saturate((lmcoord * 33.05 / 32.0) - (1.05 / 32.0));
    glcolor  = gl_Color;

    vec3 viewPos = (gl_ModelViewMatrix * gl_Vertex).xyz;
    playerPos = viewToPlayer(viewPos);

    vec3 viewNormal = normalize(gl_NormalMatrix * gl_Normal);
    worldNormal = mat3(gbufferModelViewInverse) * viewNormal;
    vec3 viewTangent = normalize(gl_NormalMatrix * at_tangent.xyz);
    worldTangent = mat3(gbufferModelViewInverse) * viewTangent;
    /* bitangent as used by the LabPBR (DirectX-style) reference shaders: cross(T, N) · w */
    worldBinormal = mat3(gbufferModelViewInverse) * normalize(gl_NormalMatrix * cross(at_tangent.xyz, gl_Normal.xyz) * at_tangent.w);

    vec2 halfSize = abs(texcoord - mc_midTexCoord);
    tileBounds = vec4(mc_midTexCoord - halfSize, halfSize * 2.0);

    materialId = MAT_SOLID;
    #if defined PROGRAM_TERRAIN || defined PROGRAM_BLOCK
    int blockId = int(mc_Entity.x + 0.5);
    if      (blockId == BLOCK_LEAVES || blockId == BLOCK_HANGING) materialId = MAT_LEAVES;
    else if (blockId == BLOCK_PLANT || blockId == BLOCK_PLANT_UPPER) materialId = MAT_PLANT;
    else if (blockId == BLOCK_EMISSIVE || blockId == BLOCK_EMISSIVE_DIM) materialId = MAT_EMISSIVE;
    else if (blockId == BLOCK_LAVA) materialId = MAT_LAVA;

    #ifdef PROGRAM_TERRAIN
    vec3 worldPos = playerPos + cameraPosition;
    #ifdef WAVING_PLANTS
    if (blockId == BLOCK_PLANT) {
        /* only the top vertices of a cross-plant move (texture v grows downward) */
        float top = texcoord.y < mc_midTexCoord.y ? 1.0 : 0.0;
        playerPos += windOffset(worldPos, 0.085) * top * smoothstep(0.1, 0.6, lmcoord.y);
    } else if (blockId == BLOCK_PLANT_UPPER) {
        float top = texcoord.y < mc_midTexCoord.y ? 1.0 : 0.55;
        playerPos += windOffset(worldPos, 0.11) * top * smoothstep(0.1, 0.6, lmcoord.y);
    }
    #endif
    #ifdef WAVING_LEAVES
    if (blockId == BLOCK_LEAVES || blockId == BLOCK_HANGING) {
        playerPos += windOffset(worldPos, 0.04) * smoothstep(0.1, 0.6, lmcoord.y);
    }
    #endif
    #endif
    #endif

    #ifdef PROGRAM_ENTITIES
    materialId = MAT_ENTITY;
    #endif

    gl_Position = applyJitter(gl_ProjectionMatrix * vec4(playerToView(playerPos), 1.0));
}

#endif /* VSH */

#ifdef FSH /* =========================================================================== FRAGMENT */

uniform sampler2D gtexture;
uniform sampler2D normals;
uniform sampler2D specular;
#ifdef PROGRAM_ENTITIES
uniform vec4 entityColor;
#endif

in vec2 texcoord;
in vec2 lmcoord;
in vec4 glcolor;
in vec3 worldNormal;
in vec3 worldTangent;
in vec3 worldBinormal;
in vec3 playerPos;
flat in int materialId;
in vec4 tileBounds;

/* output buffer list (0,1,2) is declared in each program file */
layout(location = 0) out vec4 outAlbedo;
layout(location = 1) out vec4 outNormal;
layout(location = 2) out vec4 outSpecular;

#ifdef POM
vec2 wrapTile(vec2 uv) { return tileBounds.xy + fract((uv - tileBounds.xy) / tileBounds.zw) * tileBounds.zw; }

/* Parallax occlusion mapping inside the atlas tile, using the LabPBR height channel (_n alpha). */
vec2 parallaxMapping(vec2 uv, vec3 tangentView, vec2 dx, vec2 dy, float dist) {
    if (dist > POM_DISTANCE || tangentView.z <= 0.0) return uv;
    float fade = 1.0 - smoothstep(POM_DISTANCE * 0.7, POM_DISTANCE, dist);
    vec2 stepUv = -tangentView.xy / tangentView.z * POM_DEPTH * fade * tileBounds.zw / float(POM_SAMPLES);
    float stepH = 1.0 / float(POM_SAMPLES);
    float h = 1.0;
    vec2 cur = uv;
    float texH = textureGrad(normals, wrapTile(cur), dx, dy).a;
    for (int i = 0; i < POM_SAMPLES; i++) {
        if (texH >= h) break;
        h -= stepH;
        cur += stepUv;
        texH = textureGrad(normals, wrapTile(cur), dx, dy).a;
    }
    return wrapTile(cur);
}
#endif

void main() {
    vec2 uv = texcoord;
    vec2 dx = dFdx(texcoord), dy = dFdy(texcoord);
    mat3 tbn = mat3(normalize(worldTangent), normalize(worldBinormal), normalize(worldNormal));

    #ifdef POM
    {
        vec3 V = normalize(-playerPos);
        /* tangent space: x = +u, y = +v (DirectX-style binormal), z = normal */
        vec3 tv = V * tbn;
        uv = parallaxMapping(uv, tv, dx, dy, length(playerPos));
    }
    #endif

    vec4 albedo = textureGrad(gtexture, uv, dx, dy);
    if (albedo.a < 0.1) discard;

    float vanillaAo = 1.0;
    #if defined PROGRAM_TERRAIN
    /* separateAo=true: vertex colour alpha carries vanilla AO, rgb carries the biome tint */
    albedo.rgb *= glcolor.rgb;
    vanillaAo = mix(1.0, glcolor.a, VANILLA_AO);
    #else
    albedo *= glcolor;
    #endif
    #ifdef PROGRAM_ENTITIES
    albedo.rgb = mix(albedo.rgb, entityColor.rgb, entityColor.a);
    #endif

    vec3 N = normalize(worldNormal);
    float materialAo = 1.0;
    #ifdef NORMAL_MAPPING
    {
        vec4 nTex = textureGrad(normals, uv, dx, dy);
        vec2 nxy = nTex.xy * 2.0 - 1.0;
        /* Iris supplies a neutral default (0.5, 0.5, 1, 1) when the pack has no _n texture */
        if (dot(nTex.xy, nTex.xy) > 1e-4) {
            nxy *= NORMAL_STRENGTH;
            vec3 tn = vec3(nxy, sqrt(saturate(1.0 - dot(nxy, nxy))));
            N = normalize(tbn * tn);
            materialAo = nTex.b;
        }
    }
    #endif

    vec4 spec = vec4(0.0);
    #ifdef SPECULAR_MAPPING
    spec = textureGrad(specular, uv, dx, dy);
    #endif

    #ifdef DEFAULT_EMISSION
    /* emissive fallback when the resource pack has no emission data */
    if ((materialId == MAT_EMISSIVE || materialId == MAT_LAVA) && (spec.a == 0.0 || spec.a == 1.0)) {
        float l = luminance(albedo.rgb);
        float e = materialId == MAT_LAVA ? 1.0 : smoothstep(0.45, 0.85, l);
        spec.a = clamp(e * 0.9, 0.0, 254.0 / 255.0);
    }
    #endif

    /* textures are authored in sRGB; lighting happens in linear space */
    outAlbedo = vec4(srgbToLinear(albedo.rgb), vanillaAo * materialAo);
    outNormal = vec4(encodeNormal(N), packIdLight(materialId, lmcoord), 1.0);
    outSpecular = spec;
}

#endif /* FSH */
