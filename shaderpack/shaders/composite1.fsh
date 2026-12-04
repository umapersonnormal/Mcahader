#version 330 compatibility
/*
 * Aurora Realism — volumetric light (god rays).
 *
 * Runs at 1/VL_RESOLUTION of the screen (scale.composite1 in shaders.properties); the viewport covers the
 * lower-left part of colortex6, texcoord still spans the full screen.
 *
 * For each pixel a ray is marched from the camera to the visible surface (capped at the shadow
 * distance). At every step the shadow map gives the sun/moon visibility (with stained-glass tint and
 * the water thickness above the sample), and single scattering is accumulated:
 *     dL = T · σs(h) · P(θ) · E_light · visibility · dt,     T *= exp(−σt(h) · dt)
 * Air: Rayleigh + Mie (Cornette-Shanks phase, VL_MIE_G), exponential height falloff, more haze at
 * sunrise/sunset and in rain. Underwater: water extinction, strongly forward phase, wave-driven shafts.
 * Output: colortex6.rgb = in-scattered radiance, .a = transmittance along the ray.
 */
#define SKY_LIGHTING
#include "/lib/common.glsl"

uniform sampler2D depthtex0;
uniform sampler2D noisetex;

#include "/lib/atmosphere.glsl"
#include "/lib/shadows.glsl"

in vec2 texcoord;
flat in vec3 lightCol;
flat in vec3 sunCol;
flat in vec3 moonCol;
flat in vec3 skyUp;
flat in vec3 skySide;
flat in vec3 groundBounce;

/* RENDERTARGETS: 6 */
layout(location = 0) out vec4 outVL;

void main() {
    #ifndef VOLUMETRIC_LIGHT
    outVL = vec4(0.0, 0.0, 0.0, 1.0);
    return;
    #else
    if (!hasSkylight || maxOf(lightCol) < 1e-6) { outVL = vec4(0.0, 0.0, 0.0, 1.0); return; }
    bool underwater = isEyeInWater == 1;
    #ifndef VL_UNDERWATER
    if (underwater) { outVL = vec4(0.0, 0.0, 0.0, 1.0); return; }
    #endif
    if (isEyeInWater > 1) { outVL = vec4(0.0, 0.0, 0.0, 1.0); return; }

    float depth = texture(depthtex0, texcoord).r;
    vec3 viewPos = screenToView(texcoord, depth);
    vec3 playerPos = viewToPlayer(viewPos);
    float rayLen = length(playerPos);
    vec3 dir = playerPos / rayLen;
    float maxLen = underwater ? 48.0 : min(shadowDistance * 1.1, far);
    if (depth >= 1.0) rayLen = maxLen;
    rayLen = min(rayLen, maxLen);

    vec3 L = lightDirWorld();
    float cosT = dot(dir, L);
    float dither = temporalDither(gl_FragCoord.xy);
    float eyeSky = skyLightEye();

    /* medium coefficients (per block) */
    vec3 sigmaS, sigmaT;
    float phase;
    if (underwater) {
        vec3 absorb = vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B);
        sigmaS = vec3(0.0018, 0.0060, 0.0072) * WATER_TURBIDITY * 6.0 * VL_DENSITY;
        sigmaT = absorb + sigmaS;
        phase = mix(phaseHG(cosT, 0.82), phaseHG(cosT, 0.3), 0.3);
    } else {
        float sunH = sunDirWorld().y;
        float morning = 1.0 + VL_MORNING_FOG * 3.0 * exp(-sunH * sunH * 40.0);
        float rain = 1.0 + rainStrength * 4.0;
        /* scaled-up Rayleigh/Mie so god rays read at Minecraft distances */
        vec3 rayleigh = BETA_RAYLEIGH * 40.0;
        float mie = 0.0018 * morning * rain;
        sigmaS = (rayleigh + vec3(mie)) * VL_DENSITY;
        sigmaT = sigmaS * 1.1;
        phase = (dot(rayleigh, vec3(0.333)) * phaseRayleigh(cosT) + mie * phaseCS(cosT, VL_MIE_G))
              / (dot(rayleigh, vec3(0.333)) + mie);
    }

    const int STEPS = VL_STEPS;
    float stepLen = rayLen / float(STEPS);
    vec3 scatter = vec3(0.0);
    vec3 T = vec3(1.0);
    for (int i = 0; i < STEPS; i++) {
        float t = (float(i) + dither) * stepLen;
        vec3 p = dir * t;
        float wy = p.y + cameraPosition.y;
        float hDensity = underwater ? 1.0 : exp(-max(wy - 63.0, 0.0) * 0.008);
        float waterDepth;
        vec3 vis = shadowVisibilityFast(p, waterDepth);
        /* outside the shadow map: trust the player's own sky exposure */
        vec3 sp = distortShadowClip(playerToShadowClip(p));
        if (max(abs(sp.x), abs(sp.y)) > 0.98) vis = vec3(eyeSky);
        if (underwater) {
            vec3 absorb = vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B);
            vis *= exp(-absorb * waterDepth);
            /* shafts: light focused by the waves above the sample (scrolling surface pattern) */
            vec2 surf = (p + cameraPosition + L * waterDepth).xz;
            float wave = texture(noisetex, surf * 0.09 + frameTimeCounter * 0.02).r;
            vis *= mix(1.0, smoothstep(0.35, 0.75, wave) * 1.8 + 0.1, saturate(waterDepth * 0.5));
        } else if (waterDepth > 0.0) {
            vis *= exp(-vec3(WATER_ABSORPTION_R, WATER_ABSORPTION_G, WATER_ABSORPTION_B) * waterDepth);
        }
        vec3 sT = sigmaT * hDensity;
        vec3 stepT = exp(-sT * stepLen);
        /* analytic integral of the in-scatter over the step */
        vec3 S = sigmaS * hDensity * vis * phase;
        scatter += T * S * (1.0 - stepT) / max(sT, vec3(1e-7));
        T *= stepT;
    }
    scatter *= lightCol;
    #if DEBUG_VIEW == 7
    scatter *= 4.0;
    #endif
    outVL = vec4(scatter, dot(T, vec3(0.333)));
    #endif
}
