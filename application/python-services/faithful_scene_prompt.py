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
_FICTION_CONTEXT_RE = re.compile(
    r"\b(comic|comics|bd|manga|anime|s[ée]rie|series|film|movie|game|jeu|"
    r"franchise|marvel|dc\b|pokemon|zelda|final\s*fantasy|star\s*wars|"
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


# Offline fast-path gazetteer of SINGLE-NAME icons the two-token regex misses.
# This holds only NAMES (never appearances — the look comes from real-reference
# research), so it is a dictionary, not hardcoded data. Anything not here is
# confirmed by the local LLM (general mechanism, no list needed).
_KNOWN_ICONS = {
    "goldorak", "grendizer", "natsu", "lucy", "happy", "erza", "gray", "luffy", "naruto", "sasuke", "goku", "vegeta",
    "pikachu", "mario", "luigi", "sonic", "link", "zelda", "kirby", "batman", "superman",
    "spiderman", "ironman", "hulk", "thor", "wolverine", "deadpool", "gandalf", "yoda",
    "mickey", "megaman", "ichigo", "saitama", "gojo", "tanjiro", "totoro", "charizard",
    "bulbasaur", "sangoku", "gundam", "mazinger", "voltron", "optimus", "bumblebee",
    "shrek", "buzz", "woody", "elsa", "asuka", "eva", "goldrake",
    "homer", "bart", "marge", "lisa", "springfield", "magnolia",
    "zig", "sharko", "bernie", "oggy", "asterix", "obelix", "idefix",
    "tintin", "milou", "marsupilami", "gaston", "spirou", "fantasio", "titeuf",
    "spongebob", "patrick", "bugs", "daffy", "donald", "goofy", "dingo",
    "stitch", "simba", "minion", "minions", "gru", "rick", "morty", "bender",
    "scooby", "gumball", "rayman", "crash", "spyro", "cuphead", "garfield", "snoopy",
}


def _confirm_named_via_llm(word: str) -> dict | None:
    """Ask the local LLM whether `word` is a widely-recognized named character/
    celebrity. Returns {name: canonical, basis} or None. keep_alive:0 unloads the
    model so it never hogs the GPU needed by generation."""
    try:
        import os as _os
        import json as _json
        import urllib.request as _url
        model = _os.environ.get("AURORA_MOTION_LLM", "orcarouter/Qwen3.8-27B-Uncensored")
        q = (f"Is '{word}' the name of a widely-known fictional character, hero, robot, "
             f"mascot or real celebrity that a person would recognize on sight? "
             f'Reply ONLY strict JSON: {{"is_named": true|false, "canonical": '
             f'"<full canonical name and franchise, or empty>"}}.')
        body = _json.dumps({"model": model, "prompt": q, "stream": False,
                            "options": {"temperature": 0}, "keep_alive": 0}).encode()
        req = _url.Request("http://127.0.0.1:11434/api/generate", data=body,
                           headers={"Content-Type": "application/json"})
        with _url.urlopen(req, timeout=60) as r:
            out = _json.loads(r.read().decode()).get("response", "")
        a, b = out.find("{"), out.rfind("}")
        if a < 0 or b <= a:
            return None
        d = _json.loads(out[a:b + 1])
        if d.get("is_named"):
            raw_canonical = str(d.get("canonical") or "").strip()
            clean_name = re.split(r"[,;(\[]", raw_canonical)[0].strip() or word
            return {"name": clean_name, "basis": "named_identity"}
    except Exception:  # noqa: BLE001
        pass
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
    personne. Hors-ligne (Ollama injoignable), l'appelant retombe sur la liste.
    """
    cle = (prompt or "").strip().lower()
    if not cle:
        return None
    if cle in _MEMO_IDENTITE:
        return _MEMO_IDENTITE[cle]
    try:
        import json as _json
        import os as _os
        import urllib.request as _url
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
        body = _json.dumps({"model": modele, "prompt": q, "stream": False,
                            "options": {"temperature": 0}, "keep_alive": 0}).encode()
        req = _url.Request("http://127.0.0.1:11434/api/generate", data=body,
                           headers={"Content-Type": "application/json"})
        with _url.urlopen(req, timeout=float(_os.environ.get("AURORA_IDENTITE_TIMEOUT", "90"))) as r:
            out = _json.loads(r.read().decode()).get("response", "")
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
    except Exception:  # noqa: BLE001 — hors-ligne: on retombe sur la liste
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

    # 1. Repli: noms connus codes en dur, avec contexte d'oeuvre optionnel
    # (e.g. "Happy dans Fairy Tail", "Goldorak dans l'espace", "Luffy in One Piece")
    tokens = list(re.finditer(r"\b([A-ZÀ-Ý][\wÀ-ÿ'’-]{2,})\b", prompt))
    for m in tokens:
        tok = m.group(1)
        low = tok.lower()
        if low in _NAME_STOPWORDS:
            continue
        if low in _KNOWN_ICONS:
            rest = prompt[m.end():]
            franchise_match = re.search(
                r"\b(?:dans\s+la\s+|dans\s+l['’]?|dans\s+le\s+|dans\s+les\s+|dans\s+|de\s+la\s+|de\s+l['’]?|des\s+|du\s+|de\s+|d['’]|in\s+the\s+|in\s+|from\s+the\s+|from\s+|of\s+the\s+|of\s+)([A-ZÀ-Ý][\wÀ-ÿ'’._-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’._-]+)*)",
                rest,
                re.IGNORECASE,
            )
            if franchise_match:
                raw_franchise = franchise_match.group(1).strip()
                stop = re.search(r"\s+(?:avec|sans|sur|sous|qui|afin|pour|en|posant|debout|assis|portant|tenant|with|on|in|holding|posing)\b", raw_franchise, re.IGNORECASE)
                franchise = raw_franchise[:stop.start()].strip(" ,.;:!?") if stop else raw_franchise.strip(" ,.;:!?")
                franchise = " ".join(franchise.split()[:4])
                return {
                    "name": f"{tok} {franchise}",
                    "character": tok,
                    "franchise": franchise,
                    "basis": "named_identity",
                }
            return {"name": tok, "basis": "named_identity"}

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
