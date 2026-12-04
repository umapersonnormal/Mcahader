#version 330 compatibility
/*
 * Aurora Realism — temporal anti-aliasing + eye adaptation.
 *
 * TAA: camera reprojection of the history (colortex7, never cleared) using the previous frame's
 * matrices, 5-tap Catmull-Rom history fetch, 3×3 neighbourhood variance clipping in YCoCg,
 * motion-adaptive feedback. Accumulates the dithered shadows / SSAO / volumetrics / SSR noise.
 * Eye adaptation: log-luminance of a coarse mip of colortex0, smoothed over time; stored in
 * colortex7.a (every pixel carries the same value).
 */
#include "/lib/common.glsl"

const bool colortex0MipmapEnabled = true;

uniform sampler2D colortex0;
uniform sampler2D colortex1;
uniform sampler2D colortex7;
uniform sampler2D depthtex0;

in vec2 texcoord;

/* RENDERTARGETS: 0,7 */
layout(location = 0) out vec4 outColor;
layout(location = 1) out vec4 outHistory;

vec3 rgbToYCoCg(vec3 c) { return vec3(0.25 * c.r + 0.5 * c.g + 0.25 * c.b, 0.5 * c.r - 0.5 * c.b, -0.25 * c.r + 0.5 * c.g - 0.25 * c.b); }
vec3 yCoCgToRgb(vec3 c) { return vec3(c.x + c.y - c.z, c.x + c.z, c.x - c.y - c.z); }

/* Catmull-Rom with 5 bilinear taps (corner taps dropped) */
vec3 sampleHistory(vec2 uv) {
    vec2 res = vec2(viewWidth, viewHeight);
    vec2 pos = uv * res - 0.5;
    vec2 c = floor(pos) + 0.5;
    vec2 f = pos - floor(pos);
    vec2 w0 = f * (-0.5 + f * (1.0 - 0.5 * f));
    vec2 w1 = 1.0 + f * f * (-2.5 + 1.5 * f);
    vec2 w2 = f * (0.5 + f * (2.0 - 1.5 * f));
    vec2 w3 = f * f * (-0.5 + 0.5 * f);
    vec2 w12 = w1 + w2;
    vec2 t0 = (c - 1.0) / res, t3 = (c + 2.0) / res, t12 = (c + w2 / w12) / res;
    vec3 r = texture(colortex7, vec2(t12.x, t0.y)).rgb * (w12.x * w0.y)
           + texture(colortex7, vec2(t0.x, t12.y)).rgb * (w0.x * w12.y)
           + texture(colortex7, vec2(t12.x, t12.y)).rgb * (w12.x * w12.y)
           + texture(colortex7, vec2(t3.x, t12.y)).rgb * (w3.x * w12.y)
           + texture(colortex7, vec2(t12.x, t3.y)).rgb * (w12.x * w3.y);
    float wsum = w12.x * w0.y + w0.x * w12.y + w12.x * w12.y + w3.x * w12.y + w12.x * w3.y;
    return max(r / wsum, 0.0);
}

float computeExposureLog() {
    /* average of log-luminance over a 5×5 grid of a coarse mip, centre-weighted */
    float lod = floor(log2(max(viewWidth, viewHeight))) - 4.0;
    float sum = 0.0, wsum = 0.0;
    for (int y = 0; y < 5; y++) for (int x = 0; x < 5; x++) {
        vec2 p = (vec2(x, y) + 0.5) / 5.0;
        float w = exp(-dot(p - 0.5, p - 0.5) * 6.0);
        float l = luminance(textureLod(colortex0, p, lod).rgb);
        sum += log2(max(l, 1e-5)) * w;
        wsum += w;
    }
    return sum / wsum;
}

void main() {
    vec2 uv = texcoord;
    vec3 current = texture(colortex0, uv).rgb;

    /* ---------------- eye adaptation */
    float prevLog = texelFetch(colortex7, ivec2(viewWidth * 0.5, viewHeight * 0.5), 0).a;
    float target = computeExposureLog();
    if (isnan(prevLog) || isinf(prevLog) || prevLog < -20.0 || prevLog > 20.0) prevLog = target;
    float speed = (target > prevLog ? 1.6 : 0.9) * AUTO_EXPOSURE_SPEED;   // adapt to brightness faster
    float adapted = mix(prevLog, target, 1.0 - exp(-max(frameTime, 0.0) * speed));

    #ifdef TAA
    /* closest depth in a 3×3 cross for crisp edges under motion */
    vec2 px = 1.0 / vec2(viewWidth, viewHeight);
    float d = texture(depthtex0, uv).r;
    d = min(d, texture(depthtex0, uv + vec2( px.x, 0.0)).r);
    d = min(d, texture(depthtex0, uv + vec2(-px.x, 0.0)).r);
    d = min(d, texture(depthtex0, uv + vec2(0.0,  px.y)).r);
    d = min(d, texture(depthtex0, uv + vec2(0.0, -px.y)).r);

    int id; vec2 lm;
    unpackIdLight(texture(colortex1, uv).z, id, lm);
    vec2 prevUV = uv;
    if (id != MAT_HAND) {
        vec3 view = screenToView(uv, d);
        vec4 prevClip;
        if (d >= 1.0) {
            /* sky: infinitely far, only the camera rotation matters */
            vec3 dirW = mat3(gbufferModelViewInverse) * view;
            prevClip = gbufferPreviousProjection * vec4(mat3(gbufferPreviousModelView) * dirW, 1.0);
        } else {
            vec3 prevPlayer = viewToPlayer(view) + cameraPosition - previousCameraPosition;
            prevClip = gbufferPreviousProjection * (gbufferPreviousModelView * vec4(prevPlayer, 1.0));
        }
        prevUV = prevClip.xy / prevClip.w * 0.5 + 0.5;
    }

    /* neighbourhood statistics */
    vec3 m1 = vec3(0.0), m2 = vec3(0.0);
    vec3 cur = rgbToYCoCg(current);
    for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
        vec3 s = rgbToYCoCg(texture(colortex0, uv + vec2(x, y) * px).rgb);
        m1 += s; m2 += s * s;
    }
    m1 /= 9.0; m2 /= 9.0;
    vec3 sigma = sqrt(max(m2 - m1 * m1, 0.0));
    vec3 lo = m1 - sigma * 1.25, hi = m1 + sigma * 1.25;

    vec3 hist = rgbToYCoCg(sampleHistory(prevUV));
    /* clip toward the neighbourhood mean (variance clipping) */
    vec3 center = 0.5 * (hi + lo), ext = 0.5 * (hi - lo) + 1e-5;
    vec3 off = hist - center;
    vec3 ts = abs(off / ext);
    float tmax = max(ts.x, max(ts.y, ts.z));
    if (tmax > 1.0) hist = center + off / tmax;

    float motion = length((prevUV - uv) * vec2(viewWidth, viewHeight));
    float feedback = mix(0.92, 0.80, saturate(motion / 6.0));
    if (any(lessThan(prevUV, vec2(0.0))) || any(greaterThan(prevUV, vec2(1.0)))) feedback = 0.0;
    vec3 resolved = yCoCgToRgb(mix(cur, hist, feedback));
    #else
    vec3 resolved = current;
    #endif

    resolved = max(resolved, 0.0);
    if (any(isnan(resolved))) resolved = vec3(0.0);
    outColor = vec4(resolved, 1.0);
    outHistory = vec4(resolved, adapted);
}
