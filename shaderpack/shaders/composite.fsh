#version 330 compatibility
/*
 * Aurora Realism — composite: translucent surfaces, reflections and fog.
 *
 *  Water / glass / ice (depthtex0 < depthtex1):
 *    refraction   — Snell's law in view space, re-projected; rejected if it lands in front of the surface
 *    absorption   — Beer–Lambert exp(−σt·d) over the refracted path, plus single-scattering in-scatter
 *                   L·σs/σt·(1 − exp(−σt·d)) from sun and sky light inside the water column
 *    reflection   — screen-space reflections against the opaque depth (depthtex1), sky-LUT fallback
 *                   occluded by the sky lightmap; Schlick Fresnel (water n = 1.333, glass n = 1.5),
 *                   total internal reflection when looking up from below the surface
 *    sun glint    — GGX highlight with the shadow-map visibility of the surface
 *  Smooth opaque materials (LabPBR smoothness / metals / rain puddles): glossy SSR.
 *  Fog: atmospheric perspective + border fog, underwater fog, lava / powder snow / blindness.
 */
#define SKY_LIGHTING
#include "/lib/common.glsl"

uniform sampler2D colortex0;
uniform sampler2D colortex1;
uniform sampler2D colortex2;
uniform sampler2D colortex3;
uniform sampler2D colortex4;
uniform sampler2D colortex5;
uniform sampler2D depthtex0;
uniform sampler2D depthtex1;
uniform sampler2D noisetex;

#define SKY_LUT_SAMPLER colortex3
#define NOISE_SAMPLER noisetex
#define SSR_DEPTH depthtex1
#define SSR_COVER_DEPTH depthtex0
#include "/lib/atmosphere.glsl"
#include "/lib/clouds.glsl"
#include "/lib/pbr.glsl"
#include "/lib/shadows.glsl"
#include "/lib/waves.glsl"
#include "/lib/lighting.glsl"
#include "/lib/ssr.glsl"

in vec2 texcoord;
flat in vec3 lightCol;
flat in vec3 sunCol;
flat in vec3 moonCol;
flat in vec3 skyUp;
flat in vec3 skySide;
flat in vec3 groundBounce;

/* RENDERTARGETS: 0 */
layout(location = 0) out vec4 outColor;

/* ---------------------------------------------------------------- water optics ------------------- */
vec3 waterAbsorption(vec3 biomeTint) {
    vec3 base = vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B);
    /* biome water colour → absorption: channels the tint suppresses are absorbed faster */
    vec3 t = srgbToLinear(biomeTint);
    t = t / max(maxOf(t), 1e-3);
    vec3 fromTint = -log(max(t, vec3(0.04))) * 0.18 + base * 0.6;
    return mix(base, fromTint, WATER_VANILLA_TINT);
}
vec3 waterScattering() { return vec3(0.0018, 0.0060, 0.0072) * WATER_TURBIDITY * 6.0; }

/* radiance in-scattered by the water column (single scattering, isotropic-ish) */
vec3 waterInscatter(vec3 sigmaS, vec3 sigmaT, float dist, vec3 lightInWater) {
    return lightInWater * sigmaS / sigmaT * (1.0 - exp(-sigmaT * dist));
}

/* sky / environment seen in a reflected direction when SSR misses */
vec3 reflectionFallback(vec3 R, float skyLM, bool underwater, vec3 underwaterColor) {
    if (underwater) return underwaterColor;
    if (!hasSkylight) return srgbToLinear(fogColor) * 0.6 * skyLM;
    vec3 sky = sampleEnvironment(R, groundBounce * (2.0 * RCP_PI));
    #if CLOUDS > 0
    if (R.y > 0.0) {
        vec4 c = cloudsPlanar(R, lightDirWorld(), lightCol, skyUp * RCP_PI * 0.9);
        sky = sky * c.a + c.rgb;
    }
    #endif
    /* the sky is only visible where the surface itself sees the sky */
    return sky * smoothstep(0.35, 0.95, skyLM);
}

