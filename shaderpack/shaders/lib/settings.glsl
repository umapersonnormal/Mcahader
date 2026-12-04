/*
 * Aurora Realism — user options.
 *
 * Iris parses the `#define NAME value // [a b c]` and `const ... // [a b c]` lines of this file to build
 * the in-game shader settings menu (see shaders.properties for screens and profiles).
 * Every option below is consumed by at least one program; do not add decorative options.
 */
#ifndef AURORA_SETTINGS
#define AURORA_SETTINGS

/* ---------------------------------------------------------------- Shadows ------------------------- */
const int   shadowMapResolution = 1536;  // [1024 1536 2048 3072 4096]
const float shadowDistance      = 96.0;  // [48.0 64.0 80.0 96.0 112.0 128.0 160.0 192.0 256.0]
const float shadowDistanceRenderMul = 1.0;
const float shadowIntervalSize  = 2.0;
const float sunPathRotation     = -25.0; // [-45.0 -40.0 -35.0 -30.0 -25.0 -20.0 -15.0 -10.0 -5.0 0.0 5.0 10.0 15.0 20.0 25.0 30.0 35.0 40.0 45.0]
const bool  shadowHardwareFiltering = false;
const int   noiseTextureResolution = 256;

#define SHADOW_FILTER 1           // [0 1 2] 0 = hard, 1 = soft PCF, 2 = PCSS (variable penumbra)
#define SHADOW_SAMPLES 8          // [4 8 12 16 24 32]
#define SHADOW_SOFTNESS 1.0       // [0.25 0.5 0.75 1.0 1.25 1.5 2.0 3.0]
#define SHADOW_BIAS 1.0           // [0.25 0.5 0.75 1.0 1.25 1.5 2.0 3.0]
#define CONTACT_SHADOWS           // Short screen-space ray toward the sun for fine contact detail
#define COLORED_SHADOWS           // Stained glass / water tint sunlight in the shadow map
#define SHADOW_DISTORTION 0.88    // [0.70 0.75 0.80 0.85 0.88 0.90 0.92 0.95]

/* ---------------------------------------------------------------- Volumetric light ---------------- */
#define VOLUMETRIC_LIGHT          // Shadow-mapped god rays (raymarched)
#define VL_STEPS 10               // [4 6 8 10 12 16 20 24 32]
#define VL_RESOLUTION 2           // [1 2 4] 1 = full, 2 = half, 4 = quarter resolution
#define VL_DENSITY 1.0            // [0.25 0.5 0.75 1.0 1.25 1.5 2.0 2.5 3.0 4.0]
#define VL_MIE_G 0.76             // [0.5 0.6 0.7 0.76 0.8 0.85 0.9]
#define VL_UNDERWATER             // Light shafts below the water surface
#define VL_MORNING_FOG 1.0        // [0.0 0.5 1.0 1.5 2.0 3.0] Extra haze around sunrise and sunset

/* ---------------------------------------------------------------- Water --------------------------- */
#define WATER_QUALITY 1           // [0 1 2 3] number of Gerstner waves: 4 / 6 / 9 / 12
#define WATER_WAVE_HEIGHT 1.0     // [0.0 0.25 0.5 0.75 1.0 1.25 1.5 2.0 3.0]
#define WATER_WAVE_SPEED 1.0      // [0.25 0.5 0.75 1.0 1.25 1.5 2.0]
#define WIND_DIRECTION 35         // [0 15 35 45 60 90 120 150 180 210 240 270 300 330]
#define WATER_DISPLACEMENT        // Small vertex displacement of water surfaces
#define WATER_DETAIL              // Fine noise ripples on top of the waves
#define WATER_REFLECTIONS 1       // [0 1] 0 = sky only, 1 = screen-space reflections with sky fallback
#define SSR_STEPS 12              // [8 12 16 24 32 48]
#define SSR_OPAQUE                // Reflections on smooth or metallic opaque materials
#define WATER_REFRACTION          // Snell refraction of the underwater scene
#define REFRACTION_STRENGTH 1.0   // [0.25 0.5 0.75 1.0 1.25 1.5 2.0]
#define WATER_ABSORPTION_R 0.36   // [0.10 0.20 0.28 0.36 0.45 0.55 0.70]
#define WATER_ABSORPTION_G 0.07   // [0.02 0.04 0.07 0.10 0.14 0.20]
#define WATER_ABSORPTION_B 0.045  // [0.01 0.02 0.03 0.045 0.06 0.08 0.12]
#define WATER_TURBIDITY 1.0       // [0.0 0.25 0.5 1.0 1.5 2.0 3.0] in-scattering (murkiness)
#define WATER_VANILLA_TINT 0.35   // [0.0 0.15 0.25 0.35 0.5 0.75 1.0] how much the biome water colour tints absorption
#define WATER_CAUSTICS            // Wave-derived caustics under water
#define CAUSTICS_STRENGTH 1.0     // [0.25 0.5 0.75 1.0 1.5 2.0 3.0]
#define UNDERWATER_FOG 1.0        // [0.25 0.5 0.75 1.0 1.5 2.0 3.0]

