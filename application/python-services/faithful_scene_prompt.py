#!/usr/bin/env python
"""Aurora 3D faithful-scene prompt composer.

Problem this solves
--------------------
The CLI / tunnel / extension 3D path (aurora_3d_pipeline.py -> enhance_flux_prompt
-> flux_reference_synth.synth_multiview) historically fed FLUX the *raw* user
prompt plus a couple of hardcoded brand cues. For a genuinely COMPOUND request —
a named celebrity + a decor + a mechanical apparatus + fluids + luminous effects
+ motion — nothing guaranteed the secondary elements survived into the reference
image. The diffusion model would happily collapse the scene to its dominant noun
(the person) and silently drop the alley, the steam, the neon, the turbine. The
result honored the request only "approximately" (the user's exact complaint).

Meanwhile the React UI path (ModelView.tsx -> buildFluxVisualDescription in
threeDIntent.ts) builds a much richer prompt. So UI and CLI/tunnel were NOT
aligned: same request, very different fidelity.

What this module does
----------------------
A single, deterministic, dependency-free scene decomposer. It scans the prompt
(bilingual FR/EN) and detects every requested FACET:

    identity (named real person / known character) | secondary subjects |
    decor / environment | mechanical apparatus | fluids | luminous-emissive |
    motion (body + mechanical) | materials

When the request is genuinely COMPOUND (>= 2 distinct facet families present), it
appends an explicit "MULTI-ELEMENT FIDELITY CONTRACT": one MUST-render line per
facet so the diffusion model cannot quietly simplify the scene. The user's
verbatim prompt always stays at the front; we never replace intent, we only make
the *implicit* requirement explicit.

For simple / single-facet prompts the composer is a no-op (returns the prompt
unchanged) so existing single-subject behavior is untouched — zero regression.

This is intentionally pure-stdlib so node-free unittest can exercise it and the
orchestrator can import it without any heavy dependency. It mirrors the facet
vocabulary used by buildCompoundSceneContract() in threeDIntent.ts so the UI and
CLI/tunnel paths stay aligned.

Schema: aurora.faithful_scene.v1
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys


# Each facet family: a friendly label + a compiled bilingual detector.
# Detection is keyword-level on purpose: we are not trying to fully parse the
# sentence, only to prove a requested element exists so we can force it into the
# contract. Order is cosmetic (it only affects contract line ordering).
_FACET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("decor", re.compile(
        r"\b(decor|d[ée]cor|sc[èe]ne|scene|environnement|environment|"
        r"background|arri[èe]re[\s-]?plan|paysage|landscape|cityscape|"
        r"village|villages|town|ville|city|cit[ée]|magnolia|springfield|"
        r"ruelle|all[ée]e|alley|rue|street|place\s+du\s+village|canal|canaux|"
        r"banni[èe]res?|banderoles?|enseignes?|"
        r"n[ée]o[\s-]?tokyo|cyberpunk\s+city|rooftop|toit|"
        r"for[êe]t|forest|d[ée]sert|desert|jungle|"
        r"int[ée]rieur|interior|pi[èe]ce\s+de\s+vie|dans\s+une\s+pi[èe]ce|room|chambre|atelier|workshop|"
        r"temple|ru[ie]nes?|ruins?|grotte|cave|cavern|"
        r"sous\s+la\s+pluie|in\s+the\s+rain|night\s+city|ville\s+nocturne)\b",
        re.IGNORECASE,
    )),
    ("mechanical", re.compile(
        r"\b(m[ée]canique|mechanical|m[ée]canisme|mechanism|machine|machinery|"
        r"moteur|engine|turbine|h[ée]lice|propeller|r[ée]acteur|reactor|thruster|"
        r"bras\s+m[ée]canique|bras\s+articul[ée]|mechanical\s+arm|robotic\s+arm|"
        r"engrenage|gear|pignon|piston|v[ée]rin|actuator|hydraulic|hydraulique|"
        r"pneumatic|pneumatique|rouage|cog|servo|articulation|joint\s+m[ée]canique|"
        r"exosquelette|exoskeleton|cybern[ée]tique|cybernetic|prosth[èe]se|prosthetic|"
        r"rotor|crankshaft|vilebrequin|courroie|belt\s+drive|transmission)\b",
        re.IGNORECASE,
    )),
    ("fluids", re.compile(
        r"\b(eau|water|liquide|liquid|fluide|fluid|"
        r"pluie|rain|rainfall|averse|drizzle|"
        r"vapeur|steam|fum[ée]e|smoke|brume|brouillard|fog|mist|haze|"
        r"lave|lava|magma|"
        r"flaques?|puddles?|ruissel|ruissell|drip|dripping|gouttes?|droplets?|"
        r"[ée]claboussures?|splash|spray|jet\s+d[\s']?eau|water\s+jet|"
        r"cascades?|waterfalls?|vagues?|waves?|fontaines?|fountains?|"
        r"sang|blood|huile|oil|encre|ink|miel|honey|"
        r"[ée]coulement|flow|coul[ae]nt|streaming\s+water)\b",
        re.IGNORECASE,
    )),
    ("luminous", re.compile(
        # Stem + bounded inflection so French plurals AND conjugations survive
        # the closing \b (néons, étincelles, bioluminescents, éclairent, brillent)
        # — a literal list + trailing \b otherwise silently dropped the whole
        # luminous facet, the exact "à peu près" bug this contract prevents.
        r"\b(n[ée]ons?|neons?|lumineux|lumineuse[s]?|luminous|lumi[èe]res?|light\s+source|"
        r"glow(?:s|ing|ed)?|lueurs?|halos?|aura\s+lumineuse|"
        r"bioluminescen[a-zà-ÿ]{0,4}|luminescen[a-zà-ÿ]{0,4}|fluorescent[a-zà-ÿ]{0,2}|phosphorescent[a-zà-ÿ]{0,2}|"
        r"leds?|dels?|[ée]tincel[a-zà-ÿ]{0,5}|sparkl?[a-z]{0,4}|sparks?|"
        r"[ée]clats?|[ée]clair[a-zà-ÿ]{0,5}|illumin[a-zà-ÿ]{0,6}|scintill[a-zà-ÿ]{0,5}|brill[a-zà-ÿ]{0,5}|"
        r"flash(?:es|ing)?|lasers?|hologram(?:s|me|mes)?|holographi[a-zà-ÿ]{0,4}|"
        r"[ée]missif[s]?|emissive|incandescen[a-zà-ÿ]{0,3}|braises?|embers?|"
        r"refl[èe]t[a-zà-ÿ]{0,5}|reflet[\s]+lumineux|light\s+reflection|"
        r"enseignes?\s+lumineuses?|illuminated\s+sign|backlit|r[ée]tro[\s-]?[ée]clair[a-zà-ÿ]{0,5})\b",
        re.IGNORECASE,
    )),
    ("motion", re.compile(
        # Stem + bounded inflection: "tournent", "oscille", "jaillissent",
        # "brandissent" must not be lost the way a literal "tourne|tourner" list
        # loses 3rd-person plural and other conjugations. Bounds keep stems from
        # over-matching unrelated words.
        r"\b(tourn[a-zà-ÿ]{0,5}|spin(?:s|ning|ned)?|rotat(?:e|es|ed|ing|ion|ional)?|whirl(?:s|ing|ed)?|"
        r"roul[a-zà-ÿ]{0,5}|roll(?:s|ing|ed)?|avanc[a-zà-ÿ]{0,5}|"
        r"en\s+mouvement|in\s+motion|mov(?:e|es|ed|ing|ement)?|"
        r"vol[ae][a-zà-ÿ]{0,4}|fly|flies|flying|hover(?:s|ing|ed)?|"
        r"march[ae][a-zà-ÿ]{0,4}|walk(?:s|ing|ed)?|cour(?:s|t|ent|ir|ait|aient|u|ant)|run(?:s|ning)?|"
        r"dans[ae][a-zà-ÿ]{0,3}|danc(?:e|es|ing|ed)?|saut[ae][a-zà-ÿ]{0,3}|jump(?:s|ing|ed)?|"
        r"l[èe]v[a-zà-ÿ]{0,4}|rais(?:e|es|ing|ed)?|brandi[a-zà-ÿ]{0,5}|"
        r"salu[a-zà-ÿ]{0,4}|wav(?:e|es|ing|ed)?|frapp[a-zà-ÿ]{0,4}|punch(?:es|ing|ed)?|kick(?:s|ing|ed)?|"
        r"jaill[a-zà-ÿ]{0,6}|gush(?:es|ing|ed)?|erupt(?:s|ing|ed)?|spew(?:s|ing|ed)?|"
        r"swing(?:s|ing)?|balanc[a-zà-ÿ]{0,5}|oscill[a-zà-ÿ]{0,5}|vibr[a-zà-ÿ]{0,5}|puls[a-zà-ÿ]{0,4}|"
        r"battement[s]?|battant[s]?|se\s+d[ée]plac[a-zà-ÿ]{0,4}|mouvement[s]?|movement[s]?|articul[a-zà-ÿ]{0,5})\b",
        re.IGNORECASE,
    )),
    ("materials", re.compile(
        r"\b(m[ée]tal|metal|chrome|acier|steel|fer|iron|cuivre|copper|"
        r"en\s+or\b|d['’]or\b|gold|argent|silver|aluminium|aluminum|titane|titanium|"
        r"cuir|leather|verre|glass|cristal|crystal|plastique|plastic|"
        r"bois|wood|pierre|stone|marbre|marble|b[ée]ton|concrete|"
        r"tissu|fabric|soie|silk|fourrure|fur|[ée]cailles?|scales?|"
        r"caoutchouc|rubber|c[ée]ramique|ceramic|carbone|carbon\s+fiber)\b",
        re.IGNORECASE,
    )),
]

# A "celebrity / known character" signal — a named real person or a fictional
# identity that the diffusion model must preserve exactly, not genericize. This
# mirrors hasKnownCharacterSignal() in threeDIntent.ts. We keep it deliberately
# conservative: a Proper Name (two capitalized tokens) OR a fiction context.
_PROPER_NAME_RE = re.compile(r"\b([A-ZÀ-Ý][\wÀ-ÿ'’._-]{2,}\s+[A-ZÀ-Ý][\wÀ-ÿ'’._-]{2,})\b")
# Mots qui disent qu'un sujet vient d'une OEUVRE ou d'une célébrité (genre, support, métier), jamais un nom d'oeuvre :
# la liste de franchises qui suivait (marvel, dc, pokemon, zelda, final fantasy, star wars) est archivée le 21/11/2026
# (archives/moteur_prompt_reference_20261121/faithful_scene_prompt_noms_connus.py) — une liste de noms décidait
# `basis = fiction_context` (contre-preuve du 21/11/2026) ; un nom d'oeuvre se lit par le modèle de langage.
_FICTION_CONTEXT_RE = re.compile(
    r"\b(comic|comics|bd|manga|anime|s[ée]rie|series|film|movie|game|jeu|"
    r"franchise|"
    r"acteur|actrice|actor|actress|c[ée]l[èe]bre|celebrity|chanteur|singer|"
    r"rappeur|rapper|footballeur|joueur|player|personnage\s+de)\b",
    re.IGNORECASE,
)
# Common lowercase tokens that look like a Proper Name when title-cased at the
# start of a sentence but are not identities (avoids false "identity" matches).
_NAME_STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "the", "a", "an",
    "render", "create", "generate", "make", "fais", "crée", "genere",
}


# La liste de noms de personnages écrite en dur qui servait de repli hors ligne est retirée du moteur le
# 21/11/2026 (archivée dans archives/moteur_prompt_reference_20261121/faithful_scene_prompt_noms_connus.py) : un
# nom propre vient de la lecture de la demande (`identite=`) ou du modèle de langage, jamais d'une liste.


def _generer_identite(modele: str, question: str, delai_s: float, role: str) -> str | None:
    """Réponse brute du modèle local (Ollama /api/generate) pour la lecture d'identité, ou None en cas de panne.

    Chantier du 21/11/2026 : ces appels étaient des `urlopen` nus dans un `except Exception: return None` — un
    manque de mémoire graphique se lisait « personne n'est nommé », sans reprise et sans un mot (contre-preuve du
    21/11/2026). L'appel passe par `memoire_gpu.avec_reprise` (la carte est rendue, le même modèle recommence une
    fois) ; une panne qui demeure est DITE sur la sortie de progression, mot pour mot, et rendue None : l'appelant
    ne la mémorise pas comme une réponse.
    """
    import urllib.request as _url

    import memoire_gpu

    def _dire(message: str) -> None:
        print("PROGRESS:memoire:%s" % message, flush=True)

    corps = json.dumps({"model": modele, "prompt": question, "stream": False,
                        "options": {"temperature": 0}, "keep_alive": 0}).encode()

    def _appel() -> str:
        requete = _url.Request("http://127.0.0.1:11434/api/generate", data=corps,
                               headers={"Content-Type": "application/json"})
        with _url.urlopen(requete, timeout=delai_s) as reponse:
            return str(json.loads(reponse.read().decode()).get("response", ""))

    try:
        return memoire_gpu.avec_reprise(_appel, dire=_dire)
    except Exception as exc:  # noqa: BLE001 — la panne est dite, jamais lue comme « aucun nom »
        print("PROGRESS:identite:%s indisponible après reprise (%s) — l'identité n'est pas lue par le modèle"
              % (role, memoire_gpu.texte_d_une_erreur(exc)[:240]), flush=True)
        return None


def _confirm_named_via_llm(word: str) -> dict | None:
    """Ask the local LLM whether `word` is a widely-recognized named character/
    celebrity. Returns {name: canonical, basis} or None. keep_alive:0 unloads the
    model so it never hogs the GPU needed by generation. Une panne du modèle est dite (`_generer_identite`)."""
    try:
        import os as _os
        import json as _json
        model = _os.environ.get("AURORA_MOTION_LLM", "orcarouter/Qwen3.8-27B-Uncensored")
        q = (f"Is '{word}' the name of a widely-known fictional character, hero, robot, "
             f"mascot or real celebrity that a person would recognize on sight? "
             f'Reply ONLY strict JSON: {{"is_named": true|false, "canonical": '
             f'"<full canonical name and franchise, or empty>"}}.')
        out = _generer_identite(model, q, 60.0, "confirmation d'un nom propre")
        if out is None:
            return None
        a, b = out.find("{"), out.rfind("}")
        if a < 0 or b <= a:
            return None
        d = _json.loads(out[a:b + 1])
        if d.get("is_named"):
            raw_canonical = str(d.get("canonical") or "").strip()
            clean_name = re.split(r"[,;(\[]", raw_canonical)[0].strip() or word
            return {"name": clean_name, "basis": "named_identity"}
    except (ValueError, AttributeError, TypeError) as exc:  # réponse illisible : dite, le nom reste non confirmé
        print("PROGRESS:identite:réponse illisible du modèle de confirmation d'un nom (%r)" % (exc,), flush=True)
    return None


_MEMO_IDENTITE: dict = {}


def _identifier_via_llm(prompt: str) -> dict | None:
    """Lit le PROMPT ENTIER et en extrait le personnage et son oeuvre.

    Remplace la liste codee en dur comme voie PRINCIPALE. Cette liste ne
    contenait que 57 noms (mario, goku, pikachu...): tout personnage absent
    n'etait pas reconnu, et l'ancien repli LLM ne recevait qu'un MOT isole,
    jamais la phrase — il ne pouvait donc pas comprendre « Caine de The Amazing
    Digital Circus » comme un tout. Mesure du 03/09: la regle des noms propres
    a deux mots attrapait « Digital Circus » (l'oeuvre) au lieu de « Caine »
    (le personnage).

    Rend {name, character, franchise, basis} ou None si le prompt ne nomme
    personne. Une panne du modèle (après reprise) est dite sur la sortie de progression et rend None sans être
    mémorisée (`_generer_identite`) ; la liste de noms de repli est archivée (21/11/2026).
    """
    cle = (prompt or "").strip().lower()
    if not cle:
        return None
    if cle in _MEMO_IDENTITE:
        return _MEMO_IDENTITE[cle]
    try:
        import json as _json
        import os as _os
        modele = _os.environ.get("AURORA_IDENTITE_LLM",
                                 _os.environ.get("AURORA_MOTION_LLM", "qwen3-coder:30b"))
        q = ("Tu analyses une demande de generation 3D. Dis si elle nomme un PERSONNAGE "
             "precis (fiction, jeu, dessin anime, mascotte) ou une PERSONNE REELLE celebre.\n"
             "Ignore les mots de mise en scene (fond blanc, pose, couleur, eclairage).\n"
             "Un objet ou un animal generique (un lapin, un flacon, une chaise) n'est PAS "
             "un personnage nomme.\n"
             "Reponds UNIQUEMENT en JSON strict:\n"
             '{"nomme": true|false, "personnage": "<le NOM SEUL du personnage>", '
             '"oeuvre": "<serie/film/jeu ou vide>"}\n'
             "Le champ personnage ne contient QUE le nom, jamais l'oeuvre ni la mise en scene.\n"
             'Exemple: "caine de the amazing digital circus, fond blanc" -> '
             '{"nomme": true, "personnage": "Caine", "oeuvre": "The Amazing Digital Circus"}\n'
             'Exemple: "un lapin, fond blanc" -> {"nomme": false, "personnage": "", "oeuvre": ""}\n\n'
             f"Demande: {prompt}")
        out = _generer_identite(modele, q, float(_os.environ.get("AURORA_IDENTITE_TIMEOUT", "90")),
                                "lecture d'identité")
        if out is None:
            return None             # panne dite, non mémorisée : le prochain appel redemande
        a, b = out.find("{"), out.rfind("}")
        if a < 0 or b <= a:
            _MEMO_IDENTITE[cle] = None
            return None
        d = _json.loads(out[a:b + 1])
        if not d.get("nomme"):
            _MEMO_IDENTITE[cle] = None
            return None
        perso = str(d.get("personnage") or "").strip()
        oeuvre = str(d.get("oeuvre") or "").strip()
        # Filet: certains modeles recopient toute la phrase dans « personnage ».
        # On retire l'oeuvre et le connecteur qui la relie au nom.
        if oeuvre and oeuvre.lower() in perso.lower():
            _i = perso.lower().index(oeuvre.lower())
            perso = perso[:_i].strip()
            perso = re.sub(r"\s*\b(de|du|des|dans|from|of|in)\b\s*$", "", perso,
                           flags=re.IGNORECASE).strip(" ,;:-")
        perso = " ".join(perso.split()[:4])
        if not perso:
            _MEMO_IDENTITE[cle] = None
            return None
        # `basis` DOIT rester "named_identity": tout le pipeline teste cette
        # valeur exacte pour decider s'il va chercher une VRAIE photo du
        # personnage. Un basis inedit ("llm_identity") passait au travers de
        # ces tests -> aucune recherche web -> FLUX inventait un personnage
        # generique. Mesure du 03/09: « Caine » rendu en homme quelconque en
        # costume bleu. La provenance va dans `source`, pas dans `basis`.
        res = {"name": (perso + " " + oeuvre).strip() if oeuvre else perso,
               "character": perso, "basis": "named_identity", "source": "llm"}
        if oeuvre:
            res["franchise"] = oeuvre
        _MEMO_IDENTITE[cle] = res
        return res
    except (ValueError, AttributeError, TypeError) as exc:  # réponse illisible : dite, l'identité reste non lue
        print("PROGRESS:identite:réponse illisible du modèle de lecture d'identité (%r)" % (exc,), flush=True)
        return None


def _detect_identity(prompt: str) -> dict | None:
    """Return {name, basis} when a named real person / known character is
    requested, else None. Preserves both character identity and franchise context."""
    fiction = bool(_FICTION_CONTEXT_RE.search(prompt))

    # 0. INTELLIGENCE D'ABORD: le LLM lit la phrase entiere. Les regles
    # lexicales ci-dessous ne sont plus qu'un repli hors-ligne.
    if os.environ.get("AURORA_IDENTITE_LLM_OFF") != "1":
        _par_llm = _identifier_via_llm(prompt)
        if _par_llm:
            return _par_llm

    # 1. (la liste de noms codée en dur est archivée le 21/11/2026 : aucun nom n'est reconnu par liste)

    # 2. Check 2-token Proper Names (Keanu Reeves, Abraham Lincoln...)
    for m in _PROPER_NAME_RE.finditer(prompt):
        candidate = m.group(1).strip()
        first = candidate.split()[0].lower()
        if first in _NAME_STOPWORDS:
            continue
        return {"name": candidate, "basis": "named_identity"}

    # 3. LLM confirmation fallback for lone unknown proper nouns
    for tok in re.findall(r"\b([A-ZÀ-Ý][\wÀ-ÿ'’-]{3,})\b", prompt):
        low = tok.lower()
        if low in _NAME_STOPWORDS:
            continue
        conf = _confirm_named_via_llm(tok)
        if conf:
            return conf

    if fiction:
        return {"name": None, "basis": "fiction_context"}
    return None


_STUDIO_BACKDROP_RE = re.compile(
    r"\b(?:(?:white|black|plain|neutral|solid|studio|clean|isolated|empty|transparent|uni|blanc|noir|neutre|clair|gris|vide|isole|isol[ée])\s+(?:studio\s+)?(?:background|arri[èe]re[\s-]?plan|fond|d[ée]cor)|"
    r"(?:background|arri[èe]re[\s-]?plan|fond|d[ée]cor)\s+(?:uni\s+)?(?:blanc|noir|uni|neutre|clair|gris|vide|isole|isol[ée]|white|black|plain|neutral|solid|studio|transparent))\b",
    re.IGNORECASE,
)

_TRUE_SCENE_FACETS = {"decor", "mechanical", "fluids", "luminous", "secondary_subjects"}

_NON_ENTITY_NOUNS = {
    "fond", "arriere-plan", "arrière-plan", "background", "backdrop",
    "eclairage", "éclairage", "lumiere", "lumière", "lighting", "light",
    "style", "rendu", "render", "rendering", "vue", "view", "angle",
    "camera", "caméra", "pose", "posture", "attitude", "expression",
    "sourire", "smile", "regard", "gaze", "texture", "textures",
    "materiau", "matériau", "materiaux", "matériaux", "material", "materials",
    "couleur", "couleurs", "color", "colors", "teinte", "finition", "finish",
    "surface", "surfaces", "detail", "détail", "details", "détails",
    "precision", "précision", "tolerance", "tolérance", "symetrie", "symétrie",
    "symmetry", "ombre", "ombres", "shadow", "shadows", "reflet", "reflets",
    "reflection", "reflections", "qualite", "qualité", "quality",
    "effet", "effets", "effect", "effects", "mouvement", "motion",
    "animation", "rotation", "silhouette", "contour", "contours",
    "bord", "bords", "edge", "edges", "ratio", "dimension", "dimensions",
    "echelle", "échelle", "scale", "forme", "shape", "aspect", "look",
}

_SECONDARY_ENTITY_RE = re.compile(
    r"\b(?:"
    r"(?:pos[eé]e?s?|plac[eé]e?s?|assis(?:e)?|debout|couch[eé]e?s?|allong[eé]e?s?|endormi(?:e)?s?)\s+sur\s+(?:un|une|le|la|les|des|son|sa|ses|deux|trois)|"
    r"plant[eé]e?s?\s+dans\s+(?:un|une|le|la|les|des)|"
    r"[aà]\s+c[oô]t[eé]\s+(?:d['’]un|d['’]une|du|de\s+la|des|de\s+deux|de\s+trois)|"
    r"(?:devant|derri[eè]re|sous)\s+(?:un|une|le|la|les|des|deux|trois)|"
    r"entour[eé]e?s?\s+(?:de|d['’]|par\s+des)|"
    r"accompagn[eé]e?s?\s+(?:d['’]un|d['’]une|de\s+deux|de\s+trois|des)|"
    r"(?:tenant|portant)\s+(?:un|une|des|le|la|son|sa|ses|deux|trois)|"
    r"avec\s+(?:un|une|des|deux|trois|quatre|plusieurs)|"
    r"(?:resting|placed|sitting|standing|lying|sleeping)\s+on\s+(?:a|an|the|his|her|their|two|three)|"
    r"planted\s+in\s+(?:a|an|the)|"
    r"(?:next\s+to|beside|in\s+front\s+of|behind|under)\s+(?:a|an|the|two|three)|"
    r"(?:surrounded|accompanied)\s+by|"
    r"(?:holding|carrying)\s+(?:a|an|the|his|her|their|two|three)|"
    r"with\s+(?:a|an|two|three|four|several|multiple)"
    r")\s+([a-zA-ZÀ-ÿ0-9_-]{3,}(?:\s+[a-zA-ZÀ-ÿ0-9_-]{2,}){0,2})",
    re.IGNORECASE,
)

_TRAILING_STOPWORDS_RE = re.compile(
    r"\s+\b(?:et|ou|qui|que|sur|dans|avec|sans|en|de|du|des|au|aux|and|or|with|without|on|in|of|to|from)\b.*$",
    re.IGNORECASE,
)


def _is_studio_backdrop(text: str, start: int, end: int) -> bool:
    window = text[max(0, start - 32):min(len(text), end + 32)]
    return bool(_STUDIO_BACKDROP_RE.search(window))


def _excluded_mention(text: str, start: int) -> bool:
    clause = re.split(r"[;,.!?\n]", text[:start])[-1]
    negatives = list(re.finditer(
        r"\b(?:sans|without|excluding|exclude|remove|retire|supprime|enleve|enlève|no|pas\s+de|pas\s+d['’]|aucun[e]?|ni|jamais\s+de|zero|zéro)\b",
        clause, re.I,
    ))
    positives = list(re.finditer(r"\b(?:avec|with|mais|but)\b", clause, re.I))
    if not negatives or (positives and positives[-1].start() > negatives[-1].start()):
        return False
    tail = clause[negatives[-1].end():]
    return not re.match(r"\s+(?:changer|modifier|changing|modifying|altering|toucher|touching)\b", tail, re.I)


def _extract_secondary_subjects(text: str) -> list[str]:
    """Open-vocabulary detector for companion objects / multi-entity scenes
    that do not rely on a hardcoded noun list."""
    seen: list[str] = []
    for m in _SECONDARY_ENTITY_RE.finditer(text):
        if _excluded_mention(text, m.start()):
            continue
        if _is_studio_backdrop(text, m.start(), m.end()):
            continue
        noun_part = _TRAILING_STOPWORDS_RE.sub("", m.group(1)).strip().lower()
        tokens = [t for t in re.split(r"\s+", noun_part) if t]
        if not tokens:
            continue
        if any(tok in _NON_ENTITY_NOUNS for tok in tokens):
            continue
        full_snip = _TRAILING_STOPWORDS_RE.sub("", m.group(0)).strip().lower()
        if full_snip and full_snip not in seen:
            seen.append(full_snip)
    return seen


_IDENTITE_A_CHERCHER = object()      # sentinelle : l'appelant ne sait pas, le module cherche lui-même


def detect_facets(prompt: str, motion_prompt: str | None = None, *, identite=_IDENTITE_A_CHERCHER) -> dict:
    """Decompose a prompt into requested facets.

    Returns a dict:
        {
          "identity": {name, basis} | None,
          "facets": { family: [matched snippets...] },
          "families": [family, ...],            # families that fired, in order
          "compound": bool,                     # >= 2 families with at least one scene/apparatus/effect facet, or explicit secondary_subjects
        }
    """
    text = prompt or ""
    if motion_prompt:
        text = f"{text} {motion_prompt}"

    # L'identité déjà lue dans la demande par l'appelant (`lecture_demande`) n'est pas redemandée à un autre
    # modèle : `identite` vaut un nom, ou None quand la demande n'en nomme aucun. Sans elle, la détection
    # interroge un modèle de langage (18 Go chargés puis déchargés) à chaque consigne.
    if identite is _IDENTITE_A_CHERCHER:
        identity = _detect_identity(prompt or "")
    else:
        identity = {"name": str(identite), "basis": "named_identity", "source": "contrat"} if identite else None

    facets: dict[str, list[str]] = {}
    for family, pattern in _FACET_PATTERNS:
        seen: list[str] = []
        for m in pattern.finditer(text):
            if _excluded_mention(text, m.start()):
                continue
            if family == "decor" and _is_studio_backdrop(text, m.start(), m.end()):
                continue
            snippet = m.group(0).strip().lower()
            if snippet not in seen:
                seen.append(snippet)
        if seen:
            facets[family] = seen

    secondary = _extract_secondary_subjects(text)
    if secondary:
        facets["secondary_subjects"] = secondary

    ordered_families = [fam for fam, _ in _FACET_PATTERNS] + ["secondary_subjects"]
    families = [fam for fam in ordered_families if fam in facets]

    # "compound" decides whether we inject the MULTI-ELEMENT FIDELITY CONTRACT.
    # Intrinsic subject attributes alone (identity + motion, materials + motion,
    # identity + materials) describe a SINGLE subject, not a multi-element scene.
    # Require at least one true scene/apparatus/effect facet (decor, mechanical,
    # fluids, luminous, secondary_subjects) alongside another facet (or identity),
    # OR an explicit secondary subject relation (which already pairs primary + secondary).
    family_count = len(families) + (1 if identity else 0)
    has_scene_facet = any(fam in _TRUE_SCENE_FACETS for fam in families)
    compound = (family_count >= 2 and has_scene_facet) or ("secondary_subjects" in facets)

    return {
        "schema": "aurora.faithful_scene.v1",
        "identity": identity,
        "facets": facets,
        "families": families,
        "compound": compound,
    }


# Human-readable instruction per facet family. {snips} is replaced by the
# comma-joined matched snippets so the model sees its own words echoed back.
#
# Two instruction sets resolve a conflict that ONLY surfaces when you actually
# run the pipeline: a riggable character is reconstructed from an ISOLATED
# reference (white background, A-pose) so the mesh is clean and animatable. That
# directly contradicts "render the full decor scene behind the subject". A single
# Hunyuan3D mesh cannot be both a rigged celebrity AND a separate spinning turbine
# AND volumetric rain. So:
#   * SCENE mode (non-isolated subjects: machines, dioramas, products) — keep the
#     decor/fluids as real background geometry.
#   * ISOLATED-CHARACTER mode (character/humanoid to be rigged) — express the same
#     scene facets as atmosphere ON the subject. The mood is honored without breaking the rig.
_FACET_INSTRUCTION_SCENE = {
    "decor": "the surrounding decor / environment ({snips}) must be present and "
             "readable behind and around the subject, not replaced by a plain studio backdrop; "
             "accurate spatial depth and linear perspective with no giant or out-of-scale background people, "
             "no deformed humanoid blobs or messy unrecognizable characters on banners, crisp sharp signage without gibberish lettering or missing letters, clean unpopulated architectural scenery",
    "mechanical": "the mechanical apparatus ({snips}) must be modeled as real "
                  "functional hard-surface geometry with visible parts, not hinted or omitted",
    "fluids": "the fluid / atmospheric elements ({snips}) must be visibly rendered "
              "as volumetric water/steam/smoke/spray, never dropped",
    "luminous": "the luminous / emissive elements ({snips}) must glow with strong "
                "saturated emissive color and cast visible light, not flat paint",
    "secondary_subjects": "all explicitly requested companion objects and secondary subjects ({snips}) "
                          "must be rendered in their specified spatial relationship with full 3D geometry, "
                          "never dropped or collapsed into a single object",
    "motion": "the motion ({snips}) must be expressed through pose and part "
              "orientation so the action reads clearly in the still reference",
    "materials": "the named materials ({snips}) must read as distinct PBR surfaces "
                 "with correct metalness/roughness, each material separable",
}
_FACET_INSTRUCTION_ISOLATED = {
    "decor": "the scene setting ({snips}) must appear ONLY as coloured rim-light and "
             "atmospheric tint ON the subject against a PLAIN white studio background — "
             "no environment scenery behind the subject "
             "(a clean isolated subject is mandatory for 3D reconstruction)",
    "mechanical": "any mechanical apparatus ({snips}) worn by, held by or attached to "
                  "the subject must be real geometry; standalone machinery in the scene "
                  "is conveyed only as reflection/lighting, not as separate parts",
    "fluids": "the fluid / atmospheric elements ({snips}) must appear ON and AROUND the "
              "subject itself, not as a separate volumetric background",
    "luminous": "the luminous / emissive elements ({snips}) must LIGHT the subject — "
                "coloured rim-light and glowing reflections on the materials — emissive "
                "on the figure, not as a detached background object",
    "secondary_subjects": "any requested companion item or prop ({snips}) held by, worn by or "
                          "directly supporting the subject must be rendered as readable geometry",
    "motion": "the motion ({snips}) must be expressed through pose and part orientation "
              "so the action reads clearly",
    "materials": "the named materials ({snips}) must read as distinct PBR surfaces with "
                 "correct metalness/roughness, each material separable",
}

# Kinds reconstructed from an isolated reference (rig-ready). Compound scenes with
# these subjects switch to ON-SUBJECT atmosphere phrasing.
_ISOLATED_KINDS = {"character", "humanoid", "creature"}


def compose_faithful_prompt(prompt: str, *, subject_kind: str | None = None,
                            motion_prompt: str | None = None, identite=_IDENTITE_A_CHERCHER) -> dict:
    """Build a faithful, fidelity-locked FLUX prompt from a compound request.

    Returns:
        {
          "prompt": <verbatim prompt> [+ MULTI-ELEMENT FIDELITY CONTRACT],
          "applied": bool,             # True only when a contract was appended
          "analysis": <detect_facets(...) result>,
          "contract_lines": [str, ...],
        }

    No-op (applied=False, prompt returned unchanged) for simple/single-facet
    requests so single-subject generation behavior is unchanged.
    """
    base = (prompt or "").strip()
    analysis = detect_facets(prompt, motion_prompt, identite=identite)

    if not analysis["compound"]:
        return {
            "prompt": base,
            "applied": False,
            "analysis": analysis,
            "mode": "scene",
            "contract_lines": [],
        }

    # ISOLATED-CHARACTER mode resolves the rig-vs-scene conflict: a riggable
    # character is reconstructed from an isolated reference, so scene facets are
    # reframed as atmosphere ON the subject instead of separate background
    # geometry. SCENE mode (machines, dioramas, products) keeps real backgrounds.
    isolated = (subject_kind or "").lower() in _ISOLATED_KINDS and not any(f in analysis["facets"] for f in ("decor", "mechanical", "fluids"))
    instructions = _FACET_INSTRUCTION_ISOLATED if isolated else _FACET_INSTRUCTION_SCENE
    mode = "isolated_character" if isolated else "scene"

    lines: list[str] = []

    identity = analysis["identity"]
    if identity and identity.get("name"):
        lines.append(
            f"the requested identity ({identity['name']}) must be preserved exactly "
            "— recognizable face and silhouette, no generic look-alike, no gender swap"
        )
    elif identity:
        lines.append(
            "the requested named identity must be preserved exactly, not genericized"
        )

    # In isolated mode the subject MUST sit on a plain background or neither the
    # turnaround audit (white = background) nor Hunyuan3D can segment it — that is
    # exactly what blocked the celebrity reference gate. The atmosphere survives
    # as on-subject lighting, set by the per-facet lines below.
    if isolated:
        lines.append(
            "ISOLATED FULL-BODY SUBJECT centered on a PLAIN WHITE studio background, "
            "the whole figure visible head to feet with clear white margin all around, "
            "no environment scenery behind the subject"
        )

    for family in analysis["families"]:
        snips = ", ".join(analysis["facets"][family][:4])
        template = instructions.get(family)
        if template:
            lines.append(template.format(snips=snips))

    if not lines:
        return {
            "prompt": base,
            "applied": False,
            "analysis": analysis,
            "mode": mode,
            "contract_lines": [],
        }

    # Honest trade-off note when a riggable subject is asked to carry standalone
    # scene props — a single mesh can't be both a rigged figure and separate
    # animated machinery / volumetric fluids.
    has_standalone = any(f in analysis["facets"] for f in ("decor", "mechanical", "fluids"))
    if isolated and has_standalone:
        lines.append(
            "single riggable subject: standalone scene props and separate machinery are "
            "conveyed as styling, lighting and reflection on the subject, not as separate "
            "animated geometry"
        )

    header = (
        "MULTI-ELEMENT FIDELITY CONTRACT (render EVERY element described with "
        "precise detail; do NOT simplify the scene to a single subject, do NOT "
        "omit, merge or approximate any element listed):"
    )
    contract_block = header + " " + "; ".join(lines) + "."
    composed = base.rstrip(" ,.") + "\n\n" + contract_block

    return {
        "prompt": composed,
        "applied": True,
        "analysis": analysis,
        "mode": mode,
        "contract_lines": lines,
    }


# Human/person lexical signal — distinguishes a named *human* identity (a
# celebrity, a character to rig) from a named *product* brand (Lian Li Strimer).
# Required before we nudge the subject kind to character, so a branded cable is
# never turned into a humanoid.
_HUMAN_SIGNAL_RE = re.compile(
    r"\b(personnage|person|personne|humain|human|homme|femme|man|woman|"
    r"gar[çc]on|fille|boy|girl|acteur|actrice|actor|actress|celebrity|"
    r"c[ée]l[èe]bre|chanteur|chanteuse|singer|rappeur|rapper|"
    r"footballeur|joueur|player|h[ée]ros|h[ée]ro[iï]ne|hero|heroine|"
    r"motard|biker|guerrier|warrior|soldat|soldier|danseur|dancer|"
    r"visage|face|silhouette|tenue|outfit|costume|veste|blouson|"
    r"\bil\b|\belle\b|\bhe\b|\bshe\b|\bsa\b|\bson\b|his\b|her\b)\b",
    re.IGNORECASE,
)

# Non-human kinds that a named-human prompt should override. We keep the
# original kind for anything already organic (character/humanoid/creature/
# quadruped) or hardware products (motherboard, pc_tower, computer).
_OVERRIDABLE_KINDS = {
    "vehicle", "product", "gadget", "generic", "sphere", "architecture",
}


def refine_subject_kind(prompt: str, kind: str | None,
                        motion_prompt: str | None = None) -> dict:
    """Rescue the effective subject kind for a compound prompt whose dominant
    reconstruction subject is a *person*.

    The single-bucket extract_kind() is first-match-wins: "Keanu Reeves on a
    motorcycle" matches "moto" first and returns `vehicle`, which then strips the
    human-fidelity / rigging contracts. When a named human identity plus a human
    lexical signal are present and the current kind is an object kind, we nudge it
    to `character`. The scene's vehicle/decor stay protected by the faithful
    contract — only the *primary* kind changes.

    Returns {kind, changed, reason}.
    """
    original = (kind or "generic").lower()
    text = f"{prompt or ''} {motion_prompt or ''}"
    is_hardware = bool(re.search(r"\b(motherboard|mainboard|carte\s+m[èe]re|x870e|x670e|x670|z890|z790|b850|b650)\b", text, re.I))
    if is_hardware and original in ("motherboard", "computer", "product", "pc_tower"):
        return {"kind": "motherboard", "changed": False, "reason": None}

    identity = _detect_identity(prompt or "")
    has_human_signal = bool(_HUMAN_SIGNAL_RE.search(text))
    if (identity and identity.get("name")
            and has_human_signal
            and original in _OVERRIDABLE_KINDS
            and not is_hardware):
        return {
            "kind": "character",
            "changed": True,
            "reason": (f"named human identity '{identity['name']}' + human signal "
                       f"present; rescued kind {original} -> character"),
        }
    return {"kind": original, "changed": False, "reason": None}


# ══ Prompt de l'image de référence composé depuis la lecture de la demande (21/11/2026) ══════════════════════════
# L'image de référence décide de toute la génération 3D : la reconstruction recopie ce qu'elle montre. Au banc du
# 21/11/2026, « une escrimeuse aux longs cheveux argentés et à la cape rouge, style anime, qui salue puis se met en
# garde » (animation activée) a reçu, bout à bout : une traduction mot à mot (« a escrimeuse aux longs silver-white
# hair »), un gabarit d'OBJET (« optical crystal/glass transmission … engraved calligraphy … no person, no human, no
# body »), la pose de repos du rig, « detailed realistic skin » et « physically based studio photography ». La
# référence fut un mannequin de verre gravé, alors que la lecture disait corps_articule=true et style anime.
# Cause prouvée (application/output/3d/juge/prompt_reference/20261121/avant_reproduction_escrimeuse.json) : le
# directeur cognitif (modèle 27B) a répondu HTTP 500 « CUDA error: out of memory », la panne était avalée, et le
# gabarit choisi par des motifs (« escrimeuse » inconnu des motifs = objet) partait au générateur.
#
# Loi retenue : UN chemin, piloté par le contrat de lecture (lecture_demande, source « llm ») :
#   description du sujet  — écrite en anglais par le modèle de langage local à partir de la demande et de sa
#                           lecture (memoire_gpu.avec_reprise ; une panne est dite, jamais remplacée en silence) ;
#   pose                  — repos de rig si une animation sera appliquée ; l'ACTION, avec ses objets tenus, quand
#                           la livraison est statique et que la demande décrit une action ;
#   médium                — tiré du style DEMANDÉ (universal_style_engine.clause_de_medium), jamais du sujet ;
#   cadrage et fond       — sujet entier, fond clair uni, exposition franche (la référence sert à texturer).
# Sans modèle de langage après reprise : composition minimale faite des seuls champs du contrat (sujet_en, natures,
# mouvement_en), et l'audit le dit.

SCHEMA_REFERENCE = "aurora.prompt-reference.v1"
# Replis légers quand le modèle souhaité reste en panne après reprise : les mêmes que lecture_demande, pour que la
# lecture et la description tombent sur le même modèle (lecture_demande._interroger_ollama, 15/11/2026).
MODELES_LEGERS = ("qwen3-vl:8b-instruct", "qwen3-vl:8b", "qwen3:8b", "qwen3:14b")
# La description est bornée comme le sujet du contrat de lecture (lecture_demande._valider, 15/11/2026) : plus de
# deux fois la demande, ou la demande plus 80 caractères, c'est une apparence ou une posture brodée.
FACTEUR_LONGUEUR_MAX = 2
MARGE_LONGUEUR_MAX = 80
# Jetons de réponse : la réponse est un JSON de deux champs bornés ci-dessus ; 400 jetons couvrent une demande de
# plus de 500 caractères en anglais (≈ 4 caractères par jeton, définition usuelle des tokeniseurs BPE).
JETONS_REPONSE = 400

_CONSIGNE_DESCRIPTION = (
    "Tu écris en ANGLAIS la description visuelle du sujet d'une image de référence destinée à un générateur "
    "d'images. Tu reçois la demande de l'utilisateur et sa lecture structurée. Réponds UNIQUEMENT par un objet JSON "
    '{"sujet_en": "...", "pose_en": "...", "fondements": {}}.\n'
    "- sujet_en : le ou les sujets tels que la demande les décrit : chaque être, objet, couleur, matière, vêtement, "
    "accessoire et détail que la demande NOMME, rien de plus, dans une phrase anglaise naturelle. N'invente aucune "
    "apparence (couleur, matière, tenue, coiffure) que la demande ne donne pas ; un nom propre est recopié tel "
    "quel. Un adjectif de couleur reste une couleur : « argenté » sur des cheveux dit leur teinte, jamais une "
    "matière. Aucun mot de style, de rendu, de médium, de photographie, d'éclairage, de fond, de cadrage, de "
    "caméra, de pose, d'action ni de mouvement.\n"
    "- pose_en : %s\n"
    "- fondements : pour chaque mot de sujet_en que la lecture anglaise (sujet_en, nature_en) ne contient pas, le "
    "mot exact de la demande qu'il traduit, sous la forme {\"<mot anglais>\": \"<mot exact de la demande>\"} ; un "
    "mot que la demande ne dit pas n'a rien à faire dans sujet_en. Objet vide si sujet_en ne reprend que la lecture.\n"
    "Pas de texte hors du JSON."
)
_POSE_VOULUE = ("l'action demandée figée en une pose lisible, en anglais, au présent progressif (« raising his "
                "sword overhead in his right hand ») : chaque objet que l'action implique y est nommé, tenu et "
                "entièrement visible ; seulement ce que la demande dit.")
_POSE_VIDE = "chaîne vide."

# Contradictions que la composition ne doit jamais porter (banc du 21/11/2026). Vocabulaire fermé de NOS clauses et
# des réponses du modèle, jamais appliqué à la demande : une négation de personne pour un être ; des mots de
# photographie ou de peau réelle pour un médium qui n'est pas photographique (tout style demandé hors « photo »,
# universal_style_engine.clause_de_medium → `photographique`).
_NEGATION_D_UN_ETRE = re.compile(
    r"\b(?:no|without)\s+(?:a\s+)?(?:person|people|human|humans|man|woman|body|bodies|hands?|figure)\b", re.I)
_MOTS_DE_PHOTOGRAPHIE = re.compile(
    r"\b(?:photo\w*|live[- ]action|realistic\s+skin|skin\s+pores?|pores)\b", re.I)


# FONDEMENT DE LA DESCRIPTION (contre-preuves du 21/11/2026). Le défaut du banc (un mannequin de VERRE gravé de
# calligraphie pour une escrimeuse) peut revenir par la réponse du modèle : « a female fencer made of clear crystal
# glass with engraved calligraphy », mais aussi par N'IMPORTE QUEL autre mot (« sculpted from solid ice », « diamond
# armour », « made of jade, her cape of liquid gold ») : une liste fermée de racines de matière (verre, cristal,
# gravure…) laissait passer tout le reste en silence (deuxième contre-preuve du 21/11/2026). Loi retenue, sans liste
# de matières : la description n'ajoute RIEN que la demande ne dise — c'est la consigne même du modèle (« chaque
# être, objet, couleur, matière… que la demande NOMME, rien de plus »). Ce qui se décide ici, mot par mot : un mot
# plein de la description est FONDÉ quand le contrat de lecture (écrit en anglais par le modèle de lecture, plus la
# demande française) le porte, à la flexion près ; ou quand le modèle cite le mot exact de la demande qu'il traduit
# (`fondements`, citation vérifiée littéralement dans la demande — une citation inventée ne fonde rien — et soumise
# à la conservation de `ajouts_non_fondes` : une citation REMPLACE un mot du rendu de la lecture, elle n'en AJOUTE
# jamais un second ; troisième contre-preuve du 22/11/2026, « silver metal hair » justifié par « argentes »). Ce qui ne
# se décide PAS par des mots : qu'un mot anglais traduise fidèlement un mot français (« verre » → glass) — aucune
# table de traduction ne doit le dire (règle du projet) ; refuser punissait le modèle d'avoir traduit (contre-preuve :
# « un verre à pied » décrit « a stemmed glass » retombait sur le contrat seul). Un ajout non fondé est donc renvoyé
# AU MODÈLE (une correction : le retirer, ou citer le mot exact de la demande) ; maintenu sans citation vérifiée, il
# n'est pas refusé mais DIT dans l'audit (`ajouts_non_fondes`, et une ligne de `contradictions`) et sur la sortie de
# progression. Seule la description du SUJET est contrôlée : la pose d'action traduit le mouvement français, que le
# contrat ne porte en anglais que par `mouvement_en` (souvent vide).
# Mots grammaticaux de l'anglais, jamais « pleins » : origine, définition des classes fermées (articles et
# déterminants, pronoms, prépositions, conjonctions, auxiliaires et modaux, numéraux cardinaux) — ce vocabulaire ne
# dit rien du sujet, il ne sert qu'à ne pas demander de fondement pour « with » ou « her ».
_MOTS_GRAMMATICAUX_EN = frozenset("""
a an the this that these those each every either neither both all any some no none another other such
i me my mine you your yours he him his she her hers it its we us our ours they them their theirs one ones
who whom whose which what whoever whatever
of in on at by for with without from to into onto upon over under above below beneath between among
through across along around about against within behind beside besides near off out up down past
toward towards via per like unlike than as
and or nor but yet so if then while when whereas whether because though although
is are was were be been being am has have had having do does did will would shall should can could may might must
not also very just only too
zero two three four five six seven eight nine ten eleven twelve twenty hundred
""".split())
# Longueur minimale d'un mot plein (définition : les mots de deux lettres anglais sont grammaticaux ou des sigles).
_LONGUEUR_MOT_PLEIN = 3
# Flexions anglaises pour comparer deux mots (définition : pluriel, troisième personne, participes passé et
# présent, possessif) ; une racine garde au moins 3 lettres. Deux mots se fondent l'un l'autre quand leurs formes
# fléchies se rencontrent (« capes »/« cape », « saluting »/« salutes »).
_FLEXIONS_EN = ("'s", "s", "es", "d", "ed", "ing")


def _formes(mot: str) -> set[str]:
    formes = {mot}
    for fin in _FLEXIONS_EN:
        if mot.endswith(fin) and len(mot) - len(fin) >= 3:
            formes.add(mot[: -len(fin)])
    if mot.endswith("ies") and len(mot) > 5:
        formes.add(mot[:-3] + "y")
    if mot.endswith("ing") and len(mot) > 6:
        formes.add(mot[:-3] + "e")
    return formes


def _mots_pleins(texte: str) -> list[str]:
    """Les mots pleins de `texte`, en minuscules, sans accents, coupés aux traits d'union et apostrophes."""
    mots = re.findall(r"[a-z0-9]+", _sans_accents_bas(texte))
    return [m for m in mots if len(m) >= _LONGUEUR_MOT_PLEIN and m not in _MOTS_GRAMMATICAUX_EN]


def fondement_du_contrat(lecture: dict) -> str:
    """Tout ce que la lecture de la demande dit du sujet, en anglais et en français : ce qui fonde une description."""
    morceaux = [str(lecture.get(k) or "") for k in ("demande", "sujet", "sujet_en", "mouvement")]
    for s in lecture.get("sujets") or []:
        if isinstance(s, dict):
            morceaux += [str(s.get(k) or "") for k in ("nom", "nature", "nature_en", "clause", "mouvement",
                                                       "mouvement_en")]
            morceaux.append(str((s.get("modifications") or {}).get("texte_en") or ""))
    return " ".join(morceaux)


def _sans_accents_bas(texte: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", str(texte or "").lower())
                   if unicodedata.category(c) != "Mn")


def _paires_lues(lecture: dict) -> list[tuple[str, str]]:
    """Les paires (français, anglais) que la lecture de la demande a écrites : le sujet, chaque nature, chaque
    mouvement, chaque modification. Chaque paire dit qu'un passage de la demande est DÉJÀ rendu en anglais par le
    contrat (définition du contrat v2, lecture_demande : `sujet_en` traduit `sujet`, `nature_en` traduit `nature`,
    `mouvement_en` traduit `mouvement`, `modifications.texte_en` traduit `modifications.texte`)."""
    paires = [(str(lecture.get("sujet") or ""), str(lecture.get("sujet_en") or ""))]
    for s in lecture.get("sujets") or []:
        if isinstance(s, dict):
            paires.append((str(s.get("nature") or ""), str(s.get("nature_en") or "")))
            paires.append((str(s.get("mouvement") or ""), str(s.get("mouvement_en") or "")))
            modif = s.get("modifications") or {}
            if isinstance(modif, dict):
                paires.append((str(modif.get("texte") or ""), str(modif.get("texte_en") or "")))
    return [(fr, en) for fr, en in paires if fr.strip() and en.strip()]


def _contient_le_mot(texte_sans_accents: str, mot: str) -> bool:
    return bool(mot) and re.search(r"(?<!\w)%s(?!\w)" % re.escape(mot), texte_sans_accents) is not None


def ajouts_non_fondes(texte: str, lecture: dict, fondements_cites=None) -> list[str]:
    """Mots pleins de `texte` que ni le contrat de lecture (à la flexion près) ni une citation valide ne fondent.

    `fondements_cites` : {mot anglais: mot exact de la demande} rendu par le modèle. Une citation est d'abord
    vérifiée littéralement dans la demande (mot entier, sans casse ni accents) — une citation inventée ne fonde rien.
    Elle obéit ensuite à une loi de CONSERVATION (contre-preuve du 22/11/2026) : un passage de la demande que la
    lecture a déjà rendu en anglais (une paire de `_paires_lues`) ne peut fonder un mot anglais nouveau qu'en
    REMPLACEMENT d'un mot de ce rendu que `texte` abandonne (« un verre à pied » lu « a stemmed goblet », décrit « a
    stemmed glass » : glass remplace goblet, la citation de « verre » vaut) ; jamais en AJOUT (« a female fencer
    with long silver METAL hair » garde tout « long silver hair » : citer « argentes » pour metal en ferait un
    second rendu du même mot, la couleur devenue matière — la cause du banc du 21/11/2026). Un mot de la demande
    qu'aucune paire ne couvre (la lecture ne l'a pas traduit) fonde librement ce qu'il cite. Aucune table de
    traduction : la loi ne compte que des mots abandonnés et des mots ajoutés, l'alignement vient du contrat.
    """
    formes_du_texte = set().union(*(_formes(m) for m in _mots_pleins(texte)))
    fondes = set().union(*(_formes(m) for m in _mots_pleins(fondement_du_contrat(lecture))))
    if isinstance(fondements_cites, dict):
        demande = _sans_accents_bas(lecture.get("demande") or "")
        paires = _paires_lues(lecture)
        # Budget de remplacement par paire : les mots pleins du rendu anglais que `texte` abandonne.
        budget = []
        for _fr, en in paires:
            abandonnes = {m for m in _mots_pleins(en) if not (_formes(m) & formes_du_texte)}
            budget.append(len(abandonnes))
        for anglais, cite in fondements_cites.items():
            mot = _sans_accents_bas(cite).strip()
            if not _contient_le_mot(demande, mot):
                continue
            nouveaux = [m for m in _mots_pleins(str(anglais)) if not (_formes(m) & fondes)]
            if not nouveaux:
                continue
            couvrantes = [i for i, (fr, _en) in enumerate(paires) if _contient_le_mot(_sans_accents_bas(fr), mot)]
            if couvrantes:
                payeuse = next((i for i in couvrantes if budget[i] >= len(nouveaux)), None)
                if payeuse is None:
                    continue            # un ajout à un passage déjà rendu : la citation ne fonde rien
                budget[payeuse] -= len(nouveaux)
            fondes = fondes.union(*(_formes(m) for m in nouveaux))
    restants = []
    for mot in _mots_pleins(texte):
        if not (_formes(mot) & fondes) and mot not in restants:
            restants.append(mot)
    return restants


def _mots_de_photographie(texte: str, fondement: str | None = None) -> set[str]:
    """Mots de photographie que `texte` emploie, hors ceux que le contrat de lecture emploie lui-même pour le sujet
    (« un photographe » : le mot est le sujet de l'utilisateur, pas une consigne de rendu ; contre-preuve du
    21/11/2026, où il était refusé deux fois et déclaré « incohérent »)."""
    trouves = {m.group(0).lower() for m in _MOTS_DE_PHOTOGRAPHIE.finditer(texte or "")}
    if trouves and fondement:
        trouves -= {m.group(0).lower() for m in _MOTS_DE_PHOTOGRAPHIE.finditer(fondement)}
    return trouves


def _familles_dessinees_non_fondees(texte: str, fondement: str | None) -> set[str]:
    """Familles de médium dessiné ou moulé (universal_style_engine.familles_de_medium_nommees) que `texte` nomme
    sans que le contrat de lecture les nomme lui-même (« un fan d'anime » : le mot est le sujet, pas un rendu)."""
    from universal_style_engine import familles_de_medium_nommees

    return familles_de_medium_nommees(texte) - (familles_de_medium_nommees(fondement) if fondement else set())


def contradictions_du_prompt(texte: str, *, corps_articule: bool, cible: str | None,
                             fondement: str | None = None, photographique: bool | None = None) -> list[str]:
    """Règles de cohérence que `texte` enfreint, nommément ; liste vide s'il est cohérent.

    `photographique` : le médium demandé est une photographie (clause_de_medium) ; à défaut, il se déduit de `cible`
    (universal_style_engine.medium_photographique ; cible inconnue, None : aucun contrôle de médium). `fondement`
    (texte du contrat de lecture) : les mots que le contrat emploie lui-même pour le sujet ne sont pas des consignes
    de rendu. Les deux sens du médium sont contrôlés (contre-preuve du 21/11/2026 : « an anime-style cel-shaded
    female fencer » passait sous une clause « as if photographed ») : aucun mot de photographie dans un style qui
    n'en est pas une, aucun médium dessiné ou moulé dans une photographie.
    """
    from universal_style_engine import medium_photographique

    if photographique is None:
        photographique = cible is None or medium_photographique(cible)
    regles = []
    if corps_articule and _NEGATION_D_UN_ETRE.search(texte or ""):
        regles.append("le sujet est un être : aucune négation de personne, de corps ou de mains")
    if not photographique:
        photo = _mots_de_photographie(texte, fondement)
        if photo:
            regles.append("le style demandé n'est pas une photographie : aucun mot de photographie ni de peau réelle "
                          "(%s)" % ", ".join(sorted(photo)))
    else:
        dessine = _familles_dessinees_non_fondees(texte, fondement)
        if dessine:
            regles.append("le style demandé est une photographie : aucun mot d'un médium dessiné, animé ou moulé "
                          "(famille %s)" % ", ".join(sorted(dessine)))
    return regles


# Acteur imposé de `mouvement_en` (définition du contrat v2, lecture_demande : « avec « a person » comme acteur ») :
# il désigne qui bouge, pas l'action.
_ACTEUR_DU_MOUVEMENT_EN = re.compile(r"\ba\s+person\b", re.I)


def action_jouee(texte: str, lecture: dict) -> list[str]:
    """Mots de l'action lue (`mouvement_en` des sujets, en anglais) que `texte` joue, hors ceux qui nomment aussi le
    sujet dans le contrat et hors l'acteur imposé (« a person salutes » : « person » n'est pas l'action). Sert quand la pose est le repos du
    squelette : l'action appartient alors à l'animation, jamais à la description (contre-preuve du 21/11/2026,
    « a female fencer saluting with her sword raised high » à côté de « no action »)."""
    actions = _ACTEUR_DU_MOUVEMENT_EN.sub(" ", " ".join(
        str(s.get("mouvement_en") or "") for s in (lecture.get("sujets") or []) if isinstance(s, dict)))
    sujet = " ".join([str(lecture.get("sujet_en") or "")]
                     + [str(s.get("nature_en") or "") for s in (lecture.get("sujets") or []) if isinstance(s, dict)])
    formes_sujet = set().union(*(_formes(m) for m in _mots_pleins(sujet)))
    formes_action = set().union(*(_formes(m) for m in _mots_pleins(actions) if not (_formes(m) & formes_sujet)))
    joues = []
    for mot in _mots_pleins(texte):
        if _formes(mot) & formes_action and mot not in joues:
            joues.append(mot)
    return joues


def mouvement_du_contrat(lecture: dict | None) -> str:
    """Le mouvement que la demande décrit, mots exacts : le champ de tête `mouvement`, sinon les `mouvement` des
    sujets joints par « ; » (contrat v2 : le mouvement est porté PAR SUJET, et lecture_demande._valider n'impose
    aucune cohérence entre les deux champs). Lu en ce seul endroit par la composition de la référence, la dérivation
    du mouvement et la réserve de la référence (contre-preuve du 22/11/2026 : « Asterix qui brandit son glaive »,
    champ de tête vide et sujets[0].mouvement rempli, ressortait debout sans glaive en statique, et n'était pas
    animé en animation activée avec l'audit faux « la demande ne décrit aucun mouvement »)."""
    if not isinstance(lecture, dict):
        return ""
    tete = " ".join(str(lecture.get("mouvement") or "").split())
    if tete:
        return tete
    par_sujet = []
    for s in lecture.get("sujets") or []:
        if isinstance(s, dict):
            m = " ".join(str(s.get("mouvement") or "").split())
            if m and m not in par_sujet:
                par_sujet.append(m)
    return " ; ".join(par_sujet)


def _longueur_max(demande: str) -> int:
    return max(FACTEUR_LONGUEUR_MAX * len(demande), len(demande) + MARGE_LONGUEUR_MAX)


def exemplaires_du_contrat(lecture: dict) -> int:
    """Le nombre d'objets distincts du sujet que la demande attend (`exemplaires`, contrat v2), 1 par défaut."""
    n = lecture.get("exemplaires")
    return n if type(n) is int and n >= 1 else 1


def _message_description(lecture: dict, pose_voulue: bool, repos: bool = False) -> str:
    sujets = [{k: s.get(k) for k in ("nom", "nature_en", "clause") if s.get(k)}
              | ({"modification_en": (s.get("modifications") or {}).get("texte_en")}
                 if (s.get("modifications") or {}).get("texte_en") else {})
              for s in (lecture.get("sujets") or []) if isinstance(s, dict)]
    lignes = ["Demande : %s" % lecture.get("demande"), "Sujet lu : %s" % lecture.get("sujet")]
    if lecture.get("sujet_en"):
        lignes.append("Sujet lu en anglais : %s" % lecture.get("sujet_en"))
    if sujets:
        lignes.append("Sujets : %s" % json.dumps(sujets, ensure_ascii=False))
    n = exemplaires_du_contrat(lecture)
    if n >= 2:
        lignes.append("Exemplaires : %d objets distincts du sujet ; sujet_en les nomme au pluriel avec leur nombre "
                      "(« %d … »)" % (n, n))
    mouvement = mouvement_du_contrat(lecture)
    if pose_voulue:
        lignes.append("Action à figer dans la pose : %s" % mouvement)
    elif repos and mouvement:
        lignes.append("Mouvement « %s » : il sera ANIMÉ par le squelette ; sujet_en ne le joue pas (sujet au repos)."
                      % mouvement)
    return "\n".join(lignes)


def _extraire_json(texte: str) -> dict | None:
    debut, fin = str(texte or "").find("{"), str(texte or "").rfind("}")
    if debut < 0 or fin <= debut:
        return None
    try:
        valeur = json.loads(texte[debut:fin + 1])
    except ValueError:
        return None
    return valeur if isinstance(valeur, dict) else None


def _valider_description(brut: dict | None, lecture: dict, pose_voulue: bool,
                         photographique: bool, repos: bool = False) -> tuple[dict | None, str]:
    """Rend ({"sujet_en", "pose_en"}, "") ou (None, la règle enfreinte). Les ajouts non fondés ne sont pas une
    règle de refus (voir FONDEMENT DE LA DESCRIPTION) : decrire_sujet les fait justifier par le modèle. `repos` : la
    pose sera le repos du squelette (une animation suivra) ; la description ne joue alors pas l'action."""
    if not isinstance(brut, dict):
        return None, "la réponse n'est pas un objet JSON"
    # Une réponse hors forme (liste, nombre, objet) est refusée, jamais convertie en texte : str() d'une liste mettait
    # « ['a female fencer', 'a red cape'] » en tête du prompt (contre-preuve du 21/11/2026).
    if not isinstance(brut.get("sujet_en"), str):
        return None, "sujet_en n'est pas une chaîne de caractères (une seule phrase anglaise attendue)"
    if brut.get("pose_en") is not None and not isinstance(brut.get("pose_en"), str):
        return None, "pose_en n'est pas une chaîne de caractères (une seule phrase anglaise attendue)"
    sujet_en = " ".join(brut["sujet_en"].split())
    pose_en = " ".join(str(brut.get("pose_en") or "").split()) if pose_voulue else ""
    if not sujet_en:
        return None, "sujet_en est vide"
    borne = _longueur_max(str(lecture.get("demande") or ""))
    if len(sujet_en) > borne:
        return None, ("sujet_en dépasse %d caractères : il ajoute une apparence que la demande ne donne pas" % borne)
    if pose_voulue and not pose_en:
        return None, "pose_en est vide alors que la demande décrit une action à figer"
    if len(pose_en) > borne:
        return None, "pose_en dépasse %d caractères : il ajoute une action que la demande ne donne pas" % borne
    regles = contradictions_du_prompt(sujet_en + " " + pose_en, corps_articule=lecture.get("corps_articule") is True,
                                      cible=None, photographique=photographique,
                                      fondement=fondement_du_contrat(lecture))
    if repos:
        joues = action_jouee(sujet_en, lecture)
        if joues:
            regles.append("le sujet sera animé : sujet_en le montre au repos et ne joue pas l'action (%s)"
                          % ", ".join(joues))
    if regles:
        return None, " ; ".join(regles)
    return {"sujet_en": sujet_en, "pose_en": pose_en}, ""


def _interroger_ollama(systeme: str, message: str, modele: str) -> str:
    """Appel brut au modèle local (Ollama /api/chat, JSON imposé, sans raisonnement affiché)."""
    import urllib.request
    from lecture_demande import DELAI_S, OLLAMA_URL

    corps = json.dumps({
        "model": modele, "stream": False, "format": "json", "think": False,
        "options": {"temperature": 0.0, "num_predict": JETONS_REPONSE},
        "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": message}],
    }).encode("utf-8")
    requete = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=corps, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=DELAI_S) as reponse:
        msg = json.loads(reponse.read().decode("utf-8")).get("message") or {}
        return str(msg.get("content") or msg.get("thinking") or "")


