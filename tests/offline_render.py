#!/usr/bin/env python3
"""Offline render harness for Aurora Realism (no Minecraft required).

A small synthetic world (grass terrain, a 6-block-deep water pool, stone pillars, a leaf canopy with gaps and a
polished metal block) is ray-cast in NumPy to produce the same G-buffers the gbuffers programs would write
(colortex0/1/2/4/5, depthtex0/1) and a distorted shadow map identical in layout to shadow.vsh's output
(shadowtex0/1 + shadowcolor0). The real full-screen programs of the pack — prepare, deferred, composite,
composite1 (scaled), composite2, composite3 (TAA, several frames), composite5 (bloom, mipmapped), final — are then
executed on Mesa's OpenGL 4.6 compatibility driver with Iris-equivalent uniforms. Water normals are produced by
running lib/waves.glsl on the GPU, exactly as gbuffers_water does.

This validates the *lighting, sky, water optics, volumetrics and post-processing code paths* visually. It does not
replace in-game testing (real terrain meshes, Iris buffer management, Sodium, resource-pack atlases).

Usage:  xvfb-run -a python3 tests/offline_render.py [scene ...]      -> tests/renders/<scene>.png
"""
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

os.environ.setdefault("MESA_GL_VERSION_OVERRIDE", "4.6COMPAT")
import moderngl  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import validate_shaders as vs  # noqa: E402

OUT = ROOT / "tests" / "renders"
W, H = 960, 540
SHADOW_RES = 1536
SHADOW_DIST = 96.0
SHADOW_DISTORTION = 0.88
SHADOW_Z_SCALE = 0.2
NEAR, FAR = 0.05, 256.0
FOV_Y = math.radians(70.0)

MAT_SOLID, MAT_LEAVES, MAT_WATER = 1, 2, 10


# =========================================================================================== math helpers
def normalize(v):
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def perspective(fovy, aspect, n, f):
    t = 1.0 / math.tan(fovy / 2)
    return np.array([[t / aspect, 0, 0, 0], [0, t, 0, 0],
                     [0, 0, (f + n) / (n - f), 2 * f * n / (n - f)], [0, 0, -1, 0]])


def ortho(l, r, b, t, n, f):
    return np.array([[2 / (r - l), 0, 0, -(r + l) / (r - l)], [0, 2 / (t - b), 0, -(t + b) / (t - b)],
                     [0, 0, -2 / (f - n), -(f + n) / (f - n)], [0, 0, 0, 1]])


def look_rotation(forward, up=(0, 1, 0)):
    """World->view rotation (camera looks down -Z)."""
    f = normalize(forward)
    r = normalize(np.cross(f, up))
    u = np.cross(r, f)
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = r, u, -f
    return m


def mat_uniform(m):
    return tuple(np.asarray(m, dtype=np.float32).T.flatten())


