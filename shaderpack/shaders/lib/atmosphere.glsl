/*
 * Aurora Realism — physically based atmosphere.
 *
 * Single-scattering Rayleigh + Mie (+ ozone absorption) integrated along the view ray.
 * The optical depth toward the light at every sample is evaluated analytically with a Chapman
 * grazing-incidence approximation, so the inner light-march loop of the classic O'Neil/Nishita
 * method is not needed. A coarse multiple-scattering term keeps twilight from turning black.
 *
 * The full sky is rendered once per frame into a small sky-view LUT (prepare pass, stored in the
 * top-right corner of colortex3) and sampled by the deferred / composite passes.
 *
 * Units: metres. Minecraft blocks are 1 m; the viewer is placed a few hundred metres above sea level so
 * that a small world still shows aerial perspective.
 */
#ifndef AURORA_ATMOSPHERE
#define AURORA_ATMOSPHERE

const float R_PLANET = 6360e3;
const float R_ATMOS  = 6460e3;
const float H_RAYLEIGH = 8000.0;
const float H_MIE      = 1200.0;
const vec3  BETA_RAYLEIGH = vec3(5.802e-6, 13.558e-6, 33.100e-6);   // sea-level scattering, 1/m
const float BETA_MIE_SCA  = 3.996e-6;
const float BETA_MIE_EXT  = 4.440e-6;
const vec3  BETA_OZONE    = vec3(0.650e-6, 1.881e-6, 0.085e-6);     // absorption only

const float SUN_ANGULAR_RADIUS  = 0.0093;   // ~0.53 deg diameter
const float MOON_ANGULAR_RADIUS = 0.0120;

/* HDR illuminance scale. Tuned with tests/offline_render.py so noon sunlight ≈ 10x sky ambient. */
#define SUN_ILLUMINANCE  (18.0 * SUN_INTENSITY)
#define MOON_ILLUMINANCE (0.055 * MOON_INTENSITY)

/* ---------------------------------------------------------------- phase functions ---------------- */
float phaseRayleigh(float cosTheta) { return 3.0 / (16.0 * PI) * (1.0 + cosTheta * cosTheta); }
float phaseHG(float cosTheta, float g) {
    float g2 = g * g;
    return (1.0 - g2) / (4.0 * PI * pow(max(1.0 + g2 - 2.0 * g * cosTheta, 1e-4), 1.5));
}
/* Cornette-Shanks variant: better Mie forward lobe + back scattering */
float phaseCS(float cosTheta, float g) {
    float g2 = g * g;
    return 3.0 / (8.0 * PI) * (1.0 - g2) * (1.0 + cosTheta * cosTheta)
         / ((2.0 + g2) * pow(max(1.0 + g2 - 2.0 * g * cosTheta, 1e-4), 1.5));
}

/* ---------------------------------------------------------------- geometry ----------------------- */
/* Ray / sphere (centered at origin). Returns (near, far) distances, far < 0 if no hit. */
vec2 raySphere(vec3 ro, vec3 rd, float radius) {
    float b = dot(ro, rd);
    float c = dot(ro, ro) - radius * radius;
    float d = b * b - c;
    if (d < 0.0) return vec2(-1.0);
    d = sqrt(d);
    return vec2(-b - d, -b + d);
}

/*
 * Optical depth (in units of scale height × sea-level density) from radius r toward cosZ,
 * using a Chapman-function approximation: Ch(x, mu) ≈ c / (c*mu + 1) with c = sqrt(pi/2 * x),
 * exact at mu = 1 and at the horizon (mu = 0, Ch = sqrt(pi x / 2)). Below the horizon the
 * full chord through the tangent point is used.
 */
float chapmanDepth(float r, float cosZ, float H) {
    float x = r / H;
    float h = (r - R_PLANET) / H;
    float c = sqrt(HALF_PI * x);
    if (cosZ >= 0.0) {
        return c / (c * cosZ + 1.0) * exp(-h);
    } else {
        float sinZ = sqrt(max(1.0 - cosZ * cosZ, 0.0));
        float rTangent = r * sinZ;                           // radius of closest approach
        float hT = (rTangent - R_PLANET) / H;
        if (hT < 0.0) return 1e6;                            // ray hits the planet: fully occluded
        float cT = sqrt(HALF_PI * rTangent / H);
        return 2.0 * cT * exp(-hT) - c / (1.0 - c * cosZ) * exp(-h);
    }
}

