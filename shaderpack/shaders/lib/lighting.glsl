/*
 * Aurora Realism — surface lighting shared by the deferred pass and forward-lit gbuffers programs.
 * Requires common.glsl, atmosphere.glsl, pbr.glsl, shadows.glsl.
 */
#ifndef AURORA_LIGHTING
#define AURORA_LIGHTING

/* ---------------------------------------------------------------- light sources ------------------ */
vec3 blockLightColor() { return blackbody(float(BLOCK_LIGHT_TEMP)); }

/*
 * Minecraft block light decreases by 1 per block; lm = (15 − d) / 15. Convert back to a distance and apply an
 * inverse-square-like falloff, faded to exactly 0 at light level 0.
 */
float blockLightFalloff(float lm) {
    float d = 15.0 * (1.0 - lm);
    return (1.0 / (0.09 * d * d + 0.35 * d + 1.0)) * smoothstep(0.0, 0.12, lm);
}


/* Irradiance of the ambient sky for a surface normal (directional ambient). */
vec3 skyAmbient(vec3 N, vec3 skyUp, vec3 skySide, vec3 groundBounce) {
    float up = N.y * 0.5 + 0.5;
    vec3 a = mix(skySide, skyUp, saturate(N.y));
    vec3 b = mix(groundBounce, skySide, up * 2.0);
    return N.y >= 0.0 ? a : b;
}

/* ---------------------------------------------------------------- rain wetness ------------------- */
float puddleMask(vec3 worldPos, vec3 geoN, float skyLM) {
    #ifdef RAIN_PUDDLES
    if (wetness < 0.01 || !hasSkylight) return 0.0;
    float exposure = smoothstep(0.86, 0.97, skyLM);
    float up = smoothstep(0.75, 0.98, geoN.y);
    float n = valueNoise(worldPos.xz * 0.35) * 0.6 + valueNoise(worldPos.xz * 1.3 + 17.0) * 0.4;
    float pud = smoothstep(0.56, 0.60, n + wetness * 0.08) * up;   // sharp puddle edges, ~30% cover
    return saturate(max(pud, 0.2 * up)) * exposure * wetness;
    #else
    return 0.0;
    #endif
}
/* Porous materials darken when wet; puddles become smooth water-like dielectrics. */
void applyWetness(inout Material m, inout vec3 N, vec3 geoN, float wet) {
    if (wet <= 0.0) return;
    float porous = m.metal ? 0.0 : mix(0.45, 1.0, m.porosity);
    m.albedo *= mix(1.0, 1.0 - 0.45 * porous, wet);
    float pudSmooth = mix(1.0 - m.roughness, 0.96, wet);
    m.roughness = 1.0 - pudSmooth;
    m.alpha = m.roughness * m.roughness;
    if (!m.metal) m.f0 = max(m.f0, vec3(0.02));
    N = normalize(mix(N, geoN, smoothstep(0.5, 1.0, wet)));
}

/* ---------------------------------------------------------------- main shading ------------------- */
struct LightInputs {
    vec3  playerPos;    // camera-relative world position
    vec3  N;            // shading normal (world)
    vec3  geoN;         // geometric normal (world)
    vec3  V;            // to-camera direction (world)
    vec2  lm;           // block, sky light [0,1]
    float ao;           // combined ambient occlusion
    int   id;
    float dither;
};

struct LightOutputs {
    vec3 color;
    vec3 shadow;
};

LightOutputs shadeSurface(LightInputs s, Material m, vec3 lightDir, vec3 lightCol,
                          vec3 skyUp, vec3 skySide, vec3 groundBounce, bool skipShadow) {
    LightOutputs o;
    float NoLgeo = dot(s.geoN, lightDir);
    bool foliage = s.id == MAT_LEAVES || s.id == MAT_PLANT;
    float sss = m.sss;
    #ifdef SUBSURFACE_SCATTERING
    if (foliage) sss = max(sss, 0.55);
    #else
    sss = 0.0;
    #endif

    /* ------------------------------------------------ direct light */
    vec3 shadow = vec3(0.0);
    vec3 direct = vec3(0.0);
    float waterDepth = 0.0;
    if (hasSkylight && maxOf(lightCol) > 1e-5 && (NoLgeo > 0.0 || sss > 0.0 || foliage)) {
        if (skipShadow) {
            shadow = vec3(smoothstep(0.6, 0.95, s.lm.y));
        } else {
            vec3 biasN = foliage ? lightDir * sign(NoLgeo + 1e-4) : s.geoN;
            ShadowResult sr = sampleShadow(s.playerPos, biasN, foliage ? 1.0 : NoLgeo, s.dither);
            shadow = sr.color;
            waterDepth = sr.waterDepth;
            /* beyond the shadow map the sky light decides (caves stay dark) */
            float dist = length(s.playerPos);
            float far = smoothstep(shadowDistance * 0.85, shadowDistance, dist);
            shadow = mix(shadow, vec3(smoothstep(0.6, 0.95, s.lm.y)), far);
        }
        #ifdef WATER_CAUSTICS
        if (waterDepth > 0.01) {
            vec3 absorb = vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B);
            shadow *= exp(-absorb * waterDepth) * waterCaustics(s.playerPos + cameraPosition, lightDir, waterDepth);
        }
        #else
        if (waterDepth > 0.01) shadow *= exp(-vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B) * waterDepth);
        #endif

        vec3 diff, spec;
        brdfDirect(m, s.N, s.V, lightDir, diff, spec);
        if (foliage) diff = m.albedo * RCP_PI * mix(saturate(dot(s.N, lightDir)), 0.75, 0.35);
        direct = (diff + spec) * lightCol * shadow;

        /* subsurface transmission: forward-scattered light leaving the back face */
        if (sss > 0.0) {
            float VoL = dot(-s.V, lightDir);
            float trans = mix(0.25, 1.0, phaseHG(VoL, 0.55) * 4.0 * PI * 0.25);
            float back = saturate(-dot(s.N, lightDir) * 0.6 + 0.4);
            direct += m.albedo * lightCol * shadow * sss * trans * back * RCP_PI * 0.9;
        }
    }

    /* ------------------------------------------------ ambient light */
    float skyLM = skyLightFalloff(s.lm.y);
    vec3 ambient = vec3(0.0);
    if (hasSkylight) {
        ambient += skyAmbient(s.N, skyUp, skySide, groundBounce) * skyLM * SKY_LIGHT;
    } else {
        /* Nether / End: ambient from the dimension fog colour */
        ambient += srgbToLinear(fogColor) * (hasCeiling ? 0.9 : 0.45) + vec3(0.02);
    }
    vec3 blockCol = blockLightColor();
    float bl = blockLightFalloff(s.lm.x) * 7.0 * BLOCK_LIGHT;
    /* dynamic hand light */
    float held = float(max(heldBlockLightValue, heldBlockLightValue2));
    if (held > 0.0) {
        float d = length(s.playerPos);
        bl = max(bl, blockLightFalloff(saturate((held - d) / 15.0)) * 7.0 * BLOCK_LIGHT * saturate(held - d));
    }
    ambient += blockCol * bl;
    ambient += vec3(MIN_LIGHT * 0.012) * (1.0 - skyLM) + vec3(nightVision * 0.4);
    ambient *= s.ao;

    vec3 kd = m.metal ? vec3(0.0) : (1.0 - envBRDFApprox(m.f0, m.roughness, saturate(dot(s.N, s.V))));
    o.color = direct + m.albedo * RCP_PI * ambient * kd;
    o.shadow = shadow;
    return o;
}

#endif