# =========================================================================================== scene
class Scene:
    """Axis-aligned boxes + a terrain plane with a water pool."""

    def __init__(self):
        self.ground_y = 64.0
        self.pool = (4.0, 40.0, -18.0, 18.0)          # x0 x1 z0 z1
        self.pool_floor = 58.0
        self.water_y = 63.88
        boxes = []
        # stone pillars
        for (x, z, h) in [(12, -24, 10), (22, 26, 14), (-8, 14, 7), (48, 4, 18), (30, -30, 9)]:
            boxes.append(((x, 64, z), (x + 3, 64 + h, z + 3), (0.42, 0.42, 0.44), MAT_SOLID, (0.25, 10 / 255)))
        # trunks and a leaf canopy with gaps -> god rays
        for (x, z) in [(-20, -6), (-26, 6), (-14, 10), (-30, -10)]:
            boxes.append(((x, 64, z), (x + 1, 75, z + 1), (0.30, 0.20, 0.12), MAT_SOLID, (0.15, 10 / 255)))
        rng = np.random.default_rng(3)
        for i in range(60):
            cx, cz = rng.uniform(-36, -8), rng.uniform(-20, 20)
            s = rng.uniform(2.0, 4.0)
            boxes.append(((cx, 73 + rng.uniform(0, 2), cz), (cx + s, 75.5 + rng.uniform(0, 2), cz + s),
                          (0.16, 0.30, 0.08), MAT_LEAVES, (0.30, 10 / 255)))
        # polished iron block on the shore (LabPBR hardcoded metal 230)
        boxes.append(((2, 64, -4), (4, 66, -2), (0.62, 0.62, 0.64), MAT_SOLID, (0.92, 230 / 255)))
        self.boxes = boxes
        self.bmin = np.array([b[0] for b in boxes], dtype=np.float64)
        self.bmax = np.array([b[1] for b in boxes], dtype=np.float64)

    def in_pool(self, x, z):
        x0, x1, z0, z1 = self.pool
        return (x >= x0) & (x <= x1) & (z >= z0) & (z <= z1)

    def trace(self, ro, rd, include_water):
        """Vectorised ray cast. ro (N,3), rd (N,3). Returns t, normal, albedo, material, spec(2), is_water."""
        n = rd.shape[0]
        t_best = np.full(n, np.inf)
        nrm = np.zeros((n, 3))
        alb = np.zeros((n, 3))
        mat = np.zeros(n, dtype=np.int32)
        spec = np.zeros((n, 2))
        water = np.zeros(n, dtype=bool)
        with np.errstate(divide="ignore", invalid="ignore"):
            # ground plane (outside the pool) and pool floor / walls
            for (y, inside) in ((self.ground_y, False), (self.pool_floor, True)):
                t = (y - ro[:, 1]) / rd[:, 1]
                p = ro + rd * t[:, None]
                ok = (t > 1e-4) & (t < t_best) & (self.in_pool(p[:, 0], p[:, 2]) == inside)
                t_best = np.where(ok, t, t_best)
                nrm[ok] = (0, 1, 0)
                c = (0.20, 0.36, 0.10) if not inside else (0.62, 0.56, 0.40)
                alb[ok] = c
                mat[ok] = MAT_SOLID
                spec[ok] = (0.12 if not inside else 0.3, 10 / 255)
            # pool walls (inside faces)
            x0, x1, z0, z1 = self.pool
            for axis, val, nv in ((0, x0, (1, 0, 0)), (0, x1, (-1, 0, 0)), (2, z0, (0, 0, 1)), (2, z1, (0, 0, -1))):
                t = (val - ro[:, axis]) / rd[:, axis]
                p = ro + rd * t[:, None]
                oth = 2 if axis == 0 else 0
                rng_ = (z0, z1) if axis == 0 else (x0, x1)
                ok = (t > 1e-4) & (t < t_best) & (p[:, 1] < self.ground_y) & (p[:, 1] > self.pool_floor) \
                     & (p[:, oth] >= rng_[0]) & (p[:, oth] <= rng_[1])
                t_best = np.where(ok, t, t_best)
                nrm[ok] = nv
                alb[ok] = (0.45, 0.40, 0.33)
                mat[ok] = MAT_SOLID
                spec[ok] = (0.2, 10 / 255)
            # boxes (slab method)
            inv = 1.0 / rd
            for i, (bmin, bmax, col, m, sp) in enumerate(self.boxes):
                t0 = (np.array(bmin) - ro) * inv
                t1 = (np.array(bmax) - ro) * inv
                tmin = np.max(np.minimum(t0, t1), axis=1)
                tmax = np.min(np.maximum(t0, t1), axis=1)
                ok = (tmax >= np.maximum(tmin, 1e-4)) & (tmin < t_best) & (tmin > 1e-4)
                if not ok.any():
                    continue
                t_best = np.where(ok, tmin, t_best)
                p = ro[ok] + rd[ok] * tmin[ok][:, None]
                c = (np.array(bmin) + np.array(bmax)) * 0.5
                d = (p - c) / ((np.array(bmax) - np.array(bmin)) * 0.5)
                k = np.argmax(np.abs(d), axis=1)
                nn = np.zeros_like(p)
                nn[np.arange(len(k)), k] = np.sign(d[np.arange(len(k)), k])
                nrm[ok] = nn
                alb[ok] = col
                mat[ok] = m
                spec[ok] = sp
            if include_water:
                t = (self.water_y - ro[:, 1]) / rd[:, 1]
                p = ro + rd * t[:, None]
                ok = (t > 1e-4) & (t < t_best) & self.in_pool(p[:, 0], p[:, 2])
                t_best = np.where(ok, t, t_best)
                nrm[ok] = (0, 1, 0)
                water = ok
        return t_best, nrm, alb, mat, spec, water