vec3 extinctionAt(float odR, float odM, float rain) {
    float mieScale = 1.0 + rain * 6.0;
    return BETA_RAYLEIGH * odR + BETA_MIE_EXT * mieScale * odM + BETA_OZONE * odR * 1.6;
}

/* Transmittance from a point at altitude `alt` toward direction with cos zenith `cosZ`. */
vec3 atmosphereTransmittance(float alt, float cosZ, float rain) {
    float r = R_PLANET + alt;
    float odR = chapmanDepth(r, cosZ, H_RAYLEIGH) * H_RAYLEIGH;
    float odM = chapmanDepth(r, cosZ, H_MIE) * H_MIE;
    return exp(-extinctionAt(odR, odM, rain));
}

float viewerAltitude() { return 350.0 + max(eyeAltitude - 63.0, 0.0) * 2.0; }

/*
 * In-scattered radiance along a view ray, for a light of unit illuminance in direction L.
 * Returns radiance; multiply by the light's illuminance.
 */
vec3 atmosphereScatter(vec3 V, vec3 L, int steps, float rain) {
    vec3 ro = vec3(0.0, R_PLANET + viewerAltitude(), 0.0);
    vec2 tAtm = raySphere(ro, V, R_ATMOS);
    vec2 tGround = raySphere(ro, V, R_PLANET);
    float tMax = tAtm.y;
    if (tGround.x > 0.0) tMax = tGround.x;
    tMax = min(tMax, 400e3);

    float mieScale = 1.0 + rain * 6.0;
    float cosTheta = dot(V, L);
    float pR = phaseRayleigh(cosTheta);
    float pM = phaseCS(cosTheta, mix(0.76, 0.6, rain));

    vec3 sumR = vec3(0.0), sumM = vec3(0.0), sumMS = vec3(0.0);
    float odR = 0.0, odM = 0.0;
    float tPrev = 0.0;
    for (int i = 0; i < steps; i++) {
        /* quadratic step distribution: dense near the viewer, sparse far away */
        float f = (float(i) + 0.5) / float(steps);
        float t = tMax * f * f;
        float dt = t - tPrev; tPrev = t;
        vec3 p = ro + V * t;
        float r = length(p);
        float alt = r - R_PLANET;
        float dR = exp(-alt / H_RAYLEIGH) * dt;
        float dM = exp(-alt / H_MIE) * dt;
        odR += dR; odM += dM;

        float cosZL = dot(p / r, L);
        float lR = chapmanDepth(r, cosZL, H_RAYLEIGH) * H_RAYLEIGH;
        float lM = chapmanDepth(r, cosZL, H_MIE) * H_MIE;
        vec3 T = exp(-extinctionAt(odR + lR, odM + lM, rain));

        sumR += T * dR;
        sumM += T * dM;
        /* coarse 2nd-order scattering: light that is out-scattered above this point, re-emitted isotropically */
        sumMS += exp(-extinctionAt(odR, odM, rain)) * (dR * BETA_RAYLEIGH + dM * BETA_MIE_SCA * mieScale)
               * saturate(cosZL + 0.25) * 0.6;
    }
    vec3 single = sumR * BETA_RAYLEIGH * pR + sumM * BETA_MIE_SCA * mieScale * pM;
    return single + sumMS * (1.0 / (4.0 * PI)) * (1.0 - exp(-(BETA_RAYLEIGH + BETA_MIE_SCA) * 12000.0)) * 6.0;
}

/* ---------------------------------------------------------------- sun / moon light colours ------- */
vec3 sunDirWorld()  { return normalize(mat3(gbufferModelViewInverse) * sunPosition); }
vec3 moonDirWorld() { return normalize(mat3(gbufferModelViewInverse) * moonPosition); }
vec3 lightDirWorld(){ return normalize(mat3(gbufferModelViewInverse) * shadowLightPosition); }

