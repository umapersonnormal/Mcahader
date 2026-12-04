#version 330 compatibility
/*
 * Aurora Realism -> Bedrock bake: evaluates the shaderpack's own atmosphere model (lib/atmosphere.glsl)
 * for a full in-game day, so the Bedrock Vibrant Visuals keyframes come from the same physics as the
 * Java shader. Rendered offline by tools/bedrock/build_vv_pack.py (Mesa), never shipped.
 *
 * Output texture: x = time sample i (t = i / (N-1), Bedrock convention: 0 = noon, 0.25 = sunset,
 * 0.5 = midnight, 0.75 = sunrise), y = quantity row:
 *   0  sun illuminance at the ground  (rgb, includes horizon fade)        a = sun elevation sin
 *   1  moon illuminance at the ground (rgb, full moon)                     a = moon elevation sin
 *   2  sky radiance at the zenith (sun + moon)
 *   3  sky radiance at the horizon, averaged over 8 azimuths (2 deg up)
 *   4  sky radiance at the horizon below the sun (glow side)
 *   5  rows 2-3 with rain = 1 (overcast)                                   rgb zenith, a unused
 */
#include "/lib/common.glsl"
#include "/lib/atmosphere.glsl"

uniform float tiltDeg;     // orbital tilt (Bedrock "orbital_offset_degrees", Aurora sunPathRotation)
uniform int   samples;     // N

layout(location = 0) out vec4 outColor;

vec3 sunAt(float t) {
    float a = t * TAU;
    float phi = radians(tiltDeg);
    return normalize(vec3(sin(a), cos(a) * cos(phi), cos(a) * sin(phi)));
}

vec3 skyFor(vec3 V, vec3 sd, vec3 md, float rain) {
    vec3 sky = atmosphereScatter(V, sd, 24, rain) * SUN_ILLUMINANCE
             + atmosphereScatter(V, md, 12, rain) * MOON_ILLUMINANCE * vec3(0.72, 0.85, 1.15);
    float overcast = luminance(sky);
    sky = mix(sky, vec3(overcast) * vec3(0.85, 0.9, 1.0), rain * 0.7) * (1.0 - rain * 0.35);
    return sky + vec3(0.0006, 0.0008, 0.0014) * (1.0 + V.y);
}

void main() {
    ivec2 px = ivec2(gl_FragCoord.xy);
    float t = float(px.x) / float(samples - 1);
    vec3 sd = sunAt(t);
    vec3 md = -sd;
    int row = px.y;
    vec4 o = vec4(0.0);
    if (row == 0) {
        vec3 T = atmosphereTransmittance(viewerAltitude(), sd.y, 0.0);
        o = vec4(SUN_ILLUMINANCE * T * smoothstep(-0.03, 0.04, sd.y), sd.y);
    } else if (row == 1) {
        vec3 T = atmosphereTransmittance(viewerAltitude(), md.y, 0.0);
        o = vec4(MOON_ILLUMINANCE * T * vec3(0.72, 0.85, 1.15) * smoothstep(-0.03, 0.04, md.y), md.y);
    } else if (row == 2) {
        o = vec4(skyFor(vec3(0.0, 1.0, 0.0), sd, md, 0.0), 1.0);
    } else if (row == 3) {
        vec3 acc = vec3(0.0);
        for (int k = 0; k < 8; k++) {
            float az = float(k) * (TAU / 8.0);
            acc += skyFor(normalize(vec3(cos(az), 0.035, sin(az))), sd, md, 0.0);
        }
        o = vec4(acc / 8.0, 1.0);
    } else if (row == 4) {
        vec2 h = normalize(sd.xz + vec2(1e-4, 0.0));
        o = vec4(skyFor(normalize(vec3(h.x, 0.035, h.y)), sd, md, 0.0), 1.0);
    } else {
        o = vec4(skyFor(vec3(0.0, 1.0, 0.0), sd, md, 1.0), 1.0);
    }
    outColor = o;
}
