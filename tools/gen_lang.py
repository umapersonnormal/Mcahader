#!/usr/bin/env python3
"""Writes shaderpack/shaders/lang/en_US.lang (option names, value labels, tooltips, screens, profiles)."""
from pathlib import Path

OPTIONS = {
 # name: (display, comment, {value: label})
 "shadowMapResolution": ("Shadow Resolution", "Shadow map size in texels. Higher = sharper shadows, more VRAM (4096 uses 64 MB).", {}),
 "shadowDistance": ("Shadow Distance", "How far (blocks) shadows and god rays are computed. Lower is faster.", {}),
 "sunPathRotation": ("Sun Path Angle", "Tilts the sun's path so light hits walls at natural angles.", {}),
 "SHADOW_FILTER": ("Shadow Filter", "Hard: one sample. Soft: PCF. PCSS: penumbra grows with distance to the occluder.", {"0": "Hard", "1": "Soft (PCF)", "2": "PCSS"}),
 "SHADOW_SAMPLES": ("Shadow Samples", "Filter taps per pixel. Noise is smoothed by TAA.", {}),
 "SHADOW_SOFTNESS": ("Shadow Softness", "Penumbra size multiplier.", {}),
 "SHADOW_BIAS": ("Shadow Bias", "Raise if you see shadow acne (stripes), lower if shadows detach from objects.", {}),
 "SHADOW_DISTORTION": ("Shadow Distortion", "Concentrates shadow detail near the player. Higher = sharper close, blurrier far.", {}),
 "CONTACT_SHADOWS": ("Contact Shadows", "Short screen-space rays add fine shadows where objects touch.", {}),
 "COLORED_SHADOWS": ("Coloured Shadows", "Stained glass tints sunlight; water absorbs it and creates caustics.", {}),
 "VOLUMETRIC_LIGHT": ("God Rays", "Raymarched, shadow-mapped volumetric sunlight and moonlight.", {}),
 "VL_STEPS": ("Volumetric Quality", "Raymarch steps per pixel.", {}),
 "VL_RESOLUTION": ("Volumetric Resolution", "Resolution of the volumetric light pass.", {"1": "Full", "2": "Half", "4": "Quarter"}),
 "VL_DENSITY": ("Air Density", "Strength of the light shafts.", {}),
 "VL_MIE_G": ("Forward Scattering", "Henyey-Greenstein anisotropy: higher concentrates the glow around the sun.", {}),
 "VL_MORNING_FOG": ("Sunrise Haze", "Extra haze and golden rays around sunrise and sunset.", {}),
 "VL_UNDERWATER": ("Underwater Light Shafts", "Volumetric shafts when the camera is underwater.", {}),
 "WATER_QUALITY": ("Wave Detail", "Number of Gerstner waves summed for the water surface.", {"0": "Low (4)", "1": "Medium (6)", "2": "High (9)", "3": "Ultra (12)"}),
 "WATER_WAVE_HEIGHT": ("Wave Height", "", {}),
 "WATER_WAVE_SPEED": ("Wave Speed", "", {}),
 "WIND_DIRECTION": ("Wind Direction", "Main direction (degrees) the waves travel toward.", {}),
 "WATER_DISPLACEMENT": ("Wave Displacement", "Moves water surface vertices (large waves only).", {}),
 "WATER_DETAIL": ("Ripple Detail", "Fine scrolling ripples on top of the waves.", {}),
 "WATER_REFLECTIONS": ("Water Reflections", "Sky only, or screen-space reflections with a sky fallback.", {"0": "Sky Only", "1": "Screen Space"}),
 "SSR_STEPS": ("Reflection Quality", "Ray-march steps for screen-space reflections.", {}),
 "WATER_REFRACTION": ("Refraction", "Snell's-law distortion of the scene below water and glass.", {}),
 "REFRACTION_STRENGTH": ("Refraction Strength", "", {}),
 "WATER_ABSORPTION_R": ("Absorption Red", "Beer-Lambert absorption per block for red light.", {}),
 "WATER_ABSORPTION_G": ("Absorption Green", "Beer-Lambert absorption per block for green light.", {}),
 "WATER_ABSORPTION_B": ("Absorption Blue", "Beer-Lambert absorption per block for blue light.", {}),
 "WATER_TURBIDITY": ("Turbidity", "Light scattered by particles in the water (murkiness).", {}),
 "WATER_VANILLA_TINT": ("Biome Water Colour", "How much the biome water colour changes the absorption.", {}),
 "WATER_CAUSTICS": ("Caustics", "Light patterns focused by the waves onto underwater surfaces.", {}),
 "CAUSTICS_STRENGTH": ("Caustics Strength", "", {}),
 "UNDERWATER_FOG": ("Underwater Fog", "Density multiplier of the water volume when submerged.", {}),
 "AMBIENT_OCCLUSION": ("Ambient Occlusion", "Screen-space ambient occlusion (not global illumination).", {"0": "Vanilla Only", "1": "SSAO"}),
 "AO_SAMPLES": ("AO Samples", "", {}),
 "AO_RADIUS": ("AO Radius", "", {}),
 "AO_STRENGTH": ("AO Strength", "", {}),
 "VANILLA_AO": ("Vanilla AO", "Strength of Minecraft's built-in block corner occlusion.", {}),
 "SSIL": ("Indirect Light (Experimental)", "One-bounce screen-space indirect light from the previous frame. Costs extra.", {}),
 "SUN_INTENSITY": ("Sun Brightness", "", {}),
 "MOON_INTENSITY": ("Moon Brightness", "", {}),
 "SKY_LIGHT": ("Sky Light", "Ambient light from the sky.", {}),
 "BLOCK_LIGHT": ("Torch Light", "Brightness of block light sources.", {}),
 "BLOCK_LIGHT_TEMP": ("Torch Colour (K)", "Colour temperature of block light.", {}),
 "MIN_LIGHT": ("Cave Minimum Light", "Ambient light floor in total darkness.", {}),
 "SUBSURFACE_SCATTERING": ("Subsurface Scattering", "Sunlight shines through leaves and plants.", {}),
 "NORMAL_MAPPING": ("Normal Maps", "Uses _n textures from a LabPBR resource pack.", {}),
 "SPECULAR_MAPPING": ("Specular Maps", "Uses _s textures from a LabPBR resource pack.", {}),
 "NORMAL_STRENGTH": ("Normal Strength", "", {}),
 "SSR_OPAQUE": ("Material Reflections", "Screen-space reflections on smooth/metallic blocks and puddles.", {}),
 "POM": ("Parallax Occlusion", "Depth from the LabPBR height map. Expensive.", {}),
 "POM_SAMPLES": ("Parallax Samples", "", {}),
 "POM_DEPTH": ("Parallax Depth", "", {}),
 "POM_DISTANCE": ("Parallax Distance", "", {}),
 "EMISSION_STRENGTH": ("Emission Strength", "", {}),
 "DEFAULT_EMISSION": ("Default Emission", "Light sources glow even without a PBR resource pack.", {}),
 "RAIN_PUDDLES": ("Rain Puddles", "Wet, darker and reflective surfaces while it rains.", {}),
 "WAVING_PLANTS": ("Waving Plants", "", {}),
 "WAVING_LEAVES": ("Waving Leaves", "", {}),
 "WIND_STRENGTH": ("Wind Strength", "", {}),
 "ATMOSPHERE_STEPS": ("Atmosphere Quality", "Integration steps for Rayleigh/Mie scattering (sky-view LUT).", {}),
 "CLOUDS": ("Clouds", "", {"0": "Off", "1": "Fast 2D", "2": "Volumetric"}),
 "CLOUD_STEPS": ("Cloud Quality", "Raymarch steps through the cloud layer.", {}),
 "CLOUD_LIGHT_STEPS": ("Cloud Lighting Quality", "Steps toward the sun for cloud self-shadowing.", {}),
 "CLOUD_COVERAGE": ("Cloud Coverage", "", {}),
 "CLOUD_ALTITUDE": ("Cloud Altitude", "", {}),
 "CLOUD_THICKNESS": ("Cloud Thickness", "", {}),
 "CLOUD_SPEED": ("Cloud Speed", "", {}),
 "STARS": ("Stars", "", {}),
 "STAR_BRIGHTNESS": ("Star Brightness", "", {}),
 "FOG_DENSITY": ("Atmospheric Fog", "Aerial perspective density.", {}),
 "BORDER_FOG": ("Border Fog", "Hides the edge of the render distance.", {}),
 "RAIN_FOG": ("Rain Fog", "", {}),
 "TAA": ("Temporal Anti-Aliasing", "Smooths edges and the noise of shadows, AO, god rays and reflections.", {}),
 "TAA_SHARPEN": ("Sharpening", "Counteracts TAA blur.", {}),
 "BLOOM": ("Bloom", "", {}),
 "BLOOM_STRENGTH": ("Bloom Strength", "", {}),
 "TONEMAP": ("Tonemapper", "", {"0": "AgX", "1": "ACES", "2": "Lottes", "3": "Reinhard-Jodie"}),
 "EXPOSURE": ("Exposure (EV)", "", {}),
 "AUTO_EXPOSURE": ("Eye Adaptation", "Exposure follows scene brightness (caves vs daylight).", {}),
 "AUTO_EXPOSURE_SPEED": ("Adaptation Speed", "", {}),
 "SATURATION": ("Saturation", "", {}),
 "CONTRAST": ("Contrast", "", {}),
 "WHITE_BALANCE": ("White Balance (K)", "", {}),
 "VIGNETTE": ("Vignette", "", {}),
 "CHROMATIC_ABERRATION": ("Chromatic Aberration", "", {}),
 "CA_STRENGTH": ("Aberration Strength", "", {}),
 "DEPTH_OF_FIELD": ("Depth of Field", "Auto-focus on the block at the crosshair.", {}),
 "DOF_STRENGTH": ("Blur Strength", "", {}),
 "MOTION_BLUR": ("Motion Blur", "Camera motion blur.", {}),
 "MOTION_BLUR_STRENGTH": ("Motion Blur Strength", "", {}),
 "FILM_GRAIN": ("Film Grain", "", {}),
 "DEBUG_VIEW": ("Debug View", "Shows intermediate buffers.", {"0": "Off", "1": "Albedo", "2": "Normals", "3": "Lightmap", "4": "Ambient Occlusion", "5": "Shadows", "6": "Specular", "7": "Volumetric Light"}),
}
SCREENS = {
 "SHADOWS": ("Shadows", "Shadow map resolution, distance and filtering."),
 "VOLUMETRICS": ("God Rays & Volumetrics", "Volumetric light settings."),
 "WATER": ("Water", "Waves, reflections, refraction and underwater."),
 "WATER_COLOR": ("Water Colour", "Absorption and scattering of the water volume."),
 "LIGHTING": ("Lighting & Ambient Occlusion", "Light intensities, AO and indirect light."),
 "MATERIALS": ("Materials & PBR", "LabPBR texture usage and surface effects."),
 "SKY": ("Sky, Clouds & Fog", "Atmosphere, clouds, stars and fog."),
 "POST": ("Post-Processing", "Anti-aliasing, bloom, tonemapping and grading."),
 "CINEMATIC": ("Cinematic Effects", "Depth of field, motion blur, chromatic aberration."),
 "DEBUG": ("Debug", "Developer views."),
}
PROFILES = {
 "LOW": "Low — fastest, for integrated / entry GPUs",
 "MEDIUM": "Medium — balanced (default, tuned for GeForce MX350)",
 "HIGH": "High — sharper shadows, better water and clouds",
 "ULTRA": "Ultra — maximum quality",
}

lines = ["# Aurora Realism — English (generated by tools/gen_lang.py)", ""]
for k, (name, sub) in SCREENS.items():
    lines += [f"screen.{k}={name}", f"screen.{k}.comment={sub}"]
lines.append("")
for k, v in PROFILES.items():
    lines.append(f"profile.{k}={v}")
lines.append("profile.comment=Performance profile. Changing it sets many options at once.")
lines.append("")
for k, (name, comment, values) in OPTIONS.items():
    lines.append(f"option.{k}={name}")
    if comment:
        lines.append(f"option.{k}.comment={comment}")
    for v, label in values.items():
        lines.append(f"value.{k}.{v}={label}")
out = Path(__file__).resolve().parent.parent / "shaderpack/shaders/lang/en_US.lang"
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("wrote", out, len(OPTIONS), "options")
