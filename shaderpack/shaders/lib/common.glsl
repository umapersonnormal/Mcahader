/*
 * Aurora Realism — shared constants, uniforms and helper functions.
 * Every program includes this file first (after settings.glsl).
 */
#ifndef AURORA_COMMON
#define AURORA_COMMON

#include "/lib/settings.glsl"
#include "/lib/buffers.glsl"

#define PI      3.14159265359
#define TAU     6.28318530718
#define HALF_PI 1.57079632679
#define RCP_PI  0.31830988618

/* ------------------------------------------------------------------ material ids (colortex1.w) ---- */
#define MAT_NONE        0
#define MAT_SOLID       1
#define MAT_LEAVES      2
#define MAT_PLANT       3
#define MAT_EMISSIVE    4
#define MAT_LAVA        5
#define MAT_ENTITY      6
#define MAT_HAND        7
#define MAT_FORWARD     8   // already lit in its gbuffers program -> deferred passes it through
#define MAT_WATER      10
#define MAT_GLASS      11
#define MAT_ICE        12
#define MAT_TRANSLUCENT 13
#define MAT_PORTAL     14

/* block.properties ids (mc_Entity.x) */
#define BLOCK_LEAVES       10001
#define BLOCK_PLANT        10002
#define BLOCK_EMISSIVE     10003
#define BLOCK_LAVA         10004
#define BLOCK_PLANT_UPPER  10005
#define BLOCK_HANGING      10006
#define BLOCK_EMISSIVE_DIM 10007
#define BLOCK_WATER        10010
#define BLOCK_GLASS        10011
#define BLOCK_ICE          10012
#define BLOCK_TRANSLUCENT  10013
#define BLOCK_PORTAL       10014

/* ------------------------------------------------------------------ uniforms ---------------------- */
uniform mat4 gbufferModelView;
uniform mat4 gbufferModelViewInverse;
uniform mat4 gbufferProjection;
uniform mat4 gbufferProjectionInverse;
uniform mat4 gbufferPreviousModelView;
uniform mat4 gbufferPreviousProjection;
uniform mat4 shadowModelView;
uniform mat4 shadowModelViewInverse;
uniform mat4 shadowProjection;
uniform mat4 shadowProjectionInverse;

uniform vec3  cameraPosition;
uniform vec3  previousCameraPosition;
uniform vec3  sunPosition;
uniform vec3  moonPosition;
uniform vec3  shadowLightPosition;
uniform vec3  upPosition;
uniform vec3  fogColor;
uniform vec3  skyColor;

uniform float sunAngle;
uniform float frameTimeCounter;
uniform float frameTime;
uniform float rainStrength;
uniform float wetness;
uniform float viewWidth;
uniform float viewHeight;
uniform float aspectRatio;
uniform float near;
uniform float far;
uniform float nightVision;
uniform float blindness;
uniform float darknessFactor;
uniform float centerDepthSmooth;
uniform float eyeAltitude;

uniform int   frameCounter;
uniform int   worldTime;
uniform int   moonPhase;
uniform int   isEyeInWater;
uniform int   heldBlockLightValue;
uniform int   heldBlockLightValue2;
uniform ivec2 eyeBrightnessSmooth;

uniform bool  hasSkylight;   // Iris 1.5+: false in the Nether and the End
uniform bool  hasCeiling;    // Iris 1.5+: true in the Nether