float moonPhaseBrightness() {           // full moon = 1, new moon ≈ 0.08
    /* Minecraft: phase 0 = full moon, 4 = new moon */
    return mix(1.0, 0.08, 1.0 - abs(float(moonPhase) - 4.0) / 4.0);
}

/* Sunlight reaching the ground (illuminance, HDR). */
vec3 sunIlluminance(vec3 sunDir, float rain) {
    vec3 T = atmosphereTransmittance(viewerAltitude(), sunDir.y, rain);
    return SUN_ILLUMINANCE * T * smoothstep(-0.03, 0.04, sunDir.y) * (1.0 - rain * 0.88);
}
vec3 moonIlluminance(vec3 moonDir, float rain) {
    vec3 T = atmosphereTransmittance(viewerAltitude(), moonDir.y, rain);
    /* slight purkinje-style blue shift for scotopic vision */
    return MOON_ILLUMINANCE * moonPhaseBrightness() * T * vec3(0.72, 0.85, 1.15)
         * smoothstep(-0.03, 0.04, moonDir.y) * (1.0 - rain * 0.88);
}
/* Colour of the light casting shadows (sun by day, moon by night). */
vec3 shadowLightIlluminance(float rain) {
    vec3 sd = sunDirWorld();
    return sd.y > 0.0 ? sunIlluminance(sd, rain) : moonIlluminance(moonDirWorld(), rain);
}

/* Full sky radiance in direction V (no sun/moon discs, no stars, no clouds). */
vec3 skyRadiance(vec3 V, int steps, float rain) {
    vec3 sd = sunDirWorld();
    vec3 md = moonDirWorld();
    vec3 sky = atmosphereScatter(V, sd, steps, rain) * SUN_ILLUMINANCE
             + atmosphereScatter(V, md, max(steps / 2, 4), rain) * MOON_ILLUMINANCE * moonPhaseBrightness() * vec3(0.72, 0.85, 1.15);
    /* rain: overcast sky converges to a desaturated grey */
    float overcast = luminance(sky);
    sky = mix(sky, vec3(overcast) * vec3(0.85, 0.9, 1.0), rain * 0.7) * (1.0 - rain * 0.35);
    /* faint airglow / light pollution floor so moonless nights are not pitch black */
    sky += vec3(0.0006, 0.0008, 0.0014) * (1.0 + V.y);
    return sky;
}

/* ---------------------------------------------------------------- sky-view LUT ------------------- */
#define SKY_LUT_W 192.0
#define SKY_LUT_H 96.0

vec2 skyLutOrigin() { return vec2(viewWidth - SKY_LUT_W, viewHeight - SKY_LUT_H); }

/* direction -> LUT uv (0..1); elevation mapped non-linearly to concentrate texels near the horizon */
vec2 dirToSkyLut(vec3 V) {
    float az = atan(V.x, V.z) * (0.5 * RCP_PI) + 0.5;
    float el = asin(clamp(V.y, -1.0, 1.0));
    float v = 0.5 + 0.5 * sign(el) * sqrt(abs(el) / HALF_PI);
    return vec2(az, v);
}
vec3 skyLutToDir(vec2 uv) {
    float az = (uv.x - 0.5) * TAU;
    float s = uv.y * 2.0 - 1.0;
    float el = sign(s) * s * s * HALF_PI;
    return vec3(sin(az) * cos(el), sin(el), cos(az) * cos(el));
}
/* Requires `uniform sampler2D colortex3;` in the including program. */
#ifdef SKY_LUT_SAMPLER
vec3 sampleSkyLut(vec3 V) {
    vec2 uv = dirToSkyLut(V);
    uv = clamp(uv, vec2(0.5 / SKY_LUT_W, 0.5 / SKY_LUT_H), vec2(1.0 - 0.5 / SKY_LUT_W, 1.0 - 0.5 / SKY_LUT_H));
    vec2 px = skyLutOrigin() + uv * vec2(SKY_LUT_W, SKY_LUT_H);
    return texture(SKY_LUT_SAMPLER, px / vec2(viewWidth, viewHeight)).rgb;
}
/* Environment radiance for reflections: sky above the horizon, lit ground (radiance = irradiance·albedo/π,
   passed in by the caller) below it. Minecraft terrain hides the true below-horizon sky. */
