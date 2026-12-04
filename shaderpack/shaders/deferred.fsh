#version 330 compatibility
/*
 * Aurora Realism — deferred lighting.
 *  - SSAO (normal-oriented hemisphere, view space)                    [AMBIENT_OCCLUSION]
 *  - optional one-bounce screen-space indirect light from TAA history [SSIL, experimental]
 *  - screen-space contact shadows                                     [CONTACT_SHADOWS]
 *  - LabPBR material decode, rain wetness, PBR direct + ambient lighting, emission
 *  - sky (LUT + sun/moon discs + stars) and clouds for sky pixels
 * Output: colortex0 = HDR radiance.
 */
#define SKY_LIGHTING
#include "/lib/common.glsl"

uniform sampler2D colortex0;
uniform sampler2D colortex1;
uniform sampler2D colortex2;
uniform sampler2D colortex3;
uniform sampler2D colortex7;
uniform sampler2D depthtex0;
uniform sampler2D noisetex;

#define SKY_LUT_SAMPLER colortex3
#define NOISE_SAMPLER noisetex
#include "/lib/atmosphere.glsl"
#include "/lib/clouds.glsl"
#include "/lib/pbr.glsl"
#include "/lib/shadows.glsl"
#include "/lib/waves.glsl"
#include "/lib/lighting.glsl"

in vec2 texcoord;
flat in vec3 lightCol;
flat in vec3 sunCol;
flat in vec3 moonCol;
flat in vec3 skyUp;
flat in vec3 skySide;
flat in vec3 groundBounce;

/* RENDERTARGETS: 0 */
layout(location = 0) out vec4 outColor;

/* ------------------------------------------------------------------------------------------------ */
vec3 renderSky(vec3 V, float dither) {
    if (!hasSkylight) {
        vec3 f = srgbToLinear(fogColor);
        if (hasCeiling) return f * 0.6;                                    // Nether: haze colour
        /* The End: dark violet void with stars */
        vec3 endSky = vec3(0.012, 0.008, 0.02) + f * 0.05;
        return endSky + stars(V, 1.0) * 0.6;
    }
    vec3 sd = sunDirWorld();
    vec3 md = moonDirWorld();
    vec3 sky = sampleSkyLut(V);
    float night = 1.0 - smoothstep(-0.12, 0.05, sd.y);
    sky += stars(V, night * (1.0 - rainStrength));
    sky += sunDisc(V, sd, sunCol) * (1.0 - rainStrength);
    sky += moonDisc(V, md, moonCol) * (1.0 - rainStrength) * smoothstep(-0.05, 0.05, md.y);

    #if CLOUDS > 0
    if (V.y > 0.0 || cameraPosition.y > CLOUD_BOTTOM) {
        vec3 cloudLight = lightCol * 1.0;
        vec3 cloudAmb = skyUp * RCP_PI * 0.9;
        #if CLOUDS == 2
        vec4 c = cloudsVolumetric(V, 1e9, lightDirWorld(), cloudLight, cloudAmb, dither);
        #else
        vec4 c = cloudsPlanar(V, lightDirWorld(), cloudLight, cloudAmb);
        #endif
        /* aerial perspective: distant clouds take on the sky colour */
        sky = sky * c.a + c.rgb;
    }
    #endif
    return sky;
}

/* ------------------------------------------------------------------------------------------------ */
float computeSSAO(vec3 viewPos, vec3 viewN, float dither, out vec3 indirect) {
    indirect = vec3(0.0);
    #if AMBIENT_OCCLUSION == 0
    return 1.0;
    #else
    float radius = AO_RADIUS * 0.75;
    vec3 t = normalize(cross(abs(viewN.y) < 0.99 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0), viewN));
    vec3 b = cross(viewN, t);
    float occ = 0.0;
    float rot = dither * TAU;
    for (int i = 0; i < AO_SAMPLES; i++) {
        float fi = (float(i) + 0.5) / float(AO_SAMPLES);
        /* cosine-weighted hemisphere direction (Fibonacci spiral, rotated per pixel) */
        float r = sqrt(fi);
        float phi = float(i) * 2.39996323 + rot;
        vec3 dir = t * (r * cos(phi)) + b * (r * sin(phi)) + viewN * sqrt(1.0 - fi);
        float scale = mix(0.25, 1.0, fract(fi * 7.31 + dither));
        vec3 s = viewPos + dir * radius * scale;
        vec3 sp = viewToScreen(s);
        if (sp.x < 0.0 || sp.x > 1.0 || sp.y < 0.0 || sp.y > 1.0) continue;
        float sd = texture(depthtex0, sp.xy).r;
        vec3 sv = screenToView(sp.xy, sd);
        float delta = sv.z - s.z;
        float range = smoothstep(0.0, 1.0, radius / max(abs(viewPos.z - sv.z), 1e-3));
        if (delta > 0.03) {
            occ += range;
            #ifdef SSIL
            /* the occluder reflects light toward us: previous-frame radiance as a one-bounce estimate */
            vec3 toS = normalize(sv - viewPos);
            indirect += texture(colortex7, sp.xy).rgb * saturate(dot(viewN, toS)) * range;
            #endif
        }
    }
    #ifdef SSIL
    indirect /= float(AO_SAMPLES);
    #endif
    float ao = 1.0 - occ / float(AO_SAMPLES);
    return pow(saturate(ao), AO_STRENGTH * 1.3);
    #endif
}