# =========================================================================================== encodings (mirror common.glsl)
def oct_encode(n):
    n = n / np.maximum(np.sum(np.abs(n), axis=-1, keepdims=True), 1e-9)
    xy = n[..., :2].copy()
    neg = n[..., 2] < 0
    wrapped = (1.0 - np.abs(xy[..., ::-1])) * np.where(xy >= 0, 1.0, -1.0)
    xy[neg] = wrapped[neg]
    return xy * 0.5 + 0.5


def pack_id_light(mid, lm):
    q = np.floor(np.clip(lm, 0, 1) * 63.0 + 0.5)
    return (mid + q[..., 0] * 16.0 + q[..., 1] * 1024.0) / 65535.0


# =========================================================================================== renderer
class Renderer:
    def __init__(self, config=None):
        self.ctx = moderngl.create_standalone_context()
        self.config = dict(config or {})
        settings = vs.resolve(vs.SHADERS / "lib" / "settings.glsl")
        self.settings = vs.apply_options(settings, self.config) if self.config else None
        quad = np.array([[-1, -1, 0, 0], [1, -1, 1, 0], [-1, 1, 0, 1], [1, 1, 1, 1]], dtype="f4")
        self.vbo = self.ctx.buffer(quad.tobytes())
        self.programs = {}
        noise = Image.open(vs.SHADERS / "textures" / "noise.png").convert("RGBA")
        self.noise = self.ctx.texture(noise.size, 4, noise.tobytes())
        self.noise.repeat_x = self.noise.repeat_y = True
        self.noise.build_mipmaps()

    # ------------------------------------------------------------------ shader loading
    def program(self, name):
        if name in self.programs:
            return self.programs[name]
        v = vs.build_source(vs.SHADERS / f"{name}.vsh", self.settings)
        f = vs.build_source(vs.SHADERS / f"{name}.fsh", self.settings)
        lines = v.splitlines()
        v = "\n".join([lines[0], "in vec2 aPos; in vec2 aUv;"] + lines[1:])
        v = v.replace("ftransform()", "vec4(aPos, 0.0, 1.0)").replace("gl_MultiTexCoord0", "vec4(aUv, 0.0, 1.0)")
        prog = self.ctx.program(vertex_shader=v, fragment_shader=f)
        targets = [int(x) for x in re.search(r"RENDERTARGETS:\s*([0-9,]+)", f).group(1).split(",")] \
            if "RENDERTARGETS" in f else [0]
        mip = "colortex0MipmapEnabled = true" in f
        vao = self.ctx.vertex_array(prog, [(self.vbo, "2f 2f", "aPos", "aUv")])
        self.programs[name] = (prog, vao, targets, mip)
        return self.programs[name]

    def tex(self, data, comps, dtype="f4"):
        h, w = data.shape[:2]
        t = self.ctx.texture((w, h), comps, np.ascontiguousarray(data, dtype=dtype).tobytes(), dtype=dtype)
        t.repeat_x = t.repeat_y = False
        return t

    def empty(self, w=W, h=H):
        t = self.ctx.texture((w, h), 4, dtype="f4")
        t.repeat_x = t.repeat_y = False
        return t

    def copy(self, t):
        n = self.empty(*t.size)
        fbo_src = self.ctx.framebuffer(color_attachments=[t])
        fbo_dst = self.ctx.framebuffer(color_attachments=[n])
        self.ctx.copy_framebuffer(fbo_dst, fbo_src)
        fbo_src.release(); fbo_dst.release()
        return n

    # ------------------------------------------------------------------ one pass
    def run(self, name, buffers, uniforms, scale=1.0):
        prog, vao, targets, mip = self.program(name)
        unit = 0
        for key, t in buffers.items():
            if key in prog:
                if key == "colortex0" and mip:
                    t.build_mipmaps()
                    t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
                t.use(unit)
                prog[key].value = unit
                unit += 1
        for k, v in uniforms.items():
            if k in prog:
                prog[k].value = v
        outs = [self.copy(buffers[f"colortex{i}"]) for i in targets]
        fbo = self.ctx.framebuffer(color_attachments=outs)
        fbo.use()
        self.ctx.viewport = (0, 0, max(1, int(W * scale)), max(1, int(H * scale)))
        vao.render(moderngl.TRIANGLE_STRIP)
        fbo.release()
        for i, t in zip(targets, outs):
            buffers[f"colortex{i}"].filter = (moderngl.LINEAR, moderngl.LINEAR)
            buffers[f"colortex{i}"] = t

    def water_normals(self, world_pos, mask, uniforms):
        """Run lib/waves.glsl's waterNormal() on the GPU for every water pixel (as gbuffers_water does)."""
        src_common = "#version 330 compatibility\n" + (self.settings or vs.resolve(vs.SHADERS / "lib/settings.glsl")) \
            .replace("#ifndef AURORA_SETTINGS", "#ifndef AURORA_SETTINGS_X")
        body = vs.resolve(vs.SHADERS / "lib" / "common.glsl")
        if self.settings:
            body = body.replace(vs.resolve(vs.SHADERS / "lib/settings.glsl"), self.settings, 1)
        frag = "#version 330 compatibility\n" + body + """
uniform sampler2D noisetex; uniform sampler2D posTex;
#define NOISE_SAMPLER noisetex
""" + vs.resolve(vs.SHADERS / "lib" / "waves.glsl") + """
in vec2 uv; out vec4 o;
void main(){ vec4 p = texture(posTex, uv); if (p.w < 0.5) { o = vec4(0.0); return; }
  float footprint = p.w * 2.0 / viewHeight;
  o = vec4(waterNormal(p.xz, length(p.xyz - cameraPosition) * 2.0 / viewHeight), 1.0); }"""
        vert = "#version 330 compatibility\nin vec2 aPos; in vec2 aUv; out vec2 uv; void main(){ uv=aUv; gl_Position=vec4(aPos,0,1);}"
        prog = self.ctx.program(vertex_shader=vert, fragment_shader=frag)
        vao = self.ctx.vertex_array(prog, [(self.vbo, "2f 2f", "aPos", "aUv")])
        pos = np.concatenate([world_pos, mask[..., None].astype(np.float64)], axis=-1)
        ptex = self.tex(pos[::-1], 4)
        ptex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        ptex.use(0); prog["posTex"].value = 0
        if "noisetex" in prog:
            self.noise.use(1); prog["noisetex"].value = 1
        for k, v in uniforms.items():
            if k in prog:
                prog[k].value = v
        out = self.empty()
        fbo = self.ctx.framebuffer(color_attachments=[out]); fbo.use()
        self.ctx.viewport = (0, 0, W, H)
        vao.render(moderngl.TRIANGLE_STRIP)
        data = np.frombuffer(out.read(), dtype="f4").reshape(H, W, 4)[::-1]
        return data[..., :3]


