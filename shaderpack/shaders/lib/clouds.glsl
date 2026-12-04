/*
 * Aurora Realism — clouds.
 *
 * CLOUDS == 2 : raymarched volumetric cumulus layer between CLOUD_ALTITUDE and CLOUD_ALTITUDE+CLOUD_THICKNESS.
 *               Density = coverage-remapped noise (two octaves of the tileable shipped noise texture,
 *               the second one sheared with height to break the 2D look) × vertical profile.
 *               Lighting: Beer–Lambert light march toward the sun/moon + "powder" term + dual-lobe HG.
 * CLOUDS == 1 : single-sample planar clouds (also used for cheap reflections).
 *
 * Requires `uniform sampler2D noisetex;` (textures/noise.png, 256², set in shaders.properties).
 */
#ifndef AURORA_CLOUDS
#define AURORA_CLOUDS

const float CLOUD_BOTTOM = float(CLOUD_ALTITUDE);
const float CLOUD_TOP    = float(CLOUD_ALTITUDE + CLOUD_THICKNESS);

vec2 cloudWind() { return vec2(1.0, 0.35) * frameTimeCounter * 2.2 * CLOUD_SPEED; }

float cloudCoverage() { return mix(CLOUD_COVERAGE, 0.92, rainStrength); }

/* Base shape (2 octaves) – world xz in blocks */
float cloudShape(vec2 xz) {
    vec2 p = (xz + cloudWind()) / 2400.0;
    float n = texture(noisetex, p).r * 0.65 + texture(noisetex, p * 2.7 + 0.31).r * 0.35;
    return n;
}

float cloudDensity(vec3 wp, bool detail) {
    float h = (wp.y - CLOUD_BOTTOM) / (CLOUD_TOP - CLOUD_BOTTOM);
    if (h <= 0.0 || h >= 1.0) return 0.0;
    float base = cloudShape(wp.xz);
    /* vertical profile: rounded bottoms, eroded tops */
    float profile = smoothstep(0.0, 0.18, h) * smoothstep(1.0, 0.45, h);
    float cov = cloudCoverage();
    float d = saturate((base - (1.0 - cov)) / max(cov, 0.05)) * profile;
    if (detail && d > 0.0) {
        vec2 q = (wp.xz + cloudWind() * 1.6 + vec2(wp.y * 0.9, -wp.y * 0.6)) / 380.0;
        float e = texture(noisetex, q).b;
        d = saturate(d - (1.0 - e) * 0.35 * (1.0 - d) - h * 0.12);
    }
    return d;
}

/*
 * Volumetric clouds along a world-space ray starting at the camera (player space dir V).
 * Returns rgb = in-scattered radiance, a = transmittance. maxDist limits the march (e.g. terrain).
 */
vec4 cloudsVolumetric(vec3 V, float maxDist, vec3 lightDir, vec3 lightCol, vec3 ambient, float dither) {
    vec3 ro = cameraPosition;
    if (abs(V.y) < 1e-4) return vec4(0.0, 0.0, 0.0, 1.0);
    float t0 = (CLOUD_BOTTOM - ro.y) / V.y;
    float t1 = (CLOUD_TOP - ro.y) / V.y;
    float tEnter = max(min(t0, t1), 0.0);
    float tExit  = min(max(t0, t1), maxDist);
    tExit = min(tExit, tEnter + 6000.0);
    if (tExit <= tEnter || tEnter > 30000.0) return vec4(0.0, 0.0, 0.0, 1.0);

    float stepLen = (tExit - tEnter) / float(CLOUD_STEPS);
    float cosT = dot(V, lightDir);
    /* dual-lobe phase: strong forward silver lining + soft back scattering */
    float phase = mix(phaseHG(cosT, 0.75), phaseHG(cosT, -0.25), 0.3) * 4.0 * PI;

    float T = 1.0;
    vec3 scatter = vec3(0.0);
    const float SIGMA = 0.045;              // extinction per block at density 1
    for (int i = 0; i < CLOUD_STEPS; i++) {
        vec3 p = ro + V * (tEnter + stepLen * (float(i) + dither));
        float d = cloudDensity(p, true);
        if (d <= 0.001) continue;
        /* light march */
        float od = 0.0;
        float lStep = (CLOUD_TOP - CLOUD_BOTTOM) / float(CLOUD_LIGHT_STEPS) * 0.55;
        for (int j = 1; j <= CLOUD_LIGHT_STEPS; j++) {
            od += cloudDensity(p + lightDir * lStep * (float(j) - 0.5), false) * lStep;
        }
        float lightT = exp(-SIGMA * od) ;
        float powder = 1.0 - exp(-SIGMA * od * 2.0 - d * 0.6);   // dark edges facing the light
        float hFrac = (p.y - CLOUD_BOTTOM) / (CLOUD_TOP - CLOUD_BOTTOM);
        vec3 S = lightCol * lightT * phase * mix(0.6, 1.0, powder) * 0.9
               + ambient * mix(0.35, 1.0, hFrac);
        float sigma = SIGMA * d;
        float stepT = exp(-sigma * stepLen);
        /* energy-conserving integration (Hillaire 2015) */
        scatter += T * S * (1.0 - stepT);
        T *= stepT;
        if (T < 0.02) break;
    }
    /* fade distant clouds into the atmosphere */
    float fade = exp(-tEnter / 14000.0);
    return vec4(scatter * fade, mix(1.0, T, fade));
}

/* Fast planar clouds (single noise evaluation at the mid layer). */
vec4 cloudsPlanar(vec3 V, vec3 lightDir, vec3 lightCol, vec3 ambient) {
    float mid = (CLOUD_BOTTOM + CLOUD_TOP) * 0.5;
    float t = (mid - cameraPosition.y) / V.y;
    if (V.y * (mid - cameraPosition.y) <= 0.0 || t > 25000.0) return vec4(0.0, 0.0, 0.0, 1.0);
    vec2 xz = cameraPosition.xz + V.xz * t;
    float base = cloudShape(xz);
    float cov = cloudCoverage();
    float d = saturate((base - (1.0 - cov)) / max(cov, 0.05));
    d = smoothstep(0.0, 0.7, d);
    float shade = saturate(1.0 - (cloudShape(xz + lightDir.xz * 60.0) - base) * 3.0);
    float cosT = dot(V, lightDir);
    vec3 col = lightCol * (0.25 + 0.75 * shade) * (0.08 + phaseHG(cosT, 0.6) * 0.6) + ambient;
    float fade = exp(-t / 12000.0);
    float a = d * 0.92 * fade;
    return vec4(col * a, 1.0 - a);
}

#endif
