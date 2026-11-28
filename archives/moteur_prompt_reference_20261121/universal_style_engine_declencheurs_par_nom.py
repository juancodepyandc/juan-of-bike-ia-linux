# Archivé le 21/11/2026 depuis application/python-services/universal_style_engine.py (STYLE_PROFILES[...]["triggers"] et synthesize_dynamic_style_profile, état du commit 6a7d93d) :
# déclencheurs de style par nom de personnage ou de série (le style se déduisait du SUJET), et l'ancienne capture de
# l'expression de style, qui gardait le geste qui suit (« style anime, qui salue puis se met en garde »).
# Retirés du moteur : règle de l'utilisateur du 15/11/2026 (« réaliste haut de gamme OU animation haut de gamme selon
# la demande, jamais selon le sujet ») et contre-preuves du 21/11/2026 (tests_agi/test_prompt_reference_contre.py :
# test_le_style_ne_se_deduit_pas_d_un_nom_de_personnage, test_le_classeur_de_style_ne_prend_pas_le_mouvement_pour_du_style).
# Ce fichier n'est importé par aucun module : il garde le code d'origine pour mémoire.
import re

DECLENCHEURS_PAR_NOM = {
    "cartoon_2d_flat": (
        r"\b(zig\s*et\s*sharko|zig\s+and\s+sharko|xilam|oggy|dalton|lucky\s+luke|"
        r"tex\s+avery|looney\s+tunes|cartoon\s+2d|dessin\s+anim[eé]\s+2d|flat\s+2d|"
        r"franco[- ]belge|bob\s+l'eponge|spongebob|simpsons|tom\s+et\s+jerry)\b"
    ),
    "anime_cel": (
        r"\b(inazuma\s+eleven|mark\s+evans|endou\s+mamoru|jibanyan|yo[- ]?kai\s+watch|"
        r"anime|manga\s+color|cel[- ]shad|ghibli|naruto|dragon\s+ball|one\s+piece|pokemon)\b"
    ),
    "comic_manga_ink": (
        r"\b(bande\s+dessin[eé]e|ligne\s+claire|tintin|ast[eé]rix|comics|marvel\s+comic|"
        r"encrage\s+bd|halftone|trame\s+manga)\b"
    ),
}


def ancienne_expression_de_style(text):
    """Capture d'origine : « style X » jusqu'à 45 caractères, virgules comprises."""
    return re.search(
        r"\b(?:style|fa[cç]on|esth[eé]tique|rendu|mat[iè]re|texture|sculpture\s+en|forg[eé]\s+en|taill[eé]\s+dans|coul[eé]\s+en)\s+([a-zA-ZÀ-ÿ0-9\s,'-]{3,45})",
        text,
        flags=re.IGNORECASE,
    )
