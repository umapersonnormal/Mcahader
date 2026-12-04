/*
 * Aurora Realism — shadow mapping.
 *
 * The shadow map is distorted (more texels near the player): p' = p / (|p|·D + (1 − D)).
 * Z is compressed by SHADOW_Z_SCALE so tall terrain fits the orthographic depth range.
 * Filtering: rotated Vogel-disk PCF (SHADOW_FILTER 1) or PCSS with a blocker search (SHADOW_FILTER 2).
 * Translucent casters: shadowtex0 (all casters) vs shadowtex1 (opaque only) + shadowcolor0 tint;
 * shadowcolor0.a == 1 marks water, whose thickness along the light ray drives Beer–Lambert
 * absorption and caustics.
 */
#ifndef AURORA_SHADOWS
#define AURORA_SHADOWS

#define SHADOW_Z_SCALE 0.2

float shadowDistortFactor(vec2 p) {
    return length(p) * SHADOW_DISTORTION + (1.0 - SHADOW_DISTORTION);
}
vec3 distortShadowClip(vec3 p) {
    p.xy /= shadowDistortFactor(p.xy);
    p.z *= SHADOW_Z_SCALE;
    return p;
}

#ifndef SHADOW_PASS

uniform sampler2D shadowtex0;
uniform sampler2D shadowtex1;
uniform sampler2D shadowcolor0;

/* player space position -> undistorted shadow clip space */
vec3 playerToShadowClip(vec3 playerPos) {
    vec3 sv = (shadowModelView * vec4(playerPos, 1.0)).xyz;
    return (shadowProjection * vec4(sv, 1.0)).xyz;
}

vec2 vogelDisk(int i, int n, float phi) {
    float r = sqrt((float(i) + 0.5) / float(n));
    float theta = float(i) * 2.39996323 + phi;
    return r * vec2(cos(theta), sin(theta));
}

/* depth units of shadow NDC → metres along the light direction */
float shadowDepthToMetres(float d) {
    return d * 2.0 / (abs(shadowProjection[2][2]) * SHADOW_Z_SCALE);
}

struct ShadowResult {
    vec3  color;     // light transmitted (1 = fully lit)
    float waterDepth; // metres of water crossed by the light (0 = none)
};

/*
 * worldNormal and NoL are used for normal-offset biasing.
 * dither ∈ [0,1) rotates the sampling pattern per pixel (accumulated by TAA).
 */
