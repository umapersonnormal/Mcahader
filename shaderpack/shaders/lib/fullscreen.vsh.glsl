/*
 * Aurora Realism — fullscreen-pass vertex shader with per-frame light colours.
 * Define SKY_LIGHTING to compute sun/moon illuminance and sky irradiance (from the sky-view LUT
 * written by the prepare pass) once per frame instead of once per pixel.
 */
#include "/lib/common.glsl"

out vec2 texcoord;

#ifdef SKY_LIGHTING
uniform sampler2D colortex3;
#include "/lib/atmosphere.glsl"
flat out vec3 lightCol;
flat out vec3 sunCol;
flat out vec3 moonCol;
flat out vec3 skyUp;
flat out vec3 skySide;
flat out vec3 groundBounce;

vec3 lutRadiance(vec3 dir) {
    vec2 uv = clamp(dirToSkyLut(dir), vec2(0.5 / SKY_LUT_W, 0.5 / SKY_LUT_H), vec2(1.0 - 0.5 / SKY_LUT_W, 1.0 - 0.5 / SKY_LUT_H));
    vec2 px = skyLutOrigin() + uv * vec2(SKY_LUT_W, SKY_LUT_H);
    return textureLod(colortex3, px / vec2(viewWidth, viewHeight), 0.0).rgb;
}
#endif

void main() {
    gl_Position = ftransform();
    texcoord = (gl_TextureMatrix[0] * gl_MultiTexCoord0).xy;

    #ifdef SKY_LIGHTING
    float rain = rainStrength;
    vec3 sd = sunDirWorld();
    vec3 md = moonDirWorld();
    sunCol  = sunIlluminance(sd, rain);
    moonCol = moonIlluminance(md, rain);
    lightCol = sd.y > 0.0 ? sunCol : moonCol;
    if (!hasSkylight) { lightCol = vec3(0.0); sunCol = vec3(0.0); moonCol = vec3(0.0); }

    /* Cosine-weighted quadrature of the LUT over the upper hemisphere: 4 elevation rings × 8 azimuths. */
    vec3 eUp = vec3(0.0), eSide = vec3(0.0);
    const float edges[5] = float[5](0.0, 0.2, 0.5, 0.9, 1.5708);
    for (int j = 0; j < 4; j++) {
        float e = 0.5 * (edges[j] + edges[j + 1]);
        float dOmega = TAU * (sin(edges[j + 1]) - sin(edges[j])) / 8.0;
        for (int k = 0; k < 8; k++) {
            float az = (float(k) + 0.5 * float(j & 1)) * (TAU / 8.0);
            vec3 dir = vec3(sin(az) * cos(e), sin(e), cos(az) * cos(e));
            vec3 L = lutRadiance(dir);
            eUp   += L * sin(e) * dOmega;
            eSide += L * cos(e) * dOmega * RCP_PI;
        }
    }
    skyUp = eUp;
    /* horizontal surfaces also see the ground (albedo ≈ 0.2) in the lower hemisphere */
    float sunUp = saturate(lightDirWorld().y);
    vec3 groundIrr = lightCol * sunUp + eUp;
    /* ground albedo ≈ 0.2: a vertical surface receives half of the ground's exitance, a downward one all of it */
    groundBounce = groundIrr * 0.2 * 0.5;
    skySide = eSide + groundBounce * 0.5;
    if (!hasSkylight) { skyUp = vec3(0.0); skySide = vec3(0.0); groundBounce = vec3(0.0); }
    #endif
}
