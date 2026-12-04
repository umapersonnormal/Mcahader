#version 330 compatibility
/*
 * Aurora Realism — final: bloom combine, exposure, white balance, tonemapping, colour grading,
 * TAA sharpening, chromatic aberration, vignette, film grain and dithering to 8 bit.
 */
#include "/lib/common.glsl"

uniform sampler2D colortex0;
uniform sampler2D colortex3;
uniform sampler2D colortex7;

in vec2 texcoord;

layout(location = 0) out vec4 fragColor;

/* ---------------------------------------------------------------- tonemappers -------------------- */
/*
 * AgX (Troy Sobotka). Inset/outset matrices from the reference configuration; the log2 encoding range
 * and 6th-order sigmoid polynomial fit follow Benjamin Wrensch's minimal AgX write-up.
 */
vec3 agxContrast(vec3 x) {
    vec3 x2 = x * x, x4 = x2 * x2;
    return 15.5 * x4 * x2 - 40.14 * x4 * x + 31.96 * x4 - 6.868 * x2 * x + 0.4298 * x2 + 0.1191 * x - 0.00232;
}
vec3 tonemapAgX(vec3 c) {
    const mat3 inset = mat3(0.842479062253094, 0.0423282422610123, 0.0423756549057051,
                            0.0784335999999992, 0.878468636469772, 0.0784336,
                            0.0792237451477643, 0.0791661274605434, 0.879142973793104);
    const mat3 outset = mat3(1.19687900512017, -0.0528968517574562, -0.0529716355144438,
                             -0.0980208811401368, 1.15190312990417, -0.0980434501171241,
                             -0.0990297440797205, -0.0989611768448433, 1.15107367264116);
    const float minEv = -12.47393, maxEv = 4.026069;
    c = inset * max(c, 1e-10);
    c = clamp(log2(c), minEv, maxEv);
    c = (c - minEv) / (maxEv - minEv);
    c = agxContrast(c);
    c = outset * c;
    return pow(max(c, 0.0), vec3(2.2));   // back to linear for the shared sRGB encode
}
/* ACES filmic (Stephen Hill's RRT+ODT fit) */
vec3 tonemapACES(vec3 c) {
    const mat3 inM = mat3(0.59719, 0.07600, 0.02840, 0.35458, 0.90834, 0.13383, 0.04823, 0.01566, 0.83777);
    const mat3 outM = mat3(1.60475, -0.10208, -0.00327, -0.53108, 1.10813, -0.07276, -0.07367, -0.00605, 1.07602);
    c = inM * c;
    vec3 a = c * (c + 0.0245786) - 0.000090537;
    vec3 b = c * (0.983729 * c + 0.4329510) + 0.238081;
    return saturate(outM * (a / b));
}
/* Lottes 2016 "Advanced techniques and optimization of HDR color pipelines" */
vec3 tonemapLottes(vec3 x) {
    const float a = 1.6, d = 0.977, hdrMax = 8.0, midIn = 0.18, midOut = 0.267;
    float b = (-pow(midIn, a) + pow(hdrMax, a) * midOut) / ((pow(hdrMax, a * d) - pow(midIn, a * d)) * midOut);
    float cc = (pow(hdrMax, a * d) * pow(midIn, a) - pow(hdrMax, a) * pow(midIn, a * d) * midOut)
             / ((pow(hdrMax, a * d) - pow(midIn, a * d)) * midOut);
    return pow(x, vec3(a)) / (pow(x, vec3(a * d)) * b + cc);
}
vec3 tonemapReinhardJodie(vec3 c) {
    float l = luminance(c);
    vec3 tc = c / (1.0 + c);
    return mix(c / (1.0 + l), tc, tc);
}

vec3 sampleBloom(vec2 uv) {
    /* half-resolution bloom lives in the lower-left quarter of colortex3 */
    vec2 h = 0.5 / vec2(viewWidth, viewHeight);
    return texture(colortex3, clamp(uv * 0.5, h, 0.5 - h)).rgb;
}