# =========================================================================================== scene setup
def build_frame(scene, cam_pos, cam_dir, sun_elev_deg, sun_az_deg, eye_in_water=0, rain=0.0, time=10.0):
    cam_pos = np.array(cam_pos, dtype=np.float64)
    view_rot = look_rotation(cam_dir)
    proj = perspective(FOV_Y, W / H, NEAR, FAR)
    el, az = math.radians(sun_elev_deg), math.radians(sun_az_deg)
    sun_dir = np.array([math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az)])
    moon_dir = -sun_dir
    light_dir = sun_dir if sun_dir[1] > 0 else moon_dir

    # ---- camera rays (player space: origin at the camera)
    ys, xs = np.mgrid[0:H, 0:W]
    ndc = np.stack([(xs + 0.5) / W * 2 - 1, 1 - (ys + 0.5) / H * 2], -1)   # row 0 = top
    tan_y = math.tan(FOV_Y / 2)
    dirs_v = np.stack([ndc[..., 0] * tan_y * W / H, ndc[..., 1] * tan_y, -np.ones((H, W))], -1)
    dirs_w = normalize(dirs_v @ view_rot[:3, :3])
    rd = dirs_w.reshape(-1, 3)
    ro = np.repeat(cam_pos[None], rd.shape[0], 0)

    t1, n1, a1, m1, s1, _ = scene.trace(ro, rd, include_water=False)
    t0, n0, a0, m0, s0, w0 = scene.trace(ro, rd, include_water=True)

    def depth_of(t):
        p = rd * np.where(np.isfinite(t), t, 1e9)[:, None]
        pv = p @ view_rot[:3, :3].T
        clip = np.concatenate([pv, np.ones((len(pv), 1))], 1) @ proj.T
        d = np.where(np.isfinite(t), clip[:, 2] / clip[:, 3] * 0.5 + 0.5, 1.0)
        return np.clip(d, 0, 1)

    d1, d0 = depth_of(t1), depth_of(t0)
    world0 = cam_pos + rd * np.where(np.isfinite(t0), t0, 0)[:, None]
    world1 = cam_pos + rd * np.where(np.isfinite(t1), t1, 0)[:, None]

    # lightmaps: sky light 1 outdoors, lower under the canopy and in the pool
    sky = np.ones(len(rd))
    under_canopy = (world1[:, 0] < -6) & (world1[:, 0] > -38) & (world1[:, 2] > -22) & (world1[:, 2] < 24) & (world1[:, 1] < 73)
    sky[under_canopy] = 0.8
    sky[world1[:, 1] < 63.5] = 0.9
    lm = np.stack([np.zeros(len(rd)), sky], -1)

    c0 = np.concatenate([a1 ** 2.2, np.ones((len(rd), 1))], 1)                     # linear albedo + AO
    c1 = np.concatenate([oct_encode(n1), pack_id_light(m1, lm)[:, None], np.ones((len(rd), 1))], 1)
    c2 = np.concatenate([s1, np.full((len(rd), 1), 10 / 255), np.ones((len(rd), 1))], 1)
    c2[m1 == MAT_LEAVES, 2] = 180 / 255                                               # LabPBR SSS
    c4 = np.zeros((len(rd), 4)); c4[w0] = (0.25, 0.46, 0.89, 0.7)                     # plains water tint
    c5 = np.zeros((len(rd), 4))

    gb = {k: v.reshape(H, W, -1) for k, v in dict(c0=c0, c1=c1, c2=c2, c4=c4, c5=c5).items()}
    frame = dict(gb=gb, d0=d0.reshape(H, W), d1=d1.reshape(H, W), view_rot=view_rot, proj=proj,
                 sun=sun_dir, moon=moon_dir, light=light_dir, cam=cam_pos, w0=w0.reshape(H, W),
                 world0=world0.reshape(H, W, 3), lm=lm.reshape(H, W, 2), eye=eye_in_water, rain=rain, time=time)

    # ---- shadow map (distorted, same mapping as shadow.vsh)
    D = SHADOW_DISTORTION
    s_rot = look_rotation(-light_dir, up=(0, 0, 1) if abs(light_dir[1]) > 0.99 else (0, 1, 0))
    s_mv = np.eye(4); s_mv[2, 3] = -128.0
    s_mv = s_mv @ s_rot
    s_proj = ortho(-SHADOW_DIST, SHADOW_DIST, -SHADOW_DIST, SHADOW_DIST, 0.05, 256.0)
    ys, xs = np.mgrid[0:SHADOW_RES, 0:SHADOW_RES]
    pd = np.stack([(xs + 0.5) / SHADOW_RES * 2 - 1, (ys + 0.5) / SHADOW_RES * 2 - 1], -1).reshape(-1, 2)
    r = np.linalg.norm(pd, axis=1, keepdims=True)
    p = pd * (1 - D) / np.maximum(1 - D * r, 1e-4)                                    # undistort
    inv = np.linalg.inv(s_proj @ s_mv)
    near_pts = np.concatenate([p, -np.ones((len(p), 1)), np.ones((len(p), 1))], 1) @ inv.T
    near_pts = near_pts[:, :3] / near_pts[:, 3:]
    sro = near_pts + cam_pos
    srd = np.repeat(-light_dir[None], len(sro), 0)
    st1, _, _, _, _, _ = scene.trace(sro, srd, include_water=False)
    st0, _, _, _, _, sw = scene.trace(sro, srd, include_water=True)

    def sdepth(t):
        pts = near_pts + srd * np.where(np.isfinite(t), t, 1e6)[:, None]
        clip = np.concatenate([pts, np.ones((len(pts), 1))], 1) @ (s_proj @ s_mv).T
        z = clip[:, 2] / clip[:, 3] * SHADOW_Z_SCALE
        return np.where(np.isfinite(t), np.clip(z * 0.5 + 0.5, 0, 1), 1.0)

    frame["s0"] = sdepth(st0).reshape(SHADOW_RES, SHADOW_RES)
    frame["s1"] = sdepth(st1).reshape(SHADOW_RES, SHADOW_RES)
    sc = np.ones((len(sro), 4)); sc[:, 3] = 0.5; sc[sw] = (1, 1, 1, 1)
    frame["sc"] = sc.reshape(SHADOW_RES, SHADOW_RES, 4)
    frame["s_mv"], frame["s_proj"] = s_mv, s_proj
    return frame