/* ------------------------------------------------------------------ small helpers ----------------- */
float saturate(float x) { return clamp(x, 0.0, 1.0); }
vec2  saturate(vec2 x)  { return clamp(x, 0.0, 1.0); }
vec3  saturate(vec3 x)  { return clamp(x, 0.0, 1.0); }
float sqr(float x)      { return x * x; }
float pow5(float x)     { float x2 = x * x; return x2 * x2 * x; }
float luminance(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
float maxOf(vec3 v)     { return max(v.x, max(v.y, v.z)); }
float remap(float x, float a, float b) { return saturate((x - a) / (b - a)); }

vec3 srgbToLinear(vec3 c) {
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}
vec3 linearToSrgb(vec3 c) {
    c = max(c, 0.0);
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
}

/* Black-body approximation (Tanner Helland fit, linearised) used for block light and white balance. */
vec3 blackbody(float kelvin) {
    float t = kelvin / 100.0;
    vec3 c;
    c.r = t <= 66.0 ? 1.0 : saturate(1.29293618606 * pow(t - 60.0, -0.1332047592));
    c.g = t <= 66.0 ? saturate(0.39008157876 * log(t) - 0.63184144378)
                    : saturate(1.12989086089 * pow(t - 60.0, -0.0755148492));
    c.b = t >= 66.0 ? 1.0 : (t <= 19.0 ? 0.0 : saturate(0.54320678911 * log(t - 10.0) - 1.19625408914));
    return srgbToLinear(c);
}

/* ------------------------------------------------------------------ spaces ------------------------ */
vec2 screenSize()  { return vec2(viewWidth, viewHeight); }
vec2 texelSize()   { return 1.0 / vec2(viewWidth, viewHeight); }

vec3 projectAndDivide(mat4 m, vec3 p) {
    vec4 h = m * vec4(p, 1.0);
    return h.xyz / h.w;
}
/* screen uv + depth [0,1] -> view space */
vec3 screenToView(vec2 uv, float depth) {
    return projectAndDivide(gbufferProjectionInverse, vec3(uv, depth) * 2.0 - 1.0);
}
/* view space -> screen uv + depth [0,1] */
vec3 viewToScreen(vec3 viewPos) {
    return projectAndDivide(gbufferProjection, viewPos) * 0.5 + 0.5;
}
/* view space -> "player" space (world-aligned, origin at the camera) */
vec3 viewToPlayer(vec3 viewPos) {
    return mat3(gbufferModelViewInverse) * viewPos + gbufferModelViewInverse[3].xyz;
}
vec3 playerToView(vec3 playerPos) {
    return mat3(gbufferModelView) * playerPos + gbufferModelView[3].xyz;
}
vec3 viewDirToWorld(vec3 v) { return mat3(gbufferModelViewInverse) * v; }

float linearizeDepth(float depth) {
    return (2.0 * near * far) / (far + near - (depth * 2.0 - 1.0) * (far - near));
}

/* ------------------------------------------------------------------ encodings --------------------- */
/* Octahedral unit-vector encoding into [0,1]^2 (Cigolle et al. 2014). */
vec2 octWrap(vec2 v) { return (1.0 - abs(v.yx)) * vec2(v.x >= 0.0 ? 1.0 : -1.0, v.y >= 0.0 ? 1.0 : -1.0); }
vec2 encodeNormal(vec3 n) {
    n /= abs(n.x) + abs(n.y) + abs(n.z);
    n.xy = n.z >= 0.0 ? n.xy : octWrap(n.xy);
    return n.xy * 0.5 + 0.5;
}
vec3 decodeNormal(vec2 e) {
    e = e * 2.0 - 1.0;
    vec3 n = vec3(e, 1.0 - abs(e.x) - abs(e.y));
    float t = saturate(-n.z);
    n.xy += vec2(n.x >= 0.0 ? -t : t, n.y >= 0.0 ? -t : t);
    return normalize(n);
}
/* two 8-bit values in one 16-bit unorm channel */
float pack2x8(vec2 v) {
    vec2 q = floor(saturate(v) * 255.0 + 0.5);
    return (q.x + q.y * 256.0) / 65535.0;
}
vec2 unpack2x8(float p) {
    float v = floor(p * 65535.0 + 0.5);
    float hi = floor(v / 256.0);
    return vec2(v - hi * 256.0, hi) / 255.0;
}
float encodeId(int id) { return float(id) / 255.0; }
int   decodeId(float v) { return int(v * 255.0 + 0.5); }

/* ---------------------------------------------------------------- G-buffer packing ---------------- */
/* id (4 bits) + block light (6 bits) + sky light (6 bits) in one 16-bit unorm channel.
   The paired alpha channel is always 1.0, so the buffer is safe under any blend state. */
float packIdLight(int id, vec2 lm) {
    vec2 q = floor(saturate(lm) * 63.0 + 0.5);
    return (float(id & 15) + q.x * 16.0 + q.y * 1024.0) / 65535.0;
}
void unpackIdLight(float p, out int id, out vec2 lm) {
    float v = floor(p * 65535.0 + 0.5);
    float sky = floor(v / 1024.0);
    float rest = v - sky * 1024.0;
    float bl = floor(rest / 16.0);
    id = int(rest - bl * 16.0);
    lm = vec2(bl, sky) / 63.0;
}

/* ------------------------------------------------------------------ noise ------------------------- */
/* Interleaved gradient noise (Jimenez 2014), animated with the golden ratio when TAA is on. */
float ign(vec2 fragCoord) {
    return fract(52.9829189 * fract(dot(fragCoord, vec2(0.06711056, 0.00583715))));
}
float temporalDither(vec2 fragCoord) {
    #ifdef TAA
    return fract(ign(fragCoord) + float(frameCounter % 64) * 0.61803398875);
    #else
    return ign(fragCoord);
    #endif
}
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}
float hash13(vec3 p3) {
    p3 = fract(p3 * 0.1031);
    p3 += dot(p3, p3.zyx + 31.32);
    return fract((p3.x + p3.y) * p3.z);
}

/* smooth value noise in [0,1] */
float valueNoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), f.x),
               mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), f.x), f.y);
}

/* ------------------------------------------------------------------ TAA jitter -------------------- */
vec2 halton23(int i) {
    vec2 r = vec2(0.0);
    float f = 0.5; int n = i;
    for (int k = 0; k < 8; k++) { r.x += f * float(n % 2); n /= 2; f *= 0.5; if (n == 0) break; }
    f = 1.0 / 3.0; n = i;
    for (int k = 0; k < 6; k++) { r.y += f * float(n % 3); n /= 3; f /= 3.0; if (n == 0) break; }
    return r;
}
vec2 taaOffset() {
    return (halton23(frameCounter % 8 + 1) - 0.5) * 2.0 / vec2(viewWidth, viewHeight);
}
/* Applied to gl_Position in every gbuffers vertex shader. */
vec4 applyJitter(vec4 clipPos) {
    #ifdef TAA
    clipPos.xy += taaOffset() * clipPos.w;
    #endif
    return clipPos;
}

/* ------------------------------------------------------------------ world state ------------------- */
float timeOfDayFactor() {           // 1 at noon, 0 at night, smooth around sunrise/sunset
    vec3 sunDirW = normalize(mat3(gbufferModelViewInverse) * sunPosition);
    return smoothstep(-0.08, 0.12, sunDirW.y);
}
float skyLightEye() { return float(eyeBrightnessSmooth.y) / 240.0; }
/* perceptual sky-light curve: Minecraft's sky light drops linearly per block, real irradiance much faster */
float skyLightFalloff(float lm) { return lm * lm * (3.0 - 2.0 * lm) * lm; }

#endif
