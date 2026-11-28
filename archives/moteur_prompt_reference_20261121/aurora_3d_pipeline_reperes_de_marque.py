# Archivé le 21/11/2026 depuis application/python-services/aurora_3d_pipeline.py (lignes 92-133 au commit 640607d) :
# table de repères visuels par nom de marque et de produit, ajoutée au prompt de référence par motif. Une table par
# nom est une règle par sujet (AGENTS.md, règle 10) ; le prompt de référence est désormais composé par
# faithful_scene_prompt.composer_prompt_reference à partir du contrat de lecture. Code mort, jamais importé.
import re

# iter24.fix: Brand visual fidelity table. When the prompt names a
# product whose identity is anchored on specific visual cues (PCB color,
# branded heatsinks, OLED placement, AURA RGB zones), we APPEND those
# cues to the FLUX prompt so the diffusion model has a stronger signal
# to lock onto. The user's verbatim prompt stays at the front; the cue
# block is appended after a comma so it reads naturally.
#
# Trigger: regex on the user prompt (case-insensitive). One match wins.
# Multiple brand-keys are OK — they just all append.
BRAND_VISUAL_CUES = (
    # ASUS ROG X870E Hero — white PCB Hero series with LiveDash OLED
    (
        re.compile(r"\b(x870e\s*hero|rog\s+x870e|asus\s+x870e\s*hero)\b", re.I),
        ", ASUS ROG Strix X870E Hero motherboard, white PCB with silver heatsinks, "
        "OLED LiveDash 2-inch screen on left IO heatsink showing CPU temp, RGB AURA "
        "Sync zones, AM5 socket with ILM, 4 DDR5 DIMM slots, 5 M.2 NVMe heatsinks, "
        "24-pin ATX connector, 12VHPWR PCIe connector, massive VRM heatsink with "
        "chrome accents, USB4 type-C IO shield, WiFi 7 antennas, gaming aesthetic, "
        "professional product photography, isolated white background, top-down "
        "orthographic view, ultra-detailed components, 8K resolution, sharp focus",
    ),
    # ASUS ROG generic motherboard
    (
        re.compile(r"\b(asus\s+rog|rog\s+strix|rog\s+crosshair|rog\s+maximus)\b", re.I),
        ", ASUS ROG motherboard, ROG aesthetic, RGB AURA Sync, branded heatsinks, "
        "AM5 or LGA1700 socket, multiple M.2 slots, professional product photography, "
        "isolated white background, top-down orthographic view, ultra-detailed",
    ),
    # Generic motherboard fallback — without specific brand
    (
        re.compile(r"\b(motherboard|carte\s+m[èe]re|mainboard)\b", re.I),
        ", PCB motherboard, recognisable layout with CPU socket, DIMM slots, "
        "M.2 slots, IO ports, VRM heatsinks, professional product photography, "
        "isolated white background, top-down orthographic view, ultra-detailed",
    ),
    # Lian Li Strimer V2 — the canonical RGB cable
    (
        re.compile(r"\b(strimer\s*plus|lian\s*li\s*strimer|strimer\s*v2)\b", re.I),
        ", Lian Li Strimer Plus V2 RGB PSU cable, addressable LEDs along sleeve, "
        "professional product photography, isolated black background, photorealistic",
    ),
)