_MEMO_DESCRIPTIONS: dict = {}


def decrire_sujet(lecture: dict, *, pose_voulue: bool, cible: str | None = None, interroger=None,
                  dire=None, photographique: bool | None = None, repos: bool = False) -> dict:
    """Description anglaise du sujet (et de la pose d'action) écrite par le modèle de langage local.

    Rend {"ok": True, "sujet_en", "pose_en", "source": "llm", "modele", "pannes"[, "ajouts_non_fondes"]} ou
    {"ok": False, "motif", "pannes"} : une panne n'est jamais remplacée ici, l'appelant compose le repli et le dit.
    `photographique` : le médium demandé est une photographie (clause_de_medium) ; à défaut, déduit de `cible`
    (None ou « photo » : photographique). `interroger(systeme, message, modele) -> texte` est injectable (tests,
    appelant qui a son accès au modèle) ; il passe lui aussi par `memoire_gpu.avec_reprise`. `repos` : une
    animation suivra et la pose sera le repos du squelette ; la description ne joue pas l'action.
    """
    import memoire_gpu
    from lecture_demande import MODELE_SOUHAITE

    if photographique is None:
        photographique = cible in (None, "photo")
    dire = dire or (lambda m: print("PROGRESS:memoire:%s" % m, flush=True))
    injecte = interroger is not None
    if not injecte:
        interroger = _interroger_ollama
        try:
            from llm_disponible import resoudre_modele
            modele = resoudre_modele(MODELE_SOUHAITE, "texte", bavard=False)
        except Exception:  # noqa: BLE001 — sans résolveur, on tente le modèle souhaité
            modele = MODELE_SOUHAITE
    else:
        modele = MODELE_SOUHAITE
    systeme = _CONSIGNE_DESCRIPTION % (_POSE_VOULUE if pose_voulue else _POSE_VIDE)
    message = _message_description(lecture, pose_voulue, repos)
    # La validation dépend du médium (mots de photographie interdits hors photographie) : il fait partie de la clé,
    # et une description mémorisée est validée de nouveau avant d'être resservie (une description validée pour
    # « photo » n'est jamais resservie à « cel_2d », contre-preuve du 21/11/2026).
    cle = (modele, systeme, message, cible, photographique, repos)
    if not injecte and cle in _MEMO_DESCRIPTIONS:
        memo = dict(_MEMO_DESCRIPTIONS[cle])
        revalide, _raison = _valider_description(memo, lecture, pose_voulue, photographique, repos)
        if revalide is not None:
            return memo
        del _MEMO_DESCRIPTIONS[cle]
    pannes: list[str] = []

    def _demander(texte: str, nom: str) -> str:
        return str(memoire_gpu.avec_reprise(lambda: interroger(systeme, texte, nom), dire=dire))

    candidats = (modele,) + tuple(m for m in MODELES_LEGERS if m != modele)
    if not injecte:
        try:
            from llm_disponible import modeles_installes
            installes = set(modeles_installes())
        except Exception:  # noqa: BLE001
            installes = set()
        if installes:           # liste connue : seuls les replis présents sur la machine sont tentés
            candidats = (modele,) + tuple(m for m in MODELES_LEGERS if m != modele and m in installes)

    def _avec_replis(texte: str) -> tuple[str | None, str]:
        """Le modèle souhaité (avec reprise), puis les replis légers si la panne vient du serveur ou de la mémoire."""
        for nom in candidats:
            try:
                return _demander(texte, nom), nom
            except Exception as exc:  # noqa: BLE001 — chaque panne est gardée, mot pour mot
                pannes.append("%s : %s" % (nom, memoire_gpu.texte_d_une_erreur(exc)[:240]))
                if not (memoire_gpu.est_une_panne_de_serveur(exc)
                        or memoire_gpu.est_un_manque_de_memoire(memoire_gpu.texte_d_une_erreur(exc))):
                    break           # le serveur est injoignable ou la demande en cause : un autre modèle n'y peut rien
        return None, ""

    reponse, nom = _avec_replis(message)
    if reponse is None:
        return {"ok": False, "motif": "modèle de langage indisponible après reprise", "pannes": pannes}
    brut = _extraire_json(reponse)
    description, raison = _valider_description(brut, lecture, pose_voulue, photographique, repos)
    # Seule la description du SUJET doit être fondée (voir FONDEMENT DE LA DESCRIPTION) ; les citations de la
    # première réponse comptent déjà.
    ajouts = (ajouts_non_fondes(description["sujet_en"], lecture, (brut or {}).get("fondements"))
              if description else [])
    if description is None or ajouts:
        # Une seule correction, la règle enfreinte nommée (même loi que lecture_demande). Un mot que le contrat ne
        # porte pas est renvoyé au modèle : le retirer, ou citer le mot exact de la demande qu'il traduit.
        if description is None:
            consigne = raison
        else:
            consigne = ("sujet_en emploie des mots que la lecture de la demande ne porte pas (%s). Retire chacun que la "
                        "demande ne dit pas ; s'il traduit un mot de la demande, garde-le et cite ce mot dans "
                        "\"fondements\": {\"<mot anglais>\": \"<mot exact de la demande>\"}" % ", ".join(ajouts))
        correction = ("%s\n\n---\nTa réponse précédente était : %s\nElle ne respecte pas la consigne : %s. Rends le "
                      "JSON corrigé." % (message, reponse.strip()[:600], consigne))
        corrige, raison_corrigee, brut_corrige = None, "", None
        try:
            reponse_corrigee = _demander(correction, nom)
            brut_corrige = _extraire_json(reponse_corrigee)
            corrige, raison_corrigee = _valider_description(brut_corrige, lecture, pose_voulue, photographique, repos)
        except Exception as exc:  # noqa: BLE001
            pannes.append("%s : %s" % (nom, memoire_gpu.texte_d_une_erreur(exc)[:240]))
            raison_corrigee = "panne pendant la correction"
        if corrige is not None:
            description, raison = corrige, ""
            ajouts = ajouts_non_fondes(corrige["sujet_en"], lecture, (brut_corrige or {}).get("fondements"))
        elif description is None:
            raison = raison_corrigee or raison
        # sinon : la correction a échoué, la première description (valide) reste, avec ses ajouts non fondés
    if description is None:
        return {"ok": False, "motif": "réponse du modèle %s hors consigne : %s" % (nom, raison), "pannes": pannes}
    resultat = {"ok": True, **description, "source": "llm", "modele": nom, "pannes": pannes}
    if ajouts:
        resultat["ajouts_non_fondes"] = ajouts
    if not injecte:
        _MEMO_DESCRIPTIONS[cle] = dict(resultat)
    return resultat


