#!/usr/bin/env python3
"""
Aurora Realism — release packager.

Builds the two distributable archives into dist/:
  AuroraRealism_Fabric_1.21.11.zip  — shaderpack: zip root = shaders/ + README.txt + LICENSE.txt
  AuroraRealism_PBR_1.21.11.zip     — LabPBR 1.3 resource pack: zip root = pack.mcmeta, pack.png, assets/, ...

Then re-opens each archive and checks its structure (the layout Iris and Minecraft expect), so a broken
zip is caught here rather than in game. Usage:  python3 tools/build.py [--out dist]
"""
import argparse
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHADER_ZIP = "AuroraRealism_Fabric_1.21.11.zip"
PBR_ZIP = "AuroraRealism_PBR_1.21.11.zip"
SKIP_DIRS = {"__pycache__", ".git"}
SKIP_EXT = {".pyc"}
# fixed timestamp so rebuilding identical sources gives byte-identical archives
FIXED_DATE = (2026, 1, 1, 0, 0, 0)


def add_tree(zf, src_dir, arc_prefix):
    count = 0
    for dirpath, dirnames, filenames in os.walk(src_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            if os.path.splitext(fn)[1] in SKIP_EXT:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, src_dir).replace(os.sep, "/")
            add_file(zf, full, arc_prefix + rel)
            count += 1
    return count


def add_file(zf, path, arcname):
    info = zipfile.ZipInfo(arcname, FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    with open(path, "rb") as f:
        zf.writestr(info, f.read())


def build_shaderpack(out):
    path = os.path.join(out, SHADER_ZIP)
    with zipfile.ZipFile(path, "w") as zf:
        n = add_tree(zf, os.path.join(ROOT, "shaderpack", "shaders"), "shaders/")
        add_file(zf, os.path.join(ROOT, "shaderpack", "README.txt"), "README.txt")
        add_file(zf, os.path.join(ROOT, "LICENSE"), "LICENSE.txt")
    return path, n + 2


def build_resourcepack(out):
    path = os.path.join(out, PBR_ZIP)
    with zipfile.ZipFile(path, "w") as zf:
        n = add_tree(zf, os.path.join(ROOT, "resourcepack"), "")
    return path, n


def verify_shaderpack(path):
    errs = []
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        for req in ["shaders/shaders.properties", "shaders/block.properties", "shaders/lang/en_US.lang",
                    "shaders/textures/noise.png", "shaders/final.fsh", "shaders/gbuffers_terrain.fsh",
                    "shaders/shadow.vsh", "README.txt"]:
            if req not in names:
                errs.append("missing " + req)
        tops = {n.split("/")[0] for n in names}
        if tops - {"shaders", "README.txt", "LICENSE.txt"}:
            errs.append("unexpected top-level entries: %s" % sorted(tops - {"shaders", "README.txt", "LICENSE.txt"}))
        # every #include must resolve inside the archive
        import re
        for n in names:
            if n.endswith((".fsh", ".vsh", ".glsl")):
                for inc in re.findall(r'#include\s+"([^"]+)"', zf.read(n).decode("utf-8")):
                    target = "shaders" + inc if inc.startswith("/") else os.path.normpath(
                        os.path.join(os.path.dirname(n), inc)).replace(os.sep, "/")
                    if target not in names:
                        errs.append("%s: unresolved include %s" % (n, inc))
        bad = zf.testzip()
        if bad:
            errs.append("CRC error in " + bad)
    return errs


def verify_resourcepack(path):
    errs = []
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        if "pack.mcmeta" not in names:
            errs.append("pack.mcmeta not at zip root")
        else:
            meta = json.loads(zf.read("pack.mcmeta"))
            if "pack" not in meta or "description" not in meta["pack"]:
                errs.append("pack.mcmeta lacks pack.description")
        if "pack.png" not in names:
            errs.append("pack.png not at zip root")
        tp = "assets/minecraft/optifine/texture.properties"
        if tp not in names:
            errs.append("missing " + tp)
        elif "format=lab-pbr/1.3" not in zf.read(tp).decode("utf-8"):
            errs.append("texture.properties does not declare format=lab-pbr/1.3")
        tex = [n for n in names if n.startswith("assets/minecraft/textures/block/") and n.endswith(".png")]
        base = [n for n in tex if not n.endswith(("_n.png", "_s.png"))]
        for b in base:
            for suf in ("_n.png", "_s.png"):
                if b[:-4] + suf not in names:
                    errs.append("%s has no %s companion" % (b, suf))
        if not base:
            errs.append("no block textures found")
        bad = zf.testzip()
        if bad:
            errs.append("CRC error in " + bad)
    return errs, len(base)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    sp, sn = build_shaderpack(a.out)
    rp, rn = build_resourcepack(a.out)
    e1 = verify_shaderpack(sp)
    e2, mats = verify_resourcepack(rp)
    print("%-38s %4d files  %7.1f KiB  %s" % (os.path.basename(sp), sn, os.path.getsize(sp) / 1024,
                                              "OK" if not e1 else "FAILED"))
    print("%-38s %4d files  %7.1f KiB  %s  (%d materials)" % (os.path.basename(rp), rn, os.path.getsize(rp) / 1024,
                                                             "OK" if not e2 else "FAILED", mats))
    for e in e1 + e2:
        print("  ERROR:", e)
    return 1 if (e1 or e2) else 0


if __name__ == "__main__":
    sys.exit(main())
