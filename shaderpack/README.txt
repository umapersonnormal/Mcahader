Aurora Realism - shaderpack for Iris
====================================

Target: Minecraft Java 1.21.11, Fabric Loader, Iris 1.10.x and Sodium 0.8.x (Fabric builds).
Not made for OptiFine, Oculus, Forge or NeoForge.

STATUS: statically validated and compile-tested on Mesa (OpenGL 4.6 compatibility), and
render-tested in an offline harness. It has NOT yet been run inside Minecraft. Please report
problems with your GPU, driver and Iris version.

INSTALL
-------
1. Install Fabric Loader for 1.21.11, then put the Fabric API, Sodium and Iris jars for 1.21.11
   in .minecraft/mods/
2. Copy AuroraRealism_Fabric_1.21.11.zip (do not unzip) into .minecraft/shaderpacks/
3. In game: Options > Video Settings > Shader Packs > Aurora Realism
4. Optional: install AuroraRealism_PBR_1.21.11.zip in .minecraft/resourcepacks/ for normal and
   specular maps (LabPBR 1.3).

PROFILES
--------
LOW     integrated GPUs / 2 GB cards with long render distance
MEDIUM  default; intended for entry-level dedicated GPUs (e.g. GeForce MX350 2 GB)
HIGH    mid-range GPUs
ULTRA   high-end GPUs (4096 shadow map, full-resolution volumetrics, POM)
These are starting points: no frame rate is promised until the pack is measured in game.

Settings are grouped: Shadows, Volumetrics, Water (with Water Colour), Lighting, Materials,
Sky, Post-processing (with Cinematic) and Debug. Hover an option for its description.

Notes: "SSAO" is screen-space ambient occlusion, not global illumination. "SSIL" is an
experimental one-bounce screen-space indirect light and is off by default.

Licence: code MIT, textures CC BY 4.0. See LICENSE.txt.