/* ---------------------------------------------------------------- fog ---------------------------- */
vec3 applyAirFog(vec3 color, vec3 playerPos, bool isSky) {
    if (isSky) return color;
    float dist = length(playerPos);
    vec3 V = playerPos / dist;
    if (!hasSkylight) {
        /* Nether / End: thick dimension fog */
        float density = hasCeiling ? 0.018 : 0.006;
        float f = 1.0 - exp(-dist * density * FOG_DENSITY);
        return mix(color, srgbToLinear(fogColor) * (hasCeiling ? 0.6 : 0.08), f);
    }
    /* exponential height fog: density decays above sea level */
    float worldY = playerPos.y + cameraPosition.y;
    float h0 = max(cameraPosition.y - 63.0, 0.0), h1 = max(worldY - 63.0, 0.0);
    const float FALLOFF = 0.012;
    float heightTerm = abs(h1 - h0) > 0.01 ? (exp(-FALLOFF * h0) - exp(-FALLOFF * h1)) / (FALLOFF * (h1 - h0)) : exp(-FALLOFF * h0);
    float density = (0.0011 + rainStrength * 0.0035 * RAIN_FOG) * FOG_DENSITY;
    /* thicker haze around sunrise / sunset (morning fog) */
    float sunH = sunDirWorld().y;
    density *= 1.0 + VL_MORNING_FOG * 2.0 * exp(-sunH * sunH * 60.0);
    float fogT = exp(-dist * density * heightTerm);
    /* caves: fog colour comes from the sky only if the player can see the sky */
    float skyVis = mix(0.15, 1.0, skyLightEye());
    vec3 fogCol = sampleSkyLut(normalize(vec3(V.x, max(V.y, 0.0) * 0.6 + 0.02, V.z))) * skyVis;
    color = mix(fogCol, color, fogT);
    #ifdef BORDER_FOG
    float border = smoothstep(far * 0.72, far * 0.98, length(playerPos.xz));
    color = mix(color, sampleSkyLut(normalize(vec3(V.x, max(V.y, 0.0), V.z))) * skyVis, border);
    #endif
    return color;
}

vec3 underwaterLight(float skyLM) {
    /* light available inside the water around the camera */
    return (lightCol * 0.35 + skyUp * 0.5) * RCP_PI * mix(0.2, 1.0, skyLM);
}

vec3 applyUnderwaterFog(vec3 color, float dist, vec3 absorb) {
    vec3 sigmaS = waterScattering();
    vec3 sigmaT = (absorb + sigmaS) * UNDERWATER_FOG;
    vec3 T = exp(-sigmaT * dist);
    return color * T + waterInscatter(sigmaS * UNDERWATER_FOG, sigmaT, dist, underwaterLight(skyLightEye()));
}

