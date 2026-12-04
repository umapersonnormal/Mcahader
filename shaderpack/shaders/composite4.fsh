#version 330 compatibility
/*
 * Aurora Realism — optional depth of field and camera motion blur.
 * DOF: thin-lens circle of confusion from the auto-focus distance (centerDepthSmooth), 32-tap
 * golden-angle gather weighted to avoid sharp foreground bleeding.
 * Motion blur: per-pixel camera velocity from reprojection, 8 taps.
 * The program is disabled in shaders.properties when both effects are off.
 */
#include "/lib/common.glsl"

uniform sampler2D colortex0;
uniform sampler2D colortex1;
uniform sampler2D depthtex0;

in vec2 texcoord;

/* RENDERTARGETS: 0 */
layout(location = 0) out vec4 outColor;

float cocPixels(float depth) {
    float z = linearizeDepth(depth);
    float focus = linearizeDepth(centerDepthSmooth);
    /* thin lens: CoC ∝ |z − f| / z ; scaled to pixels */
    return clamp(abs(z - focus) / max(z, 1e-3) * 9.0 * DOF_STRENGTH * viewHeight / 1080.0, 0.0, 14.0 * DOF_STRENGTH);
}

void main() {
    vec2 uv = texcoord;
    vec3 color = texture(colortex0, uv).rgb;
    vec2 px = 1.0 / vec2(viewWidth, viewHeight);
    int id; vec2 lm;
    unpackIdLight(texture(colortex1, uv).z, id, lm);
    float depth = texture(depthtex0, uv).r;

    #ifdef MOTION_BLUR
    if (id != MAT_HAND) {
        vec3 player = viewToPlayer(screenToView(uv, depth));
        vec3 prevPlayer = depth >= 1.0 ? player : player + cameraPosition - previousCameraPosition;
        vec4 prevClip = gbufferPreviousProjection * (gbufferPreviousModelView * vec4(prevPlayer, 1.0));
        vec2 prevUV = prevClip.xy / prevClip.w * 0.5 + 0.5;
        vec2 vel = (uv - prevUV) * MOTION_BLUR_STRENGTH;
        vel = clamp(vel, -0.05, 0.05);
        float dither = ign(gl_FragCoord.xy);
        vec3 acc = vec3(0.0);
        for (int i = 0; i < 8; i++) {
            vec2 s = uv - vel * ((float(i) + dither) / 8.0 - 0.5);
            acc += texture(colortex0, clamp(s, px, 1.0 - px)).rgb;
        }
        color = acc / 8.0;
    }
    #endif

    #ifdef DEPTH_OF_FIELD
    if (id != MAT_HAND) {
        float coc = cocPixels(depth);
        if (coc > 0.5) {
            vec3 acc = color; float wsum = 1.0;
            for (int i = 0; i < 32; i++) {
                float r = sqrt((float(i) + 0.5) / 32.0) * coc;
                float a = float(i) * 2.39996323;
                vec2 o = vec2(cos(a), sin(a)) * r * px;
                float sd = texture(depthtex0, uv + o).r;
                /* samples sharper than the centre may only contribute up to their own CoC */
                float w = saturate(cocPixels(sd) - r + 1.0);
                if (sd > depth) w = 1.0;
                acc += texture(colortex0, uv + o).rgb * w;
                wsum += w;
            }
            color = acc / wsum;
        }
    }
    #endif

    outColor = vec4(color, 1.0);
}
