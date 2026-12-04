/*
 * Aurora Realism — screen-space reflections.
 * Linear march in screen space (uv + depth) with exponentially growing steps, followed by a binary
 * search refinement. Returns xy = hit uv, z = confidence (0 = no hit → caller falls back to the sky).
 * Requires a depth sampler named SSR_DEPTH (opaque depth); optional SSR_COVER_DEPTH (depth incl. translucents).
 */
#ifndef AURORA_SSR
#define AURORA_SSR

vec3 traceSSR(vec3 viewPos, vec3 viewDir, float dither) {
    /* clip the ray against the near plane */
    float rayLen = (viewPos.z + viewDir.z * far * 1.5) > -near ? (-near - viewPos.z) / viewDir.z : far * 1.5;
    vec3 endView = viewPos + viewDir * rayLen;
    vec3 start = viewToScreen(viewPos);
    vec3 end   = viewToScreen(endView);
    vec3 delta = end - start;
    /* limit the march to the screen rectangle */
    float maxT = 1.0;
    if (delta.x > 0.0) maxT = min(maxT, (1.0 - start.x) / delta.x); else if (delta.x < 0.0) maxT = min(maxT, -start.x / delta.x);
    if (delta.y > 0.0) maxT = min(maxT, (1.0 - start.y) / delta.y); else if (delta.y < 0.0) maxT = min(maxT, -start.y / delta.y);
    delta *= maxT;

    const int STEPS = SSR_STEPS;
    /* exponential distribution: fine steps near the surface */
    float growth = 1.12;
    float total = (pow(growth, float(STEPS)) - 1.0) / (growth - 1.0);
    float stepScale = 1.0 / total;
    float t = stepScale * dither;
    float stepT = stepScale;
    vec3 prev = start;
    for (int i = 0; i < STEPS; i++) {
        vec3 p = start + delta * t;
        if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) break;
        float d = texture(SSR_DEPTH, p.xy).r;
        float diff = p.z - d;
        /* thickness test in linear depth so far surfaces are not accepted too greedily */
        if (diff > 0.0 && d < 1.0) {
            float thick = linearizeDepth(p.z) - linearizeDepth(d);
            if (thick < max(0.6, linearizeDepth(p.z) * 0.08)) {
                /* binary refinement between prev and p */
                vec3 a = prev, b = p;
                for (int j = 0; j < 5; j++) {
                    vec3 m = (a + b) * 0.5;
                    if (m.z > texture(SSR_DEPTH, m.xy).r) b = m; else a = m;
                }
                vec2 uv = b.xy;
                #ifdef SSR_COVER_DEPTH
                /* geometry seen *through* water/glass is not what a reflection would show: treat as a miss */
                if (texture(SSR_COVER_DEPTH, uv).r < texture(SSR_DEPTH, uv).r - 1e-5) return vec3(0.0);
                #endif
                vec2 edge = smoothstep(vec2(0.0), vec2(0.06), uv) * smoothstep(vec2(1.0), vec2(0.94), uv);
                return vec3(uv, edge.x * edge.y);
            }
        }
        prev = p;
        t += stepT;
        stepT *= growth;
        if (t > 1.0) break;
    }
    return vec3(0.0);
}

#endif