def uniforms_for(frame, frame_index):
    vr = frame["view_rot"]
    sun_v = (vr[:3, :3] @ frame["sun"]) * 100
    moon_v = (vr[:3, :3] @ frame["moon"]) * 100
    light_v = (vr[:3, :3] @ frame["light"]) * 100
    sun_angle = (math.atan2(frame["sun"][1], frame["sun"][0]) / (2 * math.pi)) % 1.0
    return {
        "gbufferModelView": mat_uniform(vr), "gbufferModelViewInverse": mat_uniform(np.linalg.inv(vr)),
        "gbufferProjection": mat_uniform(frame["proj"]), "gbufferProjectionInverse": mat_uniform(np.linalg.inv(frame["proj"])),
        "gbufferPreviousModelView": mat_uniform(vr), "gbufferPreviousProjection": mat_uniform(frame["proj"]),
        "shadowModelView": mat_uniform(frame["s_mv"]), "shadowModelViewInverse": mat_uniform(np.linalg.inv(frame["s_mv"])),
        "shadowProjection": mat_uniform(frame["s_proj"]), "shadowProjectionInverse": mat_uniform(np.linalg.inv(frame["s_proj"])),
        "cameraPosition": tuple(frame["cam"]), "previousCameraPosition": tuple(frame["cam"]),
        "sunPosition": tuple(sun_v), "moonPosition": tuple(moon_v), "shadowLightPosition": tuple(light_v),
        "upPosition": tuple(vr[:3, 1] * 100), "fogColor": (0.6, 0.7, 0.9), "skyColor": (0.5, 0.7, 1.0),
        "sunAngle": sun_angle, "frameTimeCounter": frame["time"] + frame_index / 60.0, "frameTime": 0.35,
        "rainStrength": frame["rain"], "wetness": frame["rain"], "viewWidth": float(W), "viewHeight": float(H),
        "aspectRatio": W / H, "near": NEAR, "far": FAR, "nightVision": 0.0, "blindness": 0.0, "darknessFactor": 0.0,
        "centerDepthSmooth": 0.99, "eyeAltitude": float(frame["cam"][1]), "frameCounter": frame_index,
        "worldTime": 6000, "moonPhase": 0, "isEyeInWater": frame["eye"], "heldBlockLightValue": 0,
        "heldBlockLightValue2": 0, "eyeBrightnessSmooth": (0, 240 if frame["eye"] == 0 else 200),
        "hasSkylight": True, "hasCeiling": False,
    }