float contactShadow(vec3 viewPos, vec3 lightView, float dither) {
    #ifdef CONTACT_SHADOWS
    float dist = -viewPos.z;
    if (dist > 32.0) return 1.0;
    float len = 0.25 + dist * 0.01;
    const int STEPS = 10;
    for (int i = 1; i <= STEPS; i++) {
        vec3 p = viewPos + lightView * len * (float(i) - dither) / float(STEPS);
        vec3 sp = viewToScreen(p);
        if (sp.x < 0.0 || sp.x > 1.0 || sp.y < 0.0 || sp.y > 1.0) break;
        float d = texture(depthtex0, sp.xy).r;
        float diff = linearizeDepth(sp.z) - linearizeDepth(d);
        if (diff > 0.02 && diff < 0.35) return 1.0 - smoothstep(32.0, 24.0, dist);   // fades out with distance
    }
    #endif
    return 1.0;
}

/* ------------------------------------------------------------------------------------------------ */
void main() {
    vec2 uv = texcoord;
    float depth = texture(depthtex0, uv).r;
    float dither = temporalDither(gl_FragCoord.xy);
    vec3 viewPos = screenToView(uv, depth);
    vec3 playerPos = viewToPlayer(viewPos);
    vec3 Vdir = normalize(playerPos);

    if (depth >= 1.0) {
        outColor = vec4(renderSky(Vdir, dither), 1.0);
        return;
    }

    vec4 c0 = texture(colortex0, uv);
    vec4 c1 = texture(colortex1, uv);
    int id; vec2 lm;
    unpackIdLight(c1.z, id, lm);

    /* forward-lit pixels (hand, particles …) and unknown data are passed through untouched */
    if (id == MAT_FORWARD || id == MAT_HAND || id == MAT_NONE || id > MAT_PORTAL) {
        outColor = vec4(c0.rgb, 1.0);
        return;
    }

    vec3 albedo = c0.rgb;
    float ao = c0.a;
    vec3 N = decodeNormal(c1.xy);
    vec4 spec = texture(colortex2, uv);
    Material m = decodeMaterial(albedo, spec);

    /* geometric normal from depth derivatives (robust against normal maps for biasing) */
    vec3 geoN = normalize(cross(dFdx(playerPos), dFdy(playerPos)));
    if (dot(geoN, N) < 0.0) geoN = -geoN;
    if (any(isnan(geoN)) || abs(dot(geoN, N)) < 0.2) geoN = N;

    vec3 viewN = mat3(gbufferModelView) * N;
    vec3 indirect;
    float ssao = computeSSAO(viewPos, viewN, dither, indirect);

    /* rain */
    float wet = puddleMask(playerPos + cameraPosition, geoN, lm.y);
    applyWetness(m, N, geoN, wet);

    vec3 L = lightDirWorld();
    LightInputs s;
    s.playerPos = playerPos; s.N = N; s.geoN = geoN; s.V = -Vdir; s.lm = lm;
    s.ao = ao * ssao; s.id = id; s.dither = dither;
    LightOutputs lo = shadeSurface(s, m, L, lightCol, skyUp, skySide, groundBounce, false);
    vec3 color = lo.color;

    /* contact shadows only darken the direct term already computed: approximate by scaling direct sun */
    #ifdef CONTACT_SHADOWS
    if (maxOf(lo.shadow) > 0.01 && dot(geoN, L) > 0.0) {
        float cs = contactShadow(viewPos, mat3(gbufferModelView) * L, dither);
        if (cs < 1.0) {
            vec3 diff, specD;
            brdfDirect(m, N, -Vdir, L, diff, specD);
            color -= (diff + specD) * lightCol * lo.shadow * (1.0 - cs);
            color = max(color, vec3(0.0));
        }
    }
    #endif

    #ifdef SSIL
    color += m.albedo * indirect * 0.5 * (m.metal ? 0.0 : 1.0);
    #endif

    /* ambient specular: sky reflection for surfaces not handled by SSR in composite */
    {
        vec3 R = reflect(Vdir, N);
        float NoV = saturate(dot(N, -Vdir));
        vec3 env = envBRDFApprox(m.f0, m.roughness, NoV);
        if (m.metal && m.metalId > 0) env = materialFresnel(m, NoV) * mix(0.6, 1.0, 1.0 - m.roughness);
        vec3 skyRefl = hasSkylight ? sampleEnvironment(R, groundBounce * (2.0 * RCP_PI)) : srgbToLinear(fogColor) * 0.5;
        float occl = skyLightFalloff(lm.y) * ao * ssao;
        #ifdef SSR_OPAQUE
        /* smooth surfaces get their reflection (including the sky fallback) in composite */
        float ssrWeight = smoothstep(0.55, 0.35, m.roughness);
        #else
        float ssrWeight = 0.0;
        #endif
        color += skyRefl * env * occl * (1.0 - ssrWeight) * (1.0 - m.roughness * 0.6);
    }

    /* emission (LabPBR alpha channel or block fallback) */
    float emission = m.emission;
    if (id == MAT_LAVA) emission = max(emission, 0.9);
    color += m.albedo * emission * 4.0 * EMISSION_STRENGTH;

    #if DEBUG_VIEW == 1
    color = albedo;
    #elif DEBUG_VIEW == 2
    color = N * 0.5 + 0.5;
    #elif DEBUG_VIEW == 3
    color = vec3(lm, 0.0);
    #elif DEBUG_VIEW == 4
    color = vec3(ssao * ao);
    #elif DEBUG_VIEW == 5
    color = lo.shadow;
    #elif DEBUG_VIEW == 6
    color = spec.rgb;
    #endif

    outColor = vec4(color, 1.0);
}
