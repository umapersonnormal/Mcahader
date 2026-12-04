# Installation (Windows 11)

## 1. Java and Fabric

1. Install **Java 21**. The official Minecraft Launcher bundles a suitable Java runtime, so this step is only
   needed for third-party launchers.
2. Download the **Fabric installer** from https://fabricmc.net/use/installer/ and run it.
   - Client tab → Minecraft version **1.21.11** → Loader version: the latest **stable** release.
   - Click *Install*. A "fabric-loader-…-1.21.11" profile appears in the Minecraft Launcher.
3. Start that profile once and close the game. This creates `%APPDATA%\.minecraft\mods\`.

## 2. Mods

Download the **Fabric** builds for **1.21.11** of each mod and put the `.jar` files in
`%APPDATA%\.minecraft\mods\`:

| Mod | Where | Version |
|---|---|---|
| Sodium | https://modrinth.com/mod/sodium | 0.8.x for 1.21.11 (0.8.14 was requested; see COMPATIBILITY.md) |
| Iris Shaders | https://modrinth.com/mod/iris | 1.10.x for 1.21.11 (1.10.8 was requested) |
| Fabric API | https://modrinth.com/mod/fabric-api | the 1.21.11 build. Recommended; install it if the launcher or a mod asks for it |

Do **not** install OptiFine, Oculus, Rubidium or Embeddium alongside Iris.

## 3. Shaderpack

1. Copy `AuroraRealism_Fabric_1.21.11.zip` into `%APPDATA%\.minecraft\shaderpacks\` and **leave it zipped**.
   Its root must contain the `shaders` folder, which is how `tools/build.py` creates it.
2. In game: *Options → Video Settings → Shader Packs…* → select **AuroraRealism_Fabric_1.21.11** → *Apply*.
3. *Shader Pack Settings…* opens the Aurora Realism menu. Choose a **Profile** at the top:
   - MEDIUM is the default and is aimed at a GeForce MX350 2 GB.
   - LOW is for weaker GPUs or long render distances.
   - HIGH and ULTRA are for stronger GPUs.

If a red error appears, or the pack falls back to vanilla rendering, open
`%APPDATA%\.minecraft\logs\latest.log` and search for `[Iris]` or `Aurora`. Please include that excerpt, your
GPU, driver version and Iris version in any bug report.

## 4. PBR resource pack (optional, recommended)

1. Copy `AuroraRealism_PBR_1.21.11.zip` into `%APPDATA%\.minecraft\resourcepacks\`.
2. In game: *Options → Resource Packs…* → move **Aurora Realism PBR** to the *Selected* column, above
   *Default*.
3. The shaderpack reads its normal maps (`_n`) and specular maps (`_s`) automatically.
   - To disable them, use *Materials → Normal Mapping / Specular Mapping*.
   - *Materials → Parallax Occlusion Mapping* uses the height channel.

The resource pack also works without shaders, as a plain 64×64 texture pack, and with other LabPBR 1.3
shaderpacks.

## 5. GPU settings for laptops (MX350 / hybrid graphics)

On laptops with Intel/AMD integrated graphics plus an NVIDIA GPU, Windows may run Java on the integrated GPU.
- Windows Settings → System → Display → Graphics → add `javaw.exe` (from the launcher's runtime folder) → set
  **High performance**.
- Or, in the NVIDIA Control Panel → Manage 3D settings → Program settings, choose `javaw.exe` → *High-performance
  NVIDIA processor*.

Iris's *Shader Pack Settings* screen lets you change any option without reloading the game.
