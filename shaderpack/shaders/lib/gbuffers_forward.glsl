/*
 * Aurora Realism — forward-lit gbuffers programs.
 *
 * Mode defines (exactly one):
 *   FORWARD_LIT       full PBR lighting with shadows (hand, particles, translucent entities)
 *   FORWARD_WEATHER   rain / snow: ambient + sun, no shadow lookup, soft alpha
 *   FORWARD_EMISSIVE  spider eyes, beacon beam, enchantment glint (colour only, additive/blended)
 *   FORWARD_UNLIT     lines, leashes, debug geometry
 *   FORWARD_OVERLAY   block-breaking overlay (multiplicative, writes colour only)
 *   FORWARD_DISCARD   vanilla sky geometry (the sky is drawn in deferred)
 *
 * Pixels written here are flagged in colortex1 so the deferred pass does not light them again.
 * Optional: FORWARD_HAND (material = MAT_HAND, excluded from SSR/TAA reprojection).
 */
#include "/lib/common.glsl"
#if defined FORWARD_LIT || defined FORWARD_WEATHER
#include "/lib/atmosphere.glsl"
#endif

#ifdef VSH /* =========================================================================== VERTEX */

out vec2 texcoord;
out vec2 lmcoord;
out vec4 glcolor;
out vec3 worldNormal;
out vec3 playerPos;
#if defined FORWARD_LIT || defined FORWARD_WEATHER
flat out vec3 lightCol;
flat out vec3 skyUp;
flat out vec3 skySide;
flat out vec3 groundBounce;
#endif

void main() {
    #ifdef FORWARD_DISCARD
    gl_Position = vec4(-10.0, -10.0, -10.0, 1.0);   // outside the clip volume: nothing is rasterised
    texcoord = vec2(0.0); lmcoord = vec2(0.0); glcolor = vec4(0.0); worldNormal = vec3(0.0); playerPos = vec3(0.0);
    #else
    texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;
    lmcoord  = saturate(((gl_TextureMatrix[1] * gl_MultiTexCoord1).xy * 33.05 / 32.0) - (1.05 / 32.0));
    glcolor  = gl_Color;
    vec3 viewPos = (gl_ModelViewMatrix * gl_Vertex).xyz;
    playerPos = viewToPlayer(viewPos);
    worldNormal = mat3(gbufferModelViewInverse) * normalize(gl_NormalMatrix * gl_Normal);

    #if defined FORWARD_LIT || defined FORWARD_WEATHER
    float rain = rainStrength;
    lightCol = hasSkylight ? shadowLightIlluminance(rain) : vec3(0.0);
    vec3 sd = sunDirWorld();
    vec3 h1 = normalize(vec3(sd.x, 0.15, sd.z) + vec3(0.0, 0.0, 1e-3));
    vec3 h2 = normalize(vec3(-sd.x, 0.15, -sd.z) + vec3(0.0, 0.0, 1e-3));
    vec3 Lz = skyRadiance(vec3(0.0, 1.0, 0.0), 4, rain);
    vec3 Lh = 0.5 * (skyRadiance(h1, 4, rain) + skyRadiance(h2, 4, rain));
    skyUp   = PI * mix(Lz, Lh, 0.45);
    skySide = PI * mix(Lz, Lh, 0.75) * 0.75;
    groundBounce = lightCol * saturate(lightDirWorld().y) * 0.06 + skyUp * 0.08;
    #endif

    gl_Position = applyJitter(gl_ProjectionMatrix * vec4(viewPos, 1.0));
    #endif
}

#endif /* VSH */

#ifdef FSH /* =========================================================================== FRAGMENT */

uniform sampler2D gtexture;
#if defined FORWARD_LIT
uniform sampler2D specular;
uniform vec4 entityColor;
uniform sampler2D noisetex;
#endif

in vec2 texcoord;
in vec2 lmcoord;
in vec4 glcolor;
in vec3 worldNormal;
in vec3 playerPos;
#if defined FORWARD_LIT || defined FORWARD_WEATHER
flat in vec3 lightCol;
flat in vec3 skyUp;
flat in vec3 skySide;
flat in vec3 groundBounce;
#endif

layout(location = 0) out vec4 outColor;
#if defined FORWARD_LIT || defined FORWARD_UNLIT
layout(location = 1) out vec4 outFlag;
#endif

#ifdef FORWARD_LIT
#include "/lib/pbr.glsl"
#include "/lib/shadows.glsl"
#define NOISE_SAMPLER noisetex
#include "/lib/waves.glsl"
#include "/lib/lighting.glsl"
#endif

void main() {
    #ifdef FORWARD_DISCARD
    discard;
    #else
    vec4 albedo = texture(gtexture, texcoord) * glcolor;

    #if defined FORWARD_OVERLAY
    outColor = albedo;                       // multiplicative blend with the albedo underneath

    #elif defined FORWARD_EMISSIVE
    if (albedo.a < 0.01) discard;
    outColor = vec4(srgbToLinear(albedo.rgb) * 2.0 * EMISSION_STRENGTH, albedo.a);

    #elif defined FORWARD_UNLIT
    if (albedo.a < 0.01) discard;
    outColor = vec4(srgbToLinear(albedo.rgb) * (0.25 + 0.75 * max(lmcoord.x, lmcoord.y)), albedo.a);
    outFlag = vec4(0.5, 0.5, packIdLight(MAT_FORWARD, lmcoord), 1.0);

    #elif defined FORWARD_WEATHER
    if (albedo.a < 0.01) discard;
    vec3 a = srgbToLinear(albedo.rgb);
    vec3 light = skyUp * skyLightFalloff(lmcoord.y) * 0.9 + lightCol * 0.25 + blackbody(float(BLOCK_LIGHT_TEMP)) * lmcoord.x * lmcoord.x * 2.0;
    outColor = vec4(a * light * RCP_PI, albedo.a * 0.55);

    #elif defined FORWARD_LIT
    if (albedo.a < 0.1) discard;
    #ifdef FORWARD_ENTITY_COLOR
    albedo.rgb = mix(albedo.rgb, entityColor.rgb, entityColor.a);
    #endif
    vec4 spec = vec4(0.0);
    #ifdef SPECULAR_MAPPING
    spec = texture(specular, texcoord);
    #endif
    Material m = decodeMaterial(srgbToLinear(albedo.rgb), spec);

    vec3 V = normalize(-playerPos);
    vec3 N = worldNormal;
    if (dot(N, N) < 0.5) N = normalize(V + vec3(0.0, 0.6, 0.0));   // particles: no usable normal
    N = normalize(N);

    LightInputs s;
    s.playerPos = playerPos; s.N = N; s.geoN = N; s.V = V; s.lm = lmcoord; s.ao = 1.0;
    #ifdef FORWARD_HAND
    s.id = MAT_HAND;
    #else
    s.id = MAT_FORWARD;
    #endif
    s.dither = temporalDither(gl_FragCoord.xy);
    LightOutputs lo = shadeSurface(s, m, lightDirWorld(), lightCol, skyUp, skySide, groundBounce, false);
    vec3 color = lo.color + m.albedo * m.emission * 4.0 * EMISSION_STRENGTH;
    outColor = vec4(color, albedo.a);
    outFlag = vec4(encodeNormal(N), packIdLight(s.id, lmcoord), 1.0);
    #endif
    #endif
}

#endif /* FSH */