vec3 sceneColor(vec2 uv) {
    #ifdef CHROMATIC_ABERRATION
    vec2 o = (uv - 0.5) * 0.004 * CA_STRENGTH * dot(uv - 0.5, uv - 0.5) * 4.0;
    return vec3(texture(colortex0, uv + o).r, texture(colortex0, uv).g, texture(colortex0, uv - o).b);
    #else
    return texture(colortex0, uv).rgb;
    #endif
}

void main() {
    vec2 uv = texcoord;
    vec3 color = sceneColor(uv);

    #if DEBUG_VIEW > 0 && DEBUG_VIEW < 7
    fragColor = vec4(linearToSrgb(color), 1.0);
    return;
    #endif

    #ifdef TAA
    /* contrast-adaptive sharpening to counter TAA softness (cross neighbourhood) */
    if (TAA_SHARPEN > 0.0) {
        vec2 px = 1.0 / vec2(viewWidth, viewHeight);
        vec3 n = texture(colortex0, uv + vec2(0.0, px.y)).rgb, s = texture(colortex0, uv - vec2(0.0, px.y)).rgb;
        vec3 e = texture(colortex0, uv + vec2(px.x, 0.0)).rgb, w = texture(colortex0, uv - vec2(px.x, 0.0)).rgb;
        vec3 mn = min(color, min(min(n, s), min(e, w))), mx = max(color, max(max(n, s), max(e, w)));
        vec3 amp = sqrt(saturate(min(mn, 2.0 - mx) / max(mx, 1e-4)));
        vec3 wgt = -amp * TAA_SHARPEN * 0.2;
        color = max((color + (n + s + e + w) * wgt) / (1.0 + 4.0 * wgt), 0.0);
    }
    #endif

    #ifdef BLOOM
    color = mix(color, sampleBloom(uv), BLOOM_STRENGTH);
    #endif

    /* ---------------- exposure */
    float ev = EXPOSURE;
    #ifdef AUTO_EXPOSURE
    float avgLog = texelFetch(colortex7, ivec2(viewWidth * 0.5, viewHeight * 0.5), 0).a;
    /* map scene average to mid-grey, limited so caves and nights stay dark-ish and noon is not crushed */
    float autoEv = clamp(log2(0.16) - avgLog, -4.5, 3.5);
    ev += autoEv;
    #else
    ev += -1.2;
    #endif
    color *= exp2(ev);

    /* ---------------- white balance (relative to D65) */
    vec3 wb = blackbody(6500.0) / blackbody(float(WHITE_BALANCE));
    color *= wb / luminance(wb);

    /* ---------------- tonemap */
    #if TONEMAP == 0
    color = tonemapAgX(color);
    #elif TONEMAP == 1
    color = tonemapACES(color);
    #elif TONEMAP == 2
    color = saturate(tonemapLottes(color));
    #else
    color = tonemapReinhardJodie(color);
    #endif

    /* ---------------- grading */
    float l = luminance(color);
    color = mix(vec3(l), color, SATURATION);
    color = saturate(0.18 * pow(max(color, 0.0) / 0.18, vec3(CONTRAST)));

    /* ---------------- vignette */
    vec2 v = uv - 0.5;
    v.x *= aspectRatio;
    color *= 1.0 - VIGNETTE * smoothstep(0.25, 1.1, length(v));

    vec3 srgb = linearToSrgb(color);
    if (FILM_GRAIN > 0.0) srgb += (hash12(gl_FragCoord.xy + float(frameCounter % 256) * 13.1) - 0.5) * FILM_GRAIN;
    /* triangular dither against 8-bit banding */
    srgb += (ign(gl_FragCoord.xy) + ign(gl_FragCoord.xy + 37.0) - 1.0) / 255.0;
    fragColor = vec4(saturate(srgb), 1.0);
}