def _sujet_du_contrat(lecture: dict) -> str:
    """Le sujet en anglais tel que le contrat le porte : sujet_en, sinon les natures anglaises, sinon le sujet lu."""
    sujet_en = " ".join(str(lecture.get("sujet_en") or "").split())
    if sujet_en:
        return sujet_en
    natures = [str(s.get("nature_en") or "").strip() for s in (lecture.get("sujets") or []) if isinstance(s, dict)]
    natures = [n for n in natures if n]
    return ", ".join(natures) or " ".join(str(lecture.get("sujet") or lecture.get("demande") or "").split())


def _action_du_contrat(lecture: dict) -> str:
    """L'action telle que le contrat la porte : les mouvement_en des sujets, sinon le mouvement lu (mots exacts)."""
    actions = [str(s.get("mouvement_en") or "").strip() for s in (lecture.get("sujets") or []) if isinstance(s, dict)]
    actions = [a for a in actions if a]
    mots = mouvement_du_contrat(lecture)
    if actions:
        return "; ".join(actions) + (" (« %s »)" % mots if mots else "")
    return "« %s »" % mots if mots else ""


def _cadrage_du_contrat(lecture: dict, cadrage: str | None) -> str | None:
    """head_closeup | bust_portrait | None : l'appelant (photo analysée) d'abord, sinon le cadrage lu dans la demande."""
    if cadrage in ("head_closeup", "bust_portrait"):
        return cadrage
    lus = {s.get("cadrage") for s in (lecture.get("sujets") or []) if isinstance(s, dict)}
    return "bust_portrait" if "buste" in lus else None