ShadowResult sampleShadow(vec3 playerPos, vec3 worldNormal, float NoL, float dither) {
    ShadowResult res; res.color = vec3(1.0); res.waterDepth = 0.0;

    vec3 clip0 = playerToShadowClip(playerPos);
    float distort = shadowDistortFactor(clip0.xy);
    /* texel size in world units grows with the distortion factor */
    /* d(p')/d(p) = (1 − D) / factor² radially, so one shadow texel covers base · factor² / (1 − D) metres */
    float texelWorld = 2.0 * shadowDistance / float(shadowMapResolution) * distort * distort / (1.0 - SHADOW_DISTORTION);
    float offset = texelWorld * (0.6 + 1.6 * (1.0 - saturate(NoL))) * SHADOW_BIAS;
    vec3 clip = playerToShadowClip(playerPos + worldNormal * offset);
    vec3 sp = distortShadowClip(clip) * 0.5 + 0.5;
    if (any(lessThan(sp.xy, vec2(0.0))) || any(greaterThan(sp.xy, vec2(1.0))) || sp.z >= 1.0) return res;
    float bias = 0.00008 * distort * SHADOW_BIAS;
    sp.z -= bias;

    float texel = 1.0 / float(shadowMapResolution);
    /* world-space penumbra width -> distorted shadow uv (keeps softness constant across the map) */
    float worldToUv = (1.0 - SHADOW_DISTORTION) / (distort * distort) / (2.0 * shadowDistance);
    float radius = max(0.045 * SHADOW_SOFTNESS * worldToUv, texel * 0.75);
    float phi = dither * TAU;

    #if SHADOW_FILTER == 2
    /* PCSS blocker search: average depth of occluders within a wide region */
    float blockerSum = 0.0; int blockers = 0;
    for (int i = 0; i < 8; i++) {
        vec2 o = vogelDisk(i, 8, phi) * max(radius * 7.0, texel * 6.0);
        float d = texture(shadowtex1, sp.xy + o).r;
        if (d < sp.z) { blockerSum += d; blockers++; }
    }
    if (blockers > 0) {
        float dBlock = blockerSum / float(blockers);
        float metres = shadowDepthToMetres(sp.z - dBlock);
        /* sun angular diameter ≈ 0.53° → penumbra ≈ 0.0093 × distance (scaled for gameplay) */
        float penumbraWorld = metres * 0.028 * SHADOW_SOFTNESS;
        radius = max(radius * 0.6, penumbraWorld * worldToUv);
        radius = min(radius, texel * 24.0);
    }
    #endif

    #if SHADOW_FILTER == 0
    const int N = 1;
    #else
    const int N = SHADOW_SAMPLES;
    #endif
    float lit1 = 0.0;  // opaque visibility
    float lit0 = 0.0;  // visibility including translucent casters
    vec3 tint = vec3(0.0); float tintW = 0.0;
    float waterThick = 0.0; float waterW = 0.0;
    for (int i = 0; i < N; i++) {
        vec2 uv = sp.xy;
        #if SHADOW_FILTER != 0
        uv += vogelDisk(i, N, phi) * radius;
        #endif
        float d1 = texture(shadowtex1, uv).r;
        float v1 = step(sp.z, d1);
        lit1 += v1;
        #ifdef COLORED_SHADOWS
        float d0 = texture(shadowtex0, uv).r;
        float v0 = step(sp.z, d0);
        lit0 += v0;
        if (v1 > 0.5 && v0 < 0.5) {
            vec4 sc = texture(shadowcolor0, uv);
            if (sc.a > 0.8) {                 // water
                waterThick += shadowDepthToMetres(sp.z - d0);
                waterW += 1.0;
                tint += vec3(1.0);
            } else {
                tint += sc.rgb;
            }
            tintW += 1.0;
        }
        #endif
    }
    lit1 /= float(N);
    #ifdef COLORED_SHADOWS
    lit0 /= float(N);
    vec3 translucentTint = tintW > 0.0 ? tint / tintW : vec3(1.0);
    float translucentFrac = saturate(lit1 - lit0);
    res.color = vec3(lit0) + translucentFrac * translucentTint;
    res.waterDepth = waterW > 0.0 ? waterThick / waterW : 0.0;
    #else
    res.color = vec3(lit1);
    #endif

    /* fade to "lit" at the edge of the shadow distance (sky light then decides) */
    float edge = saturate(max(abs(clip0.x), abs(clip0.y)) * 8.0 - 7.0);
    res.color = mix(res.color, vec3(1.0), edge);
    return res;
}

/* Single-tap hard visibility for raymarching (volumetric light). Returns tinted transmittance. */
vec3 shadowVisibilityFast(vec3 playerPos, out float waterDepth) {
    waterDepth = 0.0;
    vec3 sp = distortShadowClip(playerToShadowClip(playerPos)) * 0.5 + 0.5;
    if (any(lessThan(sp.xy, vec2(0.0))) || any(greaterThan(sp.xy, vec2(1.0))) || sp.z >= 1.0) return vec3(1.0);
    float d1 = texture(shadowtex1, sp.xy).r;
    if (d1 < sp.z) return vec3(0.0);
    #ifdef COLORED_SHADOWS
    float d0 = texture(shadowtex0, sp.xy).r;
    if (d0 < sp.z) {
        vec4 sc = texture(shadowcolor0, sp.xy);
        if (sc.a > 0.8) { waterDepth = shadowDepthToMetres(sp.z - d0); return vec3(1.0); }
        return sc.rgb;
    }
    #endif
    return vec3(1.0);
}

#endif /* SHADOW_PASS */
#endif
