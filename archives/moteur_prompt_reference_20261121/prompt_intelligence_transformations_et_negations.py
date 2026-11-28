# Archivé le 21/11/2026 depuis agi_core/prompt_intelligence.py (lignes 194-267, état de travail au-dessus du commit d8b4d79) :
# apparence écrite de mémoire pour des transformations nommées (CANONICAL_TRANSFORMATION_LORE) et la version d'origine
# des affirmations des règles d'exclusion (NEGATIVE_CLAUSE_RULES), qui inventaient une anatomie.
# Retirés du moteur (contre-preuve du 21/11/2026, tests_agi/test_prompt_reference_contre.py) : « un moine zen en mode
# ermite » recevait « Toad Sage Mode with horizontal toad pupils » ; « Goku en super saiyan blue » recevait à la fois
# des cheveux cyan-bleu et jaune doré (deux motifs déclenchés) ; « un robot en bois sans chapeau » recevait
# « bareheaded with full hair ». Une apparence par nom est une règle par sujet (AGENTS.md, règle 10) ; l'apparence
# d'une transformation nommée vient des mots de l'utilisateur (gardés tels quels) ou d'une référence trouvée.
# Code mort, jamais importé.
import re

CANONICAL_TRANSFORMATION_LORE: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\b(super\s*saiyan\s*blue|ssj\s*blue|ssb|super\s*saiyan\s*divin\s*bleu)\b", re.IGNORECASE),
        "transformed into Super Saiyan Blue (SSB) with upright spiky radiant cyan-blue hair, glowing turquoise-blue eyes, and a shimmering divine azure ki aura",
    ),
    (
        re.compile(r"\b(ultra\s*instinct|instinct\s*ultra|migatte)\b", re.IGNORECASE),
        "in Mastered Ultra Instinct form with shimmering silver-white hair, piercing silver eyes, and a crystalline cosmic silver-blue heat-haze aura",
    ),
    (
        re.compile(r"\b(super\s*saiyan|ssj[123]?)\b", re.IGNORECASE),
        "transformed into Super Saiyan with upright spiky golden-yellow hair, emerald-teal eyes, and a blazing golden ki aura",
    ),
    (
        re.compile(r"\b(gear\s*5|gear\s*fifth|nika)\b", re.IGNORECASE),
        "in Awakened Gear 5 (Sun God Nika) form with glowing white cloud-like hair, floating white steam hagoromo sash around the shoulders, crimson-pink eyes, joyful laughing expression, and all-white outfit",
    ),
    (
        re.compile(r"\b(mode\s*ermite|sage\s*mode)\b", re.IGNORECASE),
        "in Toad Sage Mode with golden yellow eyes, horizontal toad pupils, and orange-red pigmentation around the eyes",
    ),
    (
        re.compile(r"\b(bankai)\b", re.IGNORECASE),
        "unleashing Bankai with compressed spiritual pressure aura and transformed Bankai blade",
    ),
]

# Version d'origine (affirmations inventant une anatomie : « with full hair », « defined upper body musculature »,
# « wingless back anatomy »).
# Règles d'exclusions négatives : retire le mot interdit du prompt positif (pour empêcher FLUX/TRELLIS
# d'halluciner l'objet par simple présence du token) et le convertit en état affirmatif + negative_prompt
NEGATIVE_CLAUSE_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:son\s+|sa\s+|ses\s+|le\s+|la\s+|les\s+|un\s+|une\s+)?(?:chapeau(?:\s+de\s+paille)?|casque|capuche|couvre[- ]?chef|couronne|hat|helmet|hood|headgear)\b", re.IGNORECASE),
        "bareheaded with full hair and head clearly visible",
        "hat, straw hat, helmet, hood, headgear, cap, crown",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:son\s+|sa\s+|ses\s+|le\s+|la\s+)?(?:haut(?:\s+de\s+kimono)?|t[- ]?shirt|chemise|veste|tunique|armure\s+du\s+haut|shirt|top|upper\s+gi)\b", re.IGNORECASE),
        "bare-chested with defined upper body musculature",
        "shirt, jacket, tunic, kimono top, upper garment",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:ses\s+|les\s+|de\s+)?(?:lunettes?|bandeau|masque|glasses|eyewear|blindfold|mask)\b", re.IGNORECASE),
        "unobstructed face and uncovered eyes",
        "glasses, spectacles, sunglasses, blindfold, face mask, goggles",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:sa\s+|la\s+|de\s+)?(?:barbe|moustache|poils?\s+au\s+menton|beard|mustache|facial\s+hair)\b", re.IGNORECASE),
        "clean-shaven smooth jawline",
        "beard, mustache, stubble, facial hair, goatee",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:son\s+|le\s+|de\s+)?(?:bouclier|shield)\b", re.IGNORECASE),
        "free off-hand with no shield",
        "shield, buckler, targe",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:son\s+|sa\s+|ses\s+|d[' ]?|les?\s+)?(?:arme[s]?|epee|katana|fusil|pistolet|weapon[s]?|sword|gun)\b", re.IGNORECASE),
        "unarmed with empty hands",
        "weapon, sword, katana, blade, gun, rifle, spear, staff",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:sa\s+|la\s+|de\s+)?(?:cape|manteau|écharpe|echarpe|cape|cloak|scarf)\b", re.IGNORECASE),
        "clean back and neck silhouette with no cape or scarf",
        "cape, cloak, mantle, scarf, muffler",
    ),
    (
        re.compile(r"\b(?:sans|pas\s+de|aucun[e]?|without|no)\s+(?:ses\s+|les\s+|d[' ]?)?(?:ailes?|wings?)\b", re.IGNORECASE),
        "wingless back anatomy",
        "wings, feathered wings, bat wings",
    ),
]