/* ---------------------------------------------------------------- main --------------------------- */
void main() {
    vec2 uv = texcoord;
    float dither = temporalDither(gl_FragCoord.xy);
    float depth0 = texture(depthtex0, uv).r;
    float depth1 = texture(depthtex1, uv).r;
    vec3 view0 = screenToView(uv, depth0);
    vec3 view1 = screenToView(uv, depth1);
    vec3 player0 = viewToPlayer(view0);
    vec3 V = normalize(player0);                  // camera -> surface
    vec3 color = texture(colortex0, uv).rgb;
    bool eyeWater = isEyeInWater == 1;
    vec3 defaultAbsorb = vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B);

    if (depth0 < depth1) {
        /* ======================================================== translucent surface */
        vec4 tAlb = texture(colortex4, uv);
        vec4 tDat = texture(colortex5, uv);
        int id; vec2 lm;
        unpackIdLight(tDat.z, id, lm);
        vec3 N = decodeNormal(tDat.xy);
        bool water = id == MAT_WATER;
        bool fromBelow = dot(N, V) > 0.0;
        if (fromBelow) N = -N;
        float NoV = saturate(dot(N, -V));

        float n1 = 1.0, n2 = 1.333;
        if (id == MAT_GLASS || id == MAT_TRANSLUCENT || id == MAT_PORTAL) n2 = 1.5;
        if (id == MAT_ICE) n2 = 1.31;
        float eta = (fromBelow && water) || (eyeWater && water) ? n2 / n1 : n1 / n2;
        vec3 viewN = mat3(gbufferModelView) * N;
        vec3 viewDir = normalize(view0);
        vec3 rd = refract(viewDir, viewN, eta);
        bool tir = dot(rd, rd) < 1e-4;

        /* ---------------- refraction */
        vec2 refrUV = uv;
        #ifdef WATER_REFRACTION
        if (!tir) {
            float thick = water ? clamp(distance(view0, view1), 0.0, 5.0) : 0.35;
            vec3 hit = view0 + rd * thick * REFRACTION_STRENGTH;
            vec2 cand = viewToScreen(hit).xy;
            /* fade the offset near the screen border */
            cand = mix(uv, cand, smoothstep(0.0, 0.04, min(min(cand.x, cand.y), min(1.0 - cand.x, 1.0 - cand.y))));
            float dc = texture(depthtex1, cand).r;
            if (dc > depth0 && cand == clamp(cand, 0.0, 1.0)) refrUV = cand;
        }
        #endif
        vec3 behind = texture(colortex0, refrUV).rgb;
        float d1r = texture(depthtex1, refrUV).r;
        vec3 view1r = screenToView(refrUV, d1r);
        float path = d1r >= 1.0 ? 256.0 : distance(view0, view1r);

        /* ---------------- shadow / light at the surface */
        vec3 L = lightDirWorld();
        float NoL = dot(N, L);
        ShadowResult sr = sampleShadow(player0, N, max(NoL, 0.2), dither);
        vec3 surfShadow = sr.color;
        float farFade = smoothstep(shadowDistance * 0.85, shadowDistance, length(player0));
        surfShadow = mix(surfShadow, vec3(smoothstep(0.6, 0.95, lm.y)), farFade);
        if (!hasSkylight) surfShadow = vec3(0.0);

        vec3 transmitted;
        vec3 f0;
        float roughness;
        if (water) {
            f0 = vec3(0.02);
            roughness = 0.02;
            vec3 absorb = waterAbsorption(tAlb.rgb);
            vec3 sigmaS = waterScattering();
            vec3 sigmaT = absorb + sigmaS;
            if (!eyeWater && !fromBelow) {
                /* light inside the water column: sun (absorbed on its way down) + sky */
                vec3 sunIn = lightCol * surfShadow * exp(-absorb * min(path, 6.0) * 0.5) * 0.45 * RCP_PI;
                vec3 skyIn = skyUp * RCP_PI * skyLightFalloff(lm.y) * 0.8;
                vec3 T = exp(-sigmaT * path);
                transmitted = behind * T + waterInscatter(sigmaS, sigmaT, path, sunIn + skyIn);
                defaultAbsorb = absorb;
            } else {
                /* looking up from below: the world above is seen through the surface */
                transmitted = behind;
            }
        } else {
            /* glass, ice, slime, honey, portals: tinted transmission + diffuse body colour */
            vec3 tint = srgbToLinear(tAlb.rgb);
            float a = tAlb.a;
            f0 = vec3(id == MAT_ICE ? 0.018 : 0.04);
            roughness = id == MAT_ICE ? 0.08 : 0.03;
            vec3 filterCol = mix(vec3(1.0), tint / max(maxOf(tint), 1e-3), saturate(a * 1.3));
            vec3 diffuseLight = (lightCol * surfShadow * saturate(NoL) + skyAmbient(N, skyUp, skySide, groundBounce) * skyLightFalloff(lm.y)
                                + blockLightColor() * blockLightFalloff(lm.x) * 7.0 * BLOCK_LIGHT) * RCP_PI;
            vec3 body = tint * diffuseLight;
            if (id == MAT_PORTAL) body += tint * 3.0 * EMISSION_STRENGTH;
            transmitted = mix(behind * filterCol, body, a * 0.55);
        }

        /* ---------------- reflection */
        vec3 R = reflect(V, N);
        /* steep wave normals at grazing angles can reflect below the water plane; such rays would hit the
           next wave, not the shore, so keep them just above the surface */
        if (water && !fromBelow && R.y < 0.03) R = normalize(vec3(R.x, 0.03, R.z));
        float F = tir ? 1.0 : fresnelSchlick(NoV, f0).r;
        if (fromBelow && water && !tir) F = fresnelSchlick(saturate(dot(-V, N)), vec3(0.02)).r;
        vec3 uwColor = waterInscatter(waterScattering(), defaultAbsorb + waterScattering(), 30.0, underwaterLight(skyLightEye()));
        vec3 refl = reflectionFallback(R, lm.y, fromBelow || eyeWater, uwColor);
        #if WATER_REFLECTIONS == 1
        if (F > 0.01) {
            vec3 viewR = mat3(gbufferModelView) * R;
            vec3 hit = traceSSR(view0, viewR, dither);
            if (hit.z > 0.0) refl = mix(refl, texture(colortex0, hit.xy).rgb, hit.z);
        }
        #endif

        /* ---------------- sun / moon glint */
        vec3 Hh = normalize(L - V);
        float NoH = saturate(dot(N, Hh));
        float a = max(roughness * roughness, 0.0016);
        float spec = distributionGGX(NoH, a) * visibilitySmithGGX(NoV, saturate(NoL), a) * saturate(NoL);
        vec3 glint = lightCol * surfShadow * spec * fresnelSchlick(saturate(dot(-V, Hh)), f0) * (fromBelow ? 0.0 : 1.0);

        color = mix(transmitted, refl, F) + glint;
    }
    #ifdef SSR_OPAQUE
    else if (depth0 < 1.0) {
        /* ======================================================== glossy opaque reflections */
        vec4 c1 = texture(colortex1, uv);
        int id; vec2 lm;
        unpackIdLight(c1.z, id, lm);
        if (id != MAT_FORWARD && id != MAT_HAND && id != MAT_NONE && id <= MAT_PORTAL) {
            vec4 spec = texture(colortex2, uv);
            Material m = decodeMaterial(vec3(0.5), spec);
            vec3 N = decodeNormal(c1.xy);
            float wet = puddleMask(player0 + cameraPosition, N, lm.y);
            vec3 geoN = N;
            applyWetness(m, N, geoN, wet);
            float w = smoothstep(0.55, 0.35, m.roughness);
            if (w > 0.0) {
                /* glossy: jitter the reflection vector inside the GGX lobe (TAA resolves the noise) */
                vec2 xi = vec2(dither, fract(dither * 7.13 + 0.37));
                float phi = xi.x * TAU;
                float cosT = sqrt((1.0 - xi.y) / (1.0 + (m.alpha * m.alpha - 1.0) * xi.y));
                float sinT = sqrt(1.0 - cosT * cosT);
                vec3 tt = normalize(cross(abs(N.y) < 0.99 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0), N));
                vec3 H = normalize(tt * cos(phi) * sinT + cross(N, tt) * sin(phi) * sinT + N * cosT);
                vec3 R = reflect(V, H);
                if (dot(R, N) < 0.0) R = reflect(V, N);
                /* keep grazing rays above the surface (they would otherwise hit the ground right behind it) */
                R = normalize(R + N * max(0.03 - dot(R, N), 0.0));
                float NoV = saturate(dot(N, -V));
                vec3 albedo = texture(colortex0, uv).rgb;   // already lit; only needed for the metal tint
                vec3 env = envBRDFApprox(m.f0, m.roughness, NoV);
                if (m.metal && m.metalId > 0) env = materialFresnel(m, NoV);
                vec3 refl = reflectionFallback(R, lm.y, eyeWater, vec3(0.0));
                vec3 hit = traceSSR(view0, mat3(gbufferModelView) * R, dither);
                if (hit.z > 0.0) refl = mix(refl, texture(colortex0, hit.xy).rgb, hit.z);
                color += refl * env * w;
            }
        }
    }
    #endif

    /* ======================================================== fog */
    bool isSky = depth0 >= 1.0;
    if (isEyeInWater == 0) {
        color = applyAirFog(color, player0, isSky);
    } else if (eyeWater) {
        float dist = isSky ? 96.0 : length(player0);
        color = applyUnderwaterFog(color, dist, defaultAbsorb);
    } else if (isEyeInWater == 2) {
        float f = 1.0 - exp(-length(player0) * 1.2);
        color = mix(color, vec3(1.6, 0.35, 0.03), f);                    // lava
    } else if (isEyeInWater == 3) {
        float f = 1.0 - exp(-length(player0) * 0.8);
        color = mix(color, vec3(0.55, 0.62, 0.7) * (skyUp * RCP_PI + 0.05), f);   // powder snow
    }
    float darkFog = max(blindness, darknessFactor);
    if (darkFog > 0.0) color *= mix(1.0, exp(-length(player0) * 0.35), darkFog);

    outColor = vec4(max(color, vec3(0.0)), 1.0);
}
