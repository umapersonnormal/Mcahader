/*
 * Aurora Realism — LabPBR 1.3 material decoding and BRDF.
 *
 * LabPBR 1.3 (shaderLABS wiki):
 *   _n : R,G = normal XY (DirectX convention, +Y down), B = material AO, A = height (POM)
 *   _s : R = perceptual smoothness  (roughness = (1 − R)²)
 *        G = 0‥229 linear F0 (G/255); 230‥237 predefined metals; 255 = metal using albedo as F0
 *        B = 0‥64 porosity, 65‥255 subsurface scattering
 *        A = 0‥254 emission strength, 255 = no emission
 */
#ifndef AURORA_PBR
#define AURORA_PBR

struct Material {
    vec3  albedo;
    float roughness;      // perceptual roughness (1 − smoothness)
    float alpha;          // GGX alpha = roughness²
    vec3  f0;
    bool  metal;
    int   metalId;        // 0 = none / albedo metal, 1..8 = LabPBR hardcoded metals
    float porosity;
    float sss;
    float emission;
};

/* Complex index of refraction (N, K) of the eight LabPBR predefined metals (RGB). */
void hardcodedMetal(int id, out vec3 N, out vec3 K) {
    if      (id == 1) { N = vec3(2.9114, 2.9497, 2.5845);  K = vec3(3.0893, 2.9318, 2.7670); }  // iron
    else if (id == 2) { N = vec3(0.18299, 0.42108, 1.3734); K = vec3(3.4242, 2.3459, 1.7704); } // gold
    else if (id == 3) { N = vec3(1.3456, 0.96521, 0.61722); K = vec3(7.4746, 6.3995, 5.3031); } // aluminium
    else if (id == 4) { N = vec3(3.1071, 3.1812, 2.3230);  K = vec3(3.3314, 3.3291, 3.1350); }  // chrome
    else if (id == 5) { N = vec3(0.27105, 0.67693, 1.31640); K = vec3(3.6092, 2.6248, 2.2921); } // copper
    else if (id == 6) { N = vec3(1.9100, 1.8300, 1.4400);  K = vec3(3.5100, 3.4000, 3.1800); }  // lead
    else if (id == 7) { N = vec3(2.3757, 2.0847, 1.8453);  K = vec3(4.2655, 3.7153, 3.1365); }  // platinum
    else              { N = vec3(0.15943, 0.14512, 0.13547); K = vec3(3.9291, 3.1900, 2.3808); } // silver
}

/* Exact unpolarised Fresnel reflectance of a conductor. */
vec3 fresnelConductor(float cosI, vec3 N, vec3 K) {
    float c2 = cosI * cosI;
    vec3 nk2 = N * N + K * K;
    vec3 nc2 = 2.0 * N * cosI;
    vec3 rs = (nk2 - nc2 + c2) / (nk2 + nc2 + c2);
    vec3 rp = (nk2 * c2 - nc2 + 1.0) / (nk2 * c2 + nc2 + 1.0);
    return saturate(0.5 * (rs + rp));
}
vec3 metalF0(int id) {
    vec3 N, K; hardcodedMetal(id, N, K);
    return fresnelConductor(1.0, N, K);
}

vec3 fresnelSchlick(float cosT, vec3 f0) {
    return f0 + (1.0 - f0) * pow5(1.0 - saturate(cosT));
}

vec3 materialFresnel(Material m, float cosT) {
    if (m.metal && m.metalId > 0) {
        vec3 N, K; hardcodedMetal(m.metalId, N, K);
        /* tint the analytic curve by the albedo-derived colour so resource-pack artwork still shows */
        return fresnelConductor(saturate(cosT), N, K);
    }
    return fresnelSchlick(cosT, m.f0);
}

Material decodeMaterial(vec3 albedo, vec4 spec) {
    Material m;
    m.albedo = albedo;
    float smoothness = spec.r;
    m.roughness = clamp(1.0 - smoothness, 0.02, 1.0);
    m.alpha = m.roughness * m.roughness;

    int g = int(spec.g * 255.0 + 0.5);
    m.metal = g >= 230;
    m.metalId = (g >= 230 && g <= 237) ? g - 229 : 0;
    if (g >= 230 && g <= 237)      m.f0 = metalF0(m.metalId);
    else if (g >= 238)             m.f0 = albedo;            // 255 (and reserved 238‥254) = albedo metal
    else                           m.f0 = vec3(g > 0 ? spec.g : 0.04);   // 0 = no data -> plausible dielectric

    int b = int(spec.b * 255.0 + 0.5);
    m.porosity = b <= 64 ? float(b) / 64.0 : 0.0;
    m.sss      = b >= 65 ? float(b - 65) / 190.0 : 0.0;

    int a = int(spec.a * 255.0 + 0.5);
    m.emission = a < 255 ? float(a) / 254.0 : 0.0;
    return m;
}

/* ---------------------------------------------------------------- BRDF ------------------------------ */
float distributionGGX(float NoH, float a) {
    float a2 = a * a;
    float d = NoH * NoH * (a2 - 1.0) + 1.0;
    return a2 / (PI * d * d);
}
/* Height-correlated Smith visibility V = G / (4 NoL NoV) (Heitz 2014). */
float visibilitySmithGGX(float NoV, float NoL, float a) {
    float a2 = a * a;
    float gv = NoL * sqrt(NoV * NoV * (1.0 - a2) + a2);
    float gl = NoV * sqrt(NoL * NoL * (1.0 - a2) + a2);
    return 0.5 / max(gv + gl, 1e-5);
}

/*
 * Direct lighting BRDF × NoL for a light of unit illuminance.
 * Diffuse is Lambert weighted by (1 − F) for energy conservation; metals have no diffuse lobe.
 * Returns diffuse in .rgb of `diffuse` and specular in `specular`.
 */
void brdfDirect(Material m, vec3 N, vec3 V, vec3 L, out vec3 diffuse, out vec3 specular) {
    vec3 H = normalize(V + L);
    float NoL = saturate(dot(N, L));
    float NoV = max(dot(N, V), 1e-3);
    float NoH = saturate(dot(N, H));
    float VoH = saturate(dot(V, H));
    vec3 F = materialFresnel(m, VoH);
    if (m.metal && m.metalId > 0) F *= mix(vec3(1.0), m.albedo / max(maxOf(m.albedo), 1e-3), 0.35);
    else if (m.metal)            F = fresnelSchlick(VoH, m.f0);
    /* clamp alpha for punctual sun so highlights do not alias on very smooth surfaces */
    float a = max(m.alpha, 0.0025);
    specular = F * distributionGGX(NoH, a) * visibilitySmithGGX(NoV, NoL, a) * NoL;
    diffuse = m.metal ? vec3(0.0) : m.albedo * RCP_PI * NoL * (1.0 - F);
}

/* Split-sum style environment BRDF approximation (Karis, mobile fit). */
vec3 envBRDFApprox(vec3 f0, float roughness, float NoV) {
    const vec4 c0 = vec4(-1.0, -0.0275, -0.572, 0.022);
    const vec4 c1 = vec4( 1.0,  0.0425,  1.04, -0.04);
    vec4 r = roughness * c0 + c1;
    float a004 = min(r.x * r.x, exp2(-9.28 * NoV)) * r.x + r.y;
    vec2 AB = vec2(-1.04, 1.04) * a004 + r.zw;
    return f0 * AB.x + AB.y;
}

#endif