def render(name, frame, renderer, frames=10):
    gb = frame["gb"]
    unis = uniforms_for(frame, 0)
    # water normals via the pack's own wave code
    wn = renderer.water_normals(frame["world0"], frame["w0"], unis)
    c5 = gb["c5"].copy()
    m = frame["w0"]
    c5[m, 0:2] = oct_encode(wn[m])
    c5[m, 2] = pack_id_light(np.full(m.sum(), MAT_WATER), frame["lm"][m])
    c5[m, 3] = 1.0
    flip = lambda a: a[::-1]          # numpy row 0 = top, GL row 0 = bottom
    static = {
        "depthtex0": renderer.tex(flip(frame["d0"]), 1), "depthtex1": renderer.tex(flip(frame["d1"]), 1),
        "shadowtex0": renderer.tex(frame["s0"], 1), "shadowtex1": renderer.tex(frame["s1"], 1),
        "shadowcolor0": renderer.tex(frame["sc"], 4), "noisetex": renderer.noise,
    }
    history = renderer.tex(np.zeros((H, W, 4)), 4)
    lut_bloom = renderer.tex(np.zeros((H, W, 4)), 4)
    vl_scale = 1.0 / int(renderer.config.get("VL_RESOLUTION", 2))
    for fi in range(frames):
        unis = uniforms_for(frame, fi)
        buf = dict(static)
        buf["colortex0"] = renderer.tex(flip(gb["c0"]), 4)
        buf["colortex1"] = renderer.tex(flip(gb["c1"]), 4)
        buf["colortex2"] = renderer.tex(flip(gb["c2"]), 4)
        buf["colortex3"] = lut_bloom
        buf["colortex4"] = renderer.tex(flip(gb["c4"]), 4)
        buf["colortex5"] = renderer.tex(flip(c5), 4)
        buf["colortex6"] = renderer.tex(np.zeros((H, W, 4)), 4)
        buf["colortex7"] = history
        for prog in ("prepare", "deferred", "composite"):
            renderer.run(prog, buf, unis)
        if "VOLUMETRIC_LIGHT" not in renderer.config or renderer.config["VOLUMETRIC_LIGHT"]:
            renderer.run("composite1", buf, unis, scale=vl_scale)
            renderer.run("composite2", buf, unis)
        renderer.run("composite3", buf, unis)
        renderer.run("composite5", buf, unis, scale=0.5)
        history, lut_bloom = buf["colortex7"], buf["colortex3"]
        # final -> 8-bit
        prog, vao, _, _ = renderer.program("final")
        out = renderer.ctx.texture((W, H), 4)
        unit = 0
        for key in ("colortex0", "colortex3", "colortex7"):
            if key in prog:
                buf[key].use(unit); prog[key].value = unit; unit += 1
        for k, v in unis.items():
            if k in prog:
                prog[k].value = v
        fbo = renderer.ctx.framebuffer(color_attachments=[out]); fbo.use()
        renderer.ctx.viewport = (0, 0, W, H)
        vao.render(moderngl.TRIANGLE_STRIP)
    img = np.frombuffer(out.read(), dtype=np.uint8).reshape(H, W, 4)[::-1, :, :3]
    OUT.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img).save(OUT / f"{name}.png")
    hdr = np.frombuffer(buf["colortex0"].read(), dtype="f4").reshape(H, W, 4)
    m = {"mean8bit": round(float(img.mean()), 1), "hdr_mean": round(float(hdr[..., :3].mean()), 3),
         "nan": int(np.isnan(hdr).sum()), "inf": int(np.isinf(hdr).sum()),
         "exposure_log": round(float(np.frombuffer(history.read(), dtype='f4').reshape(H, W, 4)[H // 2, W // 2, 3]), 2)}
    print(f"  {name:22s} mean8bit={m['mean8bit']:6.1f}  hdr_mean={m['hdr_mean']:.3f}  "
          f"nan={m['nan']}  inf={m['inf']}  exposure_log={m['exposure_log']:.2f}")
    # persist per-scene metrics (merged, so scenes can be rendered in separate processes)
    mpath = ROOT / "tests" / "results" / "offline_render_metrics.json"
    mpath.parent.mkdir(parents=True, exist_ok=True)
    allm = json.loads(mpath.read_text()) if mpath.exists() else {}
    allm[name] = m
    mpath.write_text(json.dumps(allm, indent=2, sort_keys=True))
    return img


SCENES = {
    #  name: (cam_pos, cam_dir, sun_elev, sun_az, eye_in_water, rain, config overrides)
    "noon_lake":        ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, {}),
    "afternoon_forest": ((-4, 66.0, 0), (-1, 0.05, 0.05), 28, -80, 0, 0.0, {}),
    "sunset_godrays":   ((-2, 66.0, 2), (-1, 0.12, 0.1), 6, -95, 0, 0.0, {}),
    "sunset_water":     ((2, 66.0, 0), (1, -0.05, 0.0), 4, 95, 0, 0.0, {}),
    "underwater":       ((20, 61.0, 0), (0.6, 0.35, 0.4), 55, 30, 1, 0.0, {}),
    "night_moon":       ((-2, 68.0, 0), (1, 0.0, 0.2), -35, 60, 0, 0.0, {}),
    "rain":             ((-2, 68.5, 0), (1, -0.18, 0.15), 50, 40, 0, 1.0, {}),
    "dbg_norefl":       ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, {"WATER_REFLECTIONS": "0"}),
    "dbg_norefr":       ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, {"WATER_REFRACTION": False}),
    "dbg_nossr_opaque": ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, {"SSR_OPAQUE": False}),
    "noon_lake_LOW":    ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, "LOW"),
    "noon_lake_ULTRA":  ((-2, 68.5, 0), (1, -0.18, 0.15), 62, 40, 0, 0.0, "ULTRA"),
}


def main():
    names = sys.argv[1:] or list(SCENES)
    props = vs.read_properties(vs.SHADERS / "shaders.properties")
    profiles = vs.parse_profiles(props, vs.parse_options())
    scene = Scene()
    renderers = {}
    for n in names:
        cam, d, el, az, eye, rain, cfg = SCENES[n]
        cfg = profiles[cfg] if isinstance(cfg, str) else cfg
        key = repr(sorted(cfg.items()))
        if key not in renderers:
            renderers[key] = Renderer(cfg)
        frame = build_frame(scene, cam, d, el, az, eye, rain)
        render(n, frame, renderers[key])


if __name__ == "__main__":
    main()