vec3 sampleEnvironment(vec3 R, vec3 groundRadiance) {
    vec3 sky = sampleSkyLut(normalize(vec3(R.x, max(R.y, 0.0) + 0.02, R.z)));
    return mix(sky, groundRadiance, smoothstep(0.0, -0.2, R.y));
}
#endif

/* ---------------------------------------------------------------- celestial bodies --------------- */
vec3 sunDisc(vec3 V, vec3 sunDir, vec3 sunIllum) {
    float cosA = dot(V, sunDir);
    float cosR = cos(SUN_ANGULAR_RADIUS);
    if (cosA < cosR - 0.0005) return vec3(0.0);
    float r = sqrt(max(1.0 - cosA * cosA, 0.0)) / sin(SUN_ANGULAR_RADIUS);       // 0 center .. 1 limb
    float mu = sqrt(max(1.0 - r * r, 0.0));
    vec3 limb = pow(vec3(mu), vec3(0.397, 0.503, 0.652));                       // limb darkening (per channel)
    float edge = smoothstep(cosR - 0.0005, cosR + 0.0002, cosA);
    /* radiance = illuminance / solid angle of the disc */
    return sunIllum * limb * edge / (PI * SUN_ANGULAR_RADIUS * SUN_ANGULAR_RADIUS) * 0.05;
}

vec3 moonDisc(vec3 V, vec3 moonDir, vec3 moonIllum) {
    float cosA = dot(V, moonDir);
    float cosR = cos(MOON_ANGULAR_RADIUS);
    if (cosA < cosR - 0.001) return vec3(0.0);
    /* local disc coordinates */
    vec3 right = normalize(cross(moonDir, vec3(0.0, 1.0, 0.0001)));
    vec3 up = cross(right, moonDir);
    vec2 p = vec2(dot(V, right), dot(V, up)) / sin(MOON_ANGULAR_RADIUS);
    float r2 = dot(p, p);
    if (r2 > 1.0) return vec3(0.0);
    vec3 n = vec3(p, sqrt(1.0 - r2));
    /* phase: light direction in disc space rotates through the 8 Minecraft phases */
    float ph = float(moonPhase) / 8.0 * TAU;
    vec3 l = normalize(vec3(sin(ph), 0.0, cos(ph)));   // phase 0: lit side faces the viewer
    float lit = smoothstep(-0.05, 0.1, dot(n, l));
    /* procedural maria / craters */
    float maria = 0.75 + 0.25 * smoothstep(0.3, 0.7, hash12(floor(p * 7.0 + 20.0)) * 0.6 + 0.4 * hash12(floor(p * 3.0 + 9.0)));
    float edge = smoothstep(1.0, 0.94, r2);
    return vec3(0.9, 0.93, 1.0) * maria * (lit + 0.015) * edge * 2.5 * MOON_INTENSITY;
}

vec3 stars(vec3 V, float nightFactor) {
    #ifdef STARS
    if (nightFactor <= 0.001 || V.y < -0.05) return vec3(0.0);
    /* stars rotate with the sky: use the sun-aligned frame */
    float ang = sunAngle * TAU;
    vec3 d = V;
    d.xy = mat2(cos(ang), -sin(ang), sin(ang), cos(ang)) * d.xy;
    vec3 cell = floor(d * 220.0);
    float h = hash13(cell);
    float star = smoothstep(0.9965, 1.0, h);
    if (star <= 0.0) return vec3(0.0);
    vec3 local = fract(d * 220.0) - 0.5;
    float shape = smoothstep(0.32, 0.0, length(local));
    float twinkle = 0.75 + 0.25 * sin(frameTimeCounter * (2.0 + h * 6.0) + h * 100.0);
    vec3 col = mix(vec3(1.0, 0.75, 0.55), vec3(0.7, 0.85, 1.0), hash13(cell + 7.0));
    return col * star * shape * twinkle * nightFactor * 0.6 * STAR_BRIGHTNESS * saturate(V.y * 6.0 + 0.3);
    #else
    return vec3(0.0);
    #endif
}

#endif