def composer_prompt_reference(lecture: dict, *, animation_appliquee: bool, repos: str, cadrage: str | None = None,
                              objet_isole: bool = False, interroger=None, dire=None) -> dict:
    """Prompt de l'image de référence, composé d'un seul chemin depuis le contrat de lecture.

    `animation_appliquee` : une animation sera appliquée au modèle (l'appelant a un mouvement pour le rig).
    `repos` : les repères de pose de repos du pipeline (aurora_3d_pipeline.REST_POSE_CUES).
    Rend {"prompt": texte, "audit": {...}} ; l'audit dit d'où vient chaque partie et toute panne du modèle.
    """
    from universal_style_engine import clause_de_medium

    if not (isinstance(lecture, dict) and lecture.get("source") == "llm"):
        raise ValueError("composer_prompt_reference exige une lecture de la demande valide (source « llm »)")
    corps = lecture.get("corps_articule") is True
    mouvement = mouvement_du_contrat(lecture)
    pose_d_action = bool(mouvement) and not animation_appliquee
    medium = clause_de_medium(lecture.get("style"))
    photographique = bool(medium.get("photographique"))
    fondement = fondement_du_contrat(lecture)
    description = decrire_sujet(lecture, pose_voulue=pose_d_action, cible=medium["cible"], interroger=interroger,
                                dire=dire, photographique=photographique, repos=bool(animation_appliquee))
    ajouts: list[str] = []
    if description["ok"]:
        sujet_en, pose_en = description["sujet_en"], description["pose_en"]
        source = {"source": "llm", "modele": description["modele"], "pannes": description["pannes"]}
        ajouts = list(description.get("ajouts_non_fondes") or [])
        if ajouts:
            source["ajouts_non_fondes"] = ajouts
    else:
        sujet_en, pose_en = _sujet_du_contrat(lecture), (_action_du_contrat(lecture) if pose_d_action else "")
        source = {"source": "contrat_seul", "motif": description["motif"], "pannes": description["pannes"]}
    vue = _cadrage_du_contrat(lecture, cadrage)

    # Pose : la référence montre ce que le modèle 3D doit porter. La pose ne demande jamais ce que le cadrage coupe
    # (contre-preuves du 21/11/2026) : un buste ou un gros plan de la tête n'a ni membres lisibles ni objets tenus
    # « entièrement visibles » ; la pose s'y limite à ce que le cadre montre.
    coupe = vue in ("head_closeup", "bust_portrait")
    if corps and animation_appliquee and not coupe:
        pose, nature_pose = str(repos).strip().rstrip("."), "repos_de_rig"
    elif corps and animation_appliquee:
        # une animation suivra : le haut du corps au repos, de face, sans action (les repères de repos parlent du
        # corps entier, que ce cadrage ne montre pas)
        pose, nature_pose = "at rest before any movement starts, facing forward, no action, no motion blur", "repos_cadre"
    elif corps and pose_d_action and not coupe:
        pose = ("captured in the middle of the requested action: %s; every object the action involves is held "
                "and fully visible, the limbs readable and clearly separated from the body" % pose_en)
        nature_pose = "action"
    elif corps and pose_d_action:
        pose = "captured in the middle of the requested action, as far as the framing shows it: %s" % pose_en
        nature_pose = "action_cadree"
    elif corps and not coupe:
        pose, nature_pose = "the limbs readable and clearly separated from the body", "naturelle"
    elif corps:
        pose, nature_pose = "", "cadree"
    elif animation_appliquee and mouvement:
        # contrat de lecture : le sujet « dans l'état où il se trouve AVANT que le mouvement commence »
        pose, nature_pose = "shown in its initial state, before the requested movement starts", "etat_initial"
    elif pose_d_action:
        pose, nature_pose = "shown during the requested action: %s" % pose_en, "action"
    else:
        pose, nature_pose = "", "aucune"

    # Cadrage : le sujet entier (la reconstruction ne devine pas ce qui sort du cadre), ou le cadrage demandé.
    if vue == "head_closeup":
        cadre = "close-up framing of the head and shoulders, front view"
    elif vue == "bust_portrait":
        cadre = "bust framing from the head to the upper torso, without inventing legs, front view"
    elif nature_pose == "repos_de_rig":
        cadre = ""                       # les repères de repos disent déjà « full body … front view »
    elif corps:
        cadre = "the whole body visible from head to feet, three-quarter front view"
    else:
        cadre = "the whole subject visible and centered, nothing cropped, three-quarter view"
    nombre = len([s for s in (lecture.get("sujets") or []) if isinstance(s, dict)])
    if nombre >= 2:
        cadre = ", ".join(c for c in (cadre, "every one of the %d subjects described is present and complete" % nombre) if c)
    # Fond et exposition : cette image sert à TEXTURER. Un fond sombre a donné un atlas noir (mesure du 27/08 sur la
    # chaise : référence à 49/255, atlas à 1,2/255) ; un objet seul d'une scène n'emporte pas l'ambiance avec lui.
    fond = "isolated on a plain light neutral background, evenly and brightly lit, nothing in the frame besides the subject"
    if objet_isole:
        fond += (" and what it holds or wears: no prop, furniture or light source from the surrounding scene; the "
                 "scene lighting may tint the light but the background is never dark")
    # Nombre d'exemplaires (`exemplaires`, contrat v2 : « combien d'objets physiques distincts du sujet la demande veut
    # voir ») : la référence les montre tous, distincts, car la porte de référence refuse une image qui n'en montre
    # pas ce nombre (photo_rectifier.reference_trop_d_exemplaires). Contre-preuve du 21/11/2026 : « trois chaises en
    # bois », modèle en panne, composait « A wooden chair. » sans nombre.
    exemplaires = exemplaires_du_contrat(lecture)
    nombre_d_exemplaires = ("exactly %d distinct, complete exemplars of this subject in total, side by side, none "
                            "overlapping or hidden" % exemplaires) if exemplaires >= 2 else ""
    morceaux = [m.strip().rstrip(".") for m in (sujet_en, nombre_d_exemplaires, pose, medium["texte"], cadre, fond)
                if m and m.strip()]
    prompt = ". ".join(m[:1].upper() + m[1:] for m in morceaux) + "."
    audit = {
        "schema": SCHEMA_REFERENCE,
        "chemin": "contrat_de_lecture",
        "description": source,
        "medium": {"cible": medium["cible"], "source": medium["source"]},
        "pose": nature_pose,
        "animation_appliquee": bool(animation_appliquee),
        "cadrage": vue or ("corps_entier" if corps else "sujet_entier"),
        "exemplaires": exemplaires,
        # Les règles de cohérence sur le prompt entier ; les mots que le contrat emploie pour le sujet (« un
        # photographe ») n'en sont pas des consignes de rendu. Un mot de la description que ni la lecture ni une
        # citation vérifiée de la demande ne fonde est DIT ici : il reste dans le prompt (il peut traduire un mot de la
        # demande, ce qu'aucune table ne doit décider), mais le prompt n'est pas déclaré cohérent en silence.
        "contradictions": (contradictions_du_prompt(prompt, corps_articule=corps, cible=medium["cible"],
                                                    fondement=fondement, photographique=photographique)
                           + (["la description ajoute ce que ni la lecture de la demande ni une citation vérifiée de "
                               "la demande ne fondent (%s)" % ", ".join(ajouts)] if ajouts else [])),
    }
    return {"prompt": prompt, "audit": audit}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Aurora 3D faithful-scene prompt composer")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--subject-kind", default=None, dest="subject_kind")
    parser.add_argument("--motion-prompt", default=None, dest="motion_prompt")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

    out = compose_faithful_prompt(
        args.prompt, subject_kind=args.subject_kind,
        motion_prompt=args.motion_prompt,
    )
    if args.pretty:
        a = out["analysis"]
        sys.stdout.write(f"compound:   {a['compound']}\n")
        sys.stdout.write(f"identity:   {a['identity']}\n")
        sys.stdout.write(f"families:   {a['families']}\n")
        sys.stdout.write(f"applied:    {out['applied']}\n\n")
        sys.stdout.write("FLUX prompt:\n" + out["prompt"] + "\n")
    else:
        sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
