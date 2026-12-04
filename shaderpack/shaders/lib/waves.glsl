/*
 * Aurora Realism — ocean waves.
 *
 * Sum of Gerstner (trochoidal) waves, after Tessendorf "Simulating Ocean Water" and GPU Gems ch.1:
 *   P(x,t) = x + Σ Q_i A_i D_i cos(k_i D_i·x − ω_i t + φ_i)
 *   H(x,t) =     Σ     A_i     sin(k_i D_i·x − ω_i t + φ_i)
 * with deep-water dispersion ω = √(g k). Directions spread around a wind direction, wavelengths follow a
 * non-integer geometric series (no common period → no visible tiling), amplitudes are proportional to the
 * wavelength (constant steepness). Normals are analytic (no finite differences).
 *
 * Minecraft cannot subdivide the water mesh (one quad per block face), so only a small low-frequency part
 * of H is applied as vertex displacement; the full detail lives in the per-pixel normal.
 */
#ifndef AURORA_WAVES
#define AURORA_WAVES

#if WATER_QUALITY == 0
    #define WAVE_COUNT 4
#elif WATER_QUALITY == 1
    #define WAVE_COUNT 6
#elif WATER_QUALITY == 2
    #define WAVE_COUNT 9
#else
    #define WAVE_COUNT 12
#endif

const float GRAVITY = 9.81;

float waveTime() { return frameTimeCounter * WATER_WAVE_SPEED; }

/* Parameters of wave i: xy = direction, z = wavelength, w = phase offset */
vec4 waveParams(int i) {
    float wind = float(WIND_DIRECTION) * (PI / 180.0);
    float fi = float(i);
    float spread = (fract(fi * 0.618034 + 0.13) * 2.0 - 1.0) * 1.05;  // ±60° around the wind
    float a = wind + spread;
    float lambda = 11.0 * pow(0.71, fi) + 0.35;                       // 11.35 m … ~0.4 m
    return vec4(cos(a), sin(a), lambda, fi * 2.399 + 0.7);
}

/*
 * Accumulates height and analytic slope. `footprint` (metres per pixel) fades waves shorter than ~2 px
 * to avoid shimmering/aliasing in the distance.
 * Returns vec3(height, dH/dx, dH/dz).
 */
vec3 gerstnerSum(vec2 xz, float t, int count, float footprint) {
    float h = 0.0; vec2 grad = vec2(0.0);
    float ampScale = 0.021 * WATER_WAVE_HEIGHT;      // steepness k·A ≈ 0.13 per wave
    for (int i = 0; i < WAVE_COUNT; i++) {
        if (i >= count) break;
        vec4 w = waveParams(i);
        float k = TAU / w.z;
        float omega = sqrt(GRAVITY * k);
        float A = w.z * ampScale / (1.0 + float(i) * 0.15);
        float lod = saturate(w.z / max(footprint * 4.0, 1e-3) - 0.5);
        A *= lod;
        /* Gerstner horizontal displacement folded into the evaluation point (one fixed-point step) */
        float ph0 = k * dot(w.xy, xz) - omega * t + w.w;
        vec2 xzD = xz - w.xy * (A * 0.6) * cos(ph0);
        float ph = k * dot(w.xy, xzD) - omega * t + w.w;
        /* sharpened crest profile: exp(sin) keeps troughs wide and crests narrow */
        float s = sin(ph), c = cos(ph);
        float e = exp(s - 1.0);
        h += A * e;
        grad += A * e * c * k * w.xy;
    }
    return vec3(h, grad);
}

/* Low-frequency height only (the mesh has one vertex per block, shorter waves would alias). */
float waterHeight(vec2 xz) {
    return gerstnerSum(xz, waveTime(), 3, 0.0).x;
}

/*
 * World-space water surface normal at world position (x,z).
 * `noiseSampler` supplies fine detail ripples (two scrolling layers).
 */
vec3 waterNormal(vec2 xz, float footprint) {
    vec3 g = gerstnerSum(xz, waveTime(), WAVE_COUNT, footprint);
    vec2 slope = g.yz;
    #if defined WATER_DETAIL && defined NOISE_SAMPLER
    float t = waveTime();
    float detailFade = saturate(1.0 - footprint * 6.0);
    if (detailFade > 0.0) {
        float wind = float(WIND_DIRECTION) * (PI / 180.0);
        vec2 wd = vec2(cos(wind), sin(wind));
        vec2 uv1 = (xz + wd * t * 0.55) / 7.0;
        vec2 uv2 = (xz * vec2(0.8, 1.1) - wd.yx * t * 0.4) / 4.3;
        const float e = 1.0 / 256.0;
        float h1 = texture(NOISE_SAMPLER, uv1).b, h2 = texture(NOISE_SAMPLER, uv2).b;
        vec2 d1 = vec2(texture(NOISE_SAMPLER, uv1 + vec2(e, 0.0)).b - h1, texture(NOISE_SAMPLER, uv1 + vec2(0.0, e)).b - h1);
        vec2 d2 = vec2(texture(NOISE_SAMPLER, uv2 + vec2(e, 0.0)).b - h2, texture(NOISE_SAMPLER, uv2 + vec2(0.0, e)).b - h2);
        slope += (d1 * 1.6 + d2 * 1.1) * 0.9 * detailFade * WATER_WAVE_HEIGHT;
    }
    #endif
    return normalize(vec3(-slope.x, 1.0, -slope.y));
}

/*
 * Caustics from the analytic wave field.
 * Sunlight refracted at the surface (n = 1/1.333) travels `depth` metres to the receiver. Mapping a small
 * triangle of surface points to the floor, the ratio of areas (surface / floor) is the light focusing
 * factor — the physical origin of caustic networks. Low wave count keeps it cheap and flicker-free.
 */
vec2 causticProject(vec2 xz, vec3 L, float depth) {
    vec3 g = gerstnerSum(xz, waveTime(), min(WAVE_COUNT, 6), 0.0);
    vec3 n = normalize(vec3(-g.y * 1.6, 1.0, -g.z * 1.6));
    vec3 r = refract(-L, n, 1.0 / 1.333);
    return xz + r.xz / max(-r.y, 0.15) * depth;
}
float waterCaustics(vec3 worldPos, vec3 L, float depth) {
    depth = clamp(depth, 0.3, 8.0);
    /* surface point above the receiver along the refracted (approx.) light direction */
    vec2 base = worldPos.xz + L.xz / max(L.y, 0.2) * depth * 0.75;
    const float E = 0.08;
    vec2 p0 = causticProject(base, L, depth);
    vec2 p1 = causticProject(base + vec2(E, 0.0), L, depth);
    vec2 p2 = causticProject(base + vec2(0.0, E), L, depth);
    vec2 a = p1 - p0, b = p2 - p0;
    float area = abs(a.x * b.y - a.y * b.x);
    float focus = (E * E) / max(area, 1e-5);
    /* compress the dynamic range: bright filaments, dim cells, mean ≈ 1 */
    float c = pow(clamp(focus, 0.0, 6.0), 1.6) * 0.65;
    return mix(1.0, c, saturate(depth * 0.6) * CAUSTICS_STRENGTH * 0.8);
}

#endif