/* ---------------------------------------------------------------- Lighting / GI ------------------- */
#define AMBIENT_OCCLUSION 1       // [0 1] 0 = vanilla AO only, 1 = SSAO
#define AO_SAMPLES 6              // [4 6 8 12 16]
#define AO_RADIUS 1.0             // [0.5 0.75 1.0 1.5 2.0]
#define AO_STRENGTH 1.0           // [0.25 0.5 0.75 1.0 1.25 1.5 2.0]
#define VANILLA_AO 0.7            // [0.0 0.25 0.5 0.7 0.85 1.0]
//#define SSIL                    // Experimental one-bounce screen-space indirect light (uses TAA history)
#define SUN_INTENSITY 1.0         // [0.5 0.75 1.0 1.25 1.5 2.0]
#define MOON_INTENSITY 1.0        // [0.25 0.5 0.75 1.0 1.5 2.0 3.0]
#define SKY_LIGHT 1.0             // [0.5 0.75 1.0 1.25 1.5 2.0]
#define BLOCK_LIGHT 1.0           // [0.5 0.75 1.0 1.25 1.5 2.0 3.0]
#define BLOCK_LIGHT_TEMP 3000     // [2000 2500 3000 3500 4000 5000 6500]
#define MIN_LIGHT 0.6             // [0.0 0.2 0.4 0.6 0.8 1.0 1.5 2.0] cave ambient floor
#define SUBSURFACE_SCATTERING     // Light transmission through leaves and plants

/* ---------------------------------------------------------------- Materials / PBR ----------------- */
#define NORMAL_MAPPING            // Use _n textures from LabPBR resource packs
#define SPECULAR_MAPPING          // Use _s textures from LabPBR resource packs
#define NORMAL_STRENGTH 1.0       // [0.0 0.25 0.5 0.75 1.0 1.25 1.5 2.0]
//#define POM                     // Parallax occlusion mapping from the _n height channel
#define POM_SAMPLES 16            // [8 16 24 32 48 64]
#define POM_DEPTH 0.20            // [0.05 0.10 0.15 0.20 0.25 0.35 0.50]
#define POM_DISTANCE 24.0         // [8.0 16.0 24.0 32.0 48.0 64.0]
#define EMISSION_STRENGTH 1.0     // [0.0 0.5 1.0 1.5 2.0 3.0 4.0]
#define DEFAULT_EMISSION          // Light-emitting blocks glow even without a PBR pack
#define RAIN_PUDDLES              // Wet, reflective surfaces while raining
#define WAVING_PLANTS             // Wind animation for grass, flowers and crops
#define WAVING_LEAVES             // Wind animation for leaves and vines
#define WIND_STRENGTH 1.0         // [0.0 0.25 0.5 0.75 1.0 1.5 2.0]

/* ---------------------------------------------------------------- Atmosphere / sky ---------------- */
#define ATMOSPHERE_STEPS 8       // [6 8 12 16 24]
#define CLOUDS 2                  // [0 1 2] 0 = off, 1 = fast 2D, 2 = volumetric
#define CLOUD_STEPS 8            // [6 8 12 16 24 32]
#define CLOUD_LIGHT_STEPS 2       // [1 2 3 4 6]
#define CLOUD_COVERAGE 0.45       // [0.20 0.30 0.40 0.45 0.50 0.55 0.60 0.70 0.80]
#define CLOUD_ALTITUDE 260        // [200 230 260 300 350 400]
#define CLOUD_THICKNESS 140       // [60 90 120 140 180 220 280]
#define CLOUD_SPEED 1.0           // [0.0 0.5 1.0 2.0 4.0]
#define STARS                     // Procedural star field at night
#define STAR_BRIGHTNESS 1.0       // [0.25 0.5 1.0 1.5 2.0 3.0]
#define FOG_DENSITY 1.0           // [0.0 0.25 0.5 0.75 1.0 1.5 2.0 3.0] atmospheric perspective
#define BORDER_FOG                // Fade terrain into the sky at the render distance
#define RAIN_FOG 1.0              // [0.0 0.5 1.0 1.5 2.0]

/* ---------------------------------------------------------------- Post-processing ----------------- */
#define TAA                       // Temporal anti-aliasing / accumulation of noisy effects
#define TAA_SHARPEN 0.35          // [0.0 0.15 0.25 0.35 0.5 0.75 1.0]
#define BLOOM
#define BLOOM_STRENGTH 0.10       // [0.02 0.04 0.06 0.08 0.10 0.15 0.20 0.30 0.50]
#define TONEMAP 0                 // [0 1 2 3] 0 = AgX, 1 = ACES (fitted), 2 = Lottes, 3 = Reinhard-Jodie
#define EXPOSURE 0.0              // [-2.0 -1.5 -1.0 -0.5 -0.25 0.0 0.25 0.5 1.0 1.5 2.0] EV offset
#define AUTO_EXPOSURE             // Eye adaptation from scene luminance
#define AUTO_EXPOSURE_SPEED 1.0   // [0.25 0.5 1.0 2.0 4.0]
#define SATURATION 1.0            // [0.6 0.7 0.8 0.9 1.0 1.05 1.1 1.2 1.3]
#define CONTRAST 1.0              // [0.8 0.9 0.95 1.0 1.05 1.1 1.2]
#define WHITE_BALANCE 6500        // [4500 5000 5500 6000 6500 7000 7500 8000]
#define VIGNETTE 0.25             // [0.0 0.1 0.2 0.25 0.3 0.4 0.5 0.75]
//#define CHROMATIC_ABERRATION
#define CA_STRENGTH 0.5           // [0.25 0.5 0.75 1.0 1.5 2.0]
//#define DEPTH_OF_FIELD
#define DOF_STRENGTH 1.0          // [0.25 0.5 0.75 1.0 1.5 2.0 3.0]
//#define MOTION_BLUR
#define MOTION_BLUR_STRENGTH 0.5  // [0.1 0.25 0.5 0.75 1.0]
#define FILM_GRAIN 0.0            // [0.0 0.01 0.02 0.04 0.06]

/* ---------------------------------------------------------------- Debug --------------------------- */
#define DEBUG_VIEW 0              // [0 1 2 3 4 5 6 7] 0 off,1 albedo,2 normals,3 lightmap,4 AO,5 shadows,6 specular,7 volumetrics

#endif
