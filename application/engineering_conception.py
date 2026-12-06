"""Conception d'ingénieur, en amont du moteur d'assemblages : de la demande à un dossier complet et vérifié.

Aurora fait ici le travail d'un bureau d'études, seule, avec son modèle local et des outils de calcul natifs :

1. Cahier des charges. Le modèle local lit la demande en fonctions techniques chiffrées (`lire_cahier_des_charges`).
   Chaque grandeur écrite dans la demande (« 25 km/h », « 2 kg », « 30 min ») doit se retrouver, convertie, dans le
   cahier : sinon l'écart chiffré lui est renvoyé (`verifier_cahier_fidele`), comme le fait le vérificateur de lecture.
2. Dimensionnement. Chaque fonction est dimensionnée par ses lois physiques sur tout le catalogue de composants réels
   (`engineering_dimensionnement`), avec bouclage de la masse : la masse des composants choisis change les efforts, qui
   changent les composants, jusqu'à stabilité à 1 %.
3. Énergie et électricité. Fenêtre de tension du bus, batterie (ou alimentation secteur) la plus légère qui tient
   l'autonomie et le courant de crête, rails régulés, pilotes de moteurs, commande (microcontrôleur ou contrôleur de vol)
   avec attribution des broches, protection, sections de fils (intensité admissible et chute de tension), connecteurs.
4. Dossier. Nomenclature à références réelles et sources, calculs avec formules, vérifications chiffrées, articles écartés
   et pourquoi, gamme de montage électrique et essais, contraintes pour la structure et l'habillage.
5. Passage au moteur d'assemblages. Les composants dimensionnés sont imposés à la lecture mécanique (enveloppes, trous,
   quantités : `consigne_pour_lecture`, `ecarts_composants`), puis la masse de la structure réellement conçue revient
   dans le dimensionnement (`reboucler_masse`) : si un critère ne tient plus, la conception est refaite.

Rien n'est propre à un sujet : les mêmes lois servent pour un drone, un robot, une trottinette ou une machine.
"""
from __future__ import annotations

import json
import os
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable

from application import engineering_catalogue as cat
from application import engineering_dimensionnement as dim

SCHEMA_CDC = "aurora.cahier-des-charges.v1"
TYPES_FONCTION = tuple(dim.DIMENSIONNEURS)
COMMANDES = ("autonome", "telecommande", "wifi", "bluetooth", "aucune")
MESURES = sorted({c["mesure"] for c in cat.CAPTEURS} | {m for c in cat.CAPTEURS for m in c.get("autres_mesures", [])})
INTERFACES = sorted({i["role"] for i in cat.INTERFACES})

PARAMETRES_FONCTION = {
    "vol_multirotor": {"nombre_rotors": "integer", "diametre_helice_max_pouces": "number", "poussee_poids_min": "number",
                       "autonomie_min": "number", "charge_utile_kg": "number"},
    "roulage": {"nombre_roues": "integer", "roues_motrices": "integer", "diametre_roue_mm": "number", "vitesse_max_m_s": "number",
                "pente_max_deg": "number", "acceleration_m_s2": "number", "sol": "string", "autonomie_min": "number"},
    "translation": {"course_mm": "number", "charge_kg": "number", "orientation": "string", "vitesse_mm_s": "number",
                    "precision_mm": "number", "force_N": "number", "quantite": "integer"},
    "articulation": {"nombre_axes": "integer", "portee_mm": "number", "charge_kg": "number", "vitesse_deg_s": "number",
                     "precision_mm": "number", "quantite": "integer"},
    "prehension": {"force_N": "number", "ouverture_mm": "number", "bras_levier_mm": "number", "quantite": "integer"},
    "rotation_continue": {"couple_Nm": "number", "vitesse_tr_min": "number", "puissance_W": "number", "quantite": "integer"},
    "pompage": {"debit_l_min": "number", "hauteur_m": "number", "quantite": "integer"},
    "eclairage": {"nombre_led": "integer"},
    "locomotion_pattes": {"nombre_pattes": "integer", "hauteur_mm": "number", "vitesse_marche_m_s": "number",
                          "articulations_par_patte": "integer", "hauteur_marche_mm": "number", "longueur_patte_mm": "number",
                          "autonomie_min": "number"},
}

def _schema_fonction(t: str) -> dict[str, Any]:
    """Une fonction d'un type donné n'admet que les paramètres de ce type : un paramètre d'une autre fonction (ou de
    premier niveau) ne peut pas s'y glisser."""
    return {"type": "object", "properties": {
        "id": {"type": "string"}, "type": {"type": "string", "enum": [t]}, "description": {"type": "string"},
        "citation": {"type": "string"},
        "parametres": {"type": "object", "properties": {k: {"type": v} for k, v in PARAMETRES_FONCTION[t].items()},
                       "additionalProperties": False}},
        "required": ["id", "type", "description", "citation", "parametres"], "additionalProperties": False}


# champs de premier niveau : tous requis, à null quand la demande ne les fixe pas et qu'aucune hypothèse n'est utile —
# le modèle doit se prononcer sur chacun au lieu de laisser la valeur dans le texte ou dans une fonction
CHAMPS_PREMIER_NIVEAU = {
    "charge_utile_kg": {"type": ["number", "null"]},
    "masse_max_kg": {"type": ["number", "null"]},
    "dimensions_max_mm": {"type": ["array", "null"], "items": {"type": "number"}},
    "autonomie_min": {"type": ["number", "null"]},
    "alimentation": {"type": ["string", "null"], "enum": ["batterie", "secteur", None]},
    "environnement": {"type": ["string", "null"], "enum": ["interieur", "exterieur", "humide", "eau", None]},
    "commande": {"type": ["string", "null"], "enum": list(COMMANDES) + [None]},
}

SCHEMA_JSON: dict[str, Any] = {
    "type": "object",
    "properties": {
        "projet": {"type": "boolean"},
        "titre": {"type": "string"},
        "besoin": {"type": "string"},
        **CHAMPS_PREMIER_NIVEAU,
        "fonctions": {"type": "array", "items": {"anyOf": [_schema_fonction(t) for t in TYPES_FONCTION]}},
        "capteurs": {"type": "array", "items": {"type": "object", "properties": {
            "mesure": {"type": "string", "enum": MESURES}, "quantite": {"type": "integer"}, "portee_m": {"type": "number"},
            "raison": {"type": "string"}}, "required": ["mesure", "raison"]}},
        "interfaces": {"type": "array", "items": {"type": "string", "enum": INTERFACES}},
        "vision": {"type": "boolean"},
        "hypotheses": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["projet", "titre", "besoin", *CHAMPS_PREMIER_NIVEAU, "fonctions", "hypotheses"],
}

CONSIGNE = (
    "Tu es ingénieur système. On te donne la demande d'un projet. Écris son CAHIER DES CHARGES fonctionnel chiffré : ce "
    "que l'objet doit faire, avec quelles performances, sous quelles contraintes. Tu ne choisis AUCUN composant : des "
    "outils de calcul dimensionneront moteurs, batteries et électronique à partir de tes chiffres.\n"
    "Fonctions techniques (une entrée par fonction, type parmi : " + ", ".join(TYPES_FONCTION) + ") et leurs paramètres :\n"
    + "\n".join(f"- {t} : " + ", ".join(PARAMETRES_FONCTION[t]) for t in TYPES_FONCTION) + "\n"
    "vol_multirotor = voler sur hélices (drone) ; roulage = se déplacer sur roues (vitesse_max_m_s en m/s, pente_max_deg, "
    "sol parmi dur, interieur, tapis, gravier, herbe, terre, sable, neige) ; translation = déplacer une charge en ligne "
    "droite (axe de machine, ascenseur, table élévatrice : orientation horizontale ou verticale) ; articulation = bras "
    "articulé (nombre_axes, portee_mm, charge_kg à saisir au bout) ; prehension = pince ; rotation_continue = faire "
    "tourner (tambour, ventilateur, broyeur, plateau) ; pompage = déplacer un liquide ; eclairage = lumière ; locomotion_pattes = marcher sur pattes (robot humanoïde : "
    "nombre_pattes 2, hauteur_mm = taille debout ; quadrupède : 4, hauteur_mm = hauteur du dos ; hauteur_marche_mm s'il "
    "doit monter des marches). Les bras d'un robot sont une fonction articulation (quantite 2 pour deux bras), ses mains "
    "une fonction prehension.\n"
    "Règles :\n"
    "- CHAQUE grandeur chiffrée de la demande va dans le champ qui la porte, convertie dans l'unité du champ (km/h → m/s, "
    "heures → minutes, cm → mm, g → kg). N'en oublie aucune et n'en change aucune.\n"
    "- Ce que la demande ne chiffre pas mais qu'un ingénieur doit fixer (vitesse d'un robot d'intérieur, pente, autonomie "
    "raisonnable pour l'usage) : choisis une valeur réaliste pour l'usage décrit et écris-la dans hypotheses avec sa raison.\n"
    "- autonomie_min en minutes ; charge_utile_kg = ce que l'objet transporte en plus de lui-même. Ces champs de premier "
    "niveau (charge_utile_kg, masse_max_kg, dimensions_max_mm, autonomie_min, alimentation, environnement, commande) "
    "sont TOUJOURS écrits : la valeur de la demande, sinon ton hypothèse, sinon null.\n"
    "- citation de chaque fonction = les mots EXACTS de la demande qui l'exigent. Une fonction que tu ajoutes de toi-même "
    "(utile mais non demandée : stabilisateur, éclairage d'appoint…) a une citation vide : elle sera gardée seulement si "
    "le projet reste conforme avec elle, sinon proposée en option.\n"
    "- Une fonction ne porte que SES paramètres (liste ci-dessus) ; n'écris pas un paramètre à 0 pour le remplir : "
    "omets-le. N'invente aucune limite que la demande n'impose pas (diamètre d'hélice maximal, masse maximale, "
    "dimensions) : le dimensionnement choisit lui-même.\n"
    "- capteurs : chaque mesure nécessaire au fonctionnement (éviter les obstacles → distance ; se repérer → position "
    "ou cartographie ; stabiliser → orientation), avec la raison. Un drone a déjà sa centrale inertielle dans son "
    "contrôleur de vol : n'ajoute orientation que pour un autre engin.\n"
    "- interfaces : ce que l'utilisateur voit ou touche (ecran, bouton, son, led…). vision true si l'objet doit "
    "reconnaître des images.\n"
    "- commande : autonome (décide seul), telecommande (radio), wifi ou bluetooth (téléphone), aucune.\n"
    "- projet vaut false si la demande ne décrit pas un objet technique à concevoir (personnage, paysage, sculpture).\n"
    "Réponds uniquement par le JSON."
)


# --------------------------------------------------------------------------- grandeurs de la demande

def _sans_accents(t: str) -> str:
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()


# unité lue → (grandeur, facteur vers l'unité canonique). Canoniques : kg, m/s, min, mm, deg, N, N·m, W, V, mAh, L/min, tr/min.
UNITES = [
    (r"km\s*/\s*h|kmh|km/h", "vitesse", 1 / 3.6), (r"m\s*/\s*s", "vitesse", 1.0), (r"mm\s*/\s*s", "vitesse", 0.001),
    (r"cm\s*/\s*s", "vitesse", 0.01),
    (r"kg\s*\.?\s*cm", "couple", cat.KGCM), (r"n\s*\.?\s*m|nm", "couple", 1.0),
    (r"kg|kilos?|kilogrammes?", "masse", 1.0), (r"g|grammes?", "masse", 0.001), (r"t|tonnes?", "masse", 1000.0),
    (r"h|heures?", "duree", 60.0), (r"min|minutes?|mn", "duree", 1.0), (r"s|secondes?", "duree", 1 / 60),
    (r"mm|millimetres?", "longueur", 1.0), (r"cm|centimetres?", "longueur", 10.0), (r"m|metres?", "longueur", 1000.0),
    (r"pouces?|\"|inch(?:es)?", "pouces", 1.0),
    (r"°|degres?|deg", "angle", 1.0), (r"%", "pourcent", 1.0),
    (r"kn", "force", 1000.0), (r"n|newtons?", "force", 1.0),
    (r"kw", "puissance", 1000.0), (r"w|watts?", "puissance", 1.0), (r"v|volts?", "tension", 1.0),
    (r"mah", "capacite", 1.0), (r"ah", "capacite", 1000.0),
    (r"l\s*/\s*min", "debit", 1.0), (r"l\s*/\s*h", "debit", 1 / 60),
    (r"tr\s*/\s*min|rpm|tours?\s*/\s*min", "rotation", 1.0),
]
_NOMBRE = r"(\d+(?:[.,]\d+)?)"


def grandeurs_de_demande(demande: str) -> list[dict[str, Any]]:
    """Grandeurs chiffrées écrites dans la demande, converties dans l'unité canonique de leur grandeur."""
    t = _sans_accents(demande)
    out, pris = [], []
    for motif, grandeur, facteur in UNITES:
        for m in re.finditer(_NOMBRE + r"\s*(?:" + motif + r")(?![a-z])", t):
            if any(a <= m.start() < b for a, b in pris):
                continue
            pris.append((m.start(), m.end()))
            v = float(m.group(1).replace(",", "."))
            out.append({"texte": m.group(0).strip(), "grandeur": grandeur, "valeur": v * facteur, "position": m.start()})
    return sorted(out, key=lambda g: g["position"])


# grandeur canonique → champs du cahier qui peuvent la porter, avec le facteur canonique → unité du champ
CHAMPS = {
    "vitesse": [("vitesse_max_m_s", 1.0), ("vitesse_marche_m_s", 1.0), ("vitesse_mm_s", 1000.0)],
    "masse": [("charge_utile_kg", 1.0), ("masse_max_kg", 1.0), ("charge_kg", 1.0)],
    "duree": [("autonomie_min", 1.0)],
    "longueur": [("course_mm", 1.0), ("portee_mm", 1.0), ("diametre_roue_mm", 1.0), ("dimensions_max_mm", 1.0),
                 ("precision_mm", 1.0), ("ouverture_mm", 1.0), ("hauteur_m", 0.001), ("bras_levier_mm", 1.0),
                 ("hauteur_mm", 1.0), ("hauteur_marche_mm", 1.0), ("longueur_patte_mm", 1.0)],
    "pouces": [("diametre_helice_max_pouces", 1.0)],
    "angle": [("pente_max_deg", 1.0), ("vitesse_deg_s", 1.0)],
    "pourcent": [("pente_max_deg", None)],
    "force": [("force_N", 1.0)],
    "couple": [("couple_Nm", 1.0)],
    "puissance": [("puissance_W", 1.0)],
    "debit": [("debit_l_min", 1.0)],
    "rotation": [("vitesse_tr_min", 1.0)],
}


def _valeurs_du_cahier(cdc: dict[str, Any]) -> dict[str, list[float]]:
    vals: dict[str, list[float]] = {}

    def ajouter(k, v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            vals.setdefault(k, []).append(float(v))
        elif isinstance(v, list):
            for x in v:
                ajouter(k, x)
    for k, v in cdc.items():
        ajouter(k, v)
    for f in cdc.get("fonctions") or []:
        for k, v in (f.get("parametres") or {}).items():
            ajouter(k, v)
    for c in cdc.get("capteurs") or []:
        ajouter("portee_m", c.get("portee_m"))
    return vals


# choix que le dimensionnement sait faire seul (valeur par défaut ou exploration) et limites qui restreignent le
# catalogue : gardés seulement si la demande les dit ; inventés, ils fermeraient des solutions sans raison
CHOIX_DU_DIMENSIONNEMENT = {"nombre_rotors", "poussee_poids_min", "diametre_helice_max_pouces", "nombre_roues",
                            "roues_motrices", "articulations_par_patte"}
LIMITES_DE_PREMIER_NIVEAU = {"masse_max_kg", "dimensions_max_mm"}
_NOMBRES_EN_LETTRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
                       "neuf": 9, "dix": 10, "onze": 11, "douze": 12}


def _nombres_de_demande(demande: str) -> list[float]:
    t = _sans_accents(demande)
    # nombres nus seulement : « 4 minutes » est une durée, pas un nombre de rotors
    pris = [(g["position"], g["position"] + len(g["texte"])) for g in grandeurs_de_demande(demande)]
    vals = [float(m.group(0).replace(",", ".")) for m in re.finditer(r"\d+(?:[.,]\d+)?", t)
            if not any(a <= m.start() < b for a, b in pris)]
    vals += [float(v) for m, v in _NOMBRES_EN_LETTRES.items() if re.search(rf"\b{m}\b", t)]
    return vals


def _trace_dans_demande(champ: str, v: Any, demande: str) -> bool:
    """La valeur v du champ vient-elle de la demande ? grandeur chiffrée convertie dans l'unité du champ, ou nombre
    écrit (chiffres ou lettres), éventuellement dans l'unité d'un voisin (« 40 × 35 × 30 cm »)."""
    if isinstance(v, list):
        return any(_trace_dans_demande(champ, x, demande) for x in v)      # une dimension donnée suffit
    if isinstance(v, str):
        return _sans_accents(v) in _sans_accents(demande)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return False
    for g in grandeurs_de_demande(demande):
        for c, fac in CHAMPS.get(g["grandeur"], []):
            if c == champ and fac is not None and abs(g["valeur"] * fac - v) <= 0.03 * max(abs(v), 1e-6):
                return True
    return any(abs(n * fac - v) <= 1e-6 * max(abs(v), 1.0) for n in _nombres_de_demande(demande) for fac in (1.0, 10.0, 1000.0))


def ajuster_a_la_demande(demande: str, cdc: dict[str, Any]) -> list[str]:
    """Le cahier rendu fidèle à la demande, sans le modèle, là où il n'y a pas d'ambiguïté :
    - un choix de dimensionnement ou une limite que la demande ne dit pas est retiré (le calcul choisit) ;
    - une durée de la demande qu'aucun champ ne porte devient l'autonomie (seul champ de durée) ; une masse devient la
      masse maximale si la demande la dit maximale, sinon la charge de l'unique bras ou axe qui n'en a pas, sinon la
      charge utile.
    Rend les corrections faites (aussi notées dans les hypothèses)."""
    faites = []
    for k in list(LIMITES_DE_PREMIER_NIVEAU & set(cdc)):
        if not _trace_dans_demande(k, cdc[k], demande):
            faites.append(f"{k} = {cdc.pop(k)} retiré : la demande n'impose pas cette limite")
    for f in cdc.get("fonctions") or []:
        p = f.get("parametres") or {}
        for k in [k for k in p if k in CHOIX_DU_DIMENSIONNEMENT]:
            if not _trace_dans_demande(k, p[k], demande):
                faites.append(f"{f.get('id')}.{k} = {p.pop(k)} retiré : laissé au dimensionnement")
    t = _sans_accents(demande)
    # « porte 5 kg avec ses deux bras » : la charge est partagée, pas portée par chaque bras (sauf « chaque », « par »)
    total = cdc.get("charge_utile_kg")
    if total and not re.search(r"\bchaque\b|\bchacun|\bpar (bras|main|axe|pince)", t):
        for f in cdc.get("fonctions") or []:
            p = f.get("parametres") or {}
            q = int(p.get("quantite") or 1)
            if q > 1 and p.get("charge_kg") and abs(float(p["charge_kg"]) - float(total)) <= 1e-6 * max(float(total), 1.0):
                p["charge_kg"] = float(total) / q
                faites.append(f"{f.get('id')}.charge_kg : {total:g} kg partagés entre {q} → {p['charge_kg']:g} kg chacun")
    vals = _valeurs_du_cahier(cdc)
    for g in grandeurs_de_demande(demande):
        if g["grandeur"] not in ("duree", "masse"):
            continue
        if any(abs(v - g["valeur"] * fac) <= 0.03 * max(g["valeur"] * fac, 1e-6)
               for c, fac in CHAMPS[g["grandeur"]] for v in vals.get(c, [])):
            continue
        if g["grandeur"] == "duree":
            if "autonomie_min" not in cdc:
                cdc["autonomie_min"] = round(g["valeur"], 3)
                faites.append(f"« {g['texte']} » de la demande porté en autonomie_min = {cdc['autonomie_min']:g}")
            continue
        autour = t[max(0, g["position"] - 30):g["position"] + len(g["texte"]) + 12]
        if re.search(r"max|pes|poids|masse|au plus|ne depasse", autour):
            if "masse_max_kg" not in cdc:
                cdc["masse_max_kg"] = g["valeur"]
                faites.append(f"« {g['texte']} » de la demande porté en masse_max_kg = {g['valeur']:g}")
            continue
        bras = [f for f in cdc.get("fonctions") or [] if f.get("type") in ("articulation", "translation")
                and "charge_kg" not in (f.get("parametres") or {})]
        if len(bras) == 1 and "charge_utile_kg" not in cdc:
            bras[0].setdefault("parametres", {})["charge_kg"] = g["valeur"]
            faites.append(f"« {g['texte']} » de la demande porté en {bras[0].get('id')}.charge_kg = {g['valeur']:g}")
        elif "charge_utile_kg" not in cdc:
            cdc["charge_utile_kg"] = g["valeur"]
            faites.append(f"« {g['texte']} » de la demande porté en charge_utile_kg = {g['valeur']:g}")
    cdc.setdefault("hypotheses", []).extend(faites)
    return faites


def verifier_cahier_fidele(demande: str, cdc: dict[str, Any]) -> list[str]:
    """Écarts : grandeurs de la demande qu'aucun champ du cahier ne porte (à 3 % près, conversion faite)."""
    vals = _valeurs_du_cahier(cdc)
    ecarts = []
    for g in grandeurs_de_demande(demande):
        if g["grandeur"] in ("tension", "capacite"):
            continue        # une tension ou une capacité demandée contraint le choix de batterie : vérifiée au dimensionnement
        trouve = False
        for champ, facteur in CHAMPS.get(g["grandeur"], []):
            for v in vals.get(champ, []):
                attendu = g["valeur"] * facteur if facteur is not None else math.degrees(math.atan(g["valeur"] / 100.0))
                if g["grandeur"] == "pourcent" and abs(v - g["valeur"]) <= 0.03 * max(1.0, g["valeur"]):
                    attendu = v       # pente lue en % recopiée telle quelle : refusée plus bas (unité fausse)
                    trouve = False
                    break
                if abs(v - attendu) <= 0.03 * max(abs(attendu), 1e-6) + 1e-6:
                    trouve = True
                    break
            if trouve:
                break
        if g["grandeur"] == "longueur" and not trouve:
            # une longueur en mètres peut aussi être une portée de capteur ou une hauteur de pompage
            trouve = any(abs(v - g["valeur"] / 1000.0) <= 0.03 * g["valeur"] / 1000.0 for v in vals.get("portee_m", []) + vals.get("hauteur_m", []))
        if not trouve and g["grandeur"] in CHAMPS:
            champs = ", ".join(c for c, _ in CHAMPS[g["grandeur"]][:4])
            if g["grandeur"] == "pourcent":
                ecarts.append(f"« {g['texte']} » est une pente : écris pente_max_deg = atan({g['valeur']:g} / 100) = "
                              f"{math.degrees(math.atan(g['valeur'] / 100)):.1f}°")
            else:
                cible = CHAMPS[g["grandeur"]][0]
                ecarts.append(f"« {g['texte']} » de la demande n'apparaît dans aucun champ ({champs}…) : par exemple "
                              f"{cible[0]} = {g['valeur'] * cible[1]:g}")
    return ecarts


# paramètre écrit dans une fonction qui ne le porte pas, et qui a un équivalent de premier niveau
VERS_PREMIER_NIVEAU = {"charge_kg": "charge_utile_kg", "charge_utile_kg": "charge_utile_kg", "autonomie_min": "autonomie_min",
                       "masse_max_kg": "masse_max_kg", "dimensions_max_mm": "dimensions_max_mm"}


def _replacer_parametre(cdc: dict[str, Any], par_type: dict[str, list[dict[str, Any]]], f: dict[str, Any], k: str,
                        v: Any) -> str | None:
    """Un paramètre égaré n'est ni refusé en boucle ni perdu : vide (null, 0, "") il est retiré ; sinon il va là où il a
    un sens sans ambiguïté — au premier niveau s'il en a un équivalent libre, dans l'unique fonction du type qui le
    porte. Sinon il est retiré et noté dans les hypothèses ; si la demande le chiffrait, le contrôle de fidélité le
    redemandera. Rend un écart seulement pour une valeur illisible."""
    if v is None or v == "" or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0):
        return None
    if k in VERS_PREMIER_NIVEAU and VERS_PREMIER_NIVEAU[k] not in cdc:
        cdc[VERS_PREMIER_NIVEAU[k]] = v
        cdc["hypotheses"].append(f"{k} = {v} écrit dans la fonction {f.get('id')} : porté au cahier ({VERS_PREMIER_NIVEAU[k]})")
        return None
    porteurs = [t for t, ps in PARAMETRES_FONCTION.items() if k in ps and t != f["type"]]
    cibles = [g for t in porteurs for g in par_type.get(t, []) if k not in (g.get("parametres") or {})]
    if len(cibles) == 1:
        cibles[0].setdefault("parametres", {})[k] = v
        cdc["hypotheses"].append(f"{k} = {v} écrit dans la fonction {f.get('id')} : déplacé vers {cibles[0].get('id')}")
        return None
    cdc["hypotheses"].append(f"{k} = {v} ignoré : ce n'est pas un paramètre de {f['type']}")
    return None


def normaliser_cahier(cdc: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Cahier validé et complété, ou ErreurCahier avec les écarts de contrat."""
    ecarts = []
    if not isinstance(cdc, dict):
        raise ErreurCahier("la réponse n'est pas un objet")
    out = json.loads(json.dumps(cdc))
    # null = « la demande ne le fixe pas » : la clé disparaît, les valeurs par défaut du dimensionnement s'appliquent
    for k in [k for k, v in out.items() if v is None]:
        del out[k]
    out.setdefault("hypotheses", [])
    if not isinstance(out["hypotheses"], list):
        out["hypotheses"] = [str(out["hypotheses"])]
    fonctions = out.get("fonctions")
    par_type: dict[str, list[dict[str, Any]]] = {}
    for f in fonctions or []:
        if isinstance(f, dict) and f.get("type") in TYPES_FONCTION:
            par_type.setdefault(f["type"], []).append(f)
    if out.get("projet") is not False and not fonctions:
        ecarts.append("fonctions vide : décris au moins une fonction technique")
    ids = set()
    for i, f in enumerate(fonctions or []):
        if not isinstance(f, dict):
            ecarts.append(f"fonctions[{i}] n'est pas un objet")
            continue
        t = f.get("type")
        if t not in TYPES_FONCTION:
            ecarts.append(f"fonctions[{i}].type « {t} » inconnu (valeurs : {', '.join(TYPES_FONCTION)})")
            continue
        f.setdefault("id", f"{t}_{i + 1}")
        if f["id"] in ids:
            f["id"] = f"{f['id']}_{i + 1}"
        ids.add(f["id"])
        params = f.get("parametres") or {}
        if not isinstance(params, dict):
            ecarts.append(f"fonctions[{i}].parametres n'est pas un objet")
            params = {}
        for k in [k for k in params if k not in PARAMETRES_FONCTION[t]]:
            ecart = _replacer_parametre(out, par_type, f, k, params.pop(k))
            if ecart:
                ecarts.append(f"fonctions[{i}] ({t}) : {ecart}")
        for k in [k for k, v in params.items() if v is None]:
            del params[k]
        for k, v in list(params.items()):
            if k in PARAMETRES_FONCTION[t] and PARAMETRES_FONCTION[t][k] in ("number", "integer"):
                try:
                    params[k] = float(v) if PARAMETRES_FONCTION[t][k] == "number" else int(round(float(v)))
                except (TypeError, ValueError):
                    ecarts.append(f"fonctions[{i}].parametres.{k} = {v!r} n'est pas un nombre")
        f["parametres"] = params
    if "dimensions_max_mm" in out:
        _normaliser_dimensions(out, ecarts)
    if out.get("alimentation") not in (None, "batterie", "secteur"):
        ecarts.append(f"alimentation « {out.get('alimentation')} » : batterie ou secteur")
    if ecarts:
        raise ErreurCahier(" ; ".join(ecarts))
    return out, ecarts


def _normaliser_dimensions(out: dict[str, Any], ecarts: list[str]) -> None:
    """Enveloppe maximale [x, y, z] en mm. Une cote nulle, négative ou vide n'est pas une limite : la demande ne la fixe
    pas (« 15 × 15 cm » ne dit rien de la hauteur). Les cotes étant positionnelles, on garde les cotes positives jusqu'à
    la première cote non fixée ; avec moins de deux cotes, l'enveloppe ne contraint rien et disparaît."""
    dims = out["dimensions_max_mm"]
    if not isinstance(dims, list):
        ecarts.append(f"dimensions_max_mm = {dims!r} : liste [x, y, z] en mm attendue")
        return
    gardees = []
    for x in dims[:3]:
        try:
            v = float(x)
        except (TypeError, ValueError):
            v = 0.0
        if not math.isfinite(v) or v <= 0:
            break
        gardees.append(v)
    if len(gardees) == len(dims):
        out["dimensions_max_mm"] = gardees
        return
    if len(gardees) >= 2:
        out["dimensions_max_mm"] = gardees
        out["hypotheses"].append(f"dimensions_max_mm = {dims} : cote non fixée par la demande, enveloppe limitée à {gardees}")
    else:
        del out["dimensions_max_mm"]
        out["hypotheses"].append(f"dimensions_max_mm = {dims} : moins de deux cotes fixées, aucune enveloppe imposée")


class ErreurCahier(ValueError):
    pass


# --------------------------------------------------------------------------- sous-systèmes de mesure, d'interface et de commande

def choisir_capteurs(cdc: dict[str, Any]) -> dict[str, Any]:
    ss = dim.sous_systeme("perception", "perception")
    for c in cdc.get("capteurs") or []:
        mesure = c.get("mesure")
        portee = float(c.get("portee_m") or 0.0)
        cands = [k for k in cat.CAPTEURS if k["mesure"] == mesure or mesure in k.get("autres_mesures", [])]
        cands = [k for k in cands if k.get("portee_m", 1e9) >= portee]
        if not cands:
            ss["faisable"] = False
            ss["ecart"] = f"aucun capteur du catalogue ne mesure {mesure} à {portee} m"
            continue
        k = min(cands, key=lambda k: (k["masse_g"], k.get("courant_A", 0)))
        for autre in cands:
            if autre is not k:
                ss["ecartes"].append({"ref": autre["ref"], "raison": f"plus lourd ou plus gourmand que {k['ref']}"})
        q = int(c.get("quantite") or 1)
        ss["composants"].append(dim.composant(f"capteur de {mesure}", k, q, k.get("categorie") or "carte_electronique",
                                              raison=c.get("raison")))
        ss["consommateurs"].append(dim.consommateur(k["ref"], q, (k["tension_V"] * 0.95, k["tension_V"] * 1.05), k["courant_A"],
                                                    k["courant_A"] * 1.5, k["signaux"], rail=f"{k['tension_V']:g}V"))
        if portee:
            ss["verifications"].append(dim.verif(f"portée de {k['ref']} (m)", k.get("portee_m", 0), portee))
    if cdc.get("vision") and not any(c.get("mesure") == "image" for c in cdc.get("capteurs") or []):
        # reconnaître des images exige une caméra, même si le cahier ne l'a pas listée parmi les capteurs
        cam = min((k for k in cat.CAPTEURS if k["mesure"] == "image"), key=lambda k: (k["masse_g"], k.get("courant_A", 0)), default=None)
        if cam is not None:
            ss["hypotheses"].append(f"vision demandée sans capteur d'image au cahier : {cam['ref']} ajoutée")
            ss["composants"].append(dim.composant("capteur de image", cam, 1, cam.get("categorie") or "carte_electronique",
                                                  raison="vision demandée"))
            ss["consommateurs"].append(dim.consommateur(cam["ref"], 1, (cam["tension_V"] * 0.95, cam["tension_V"] * 1.05),
                                                        cam["courant_A"], cam["courant_A"] * 1.5, cam["signaux"],
                                                        rail=f"{cam['tension_V']:g}V"))
    for role in cdc.get("interfaces") or []:
        it = next((i for i in cat.INTERFACES if i["role"] == role), None)
        if it is None:
            continue
        if role == "led":
            continue    # un éclairage décoratif passe par la fonction eclairage (nombre de LED)
        ss["composants"].append(dim.composant(f"interface : {role}", it, 1, it.get("categorie") or "carte_electronique"))
        ss["consommateurs"].append(dim.consommateur(it["ref"], 1, (it["tension_V"] * 0.95, it["tension_V"] * 1.05), it["courant_A"],
                                                    it["courant_A"] * 1.5, it["signaux"], rail=f"{it['tension_V']:g}V"))
    return ss


def besoins_de_signaux(consommateurs: list[dict[str, Any]]) -> dict[str, int]:
    tot: dict[str, int] = {}
    for c in consommateurs:
        for s, n in (c.get("signaux") or {}).items():
            tot[s] = tot.get(s, 0) + n * (c["quantite"] if s not in ("i2c",) else 1)
    if tot.get("i2c"):
        tot["i2c"] = 1          # un seul bus I2C partagé (adresses distinctes)
    return tot


DEBIT_CAN_BIT_S = 1_000_000    # débit des bus CAN des actionneurs (le calcul de charge du bus le suppose)
F_COMMANDE_CAN = 500          # Hz : fréquence de la boucle articulaire d'un robot à pattes ou d'un bras dynamique
CAN_SPI_MAX = 2               # contrôleurs CAN MCP2515 sur SPI : au-delà, la latence d'interruption fait perdre des trames


def _rail_carte(carte: dict[str, Any]) -> str:
    """Rail régulé d'une carte : 5 V si elle l'accepte, sinon la tension normalisée la plus basse de sa plage."""
    lo, hi = carte["alim_V"]
    for v in (5.0, 12.0, 9.0, 19.0, 24.0):
        if lo <= v <= hi:
            return f"{v:g}V"
    return "bus"


def choisir_commande(cdc: dict[str, Any], consommateurs: list[dict[str, Any]], vol: dict[str, Any] | None) -> dict[str, Any]:
    """Contrôleur de vol pour un multirotor ; sinon le microcontrôleur le plus simple qui a les broches, les liaisons
    et le sans-fil demandés (une carte de vision s'y ajoute quand l'objet doit reconnaître des images)."""
    ss = dim.sous_systeme("commande", "commande")
    sig = besoins_de_signaux(consommateurs)
    commande = cdc.get("commande") or ("telecommande" if vol else "autonome")
    if vol:
        n = vol.get("rotors", 4)
        s = int(round(vol["tension_bus"][1] / 4.2))
        fc = next((f for f in cat.CONTROLEURS_DE_VOL if f["sorties_moteur"] >= n and f["cellules"][0] <= s <= f["cellules"][1]), None)
        if fc is None:
            ss["faisable"], ss["ecart"] = False, f"aucun contrôleur de vol pour {n} moteurs en {s}S"
            return ss
        ss["composants"].append(dim.composant("contrôleur de vol", fc, 1, "carte_electronique"))
        ss["consommateurs"].append(dim.consommateur(fc["ref"], 1, (s * 3.3, s * 4.25), 0.15, 0.3, rail="bus"))
        uarts = 0
        if commande in ("telecommande", "autonome"):
            ext = cat.EXTENSIONS["recepteur_radio"]
            ss["composants"].append(dim.composant("récepteur radio", ext, 1, "antenne"))
            ss["consommateurs"].append(dim.consommateur(ext["ref"], 1, (4.5, 5.5), ext["courant_A"], ext["courant_A"], rail="5V"))
            uarts += 1
        if commande == "autonome" or any(c.get("mesure") == "position" for c in cdc.get("capteurs") or []):
            ext = cat.EXTENSIONS["gnss"]
            if not any("GNSS" in c["nom"] for c in consommateurs):
                ss["composants"].append(dim.composant("récepteur GNSS et compas", ext, 1, "antenne"))
                ss["consommateurs"].append(dim.consommateur(ext["ref"], 1, (4.5, 5.5), ext["courant_A"], ext["courant_A"], rail="5V"))
            uarts += 1
        uarts += sig.get("uart", 0)
        ss["verifications"].append(dim.verif("sorties moteur du contrôleur de vol", fc["sorties_moteur"], n))
        ss["verifications"].append(dim.verif("UART du contrôleur de vol", fc["uart"], uarts))
        ss["controleur"] = fc
        ss["bec_5V_A"] = fc["bec_5V_A"]
        return ss
    besoin_sans_fil = {"wifi": ["wifi"], "bluetooth": ["ble"]}.get(commande, [])
    # bus CAN : chaque nœud reçoit une consigne et rend son état à F_COMMANDE_CAN (2 trames de ~130 bits, bourrage compris)
    # sur un bus à DEBIT_CAN_BIT_S chargé à 70 % au plus
    noeuds_can = sig.get("can", 0)
    bus_can = math.ceil(noeuds_can * 2 * 130 * F_COMMANDE_CAN / (DEBIT_CAN_BIT_S * 0.7)) if noeuds_can else 0
    # la boucle temps réel (bus CAN) ne tourne jamais sur l'ordinateur de vision (Linux) : un microcontrôleur la porte
    vision_separee = bool(cdc.get("vision") and bus_can)
    # trop de bus pour une seule carte : plusieurs microcontrôleurs identiques se partagent les bus (un par groupe de
    # membres), reliés en USB au calculateur principal, comme sur les robots à commande répartie
    capacite = max((m.get("can", 0) + CAN_SPI_MAX for m in cat.MICROCONTROLEURS if not m.get("vision")), default=0)
    n_mcu = math.ceil(bus_can / capacite) if bus_can and capacite and bus_can > capacite else 1
    bus_total = bus_can
    if n_mcu > 1:
        bus_can = math.ceil(bus_can / n_mcu)
        vision_separee = True       # un calculateur coordonne les cartes temps réel
        ss["hypotheses"].append(f"{bus_total} bus CAN : {n_mcu} microcontrôleurs temps réel de {bus_can} bus chacun, "
                                "coordonnés par le calculateur principal")
    if bus_can:
        ss["calculs"].append(dim.calcul("bus CAN nécessaires", bus_can, "", f"⌈nœuds × 260 bits × {F_COMMANDE_CAN} Hz / 700 kbit/s⌉"))
    servos_pwm = sig.get("pwm", 0)
    bus_servo = sig.get("uart_bus", 0)
    extensions = []
    choisi = None
    # premier essai : une seule carte si elle suffit ; sinon un calculateur principal (vision, sans-fil, planification)
    # et un microcontrôleur temps réel pour les entrées-sorties
    essais = [vision_separee] + ([True] if not vision_separee else [])
    for vision_separee in essais:
        for mcu in sorted(cat.MICROCONTROLEURS, key=lambda m: (m.get("vision", False), m["calcul"], m["masse_g"])):
            raisons = []
            # avec un calculateur principal, c'est lui qui porte le sans-fil
            if not vision_separee and any(w not in mcu["sans_fil"] for w in besoin_sans_fil):
                raisons.append(f"pas de {'/'.join(besoin_sans_fil)}")
            pwm_dispo = sum(1 for b in mcu["broches"] if "pwm" in b["caps"])
            ext = []
            pwm_besoin = servos_pwm
            if pwm_besoin > pwm_dispo or pwm_besoin > 8:
                ext.append("pwm16")          # au-delà de 8 servos, une carte PWM dédiée décharge les minuteries
                pwm_besoin = sum(1 for c in consommateurs for s in (c.get("signaux") or {}) if s == "pwm" and c.get("rail") != "servo")
            uart_besoin = sig.get("uart", 0) + (1 if bus_servo else 0)
            if bus_servo:
                ext.append("bus_servo")
            can_natifs = min(bus_can, mcu.get("can", 0))
            can_spi = bus_can - can_natifs
            ext += ["transceiver_can"] * can_natifs + ["can_spi"] * can_spi
            if can_spi > CAN_SPI_MAX:
                raisons.append(f"{bus_can} bus CAN : {mcu.get('can', 0)} natifs + {can_spi} contrôleurs SPI (au plus {CAN_SPI_MAX})")
            gpio_besoin = sig.get("gpio", 0) + pwm_besoin + (3 + 2 * can_spi if can_spi else 0) + 2 * sum(
                1 for _ in range(can_natifs) if not mcu.get("bus_can"))
            adc_besoin = sig.get("adc", 0)
            gpio_dispo = sum(1 for b in mcu["broches"] if "gpio" in b["caps"])
            adc_dispo = sum(1 for b in mcu["broches"] if "adc" in b["caps"])
            if pwm_besoin > pwm_dispo:
                raisons.append(f"{pwm_besoin} PWM > {pwm_dispo}")
            if gpio_besoin + adc_besoin > gpio_dispo + sum(1 for b in mcu["broches"] if b["caps"] == {"adc"}):
                raisons.append(f"{gpio_besoin + adc_besoin} broches > {gpio_dispo}")
            if adc_besoin > adc_dispo:
                raisons.append(f"{adc_besoin} entrées analogiques > {adc_dispo}")
            if uart_besoin > len(mcu["uart"]):
                raisons.append(f"{uart_besoin} UART > {len(mcu['uart'])}")
            if vision_separee and mcu.get("vision"):
                raisons.append("boucle temps réel des bus CAN : microcontrôleur dédié, la vision à part")
            if sig.get("csi") and not mcu.get("vision") and not vision_separee:
                raisons.append("pas d'entrée caméra CSI")
            if cdc.get("vision") and not mcu.get("vision") and not vision_separee:
                raisons.append("pas assez de calcul pour la vision")
            if raisons:
                ss["ecartes"].append({"ref": mcu["ref"], "raison": " ; ".join(raisons)})
                continue
            essai_broches = attribuer_broches(mcu, consommateurs, ext, n_mcu)
            if essai_broches["manques"]:
                # le décompte des broches ne suffit pas : l'attribution réelle (broches dédiées) tranche
                ss["ecartes"].append({"ref": mcu["ref"], "raison": "brochage impossible : " + ", ".join(essai_broches["manques"][:3])})
                continue
            extensions = ext
            ss["composants"].append(dim.composant("microcontrôleur" + (" temps réel (un par groupe de bus CAN)" if n_mcu > 1 else ""),
                                                  mcu, n_mcu, "carte_electronique"))
            ss["consommateurs"].append(dim.consommateur(mcu["ref"], n_mcu, tuple(mcu["alim_V"]), mcu["courant_A"] * 0.6, mcu["courant_A"],
                                                        rail="5V" if mcu["alim_V"][0] <= 5.0 <= mcu["alim_V"][1] else "bus"))
            ss["microcontroleur"] = choisi = mcu
            break
        if choisi:
            break
    if choisi is None:
        ss["faisable"], ss["ecart"] = False, "aucun microcontrôleur du catalogue n'a les broches et liaisons demandées"
        return ss
    for e in dict.fromkeys(extensions):
        art, q = cat.EXTENSIONS[e], extensions.count(e) * n_mcu
        ss["composants"].append(dim.composant(art["ref"].split(" (")[0], art, q, "carte_electronique"))
        ss["consommateurs"].append(dim.consommateur(art["ref"], q, (3.0, 5.5), art["courant_A"], art["courant_A"], rail="5V"))
    if vision_separee:
        vis = next((m for m in sorted(cat.MICROCONTROLEURS, key=lambda m: (m["calcul"], m["masse_g"]))
                    if m.get("vision") and all(w in m["sans_fil"] for w in besoin_sans_fil)), None)
        if vis is None:
            ss["faisable"], ss["ecart"] = False, "aucun calculateur de vision au catalogue"
            return ss
        ss["composants"].append(dim.composant("calculateur principal : vision, planification, liaison sans fil (USB vers le microcontrôleur)", vis, 1,
                                              "carte_electronique"))
        ss["consommateurs"].append(dim.consommateur(vis["ref"], 1, tuple(vis["alim_V"]), vis["courant_A"] * 0.6, vis["courant_A"],
                                                    rail=_rail_carte(vis)))
        ss["calculateur_vision"] = vis
    ss["extensions"] = extensions
    ss["bus_can"] = bus_total
    ss["microcontroleurs_temps_reel"] = n_mcu
    ss["brochage"] = attribuer_broches(ss["microcontroleur"], consommateurs, extensions, n_mcu)
    if n_mcu > 1:
        ss["brochage"]["par_carte"] = f"brochage de chacune des {n_mcu} cartes temps réel (bus CAN) ; les autres liaisons sur la carte n° 1"
    ss["verifications"].append(dim.verif("broches attribuées sans manque", 0 if ss["brochage"]["manques"] else 1, 1))
    return ss


def attribuer_broches(mcu: dict[str, Any], consommateurs: list[dict[str, Any]], extensions: list[str], n_mcu: int = 1) -> dict[str, Any]:
    """Brochage réel : PWM sur les broches qui en ont, analogiques sur les ADC, I2C, SPI, I2S et UART sur leurs broches
    dédiées. Chaque ligne porte, en plus de son libellé (`usage`), des champs structurés pour le firmware et la netlist :
    `type` (i2c, can, spi, i2s, uart, bus_servo, pca9685, pwm, adc, gpio), `composant`, `indice`, `roles` (nom du signal de
    chaque broche quand le catalogue le donne), `nature` (servo), `objet` (Serial2, CAN1…) et `can` pour un bus CAN."""
    libres = [dict(b) for b in mcu["broches"]]
    pris: set[str] = set()
    table, manques = [], []

    # broches d'une fonction matérielle (UART, SPI, I2S, CAN, I2C) : prises en dernier par une ligne quelconque, pour que
    # ces fonctions restent disponibles aux appareils qui en ont besoin
    speciales = {x for k in ("uart", "bus_can") for pq in (mcu.get(k) or []) for x in pq}
    speciales |= {x for k in ("spi", "i2s", "i2c", "i2s_reservees") for x in (mcu.get(k) or [])}

    def prendre(cap: str) -> str | None:
        ordre = sorted((b for b in libres if cap in b["caps"] and b["nom"] not in pris),
                       key=lambda b: (b["nom"] in speciales, len(b["caps"])))
        if not ordre:
            return None
        pris.add(ordre[0]["nom"])
        return ordre[0]["nom"]
    if any("i2c" in (c.get("signaux") or {}) for c in consommateurs) or "pwm16" in extensions:
        table.append({"broches": mcu["i2c"], "usage": "bus I2C (SDA, SCL) partagé : " + ", ".join(
            sorted({c["nom"] for c in consommateurs if "i2c" in (c.get("signaux") or {})} | ({"PCA9685"} if "pwm16" in extensions else set()))),
            "type": "i2c", "roles": ["SDA", "SCL"],
            "composants": sorted({c["nom"] for c in consommateurs if "i2c" in (c.get("signaux") or {})})})
        pris.update(mcu["i2c"])
    noeuds = [c for c in consommateurs if (c.get("signaux") or {}).get("can")]
    n_noeuds = math.ceil(sum(c["quantite"] for c in noeuds) / n_mcu)     # nœuds portés par chaque carte
    n_natifs = extensions.count("transceiver_can")
    n_spi = extensions.count("can_spi")
    nb = n_natifs + n_spi
    if n_spi and mcu.get("spi"):
        pris.update(mcu["spi"])           # SPI matériel (SCK, MOSI, MISO) réservé avant toute autre attribution
    # I2S : broches dédiées de la carte (réservées avant le reste), ou matrice libre (ESP32 : 3 GPIO quelconques ; RP2040 par
    # PIO : LRCLK = BCLK + 1) ; sans I2S, la carte ne convient pas (manque)
    for c in [c for c in consommateurs if (c.get("signaux") or {}).get("i2s")]:
        noms = (c.get("signaux_noms") or cat.noms_signaux(c["nom"])).get("i2s") or ["BCLK", "LRC", "DIN"]
        for q in range(c["quantite"]):
            if mcu.get("i2s") and q == 0 and not (set(mcu["i2s"]) & pris):
                br = list(mcu["i2s"])
                pris.update(br + list(mcu.get("i2s_reservees") or []))
            elif mcu.get("i2s_libre") == "consecutives":
                gp = sorted((int(b["nom"][2:]) for b in libres if b["nom"].startswith("GP") and "gpio" in b["caps"]
                             and b["nom"] not in pris), key=int)
                k = next((g for g in gp if g + 1 in gp), None)
                rest = [g for g in gp if k is not None and g not in (k, k + 1)]
                if k is None or not rest:
                    manques.append(f"I2S pour {c['nom']}")
                    continue
                br = [f"GP{k}", f"GP{k + 1}", f"GP{rest[0]}"]
                pris.update(br)
            elif mcu.get("i2s_libre"):
                br = [prendre("gpio") for _ in range(3)]
                if None in br:
                    manques.append(f"I2S pour {c['nom']}")
                    continue
            else:
                manques.append(f"I2S pour {c['nom']} (pas d'I2S sur {mcu['ref']})")
                continue
            table.append({"broches": br, "usage": f"I2S {c['nom']}" + (f" n° {q + 1}" if c["quantite"] > 1 else ""),
                          "type": "i2s", "composant": c["nom"], "indice": q + 1, "roles": noms[:3],
                          "objet": mcu.get("i2s_objet") if mcu.get("i2s") else None})
    if nb:
        objets_can = list(mcu.get("bus_can_objets") or [None] * len(mcu.get("bus_can") or []))
        libres_can = [(list(pq), ob) for pq, ob in zip(mcu.get("bus_can") or [], objets_can)]
        par_bus = math.ceil(n_noeuds / nb)
        for k in range(nb):
            objet = None
            if k < n_natifs:
                # premier contrôleur intégré dont les broches sont encore libres
                j = next((j for j, (pq, _) in enumerate(libres_can) if not set(pq) & pris), None)
                if j is not None:
                    paire, objet = libres_can.pop(j)
                else:
                    paire = [prendre("gpio"), prendre("gpio")]
                pris.update(b for b in paire if b)
                genre, roles, nature = "contrôleur CAN intégré + SN65HVD230", ["TX", "RX"], "natif"
            else:
                paire = [prendre("gpio"), prendre("gpio")]
                genre, roles, nature = "MCP2515 sur SPI (CS, INT)", ["CS", "INT"], "mcp2515"
            if None in paire:
                manques.append(f"bus CAN n° {k + 1}")
                continue
            table.append({"broches": paire, "usage": f"bus CAN n° {k + 1} ({genre}) : jusqu'à {par_bus} actionneurs, terminaison 120 Ω aux deux bouts",
                          "type": "can", "indice": k + 1, "roles": roles, "objet": objet,
                          "can": {"controleur": nature, "noeuds_max": par_bus, "debit_bit_s": DEBIT_CAN_BIT_S}})
        if n_spi:
            # broches du SPI matériel de la carte ; sans elles, un SPI logiciel sur 3 GPIO (plus lent, signalé)
            spi = list(mcu["spi"]) if mcu.get("spi") else [prendre("gpio") for _ in range(3)]
            if not mcu.get("spi"):
                manques.append("SPI matériel inconnu pour cette carte : SPI logiciel sur GPIO")
            if None in spi:
                manques.append("bus SPI des contrôleurs CAN")
            else:
                table.append({"broches": spi, "usage": "SPI (SCK, MOSI, MISO) partagé des contrôleurs CAN MCP2515",
                              "type": "spi", "roles": ["SCK", "MOSI", "MISO"], "materiel": bool(mcu.get("spi"))})
    # UART matériels encore libres (une paire déjà prise par un bus CAN ou l'I2S n'est plus disponible), avec leur objet
    objets_uart = list(mcu.get("uart_objets") or [None] * len(mcu["uart"]))
    uarts = [(pq, ob) for pq, ob in zip(mcu["uart"], objets_uart) if not set(pq) & pris]
    for c in consommateurs:
        sig = c.get("signaux") or {}
        for k in range((sig.get("uart", 0) + (1 if sig.get("uart_bus") else 0)) * (1 if sig.get("uart_bus") else c["quantite"])):
            if any(t["usage"].startswith("bus série demi-duplex") for t in table) and sig.get("uart_bus"):
                break
            objet = None
            if uarts:
                paire, objet = uarts.pop(0)
                pris.update(paire)
            else:
                # pas d'UART matériel libre : un port logiciel ne tient ni le bus des servos (1 Mbit/s) ni un capteur
                # qui émet en continu sans perte ; la carte ne convient pas
                manques.append(f"UART matériel pour {c['nom']}")
                continue
            usage = "bus série demi-duplex des servos (adaptateur)" if sig.get("uart_bus") else f"UART {c['nom']}"
            table.append({"broches": paire, "usage": usage, "type": "bus_servo" if sig.get("uart_bus") else "uart",
                          "composant": c["nom"], "roles": ["TX", "RX"], "objet": objet, "logiciel": objet is None})
    for cap in ("pwm", "adc", "gpio"):
        for c in consommateurs:
            n = (c.get("signaux") or {}).get(cap, 0)
            if not n or (cap == "pwm" and "pwm16" in extensions and c.get("rail") == "servo"):
                continue
            noms = (c.get("signaux_noms") or cat.noms_signaux(c["nom"])).get(cap) or []
            for q in range(c["quantite"]):
                for k in range(n):
                    b = prendre(cap)
                    if b is None:
                        manques.append(f"{cap} pour {c['nom']}")
                    else:
                        table.append({"broches": [b], "usage": f"{cap.upper()} {c['nom']}" + (f" n° {q + 1}" if c["quantite"] > 1 else ""),
                                      "type": cap, "composant": c["nom"], "indice": q + 1,
                                      "roles": [noms[k] if k < len(noms) else f"{cap.upper()}{k + 1}"],
                                      "nature": "servo" if c.get("rail") == "servo" and cap == "pwm" else None})
    if "pwm16" in extensions:
        n = sum(c["quantite"] for c in consommateurs if c.get("rail") == "servo" and "pwm" in (c.get("signaux") or {}))
        table.append({"broches": ["PCA9685 voies 0-" + str(n - 1)], "usage": f"{n} servos", "type": "pca9685", "voies": n,
                      "composants": sorted({c["nom"] for c in consommateurs if c.get("rail") == "servo" and "pwm" in (c.get("signaux") or {})})})
    return {"microcontroleur": mcu["ref"], "logique_V": mcu["logique_V"], "table": table, "manques": manques}


# --------------------------------------------------------------------------- architecture électrique

def _awg(courant_cont: float, courant_crete: float) -> dict[str, Any]:
    """Plus fine section dont l'intensité admissible tient 1,25 × le courant continu, et 4 × elle les crêtes brèves
    (≤ 10 s) sur fil silicone 200 °C ; jamais plus fin que 26 AWG en puissance."""
    for a in sorted(cat.AWG, key=lambda a: a["section_mm2"]):
        if a["awg"] > 26:
            continue
        if a["courant_A"] >= 1.25 * courant_cont and 4 * a["courant_A"] >= courant_crete:
            return a
    return max(cat.AWG, key=lambda a: a["section_mm2"])


def _connecteur(courant_cont: float, courant_crete: float) -> dict[str, Any]:
    for c in cat.CONNECTEURS:
        if c["usage"] == "puissance" and c["courant_A"] >= courant_cont and c.get("courant_crete_A", c["courant_A"]) >= courant_crete:
            return c
    return cat.CONNECTEURS[-1]


def _regulateur(tension: float, courant: float, entree: tuple[float, float]) -> dict[str, Any] | None:
    for r in sorted(cat.REGULATEURS, key=lambda r: r["masse_g"]):
        sortie_ok = r["sortie_V"] == tension or (r["sortie_V"] is None and 1.25 <= tension <= entree[0] - 1.5)
        if sortie_ok and r["courant_A"] >= courant and r["entree_V"][0] <= entree[0] and entree[1] <= r["entree_V"][1]:
            if r["rendement"] is None and (entree[1] - tension) * courant > 1.0:
                continue        # régulateur linéaire : plus d'1 W perdu en chaleur, refusé
            return r
    return None


def _deriver_rail(nom: str, tension: float, charges: list[dict[str, Any]], moy: float, crete: float,
                  v_rng: tuple[float, float], rails: dict[str, list[dict[str, Any]]], file_rails: list[str],
                  servis: set[str], arch: dict[str, Any]) -> bool:
    """Aucun régulateur ne tire ce rail du bus (entrée trop haute) : il est tiré d'un rail intermédiaire plus haut,
    existant ou créé, que le bus sait servir (étage abaisseur en cascade : 42 V → 5 V → 3,3 V). Le rail intermédiaire
    reçoit la consommation de l'étage aval, rendement compris, et passe ensuite dans la file comme tout rail. Rend
    True si l'étage est posé."""
    hautes = sorted({r["sortie_V"] for r in cat.REGULATEURS if r["sortie_V"] and r["sortie_V"] > tension}
                    | {_v(n) for n in rails if _v(n) > tension})
    for v_i in hautes:
        n_i = f"{v_i:g}V"
        if n_i in servis or any(n.startswith(n_i + "#") for n in servis):
            continue
        aval = _regulateur(tension, crete * 1.25, (0.95 * v_i, 1.05 * v_i))
        if aval is None:
            continue
        eta = aval["rendement"] or tension / v_i
        derive = {"nom": f"rail {nom} (via {aval['ref']})", "quantite": 1, "tension_V": [0.95 * v_i, 1.05 * v_i],
                  "courant_moyen_A": tension * moy / eta / v_i, "courant_crete_A": tension * crete / eta / v_i,
                  "signaux": {}, "pilote": None, "rail": n_i, "_rail_derive": True}
        charge_i = rails.get(n_i, []) + [derive]
        moy_i = sum(c["courant_moyen_A"] * c["quantite"] for c in charge_i)
        crete_i = max(moy_i + max(c["courant_crete_A"] - c["courant_moyen_A"] for c in charge_i),
                      0.6 * sum(c["courant_crete_A"] * c["quantite"] for c in charge_i))
        if _regulateur(v_i, crete_i * 1.25, v_rng) is None:
            continue
        rails[n_i] = charge_i
        if n_i not in file_rails:
            file_rails.append(n_i)
            file_rails.sort(key=lambda n: (_v(n), n))
        arch["composants"].append(dim.composant(f"régulateur du rail {nom} (depuis le rail {n_i})", aval, 1, "carte_electronique",
                                                reglage=None if aval["sortie_V"] else f"régler la sortie à {tension:g} V à vide"))
        arch["rails"].append({"rail": nom, "tension_V": tension, "courant_A": round(crete, 3), "source": f"{aval['ref']} sur le rail {n_i}",
                              "charges": [c["nom"] for c in charges], "pertes_W": round(tension * moy * (1 / eta - 1), 2)})
        arch["verifications"].append(dim.verif(f"régulateur {nom} : courant ≥ 1,25 × crête du rail (A)", aval["courant_A"], 1.25 * crete))
        return True
    return False


def _v(n: str) -> float:
    return float(n.split(":")[-1].split("#")[0].rstrip("V"))


def fenetre_bus(consommateurs: list[dict[str, Any]], pilotes: list[dict[str, Any]]) -> tuple[float, float, list[str]]:
    """Plage de tension du bus batterie : intersection des plages des charges branchées sur le bus et des pilotes."""
    lo, hi, raisons = 0.0, 1000.0, []
    for c in consommateurs:
        if c.get("rail") == "bus" or c.get("pilote"):
            vmin, vmax = c["tension_V"]
            if c.get("pilote") == "cc":
                vmin = max(vmin, 0.85 * vmax / 1.1)     # un moteur CC sous-alimenté perd sa vitesse : ≥ 85 % de sa tension
                vmax = 2.0 * vmax / 1.1                 # au-dessus, le pilote borne le rapport cyclique à V_moteur / V_bus
            if vmin > lo:
                lo, raisons = vmin, raisons + [f"≥ {vmin:.1f} V pour {c['nom']}"]
            if vmax < hi:
                hi, raisons = vmax, raisons + [f"≤ {vmax:.1f} V pour {c['nom']}"]
    for p in pilotes:
        lo, hi = max(lo, p["tension_V"][0]), min(hi, p["tension_V"][1])
    return lo, hi, raisons


def choisir_pilotes(consommateurs: list[dict[str, Any]], v_bus: tuple[float, float]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    composants, verifs, ecarts = [], [], []
    cc = [c for c in consommateurs if c.get("pilote") == "cc"]
    for c in cc:
        n = c["quantite"]
        ok = [p for p in cat.PILOTES_CC if p["courant_A"] >= c["courant_moyen_A"] * 1.25 and p["courant_crete_A"] >= c["courant_crete_A"]
              and p["tension_V"][0] <= v_bus[0] and v_bus[1] <= p["tension_V"][1]]
        if not ok:
            ecarts.append(f"aucun pilote CC pour {c['nom']} ({c['courant_moyen_A']:.1f} A, crête {c['courant_crete_A']:.1f} A, "
                          f"bus {v_bus[0]:.1f}-{v_bus[1]:.1f} V)")
            continue
        p = min(ok, key=lambda p: math.ceil(n / p["voies"]) * p["masse_g"])
        q = math.ceil(n / p["voies"])
        composants.append(dim.composant(f"pilote de {c['nom']}", p, q, "carte_electronique"))
        c["signaux"] = {k: math.ceil(v / p["voies"]) for k, v in p["signaux"].items()}
        if p.get("signaux_noms"):
            c["signaux_noms"] = p["signaux_noms"]      # noms par voie, dans l'ordre des broches (pour le firmware)
        v_mot = c["tension_V"][1] / 1.1
        if v_bus[1] > 1.1 * v_mot:
            composants[-1]["rapport_cyclique_max"] = round(v_mot / v_bus[1], 3)
            composants[-1]["reglage"] = (f"limiter le rapport cyclique PWM à {100 * v_mot / v_bus[1]:.0f} % "
                                         f"(moteur {v_mot:g} V sur bus de {v_bus[1]:.1f} V à pleine charge)")
        verifs.append(dim.verif(f"courant continu du pilote ≥ 1,25 × {c['nom']} (A)", p["courant_A"], 1.25 * c["courant_moyen_A"]))
        verifs.append(dim.verif(f"courant de crête du pilote ≥ crête de {c['nom']} (A)", p["courant_crete_A"], c["courant_crete_A"]))
    for c in [c for c in consommateurs if c.get("pilote") == "pas_a_pas"]:
        ok = [p for p in cat.PILOTES_PAS_A_PAS if p["courant_refroidi_A"] >= c["courant_crete_A"]
              and p["tension_V"][0] <= v_bus[0] and v_bus[1] <= p["tension_V"][1]]
        if not ok:
            ecarts.append(f"aucun pilote pas à pas pour {c['nom']} ({c['courant_crete_A']:.1f} A, bus {v_bus[0]:.1f}-{v_bus[1]:.1f} V)")
            continue
        # sans radiateur si possible ; à défaut avec radiateur (dit dans la gamme)
        sans = [p for p in ok if p["courant_A"] >= c["courant_crete_A"]]
        p = min(sans or ok, key=lambda p: p["masse_g"])
        composants.append(dim.composant(f"pilote de {c['nom']}", p, c["quantite"], "carte_electronique",
                                        radiateur=not sans, reglage=p.get("vref")))
        if p.get("signaux_noms"):
            c["signaux_noms"] = p["signaux_noms"]
        verifs.append(dim.verif(f"courant du pilote ≥ courant de phase de {c['nom']} (A)",
                                p["courant_A"] if sans else p["courant_refroidi_A"], c["courant_crete_A"]))
    return composants, verifs, ecarts


# Ondulation admise sur le bus des pilotes et fréquence de découpage retenue pour dimensionner leur découplage
ONDULATION_BUS = 0.01          # 1 % de la tension nominale
F_DECOUPAGE_HZ = 20_000.0      # au-dessus de la bande audible ; un pilote plus rapide demande moins de capacité
ECHAUFFEMENT_MAX_K = 50.0      # jonction d'un MOSFET au-dessus de l'ambiante, en continu
LONGUEUR_TRONC_M = 0.15       # batterie → distribution
PUISSANCE_ARRET_URGENCE_W = 80.0   # ISO 10218-1 (5.10.5) : au-delà de 80 W, un robot n'est plus « limité en puissance »


def _proteger_bus(arch: dict[str, Any], source: dict[str, Any], bus: list[dict[str, Any]], v_nom: float,
                  v_rng: tuple[float, float], i_moy: float, i_crete: float, vol: bool) -> None:
    """Fusible (calibre et tension assignée), anti-inversion et coupure électroniques, écrêtage, découplage, appel de
    courant et arrêt d'urgence, chacun dimensionné par sa loi (aucune valeur propre à un sujet)."""
    secteur = source.get("type") == "secteur"
    v_max = v_rng[1]
    prot: list[dict[str, Any]] = []
    # 1. fusible : ≥ 1,25 × moyen et ≥ 0,7 × crête (tolère les démarrages), tension assignée ≥ tension max du bus
    besoin = max(1.25 * i_moy, 0.7 * i_crete)
    fus = next(((fam, cal) for fam in cat.FUSIBLES if fam["tension_V"] >= v_max
                for cal in fam["calibres_A"] if cal >= besoin), None)
    if fus is not None:
        fam, cal = fus
        arch["protection"] = {"fusible_A": cal, "famille": fam["famille"], "tension_assignee_V": fam["tension_V"],
                              "type": f"{fam['famille']} temporisé au plus près de la batterie",
                              "regle": "≥ 1,25 × courant moyen et ≥ 0,7 × crête (tolère les démarrages), "
                                       "tension assignée ≥ tension max du bus"}
        arch["composants"].append(dim.composant("fusible général", {"ref": f"{fam['famille']} {cal:g} A", "masse_g": fam["masse_g"],
                                                                    "source": fam["source"]}, 1, "carte_electronique"))
        arch["verifications"].append(dim.verif("fusible : tension assignée ≥ tension max du bus (V)", fam["tension_V"], v_max))
    else:
        arch["protection"] = {"fusible_A": None, "type": f"aucun fusible du catalogue ne coupe {besoin:.0f} A sous {v_max:g} V",
                              "regle": "fusible ≥ 1,25 × moyen et ≥ 0,7 × crête, tension assignée ≥ tension max du bus"}
        arch["ecarts"].append(f"energie_electricite : {arch['protection']['type']}")
    # 2. écrêtage des surtensions (coupure de courant dans l'inductance des fils, régénération brève)
    tvs = next((t for t in cat.TVS_SMBJ if t["vwm_V"] >= v_max), None)
    if tvs is None:
        arch["ecarts"].append(f"energie_electricite : aucune diode d'écrêtage de veille ≥ {v_max:g} V au catalogue")
    else:
        prot.append({"fonction": "écrêtage du bus", "ref": tvs["ref"], "vwm_V": tvs["vwm_V"], "vc_V": tvs["vc_V"],
                     "empreinte": tvs.get("empreinte"),
                     "regle": "tension de veille ≥ tension max du bus (batterie pleine) : ne conduit jamais en service"})
        arch["composants"].append(dim.composant("écrêtage du bus", tvs, 1, "carte_electronique"))
        arch["verifications"].append(dim.verif(f"{tvs['ref']} : tension de veille ≥ tension max du bus (V)", tvs["vwm_V"], v_max))
    # 3. découplage du bus des charges à découpage : C ≥ I·D(1−D) / (f·ΔV), pire cas D = 0,5
    i_decoupe = sum(b["courant_moyen_A"] for b in arch["bilan"] if not b["charge"].startswith("rail "))
    c_bus_uF = i_decoupe / (4.0 * F_DECOUPAGE_HZ * ONDULATION_BUS * v_nom) * 1e6
    tension_c = next((t for t in cat.CONDENSATEURS_TENSIONS_V if t * 0.8 >= v_max), None)
    if c_bus_uF > 0 and tension_c:
        val = next((v for v in cat.CONDENSATEURS_VALEURS_UF if v >= c_bus_uF), cat.CONDENSATEURS_VALEURS_UF[-1])
        n_c = max(1, -(-int(round(c_bus_uF)) // val))
        prot.append({"fonction": "découplage du bus", "ref": f"{n_c} × {val} µF {tension_c} V faible ESR",
                     "capacite_uF": n_c * val, "besoin_uF": round(c_bus_uF, 1), "nombre": n_c, "valeur": f"{val} µF {tension_c} V",
                     "regle": f"C ≥ I/(4·f·ΔV), I = {i_decoupe:.2f} A des charges à découpage, f = {F_DECOUPAGE_HZ / 1000:g} kHz, "
                              f"ΔV = {ONDULATION_BUS:.0%} du nominal ; tension ≥ max du bus / 0,8 ; au plus près des pilotes"})
        arch["composants"].append(dim.composant("découplage du bus", {"ref": f"condensateur {val} µF {tension_c} V faible ESR",
                                                                      "masse_g": 0.002 * val * tension_c ** 0.5 + 1.0,
                                                                      "source": "électrolytique aluminium faible ESR (Panasonic FR, Nichicon HE…)"},
                                                n_c, "carte_electronique"))
        arch["verifications"].append(dim.verif("découplage du bus : capacité ≥ besoin d'ondulation (µF)", n_c * val, c_bus_uF))
    c_total_F = sum(p.get("capacite_uF", 0) for p in prot) * 1e-6
    if c_total_F > 0:
        # surtension quand la crête est coupée net : l'énergie ½·L·I² des fils passe dans le découplage, ΔV = I·√(L/C)
        # (L ≈ 1 µH par mètre de boucle aller-retour du tronc)
        l_h = 1e-6 * 2 * LONGUEUR_TRONC_M
        dv = i_crete * (l_h / c_total_F) ** 0.5
        prot[-1]["surtension_coupure_V"] = round(v_max + dv, 2)
        tenue = min((b["tension_V"][1] for b in bus if b.get("tension_V") and not b.get("_rail_derive")), default=None)
        if tvs and tenue and tvs["vc_V"] > tenue:
            prot[-1]["remarque"] = (f"l'écrêtage {tvs['ref']} ({tvs['vc_V']:g} V à Ipp) dépasse la plage de service des charges du bus "
                                    f"({tenue:g} V) : c'est le découplage qui borne la coupure à {v_max + dv:.1f} V ; "
                                    "vérifier la tenue absolue sur les fiches")
    # 4. anti-inversion et coupure : diode idéale + deux MOSFET N tête-bêche (le courant ne traverse pas l'interrupteur)
    if secteur:
        arch["coupure"] = "interrupteur de l'alimentation secteur"
        prot.append({"fonction": "anti-inversion", "ref": "sans objet",
                     "regle": "alimentation secteur à connecteur détrompé : pas d'inversion possible"})
    else:
        ctl = next((c for c in cat.CONTROLEURS_DIODE_IDEALE if c["entree_V"][0] <= v_rng[0] and v_max <= c["entree_V"][1]), None)
        v_tenue = tvs["vc_V"] if tvs else v_max
        choix = None
        for q in cat.MOSFETS_PUISSANCE:
            if q["vds_V"] < v_tenue:
                continue
            for n in range(1, 9):
                # rds_on à chaud (× 1,5 à 100 °C) ; échauffement P·Rth par MOSFET ; crête partagée
                p_q = (i_moy / n) ** 2 * q["rds_on_ohm"] * 1.5
                if p_q * q["rth_ja_K_W"] <= ECHAUFFEMENT_MAX_K and i_crete / n <= q["id_A"]:
                    choix = (q, n, p_q)
                    break
            if choix:
                break
        if ctl is None or choix is None:
            arch["ecarts"].append(f"energie_electricite : aucune coupure électronique pour {v_max:g} V / {i_crete:.0f} A au catalogue")
            arch["coupure"] = "prise d'armement (débrancher le connecteur batterie)"
        else:
            q, n, p_q = choix
            arch["coupure"] = f"interrupteur de commande sur EN de {ctl['ref'].split(' (')[0]} (le courant passe par les MOSFET)"
            # appel de courant : la rampe de HGATE charge le découplage sous un courant borné (moitié du fusible)
            i_lim = 0.5 * (arch["protection"].get("fusible_A") or i_crete)
            t_rampe_ms = c_total_F * v_max / max(i_lim, 1e-6) * 1000.0
            e_j = 0.5 * c_total_F * v_max ** 2
            prot.append({"fonction": "anti-inversion et coupure", "ref": ctl["ref"], "mosfet": q["ref"], "mosfets_par_branche": n,
                         "empreinte_mosfet": q.get("empreinte"), "empreinte": ctl.get("empreinte"),
                         "pertes_W": round(2 * n * p_q, 3), "echauffement_K": round(p_q * q["rth_ja_K_W"], 1),
                         "regle": "MOSFET : Vds ≥ écrêtage, (I/n)²·1,5·Rds(on)·Rth ≤ 50 K, crête/n ≤ Id ; "
                                  "un MOSFET bloque l'inversion, l'autre coupe sur EN"})
            if c_total_F > 0:
                prot.append({"fonction": "limitation de l'appel de courant", "ref": f"rampe HGATE de {ctl['ref'].split(' (')[0]}",
                             "courant_A": round(i_lim, 1), "duree_ms": round(t_rampe_ms, 2), "energie_J": round(e_j, 3),
                             "regle": "t = C·V/I à la moitié du calibre du fusible ; énergie ½CV² dissipée dans le MOSFET de coupure"})
            arch["composants"].append(dim.composant("anti-inversion et coupure", ctl, 1, "carte_electronique"))
            arch["composants"].append(dim.composant("MOSFET d'anti-inversion et de coupure", q, 2 * n, "carte_electronique"))
            arch["verifications"].append(dim.verif(f"MOSFET {q['ref'].split(' (')[0]} : Vds ≥ écrêtage du bus (V)", q["vds_V"], v_tenue))
            arch["verifications"].append(dim.verif("MOSFET de coupure : échauffement en continu (K)", p_q * q["rth_ja_K_W"],
                                                   ECHAUFFEMENT_MAX_K, "<="))
    # 5. arrêt d'urgence : tout engin au sol dont les actionneurs dépassent la limite d'un robot limité en puissance ;
    #    un engin volant ne coupe pas en l'air : il se désarme par la radio (et par la sécurité de perte de liaison)
    p_meca = sum(b["courant_crete_A"] for b in arch["bilan"] if not b["charge"].startswith("rail ")) * v_nom
    if vol:
        prot.append({"fonction": "arrêt", "ref": "désarmement radio et sécurité de perte de liaison du récepteur",
                     "regle": "un engin volant ne coupe pas son bus en vol"})
    elif p_meca > PUISSANCE_ARRET_URGENCE_W:
        a_u = cat.ARRET_URGENCE
        prot.append({"fonction": "arrêt d'urgence", "ref": a_u["ref"], "puissance_W": round(p_meca, 1),
                     "regle": f"puissance des actionneurs {p_meca:.0f} W > {PUISSANCE_ARRET_URGENCE_W:g} W (ISO 10218-1) ; "
                              "contact NF en série avec EN : arrêt de catégorie 0 (ISO 13850)" if not secteur else
                              "contact NF coupant le secteur de l'alimentation : arrêt de catégorie 0 (ISO 13850)"})
        arch["composants"].append(dim.composant("arrêt d'urgence", a_u, 1, "carte_electronique"))
    arch["protections"] = prot



def architecture_electrique(cdc: dict[str, Any], consommateurs: list[dict[str, Any]], source: dict[str, Any],
                            commande: dict[str, Any], longueur_branche_m: float) -> dict[str, Any]:
    """Rails, régulateurs, protection, fils et connecteurs, bilan de puissance, schéma et câblage."""
    v_nom = source["tension_nominale_V"]
    v_rng = (source["tension_min_V"], source["tension_max_V"])
    arch: dict[str, Any] = {"source": source["ref"], "tension_bus_V": [round(v_rng[0], 2), round(v_nom, 2), round(v_rng[1], 2)],
                            "rails": [], "composants": [], "fils": [], "verifications": [], "ecarts": [], "bilan": []}
    # rails régulés
    rails: dict[str, list[dict[str, Any]]] = {}
    for c in consommateurs:
        r = c.get("rail")
        if r == "bus" or (r is None and c.get("pilote")):
            continue
        if c["courant_crete_A"] <= 0:
            c["rail"] = "logique"       # contact passif (fin de course, bouton) : une entrée avec rappel, aucun rail
            continue
        if r == "servo" or r is None:
            vmin, vmax = c["tension_V"]
            if vmin <= v_rng[0] and v_rng[1] <= vmax:
                c["rail"] = "bus"
                continue
            nom_v = c.get("tension_nominale_V")
            if nom_v:
                # la tension où la fiche donne le couple ; 4,8 V se sert sur un rail 5 V standard
                cible = 5.0 if abs(nom_v - 5.0) <= 0.3 and vmin <= 5.0 <= vmax else nom_v
            else:
                cible = 5.0 if vmin <= 5.0 <= vmax else (6.0 if vmin <= 6.0 <= vmax else round((vmin + vmax) / 2, 1))
            r = ("servo:" if r == "servo" else "") + f"{cible:g}V"
            c["rail"] = r
        rails.setdefault(r, []).append(c)
    bec_fc = commande.get("bec_5V_A", 0.0)

    # tensions croissantes : un rail bas qui ne peut pas être tiré du bus se tire d'un rail plus haut, encore à servir
    file_rails = sorted(rails, key=lambda n: (_v(n), n))
    servis: set[str] = set()
    while file_rails:
        nom = file_rails.pop(0)
        servis.add(nom)
        charges = rails[nom]
        tension = float(nom.split(":")[-1].split("#")[0].rstrip("V"))
        moy = sum(c["courant_moyen_A"] * c["quantite"] for c in charges)
        crete_ind = max(c["courant_crete_A"] - c["courant_moyen_A"] for c in charges)
        crete = max(moy + crete_ind, 0.6 * sum(c["courant_crete_A"] * c["quantite"] for c in charges))
        entree = v_rng
        if tension == 3.3 and commande.get("microcontroleur") and commande["microcontroleur"]["logique_V"] == 3.3 and crete <= 0.25:
            arch["rails"].append({"rail": nom, "tension_V": tension, "courant_A": round(crete, 3), "source": "régulateur 3,3 V de la carte de commande",
                                  "charges": [c["nom"] for c in charges]})
            continue
        if nom == "5V" and bec_fc and crete <= bec_fc:
            arch["rails"].append({"rail": nom, "tension_V": tension, "courant_A": round(crete, 3), "source": "BEC 5 V du contrôleur de vol",
                                  "charges": [c["nom"] for c in charges]})
            arch["verifications"].append(dim.verif("courant du rail 5 V ≤ BEC du contrôleur de vol (A)", crete, bec_fc, "<="))
            continue
        reg = _regulateur(tension, crete * 1.25, entree)
        if reg is None and len(charges) > 1:
            # aucun régulateur assez fort pour tout le rail : le rail est partagé en branches, une par régulateur, chaque
            # charge sur une seule branche (jamais deux régulateurs en parallèle sur la même charge)
            plus_fort = max((r["courant_A"] for r in cat.REGULATEURS if _regulateur(tension, r["courant_A"], entree) is r), default=0.0)
            branches: list[list[dict[str, Any]]] = []
            for c in sorted(charges, key=lambda c: -c["courant_crete_A"] * c["quantite"]):
                for q in range(c["quantite"]):
                    unite = {**c, "quantite": 1}
                    for br in branches:
                        if 1.25 * max(sum(x["courant_moyen_A"] for x in br + [unite]) + max(x["courant_crete_A"] - x["courant_moyen_A"] for x in br + [unite]),
                                      0.6 * sum(x["courant_crete_A"] for x in br + [unite])) <= plus_fort:
                            br.append(unite)
                            break
                    else:
                        branches.append([unite])
            if len(branches) > 1 and all(len(br) for br in branches):
                for k, br in enumerate(branches, 1):
                    rails[f"{nom}#{k}"] = br
                    file_rails.append(f"{nom}#{k}")
                continue
        if reg is None and _deriver_rail(nom, tension, charges, moy, crete, v_rng, rails, file_rails, servis, arch):
            continue
        if reg is None:
            arch["ecarts"].append(f"aucun régulateur {tension:g} V {crete * 1.25:.1f} A pour une entrée {entree[0]:.1f}-{entree[1]:.1f} V")
            continue
        arch["composants"].append(dim.composant(f"régulateur du rail {nom}", reg, 1, "carte_electronique",
                                                reglage=None if reg["sortie_V"] else f"régler la sortie à {tension:g} V à vide"))
        eta = reg["rendement"] or tension / v_nom
        arch["rails"].append({"rail": nom, "tension_V": tension, "courant_A": round(crete, 3), "source": reg["ref"],
                              "charges": [c["nom"] for c in charges], "pertes_W": round(tension * moy * (1 / eta - 1), 2)})
        arch["verifications"].append(dim.verif(f"régulateur {nom} : courant ≥ 1,25 × crête du rail (A)", reg["courant_A"], 1.25 * crete))
        # consommation vue du bus
        consommateurs.append({"nom": f"rail {nom} (via {reg['ref']})", "quantite": 1, "tension_V": list(reg["entree_V"]),
                              "courant_moyen_A": tension * moy / eta / v_nom, "courant_crete_A": tension * crete / eta / v_rng[0],
                              "signaux": {}, "pilote": None, "rail": "bus", "_rail_derive": True})
    # bilan au bus
    bus = [c for c in consommateurs if (c.get("rail") == "bus" or c.get("pilote")) and c.get("rail") != "logique"]
    i_moy = i_crete = p_moy = 0.0
    for c in bus:
        if "puissance_moyenne_W" in c:
            im, ic = c["puissance_moyenne_W"] / v_nom, c["puissance_crete_W"] / v_rng[0]
        else:
            im, ic = c["courant_moyen_A"], c["courant_crete_A"]
        # crête simultanée : seules les unités qui forcent en même temps comptent (pattes en appui d'une allure)
        im, ic = im * c["quantite"], ic * max(1.0, c["quantite"] * float(c.get("simultaneite", 1.0)))
        i_moy += im
        i_crete += ic
        p_moy += im * v_nom
        arch["bilan"].append({"charge": c["nom"], "quantite": c["quantite"], "courant_moyen_A": round(im, 3), "courant_crete_A": round(ic, 3),
                              "puissance_moyenne_W": round(im * v_nom, 2)})
    arch["courant_moyen_A"], arch["courant_crete_A"], arch["puissance_moyenne_W"] = round(i_moy, 3), round(i_crete, 3), round(p_moy, 2)
    # protection et coupure
    vol = any(f.get("type") == "vol_multirotor" for f in cdc.get("fonctions") or [])
    _proteger_bus(arch, source, bus, v_nom, v_rng, i_moy, i_crete, vol)
    conn = _connecteur(i_moy * 1.25, i_crete)
    arch["connecteur_principal"] = conn["ref"]
    arch["verifications"].append(dim.verif(f"connecteur {conn['ref']} : courant continu ≥ 1,25 × moyen (A)", conn["courant_A"], 1.25 * i_moy))
    if source.get("courant_max_A"):
        arch["verifications"].append(dim.verif("crête du bus ≤ débit de la source (A)", i_crete, source["courant_max_A"], "<="))
    # fils : tronc batterie → distribution, puis une branche par charge du bus
    tronc = _awg(i_moy, i_crete)
    arch["fils"].append({"de": source["ref"], "vers": "distribution", "awg": tronc["awg"], "longueur_m": LONGUEUR_TRONC_M,
                         "courant_A": round(i_moy, 2), "couleurs": "rouge (+), noir (−)"})
    chute_tronc = 2 * LONGUEUR_TRONC_M * cat.RESISTIVITE_CUIVRE / tronc["section_mm2"] * i_moy
    for b in arch["bilan"]:
        a = _awg(b["courant_moyen_A"] / max(1, b["quantite"]), b["courant_crete_A"] / max(1, b["quantite"]))
        chute = chute_tronc + 2 * longueur_branche_m * cat.RESISTIVITE_CUIVRE / a["section_mm2"] * b["courant_moyen_A"] / max(1, b["quantite"])
        arch["fils"].append({"de": "distribution", "vers": b["charge"], "awg": a["awg"], "longueur_m": round(longueur_branche_m, 2),
                             "courant_A": round(b["courant_moyen_A"] / max(1, b["quantite"]), 2), "quantite": b["quantite"],
                             "chute_V": round(chute, 3)})
        arch["verifications"].append(dim.verif(f"chute de tension vers {b['charge']} ≤ 3 % (V)", chute, 0.03 * v_nom, "<="))
    arch["fils"].append({"de": "carte de commande", "vers": "capteurs, pilotes, servos (signaux)", "awg": 26, "longueur_m": round(longueur_branche_m, 2),
                         "courant_A": 0.02, "couleurs": "jaune/blanc (signal), rouge, noir ; connecteurs " + ("JST-PH" if True else "")})
    return arch


# --------------------------------------------------------------------------- conception complète

def _masse_structure_estimee(cdc: dict[str, Any], masse_utile_g: float) -> tuple[float, str]:
    dims = cdc.get("dimensions_max_mm")
    if isinstance(dims, list) and len(dims) >= 2 and all(isinstance(x, (int, float)) and x > 0 for x in dims[:2]):
        x, y = float(dims[0]), float(dims[1])
        z = float(dims[2]) if len(dims) > 2 else 0.4 * min(x, y)
        # plateau de 4 mm + parois de 3 mm sur le pourtour, PETG (1,27 g/cm³), remplissage 40 % des parois imprimées
        v = (x * y * 4 + 2 * (x + y) * z * 3 * 0.4) / 1000.0
        return v * 1.27, f"plateau 4 mm + parois 3 mm d'une enveloppe {x:.0f}×{y:.0f}×{z:.0f} mm en PETG"
    return 0.35 * masse_utile_g, "35 % de la masse des composants et de la charge (fraction structurelle usuelle d'un engin)"


def concevoir_projet(cdc: dict[str, Any], *, masse_structure_mesuree_g: float | None = None,
                     longueur_branche_m: float | None = None,
                     mesures_dynamiques: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Dimensionnement complet d'un cahier normalisé. Rend le dossier de conception (dict sérialisable).
    `mesures_dynamiques` : {id de fonction: mesures de la marche simulée} (voir engineering_dynamique.reboucler)."""
    cdc, _ = normaliser_cahier(cdc)
    hyp = list(cdc.get("hypotheses") or [])
    charge = float(cdc.get("charge_utile_kg") or 0.0) * 1000.0
    fonctions = [f for f in cdc.get("fonctions") or [] if f.get("type") in TYPES_FONCTION]
    # mains d'un humanoïde : à l'échelle de sa stature (bras de levier du serrage tiré de la main humaine)
    bip = next((f for f in fonctions if f["type"] == "locomotion_pattes" and f["parametres"].get("hauteur_mm")
                and int(f["parametres"].get("nombre_pattes") or 0) == 2), None)
    for f in fonctions:
        if bip is not None and f["type"] == "prehension":
            H_b = float(bip["parametres"]["hauteur_mm"])
            if not f["parametres"].get("bras_levier_mm"):
                f["parametres"]["bras_levier_mm"] = round(dim.bras_levier_main_humaine(H_b), 1)
                hyp.append(f"{f['id']} : main à l'échelle d'une stature de {H_b:g} mm, serrage à "
                           f"{f['parametres']['bras_levier_mm']:g} mm de l'articulation des doigts (½ longueur de main, 0,108 H)")
    for f in fonctions:
        if cdc.get("autonomie_min") and f["type"] in ("vol_multirotor", "roulage", "locomotion_pattes") and not f["parametres"].get("autonomie_min"):
            f["parametres"]["autonomie_min"] = cdc["autonomie_min"]
        if f["type"] == "vol_multirotor" and charge and not f["parametres"].get("charge_utile_kg"):
            f["parametres"]["charge_utile_kg"] = charge / 1000.0
    autonomie = float(cdc.get("autonomie_min") or max([float(f["parametres"].get("autonomie_min") or 0) for f in fonctions] or [0]))
    secteur = cdc.get("alimentation") == "secteur"
    if longueur_branche_m is None:
        dims = cdc.get("dimensions_max_mm") or []
        longueur_branche_m = max(0.15, 0.5 * (float(dims[0]) + float(dims[1])) / 1000.0) if len(dims) >= 2 else 0.3
    perception = choisir_capteurs(cdc)
    vol_f = next((f for f in fonctions if f["type"] == "vol_multirotor"), None)
    autres_f = [f for f in fonctions if f is not vol_f]
    masse_totale = charge + 500.0
    tension_bus = 12.0
    historique = []
    relance = False
    resultat: dict[str, Any] = {}
    for tour in range(10):
        sss = []
        for f in autres_f:
            fn = dim.DIMENSIONNEURS[f["type"]]
            p = {**f["parametres"], "id": f["id"]}
            if mesures_dynamiques and f["id"] in mesures_dynamiques:
                p["mesures_dynamiques"] = mesures_dynamiques[f["id"]]
            if f["type"] in ("roulage", "locomotion_pattes"):
                ss = fn(p, masse_totale, tension_bus)
            elif f["type"] in ("translation", "rotation_continue"):
                ss = fn(p, tension_bus if f["type"] == "rotation_continue" else max(tension_bus, 12.0))
            else:
                ss = fn(p)
            ss["description"] = f.get("description")
            sss.append(ss)
        cons = [c for ss in sss + [perception] for c in ss["consommateurs"]]
        masse_autres = charge * 0 + sum(dim.masse_composants(ss) for ss in sss + [perception])
        vol = None
        if vol_f:
            # puissance des autres charges (capteurs, commande ≈ 3 W) vue par la batterie du vol
            p_autres = sum(c["courant_moyen_A"] * c["quantite"] * c["tension_V"][1] for c in cons) + 3.0
            mission = " ".join(str(x or "") for x in (cdc.get("titre"), cdc.get("besoin"), vol_f.get("description"),
                                                       cdc.get("environnement")))
            vol = dim.dimensionner_vol({**vol_f["parametres"], "id": vol_f["id"], "mission": mission,
                                        "masse_structure_mesuree_g": masse_structure_mesuree_g,
                                        "masse_max_g": float(cdc.get("masse_max_kg") or 0.0) * 1000.0 or None},
                                       masse_autres + 40.0, p_autres)
            vol["description"] = vol_f.get("description")
            sss.insert(0, vol)
            cons = [c for ss in sss + [perception] for c in ss["consommateurs"]]
        commande = choisir_commande(cdc, cons, vol if vol and vol["faisable"] else None)
        cons_tous = [dict(c) for c in cons + commande["consommateurs"]]
        # source d'énergie : architecture sur une source provisoire de la bonne tension, puis la source réelle choisie sur
        # le bilan de cette architecture (puissance moyenne, crête au bus), puis l'architecture définitive sur elle
        lo, hi, raisons_bus = fenetre_bus(cons_tous, [])
        regulee = any(c.get("rail") not in (None, "bus") and c["courant_crete_A"] > 0 for c in cons_tous)
        lo_b = max(lo, 6.0 if regulee else lo)          # un abaisseur 5 V demande au moins 6 V en entrée
        source, v_est = None, max(lo_b, min(hi, tension_bus))
        if vol and vol["faisable"]:
            source = vol["batterie"]
        else:
            if secteur:
                v_est = next((v for v in ((24.0, 12.0, 5.0) if any(c.get("pilote") == "pas_a_pas" for c in cons_tous) else (12.0, 24.0, 5.0))
                              if lo_b <= v <= hi), None)
            if v_est is not None and lo_b <= hi:
                prov = {"ref": "source provisoire", "type": "secteur" if secteur else "provisoire", "tension_nominale_V": v_est,
                        "tension_min_V": v_est * (0.97 if secteur else 0.93), "tension_max_V": v_est * (1.03 if secteur else 1.07)}
                cons_p = json.loads(json.dumps(cons_tous))
                choisir_pilotes(cons_p, (prov["tension_min_V"], prov["tension_max_V"]))
                arch_p = architecture_electrique(cdc, cons_p, prov, commande, longueur_branche_m)
                if secteur:
                    alim = next((a for a in sorted(cat.ALIMENTATIONS_SECTEUR, key=lambda a: a["masse_g"])
                                 if a["tension_V"] == v_est and a["courant_A"] >= 1.25 * arch_p["courant_crete_A"]), None)
                    if alim:
                        source = {**alim, "type": "secteur", "tension_nominale_V": alim["tension_V"], "tension_min_V": alim["tension_V"] * 0.97,
                                  "tension_max_V": alim["tension_V"] * 1.03, "courant_max_A": alim["courant_A"], "categorie": "carte_electronique"}
                else:
                    minutes = autonomie or 60.0
                    if not autonomie and tour == 0:
                        hyp.append("autonomie de 60 min (non fixée)")
                    source, _ = choisir_batterie_projet(lo_b, hi, arch_p["puissance_moyenne_W"] / 0.95 * minutes / 60.0,
                                                        arch_p["courant_crete_A"] * v_est / lo_b)
        if source is None and not relance and lo > tension_bus * 1.1:
            # bus imposé plus haut par d'autres charges (actionneurs 24-48 V) : on redimensionne les moteurs pour ce bus
            relance, tension_bus = True, lo
            hyp.append(f"bus relevé à {lo:g} V par les charges qui l'exigent ; moteurs choisis pour cette tension")
            continue
        if source is None:
            resultat = {"faisable": False, "ecart": f"aucune source d'énergie pour un bus {lo_b:.1f}-{hi:.1f} V ({'; '.join(raisons_bus)})",
                        "sous_systemes": sss + [perception, commande]}
            break
        v_bus = (source["tension_min_V"], source["tension_max_V"])
        pilotes, verifs_pil, ecarts_pil = choisir_pilotes(cons_tous, v_bus)
        commande = choisir_commande(cdc, cons_tous[:len(cons)], vol if vol and vol["faisable"] else None)
        # la commande rechoisie (les pilotes ont fixé les signaux) peut changer de carte : ce sont ses consommateurs à
        # elle que l'architecture alimente, pas ceux du premier choix
        cons_tous = cons_tous[:len(cons)] + [dict(c) for c in commande["consommateurs"]]
        arch = architecture_electrique(cdc, cons_tous, source, commande, longueur_branche_m)
        if (source.get("type") not in ("secteur",) and not (vol and vol["faisable"]) and source.get("courant_max_A")
                and arch["courant_crete_A"] > source["courant_max_A"] and v_est is not None):
            # la crête recalculée à la tension réelle du pack dépasse son débit : pack redimensionné sur cette crête
            # jamais moins d'énergie que le pack qu'il remplace (son autonomie a été vérifiée sur le bilan complet)
            e_utile = max(arch["puissance_moyenne_W"] / 0.95 * (autonomie or 60.0) / 60.0,
                          float(source.get("energie_Wh") or 0.0) * dim.PROFONDEUR_DECHARGE)
            plus, _ = choisir_batterie_projet(lo_b, hi, e_utile, arch["courant_crete_A"])
            if plus is not None:
                source = plus
                v_bus = (source["tension_min_V"], source["tension_max_V"])
                pilotes, verifs_pil, ecarts_pil = choisir_pilotes(cons_tous, v_bus)
                arch = architecture_electrique(cdc, cons_tous, source, commande, longueur_branche_m)
        elec = dim.sous_systeme("energie_electricite", "energie_electricite")
        if not (vol and vol["faisable"]):
            elec["composants"].append(dim.composant("source d'énergie", source, 1, source.get("categorie"),
                                                    **({"energie_Wh": round(float(source["energie_Wh"]), 1)} if source.get("energie_Wh") else {})))
        elec["composants"] += pilotes + arch["composants"]
        elec["verifications"] += verifs_pil + arch["verifications"]
        for e in ecarts_pil + arch["ecarts"]:
            elec["faisable"] = False
            elec["ecart"] = (elec.get("ecart", "") + " ; " + e).strip(" ;")
        # autonomie réelle (hors vol, déjà calculée par le dimensionnement du vol)
        if not (vol and vol["faisable"]) and source.get("type") != "secteur":
            duree = dim.PROFONDEUR_DECHARGE * source["energie_Wh"] / max(arch["puissance_moyenne_W"] / 0.95, 1e-6) * 60.0
            elec["calculs"].append(dim.calcul("autonomie", duree, "min", "0,8 × E / (P_moyenne / 0,95) × 60"))
            elec["verifications"].append(dim.verif("autonomie ≥ demandée (min)", duree, autonomie or 60.0))
            elec["autonomie_min"] = round(duree, 1)
        fils_g = sum(f.get("longueur_m", 0) * f.get("quantite", 1) * 2 * next(a["section_mm2"] for a in cat.AWG if a["awg"] == f["awg"]) * 8.96
                     * 1.3 for f in arch["fils"])
        elec["composants"].append({"role": "fils et connecteurs", "ref": f"fil silicone + {arch['connecteur_principal']}", "quantite": 1,
                                   "masse_g": round(fils_g + 15.0, 1), "enveloppe_mm": None, "trous": None, "categorie": None,
                                   "source": "masse du cuivre des fils du câblage × 1,3 (isolant) + connecteurs", "verifie": False})
        sss.append(perception) if perception["composants"] else None
        sss += [commande, elec]
        m_comp = sum(dim.masse_composants(ss) for ss in sss)
        if vol and vol["faisable"]:
            # la masse du vol inclut déjà la structure estimée, la batterie et la propulsion
            m_struct = vol["masse_structure_estimee_g"] or masse_structure_mesuree_g or 0.0
            note_struct = "cadre multirotor (estimation)" if vol["masse_structure_estimee_g"] else "structure conçue (mesurée)"
        elif masse_structure_mesuree_g is not None:
            m_struct, note_struct = masse_structure_mesuree_g, "structure conçue (mesurée)"
        else:
            m_struct, note_struct = _masse_structure_estimee(cdc, m_comp + charge)
        nouvelle = charge + m_comp + m_struct + sum(ss.get("masse_segments_g", 0.0) for ss in sss)
        historique.append(round(nouvelle, 1))
        resultat = {"faisable": all(ss.get("faisable", True) for ss in sss), "sous_systemes": sss, "architecture": arch,
                    "source": source, "masse_totale_g": round(nouvelle, 1), "masse_structure_g": round(m_struct, 1),
                    "origine_masse_structure": note_struct}
        v_n = source["tension_nominale_V"]
        resultat["masse_dimensionnement_g"] = round(masse_totale, 1)
        resultat["tension_dimensionnement_V"] = tension_bus
        if abs(nouvelle - masse_totale) <= 0.01 * nouvelle and abs(v_n - tension_bus) <= 0.05 * v_n:
            break
        # choix discrets (nombre d'éléments de batterie, actionneur suivant) : la boucle peut osciller entre deux conceptions.
        # Passé deux tours, elle devient conservatrice : on dimensionne pour la plus lourde masse et la plus basse tension
        # rencontrées, et l'on s'arrête dès que la conception tient sa propre masse réelle (≤ masse de dimensionnement)
        if tour >= 2 and nouvelle <= masse_totale * 1.01 and v_n >= tension_bus * 0.95:
            break
        if tour >= 2:
            masse_totale, tension_bus = max(masse_totale, nouvelle), min(tension_bus, v_n)
        else:
            masse_totale, tension_bus = nouvelle, v_n
    resultat["bouclage_masse_g"] = historique
    m_dim = resultat.get("masse_dimensionnement_g") or 0.0
    resultat["bouclage_converge"] = bool(historique) and historique[-1] <= m_dim * 1.01
    return assembler_dossier(cdc, resultat, hyp)


def choisir_batterie_projet(lo: float, hi: float, energie_Wh: float, courant_crete_A: float):
    return dim.choisir_batterie(lo, hi, energie_Wh, courant_crete_A, "auto")


# Organes d'usage : ce qu'un objet fini doit offrir à son utilisateur sans démontage, discret mais accessible
C_CHARGE = 0.5                  # courant de charge standard des fiches Li-ion et LiPo (0,5 C)
H_CONVECTION_W_M2K = 5.0        # convection naturelle de l'air, paroi verticale (ordre de grandeur des manuels)
ECHAUFFEMENT_INTERNE_MAX_K = 15.0   # au-delà, l'électronique et la batterie vieillissent (loi d'Arrhenius)
E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


def _e24_au_dessus(x: float) -> float:
    dec = 10 ** math.floor(math.log10(x))
    return next((v * dec for v in E24 if v * dec >= x - 1e-9), 10 * dec)


def organes_usage(cdc: dict[str, Any], sss: list[dict[str, Any]], arch: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Charge, accès batterie, service, commande, mesure de la batterie et aération, chacun dimensionné ; la mise en
    volume les intègre au carénage (ouverture discrète : dessous, dos ou sous un capot, jamais dans la course d'un
    membre ni sous une hélice)."""
    if not arch:
        return []
    out: list[dict[str, Any]] = []
    comps = [c for ss in sss for c in ss.get("composants") or []]
    batt = next((c for c in comps if c.get("role") == "source d'énergie" and c.get("energie_Wh")), None)
    v_nom, v_max = arch["tension_bus_V"][1], arch["tension_bus_V"][2]
    if batt is not None:
        ah = batt["energie_Wh"] / v_nom
        i_ch = C_CHARGE * ah
        conn = _connecteur(i_ch, i_ch)
        lipo = "LiPo" in batt["ref"]
        cellules = max(1, round(v_max / 4.2))
        out.append({"organe": "port de charge", "ref": conn["ref"], "courant_A": round(i_ch, 2),
                    "tension_fin_de_charge_V": round(v_max, 2), "duree_h": round(1 / C_CHARGE, 1),
                    "regle": f"0,5 C ({i_ch:.1f} A) en courant constant puis {v_max:g} V en tension constante ; "
                             + ("chargeur équilibreur (LiPo sans BMS)" if lipo else "par le BMS du pack"),
                    "placement": "en retrait dans le carénage, détrompé, sous un cache ; hors de la course des membres"})
        if lipo:
            out.append({"organe": "prise d'équilibrage", "ref": f"JST-XH {cellules + 1} broches",
                        "regle": f"{cellules} cellules : une broche par cellule plus le commun",
                        "placement": "à côté du port de charge, sous le même cache"})
        e = sorted(batt.get("enveloppe_mm") or [0, 0, 0], reverse=True)
        out.append({"organe": "trappe d'accès batterie", "ouverture_mm": [round(e[0] + 10, 1), round(e[1] + 10, 1)],
                    "regle": "deux plus grandes faces de la batterie + 5 mm de jeu par côté ; fermeture par vis imperdables "
                             "ou quart de tour ; batterie retenue par sangle, jamais par la trappe",
                    "placement": "dessous ou dos, du côté opposé aux appuis et aux hélices"})
        # mesure de la batterie par le microcontrôleur : pont diviseur ramenant la tension pleine charge sous 3,0 V
        r2 = 10.0
        r1 = _e24_au_dessus(r2 * (v_max / 3.0 - 1.0))
        out.append({"organe": "mesure de la tension batterie", "ref": f"pont diviseur {r1:g} kΩ / {r2:g} kΩ",
                    "r1_kohm": r1, "r2_kohm": r2, "tension_min_V": round(arch["tension_bus_V"][0], 2),
                    "tension_max_V": round(v_max, 2), "tension_adc_max_V": round(v_max * r2 / (r1 + r2), 3),
                    "regle": "R1 = R2·(Vmax/3,0 − 1) arrondie au-dessus (E24) : jamais plus de 3,0 V sur l'entrée analogique",
                    "placement": "sur la carte de commande ; voyant d'état visible de l'extérieur"})
    mcu = next((ss["microcontroleur"] for ss in sss if ss.get("microcontroleur")), None)
    if mcu:
        out.append({"organe": "port de programmation", "ref": f"USB de {mcu['ref']}",
                    "regle": "reprogrammer sans démonter", "placement": "sous la trappe de service ou la trappe batterie"})
    out.append({"organe": "commande marche/arrêt", "ref": arch.get("coupure"),
                "regle": "atteignable sans passer la main près d'une pièce mobile", "placement": "dos ou dessus, en retrait"})
    for p in arch.get("protections") or []:
        if p["fonction"] == "arrêt d'urgence":
            out.append({"organe": "arrêt d'urgence", "ref": p["ref"], "regle": "visible et atteignable (ISO 13850), jamais masqué",
                        "placement": "dessus ou dos, saillant et rouge sur fond jaune : la seule pièce volontairement visible"})
    # aération : pertes internes contre convection naturelle sur la surface du carénage
    pertes = sum(r.get("pertes_W") or 0.0 for r in arch.get("rails") or []) + sum(
        p.get("pertes_W") or 0.0 for p in arch.get("protections") or [])
    dims = [float(x) for x in cdc.get("dimensions_max_mm") or [] if isinstance(x, (int, float)) and x > 0]
    if pertes > 0 and len(dims) >= 2:
        x, y = dims[0] / 1000, dims[1] / 1000
        z = dims[2] / 1000 if len(dims) > 2 else 0.4 * min(x, y)
        aire = 2 * (x * y + x * z + y * z)
        dT = pertes / (H_CONVECTION_W_M2K * aire)
        out.append({"organe": "aération", "pertes_W": round(pertes, 2), "echauffement_K": round(dT, 1),
                    "necessaire": dT > ECHAUFFEMENT_INTERNE_MAX_K,
                    "regle": f"ΔT = P/(h·S), h = {H_CONVECTION_W_M2K:g} W/m²K, S = {aire:.3f} m² ; ouïes si ΔT > "
                             f"{ECHAUFFEMENT_INTERNE_MAX_K:g} K",
                    "placement": "ouïes basses et hautes (tirage), masquées sous les arêtes du carénage"})
    return out



def assembler_dossier(cdc: dict[str, Any], r: dict[str, Any], hyp: list[str]) -> dict[str, Any]:
    sss = r.get("sous_systemes", [])
    verifs = []
    for ss in sss:
        for v in ss.get("verifications", []):
            verifs.append({**v, "sous_systeme": ss["id"]})
        hyp += [f"{ss['id']} : {h}" for h in ss.get("hypotheses", [])]
    masse_max = cdc.get("masse_max_kg")
    if masse_max and r.get("masse_totale_g"):
        verifs.append({**dim.verif("masse totale ≤ masse maximale (kg)", r["masse_totale_g"] / 1000.0, float(masse_max), "<="),
                       "sous_systeme": "projet"})
    dims = cdc.get("dimensions_max_mm") or []
    if len(dims) >= 3 and r.get("sous_systemes"):
        v_comp = sum(math.prod(c["enveloppe_mm"]) if c.get("enveloppe_mm") and len(c["enveloppe_mm"]) == 3 else
                     (math.pi * (c["enveloppe_mm"][0] / 2) ** 2 * c["enveloppe_mm"][1] if c.get("enveloppe_mm") and len(c["enveloppe_mm"]) == 2 else 0)
                     * 1 for ss in sss for c in ss["composants"] for _ in range(c["quantite"]))
        verifs.append({**dim.verif("volume des composants ≤ 50 % de l'enveloppe permise (mm³)", v_comp, 0.5 * math.prod(dims[:3]), "<="),
                       "sous_systeme": "projet"})
    if r.get("bouclage_masse_g"):
        reel, dimm = r["bouclage_masse_g"][-1], r.get("masse_dimensionnement_g") or 0.0
        verifs.append({**dim.verif("bouclage de masse : masse réelle au plus 1 % au-dessus de la masse de dimensionnement (%)",
                                   100 * (reel - dimm) / reel if dimm else 100.0, 1.0, "<="), "sous_systeme": "projet"})
    if r.get("architecture"):
        # netlist tirée de l'architecture et du brochage : aucun fil en l'air, tout alimenté, tout relié
        from application import engineering_netlist as nl
        for v in nl.construire({"sous_systemes": sss, "architecture_electrique": r["architecture"]})["verifications"]:
            verifs.append({**v, "sous_systeme": "netlist"})
    ecarts = [f"{ss['id']} : {ss['ecart']}" for ss in sss if ss.get("ecart")]
    if r.get("ecart"):
        ecarts.append(r["ecart"])
    nomenclature = nomenclature_projet(sss)
    dossier = {
        "schema": "aurora.conception.v1", "titre": cdc.get("titre"), "cahier_des_charges": cdc,
        "faisable": bool(r.get("faisable")) and not ecarts, "ecarts": ecarts,
        "sous_systemes": sss, "architecture_electrique": r.get("architecture"), "masse_totale_g": r.get("masse_totale_g"),
        "masse_structure_g": r.get("masse_structure_g"), "origine_masse_structure": r.get("origine_masse_structure"),
        "bouclage_masse_g": r.get("bouclage_masse_g"), "masse_dimensionnement_g": r.get("masse_dimensionnement_g"),
        "bouclage_converge": r.get("bouclage_converge"), "nomenclature": nomenclature, "verifications": verifs,
        "conforme": bool(r.get("faisable")) and not ecarts and all(v["ok"] for v in verifs),
        "hypotheses": hyp, "gamme_electrique": gamme_electrique(sss, r.get("architecture")),
        "contraintes_structure": contraintes_structure(cdc, sss, r.get("architecture")),
        "organes_usage": organes_usage(cdc, sss, r.get("architecture")),
    }
    brancher_mesure_batterie(dossier)
    dossier["resume"] = resume(dossier)
    return dossier


def brancher_mesure_batterie(dossier: dict[str, Any]) -> None:
    """Relie le pont diviseur de mesure de la batterie à une entrée analogique libre du microcontrôleur (ligne
    `ADC mesure de la tension batterie`, rôle VBAT) ; sans entrée libre, une vérification échoue."""
    pont = next((o for o in dossier.get("organes_usage") or [] if o["organe"] == "mesure de la tension batterie"), None)
    ss = next((s for s in dossier.get("sous_systemes") or [] if s.get("brochage") and s.get("microcontroleur")), None)
    if pont is None or ss is None:
        return
    mcu, b = ss["microcontroleur"], ss["brochage"]
    pris = {x for l in b["table"] for x in l["broches"]} | set(mcu.get("i2s_reservees") or [])
    libres = sorted((x for x in mcu["broches"] if "adc" in x["caps"] and x["nom"] not in pris), key=lambda x: len(x["caps"]))
    ok = bool(libres)
    if ok:
        b["table"].append({"broches": [libres[0]["nom"]], "usage": "ADC mesure de la tension batterie", "type": "adc",
                           "composant": "mesure de la tension batterie", "indice": 1, "roles": ["VBAT"], "nature": None})
        pont["broche"] = libres[0]["nom"]
    v = dim.verif("entrée analogique libre pour la mesure de la batterie", 1 if ok else 0, 1)
    ss.setdefault("verifications", []).append(v)
    dossier["verifications"].append({**v, "sous_systeme": ss["id"]})
    dossier["conforme"] = dossier["conforme"] and ok


def nomenclature_projet(sss: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lignes: dict[str, dict[str, Any]] = {}
    for ss in sss:
        for c in ss.get("composants", []):
            l = lignes.setdefault(c["ref"], {"ref": c["ref"], "role": c["role"], "quantite": 0, "masse_unitaire_g": c["masse_g"],
                                             "source": c.get("source"), "verifie": c.get("verifie", False), "sous_systemes": []})
            l["quantite"] += c["quantite"]
            if ss["id"] not in l["sous_systemes"]:
                l["sous_systemes"].append(ss["id"])
    return sorted(lignes.values(), key=lambda l: (-l["masse_unitaire_g"] * l["quantite"]))


def gamme_electrique(sss: list[dict[str, Any]], arch: dict[str, Any] | None) -> list[str]:
    """Gamme de câblage, de réglage et d'essais tirée de l'architecture (aucune étape propre à un sujet)."""
    if not arch:
        return []
    etapes = []
    comps = [c for ss in sss for c in ss.get("composants", [])]
    etapes.append(f"Préparer la source ({arch['source']}) : souder le connecteur {arch['connecteur_principal']}, "
                  f"tronc en {arch['fils'][0]['awg']} AWG rouge/noir, gaine thermorétractable.")
    p = arch.get("protection") or {}
    if p.get("fusible_A"):
        etapes.append(f"Poser le porte-fusible au plus près du + batterie : {p.get('famille', 'fusible')} {p['fusible_A']:g} A ({p['regle']}).")
    else:
        etapes.append(f"Protection : {p.get('type')} ; {p.get('regle')}.")
    etapes.append(f"Poser la coupure générale : {arch['coupure']}.")
    for pr in arch.get("protections") or []:
        if pr.get("ref") and pr["ref"] != "sans objet":
            etapes.append(f"Protection, {pr['fonction']} : {pr['ref']}" + (f" ({pr['regle']})" if pr.get("regle") else "") + ".")
    for r in arch.get("rails", []):
        if r["source"].startswith(("régulateur 3,3 V de la carte", "BEC")):
            etapes.append(f"Rail {r['rail']} : pris sur {r['source']} ({r['courant_A']:.2f} A) pour {', '.join(r['charges'])}.")
            continue
        etapes.append(f"Câbler le rail {r['rail']} depuis {r['source']} ; mesurer la tension à vide au multimètre avant de "
                      f"brancher {', '.join(r['charges'])}.")
    for c in comps:
        if c.get("reglage"):
            etapes.append(f"Régler {c['ref']} : {c['reglage']}" + (" ; poser son radiateur." if c.get("radiateur") else "."))
    for c in comps:
        if c["categorie"] == "moteur_brushless":
            etapes.append("Souder les trois phases de chaque moteur sur son ESC ; protocole DShot dans le contrôleur de vol ; vérifier "
                          "le sens de rotation hélices retirées et l'inverser par logiciel (deux moteurs en sens inverse).")
            break
    etapes.append("Signaux : câbler chaque liaison selon le brochage (fils 26 AWG, masse commune entre logique et puissance).")
    etapes.append("Contrôles avant mise sous tension : continuité de chaque fil, absence de court-circuit entre + et − du bus "
                  "(> 1 kΩ), polarité de chaque connecteur.")
    etapes.append("Première mise sous tension à travers un limiteur de courant (ampoule ou « smoke stopper »), sans moteur "
                  f"attelé : courant de repos attendu {sum(b['courant_moyen_A'] for b in arch['bilan'] if 'moteur' not in b['charge']):.2f} A.")
    etapes.append(f"Essais fonctionnels : chaque actionneur seul, puis ensemble ; mesurer le courant moyen du bus (prévu "
                  f"{arch['courant_moyen_A']:.2f} A) et la température des pilotes et régulateurs après 10 min.")
    return etapes


def contraintes_structure(cdc: dict[str, Any], sss: list[dict[str, Any]], arch: dict[str, Any] | None) -> list[str]:
    """Contraintes chiffrées que la structure et l'habillage doivent respecter (fonction d'abord, forme ensuite)."""
    out = []
    for ss in sss:
        if ss["fonction"] == "vol_multirotor" and ss.get("faisable") and ss.get("diametre_helice_mm"):
            d = ss["diametre_helice_mm"]
            n = ss.get("rotors", 4)
            jeu = max(3.0, d / 20.0)
            rho = (d + jeu) / (2 * math.sin(math.pi / n))
            out.append(f"Moteurs à au moins {rho:.0f} mm de l'axe central ({n} rotors de Ø{d:.0f} mm, jeu {jeu:.0f} mm entre disques) ; "
                       f"empattement diagonal ≥ {2 * rho:.0f} mm.")
            out.append("Batterie au centre de poussée (centre de gravité sur l'axe des moteurs à ±5 mm), sanglée, accessible sans outil.")
        if ss["fonction"] == "roulage" and ss.get("faisable"):
            roue = next(c for c in ss["composants"] if c["role"] == "roue")
            out.append(f"Roues de Ø{roue['enveloppe_mm'] and roue['enveloppe_mm'][0] or ''} : garde au sol ≥ 10 % du diamètre ; voie "
                       f"≥ 2 × hauteur du centre de gravité × tan(pente max) × 1,5 pour ne pas basculer en dévers.")
        if ss["fonction"] == "articulation" and ss.get("faisable"):
            out.append("Segments du bras : " + ", ".join(f"{l:.0f} mm" for l in ss.get("longueurs_segments_mm", []))
                       + " ; flèche au bout ≤ 1 mm sous la charge (raidir le premier segment en premier).")
        if ss["fonction"] == "translation" and ss.get("faisable"):
            out.append("Axe linéaire : moteur aligné sur la vis par un accouplement élastique ; palier fixe côté moteur, palier libre "
                       "à l'autre bout ; butées de fin de course mécaniques au-delà des capteurs.")
    if arch:
        pertes = sum(r.get("pertes_W", 0.0) for r in arch.get("rails", []))
        if pertes > 1.0:
            out.append(f"Évacuer {pertes:.1f} W de pertes des régulateurs : ouïes ou contact avec une paroi métallique.")
        out.append(f"Prévoir un passage de fils de Ø ≥ {max(5.0, 2.5 * (4 - (arch['fils'][0]['awg'] - 10) / 4)):.0f} mm pour le tronc "
                   f"({arch['fils'][0]['awg']} AWG) et des serre-câbles tous les 80 mm.")
    env = cdc.get("environnement")
    if env in ("exterieur", "humide", "eau"):
        out.append("Électronique dans un boîtier fermé (indice IP54 au moins) : joints aux couvercles, presse-étoupes aux "
                   "passages de câbles, connecteurs vers le bas.")
    return out


def resume(d: dict[str, Any]) -> dict[str, Any]:
    v = d["verifications"]
    out = {"conforme": d["conforme"], "verifications_ok": sum(1 for x in v if x["ok"]), "verifications": len(v),
           "masse_totale_g": d.get("masse_totale_g"), "composants": sum(l["quantite"] for l in d["nomenclature"]),
           "references_verifiees": sum(1 for l in d["nomenclature"] if l["verifie"]), "references": len(d["nomenclature"])}
    if not d["faisable"]:
        # une conception incomplète n'a pas de performances : aucune autonomie ni vitesse partielle n'est rapportée
        out["masse_totale_g"] = None
        return out
    for ss in d["sous_systemes"]:
        for c in ss.get("calculs", []):
            if c["grandeur"] in ("autonomie en stationnaire", "autonomie"):
                out["autonomie_min"] = c["valeur"]
            if c["grandeur"] == "vitesse atteinte":
                out["vitesse_m_s"] = c["valeur"]
    return out


# --------------------------------------------------------------------------- exploration de concepts

# Espace de conception de chaque fonction : paramètres d'architecture qu'un ingénieur fait varier quand la demande ne les
# fixe pas. Ce sont des choix d'architecture (nombre de rotors, roues motrices, articulations), jamais des performances.
ESPACE_DE_CONCEPTION = {
    "vol_multirotor": {"nombre_rotors": [4, 6, 8]},
    "roulage": {"roues_motrices": [2, 4], "nombre_roues": [3, 4, 6]},
    # bipède : 6 articulations par jambe (lacet de hanche pour tourner, cheville en deux axes pour l'équilibre statique) ;
    # quadrupède/hexapode : 3 (abduction, hanche, genou) ou 4 (avec cheville)
    "locomotion_pattes": lambda p: {"articulations_par_patte": [6] if int(p.get("nombre_pattes") or 2) == 2 else [3, 4]},
    "translation": {},
    "articulation": {},
}
SOLS_ACCIDENTES = ("gravier", "herbe", "terre", "sable", "neige")


def _substitutions_de_mobilite(f: dict[str, Any], cdc: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    """Autres principes de locomotion pour la même mission : des roues à la place des pattes et inversement. La
    substitution garde la vitesse, et dit ce qu'elle perd (une marche d'escalier ne se franchit pas avec des roues plus
    petites que deux fois sa hauteur)."""
    p = f["parametres"]
    out = []
    if f["type"] == "roulage":
        dims = cdc.get("dimensions_max_mm") or []
        h = float(dims[2]) if len(dims) >= 3 else 400.0
        for n in (4, 6):
            out.append(("locomotion_pattes", {"nombre_pattes": n, "hauteur_mm": h, "vitesse_marche_m_s": p.get("vitesse_max_m_s"),
                                              "articulations_par_patte": 3, "autonomie_min": p.get("autonomie_min")},
                        f"{n} pattes à la place des roues (terrain {p.get('sol') or 'non précisé'})"))
    elif f["type"] == "locomotion_pattes":
        # même capacité de franchissement : la marche demandée, sinon l'obstacle qu'une patte enjambe (≈ 30 % de la hauteur
        # de hanche) ; une roue motrice franchit ≈ 0,4 × son diamètre
        h = float(p.get("hauteur_mm") or 500.0) * (0.491 if int(p.get("nombre_pattes") or 2) == 2 else 0.9)
        obstacle = float(p.get("hauteur_marche_mm") or 0.0) or 0.3 * h
        d = max(100.0, obstacle / 0.4)
        sol = {"interieur": "interieur", "exterieur": "terre", "humide": "herbe"}.get(cdc.get("environnement") or "", "dur")
        q = {"nombre_roues": 4, "roues_motrices": 4, "vitesse_max_m_s": p.get("vitesse_marche_m_s"), "pente_max_deg": 15.0,
             "sol": sol, "diametre_roue_mm": d, "autonomie_min": p.get("autonomie_min")}
        out.append(("roulage", q, f"base à 4 roues motrices à la place des pattes (roues de {d:.0f} mm pour franchir "
                                  f"{obstacle:.0f} mm, sol {sol}, pente 15°)"))
    return out


def _variantes(cdc: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    cdc, _ = normaliser_cahier(cdc)
    out: list[tuple[str, dict[str, Any]]] = [("lecture du cahier", cdc)]
    for i, f in enumerate(cdc.get("fonctions") or []):
        espace = ESPACE_DE_CONCEPTION.get(f["type"], {})
        if callable(espace):
            espace = espace(f["parametres"])
        for k, valeurs in espace.items():
            for v in valeurs:
                if f["parametres"].get(k) == v:
                    continue
                c = json.loads(json.dumps(cdc))
                c["fonctions"][i]["parametres"][k] = v
                pr = c["fonctions"][i]["parametres"]
                if f["type"] == "roulage" and int(pr.get("roues_motrices") or 2) > int(pr.get("nombre_roues") or 4):
                    continue
                out.append((f"{f['id']} : {k} = {v}", c))
        for t, params, texte in _substitutions_de_mobilite(f, cdc):
            c = json.loads(json.dumps(cdc))
            c["fonctions"][i] = {"id": f["id"], "type": t, "description": texte,
                                 "parametres": {k: v for k, v in params.items() if v is not None}}
            out.append((f"{f['id']} : {texte} [changement de principe]", c))
    return out


def _domine(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """a domine b : au moins aussi bon sur la masse, l'autonomie et le nombre de composants, strictement meilleur sur un."""
    ka = (a["masse_g"], -a["autonomie_min"], a["composants"])
    kb = (b["masse_g"], -b["autonomie_min"], b["composants"])
    return all(x <= y for x, y in zip(ka, kb)) and ka != kb


def explorer_concepts(cdc: dict[str, Any], *, max_variantes: int = 16) -> dict[str, Any]:
    """Dimensionne plusieurs architectures pour la même mission (nombre de rotors, roues motrices, articulations, roues
    contre pattes) et les compare par le calcul : front de Pareto masse / autonomie / nombre de composants parmi les
    conceptions conformes, et la recommandée avec ses gains chiffrés sur la lecture directe du cahier. Une variante
    conforme qui domine la lecture directe est un prototype nouveau justifié par le calcul, pas par l'habitude."""
    variantes = []
    for nom, c in _variantes(cdc)[:max_variantes]:
        try:
            d = concevoir_projet(c)
        except Exception as e:      # noqa: BLE001 — une variante impossible est un résultat, pas une panne
            variantes.append({"id": nom, "conforme": False, "ecart": f"{type(e).__name__}: {e}"})
            continue
        r = d["resume"]
        variantes.append({"id": nom, "conforme": bool(d["conforme"]), "masse_g": r.get("masse_totale_g") or 0.0,
                          "autonomie_min": r.get("autonomie_min") or 0.0, "composants": r.get("composants") or 0,
                          "vitesse_m_s": r.get("vitesse_m_s"), "ecarts": d["ecarts"][:2],
                          "verifications_non_tenues": [v["critere"] for v in d["verifications"] if not v["ok"]][:3],
                          "fonctions": [f"{f['id']}:{f['type']}" for f in c.get("fonctions") or []], "dossier": d})
    for v in variantes:
        v["changement_de_principe"] = v["id"].endswith("[changement de principe]")
    tous_ok = [v for v in variantes if v["conforme"]]
    # le principe demandé (pattes, roues, rotors) est gardé pour la conception retenue ; un autre principe qui fait mieux
    # devient une proposition innovante, chiffrée, soumise au demandeur
    ok = [v for v in tous_ok if not v["changement_de_principe"]]
    front = [v for v in ok if not any(_domine(w, v) for w in ok if w is not v)]
    base = variantes[0] if variantes else None
    rec, justification = None, "aucune architecture conforme : voir les écarts de chaque variante"
    if front:
        # recommandée : la plus légère du front qui garde au moins l'autonomie demandée (toutes la gardent : conformes)
        rec = min(front, key=lambda v: (v["masse_g"], v["composants"], -v["autonomie_min"]))
        if base and base["conforme"] and rec is not base:
            gains = []
            if rec["masse_g"] < base["masse_g"]:
                gains.append(f"{100 * (1 - rec['masse_g'] / base['masse_g']):.0f} % plus léger ({rec['masse_g']:.0f} g contre {base['masse_g']:.0f})")
            if rec["autonomie_min"] > base["autonomie_min"]:
                gains.append(f"autonomie {rec['autonomie_min']:.0f} min contre {base['autonomie_min']:.0f}")
            if rec["composants"] < base["composants"]:
                gains.append(f"{base['composants'] - rec['composants']} composants de moins")
            justification = f"« {rec['id']} » : " + (", ".join(gains) if gains else "équivalent, sur le front de Pareto")
        elif base and not base["conforme"]:
            justification = (f"la lecture directe n'est pas conforme ({'; '.join(base.get('ecarts') or base.get('verifications_non_tenues') or [])}) ; "
                             f"« {rec['id']} » l'est : {rec['masse_g']:.0f} g, {rec['autonomie_min']:.0f} min")
        else:
            justification = "la lecture directe du cahier est déjà sur le front de Pareto et la plus légère"
    propositions = []
    for v in tous_ok:
        if v["changement_de_principe"] and rec and _domine(v, rec):
            propositions.append({"id": v["id"], "masse_g": v["masse_g"], "autonomie_min": v["autonomie_min"],
                                 "gain": f"{100 * (1 - v['masse_g'] / rec['masse_g']):.0f} % plus léger, autonomie "
                                         f"{v['autonomie_min']:.0f} min contre {rec['autonomie_min']:.0f}, "
                                         f"{rec['composants'] - v['composants']} composants de moins"})
    return {"variantes": [{k: v for k, v in x.items() if k != "dossier"} for x in variantes],
            "propositions_innovantes": propositions,
            "front_pareto": [v["id"] for v in front], "recommandee": rec["id"] if rec else None,
            "innovation": bool(propositions) or bool(rec and base and rec is not base and (not base["conforme"] or _domine(rec, base))),
            "justification": justification, "dossier_recommande": rec["dossier"] if rec else None}


# --------------------------------------------------------------------------- dossier écrit

def ecrire_dossier(dossier: dict[str, Any], sortie: Path, compiler_firmware: bool = False) -> dict[str, Any]:
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "conception.json").write_text(json.dumps(dossier, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (sortie / "CONCEPTION.md").write_text(dossier_markdown(dossier), encoding="utf-8")
    (sortie / "schema_electrique.svg").write_text(schema_svg(dossier), encoding="utf-8")
    fichiers = {"json": str(sortie / "conception.json"), "md": str(sortie / "CONCEPTION.md"), "svg": str(sortie / "schema_electrique.svg")}
    if dossier.get("architecture_electrique"):
        from application import engineering_netlist as nl
        net = nl.construire(dossier)
        (sortie / "netlist.net").write_text(nl.kicad(net, dossier.get("titre") or ""), encoding="utf-8")
        (sortie / "netlist.json").write_text(json.dumps(nl.neutre(net, dossier), ensure_ascii=False, indent=1), encoding="utf-8")
        fichiers.update({"netlist_kicad": str(sortie / "netlist.net"), "netlist": str(sortie / "netlist.json")})
    if dossier.get("dynamique"):
        from application import engineering_dynamique as dyn
        fichiers.update(dyn.ecrire_modele(dossier, sortie))
    # firmware de base (projet PlatformIO) depuis le brochage de chaque microcontrôleur ; compilé sur demande
    if any(ss.get("brochage") or ss.get("controleur") for ss in dossier.get("sous_systemes") or []):
        from application import engineering_firmware as fw
        projets = fw.ecrire(dossier, sortie)
        if compiler_firmware:
            for p in projets:
                if p["env"] == "betaflight":
                    continue
                p["compilation"] = fw.verifier_compilation(Path(p["dossier"]))
        fichiers["firmware"] = projets[0]["dossier"] if len(projets) == 1 else [p["dossier"] for p in projets]
        dossier["firmware"] = projets
        (sortie / "conception.json").write_text(json.dumps(dossier, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return fichiers


def _f(x: Any) -> str:
    if isinstance(x, float):
        return f"{x:.3g}" if abs(x) < 100 else f"{x:.0f}"
    return str(x)


def _dynamique_markdown(r: dict[str, Any]) -> list[str]:
    mr = r["marche_reelle"]
    L = ["### Marche simulée (MuJoCo)", "",
         f"Méthode : {r['methode']}. Vitesse demandée {r['vitesse_m_s']:g} m/s, pas de {r['duree_pas_s']:g} s ; "
         f"vitesse tenue avec les actionneurs choisis : **{r['vitesse_validee_m_s']:g} m/s**.", ""]
    if mr["chute"]:
        L.append(f"- Avec les actionneurs choisis : chute à {mr['instant_chute_s']:.2f} s après {mr['distance_m']:.2f} m.")
    else:
        L.append(f"- Avec les actionneurs choisis : {mr['distance_m']:.2f} m parcourus sans chute, "
                 f"{mr['vitesse_moyenne_m_s']:g} m/s mesurés en régime établi.")
    b = r.get("bilan")
    if b:
        L += ["", f"Bilan à {b['vitesse_m_s']:g} m/s : puissance mécanique {b['puissance_mecanique_W']:g} W, pertes Joule "
                  f"{b['pertes_joule_W']:g} W (majorant), veille {b['veille_W']:g} W, autres {b['autres_W']:g} W, total "
                  f"{b['puissance_totale_W']:g} W ; coût de transport {b['cout_de_transport']:g}"
                  + (f" ; autonomie en marche {b['autonomie_marche_min']:g} min." if b.get("autonomie_marche_min") else "."), "",
              "| Articulation | Couple efficace | Couple continu | Échauffement relatif |", "|---|---|---|---|"]
        L += [f"| {k[:-2]} | {t['couple_efficace_Nm']:.1f} N·m | {t['couple_continu_Nm']:.1f} N·m | × {t['echauffement_relatif']:.2f} |"
              for k, t in b["thermique"].items() if k.endswith("_g")]
    L += ["", "| Articulation | Crête utile | Crête max | Vitesse max |", "|---|---|---|---|"]
    L += [f"| {k[:-2]} | {a['couple_crete_utile_Nm']:.0f} N·m | {a['couple_crete_Nm']:.0f} N·m | {a['vitesse_max_deg_s']:.0f} °/s |"
          for k, a in mr["articulations"].items() if k.endswith("_g")]
    for cle, nom in (("escalier", "Montée"), ("descente_escalier", "Descente")):
        e = r.get(cle)
        if e:
            L += ["", f"{nom} d'escalier {e['hauteur_marche_m'] * 100:.0f} × {e['giron_m'] * 100:.0f} cm : "
                  + (f"{e.get('marches_franchies')} marches sans chute" if e["ok"] else f"échec ({e['raison']})")
                  + (f" ; genou {e['couples']['genou']['crete_utile_Nm']:.0f} N·m de crête utile pour "
                     f"{e['couples']['genou']['crete_actionneur_Nm']:.0f}" if e.get("couples") else "") + "."]
    mp = r.get("manipulation")
    if mp:
        lev = mp["levee"]
        L += ["", "### Manipulation simulée (MuJoCo)", "",
              f"Prise de {mp['charge_totale_kg']:g} kg au plan de travail ({lev['hauteur_prise_m']:.2f} m), levée en "
              f"{lev['duree_levee_s']:.2f} s jusqu'au portage : " + ("chute" if lev["chute"] else "sans chute")
              + f", ZMP à {lev['marge_zmp_min_mm']:.0f} mm du bord des pieds au plus près, main à {lev['ecart_main_max_mm']:.0f} mm "
              f"de sa trajectoire au plus loin. Marche en portant : {mp['vitesse_portage_m_s']:g} m/s"
              + (f", autonomie {mp['bilan_portage']['autonomie_marche_min']:g} min" if (mp.get("bilan_portage") or {}).get("autonomie_marche_min") else "")
              + ".", "", "| Axe du bras | Crête utile (levée) | Crête actionneur | Efficace (portage) | Continu |", "|---|---|---|---|---|"]
        th = (mp.get("bilan_portage") or {}).get("thermique") or {}
        L += [f"| {k[:-2]} | {a['couple_crete_utile_Nm']:.1f} N·m | {a['couple_crete_actionneur_Nm']:.0f} N·m | "
              f"{th.get(k, {}).get('couple_efficace_Nm', float('nan')):.1f} N·m | {a['couple_continu_actionneur_Nm']:.0f} N·m |"
              for k, a in lev["bras"].items() if k.endswith("_g")]
        L += [f"- {x}" for x in mp.get("avertissements", [])]
    return L + [""]


def dossier_markdown(d: dict[str, Any]) -> str:
    cdc = d["cahier_des_charges"]
    L = [f"# Dossier de conception : {d.get('titre') or 'projet'}", ""]
    L.append(f"**Verdict : {'conforme' if d['conforme'] else 'non conforme'}** — {d['resume']['verifications_ok']}/"
             f"{d['resume']['verifications']} vérifications chiffrées tenues ; masse totale {d.get('masse_totale_g')} g "
             f"(structure : {d.get('origine_masse_structure')}).")
    if d["ecarts"]:
        L += ["", "**Écarts :**"] + [f"- {e}" for e in d["ecarts"]]
    if d.get("remedes"):
        L += ["", "**Remèdes chiffrés :**"] + [f"- {e}" for e in d["remedes"]]
    L += ["", "## 1. Cahier des charges", "", f"Besoin : {cdc.get('besoin', '')}", ""]
    for k in ("charge_utile_kg", "masse_max_kg", "dimensions_max_mm", "autonomie_min", "alimentation", "environnement", "commande"):
        if cdc.get(k) not in (None, "", []):
            L.append(f"- {k} : {cdc[k]}")
    for f in cdc.get("fonctions", []):
        L.append(f"- Fonction `{f['type']}` ({f.get('description', '')}) : " + ", ".join(f"{k} = {v}" for k, v in f["parametres"].items()))
    L += ["", "## 2. Sous-systèmes, calculs et choix", ""]
    for ss in d["sous_systemes"]:
        L += [f"### {ss['id']} ({ss['fonction']})", ""]
        if ss.get("ecart"):
            L.append(f"**Écart :** {ss['ecart']}\n")
        if ss["composants"]:
            L += ["| Rôle | Référence | Qté | Masse unitaire |", "|---|---|---|---|"]
            L += [f"| {c['role']} | {c['ref']} | {c['quantite']} | {c['masse_g']:.1f} g |" for c in ss["composants"]]
            L.append("")
        if ss["calculs"]:
            L += ["| Grandeur | Valeur | Formule |", "|---|---|---|"]
            L += [f"| {c['grandeur']} | {_f(c['valeur'])} {c['unite']} | {c['formule']} |" for c in ss["calculs"]]
            L.append("")
        if ss["verifications"]:
            L += [f"- {'✅' if v['ok'] else '❌'} {v['critere']} : {_f(v['valeur'])} {v['sens']} {_f(v['seuil'])}" for v in ss["verifications"]]
            L.append("")
        if ss.get("ecartes"):
            L.append("<details><summary>Articles écartés</summary>\n")
            L += [f"- {e['ref']} : {e['raison']}" for e in ss["ecartes"][:12]]
            L.append("\n</details>\n")
    if d.get("dynamique"):
        L += _dynamique_markdown(d["dynamique"])
    a = d.get("architecture_electrique")
    if a:
        L += ["## 3. Architecture électrique", "",
              f"Bus : {a['source']}, {a['tension_bus_V'][0]}–{a['tension_bus_V'][2]} V (nominal {a['tension_bus_V'][1]} V) ; "
              f"courant moyen {a['courant_moyen_A']} A, crête {a['courant_crete_A']} A, puissance moyenne {a['puissance_moyenne_W']} W.", "",
              f"Protection : {a['protection']['type']}" + (f" {a['protection']['fusible_A']:g} A" if a['protection'].get('fusible_A') else "")
              + f" ; coupure : {a['coupure']} ; connecteur principal : {a['connecteur_principal']}.", "",
              "| Rail | Tension | Courant | Source | Charges |", "|---|---|---|---|---|"]
        L += [f"| {r['rail']} | {r['tension_V']} V | {r['courant_A']} A | {r['source']} | {', '.join(r['charges'])} |" for r in a["rails"]]
        L += ["", "| De | Vers | Section | Longueur | Courant |", "|---|---|---|---|---|"]
        L += [f"| {f['de']} | {f['vers']} | {f['awg']} AWG | {f['longueur_m']} m | {f['courant_A']} A |" for f in a["fils"]]
        L.append("")
        for ss in d["sous_systemes"]:
            if ss.get("brochage"):
                L += [f"Brochage ({ss['brochage']['microcontroleur']}, logique {ss['brochage']['logique_V']} V) :", "",
                      "| Broches | Usage |", "|---|---|"]
                L += [f"| {', '.join(b for b in t['broches'])} | {t['usage']} |" for t in ss["brochage"]["table"]]
                L.append("")
    L += ["## 4. Nomenclature", "", "| Référence | Rôle | Qté | Masse unitaire | Source | Relue |", "|---|---|---|---|---|---|"]
    L += [f"| {l['ref']} | {l['role']} | {l['quantite']} | {l['masse_unitaire_g']:.1f} g | {l.get('source') or ''} | "
          f"{'oui' if l['verifie'] else 'à revérifier'} |" for l in d["nomenclature"]]
    L += ["", "## 5. Gamme de montage électrique et essais", ""] + [f"{i}. {e}" for i, e in enumerate(d["gamme_electrique"], 1)]
    L += ["", "## 6. Contraintes pour la structure et l'habillage", ""] + [f"- {c}" for c in d["contraintes_structure"]]
    L += ["", "## 7. Hypothèses", ""] + [f"- {h}" for h in d["hypotheses"]]
    L += ["", f"Bouclage de masse (g, par tour) : {d.get('bouclage_masse_g')}", ""]
    return "\n".join(L)


def schema_svg(d: dict[str, Any]) -> str:
    """Schéma de principe : source → protection → rails et pilotes → charges, en colonnes."""
    a = d.get("architecture_electrique") or {}
    col = [[a.get("source", "?")], [f"{(a.get('protection') or {}).get('fusible_A') or '—'} A", a.get("coupure", "")],
           [r["rail"] + " : " + r["source"] for r in a.get("rails", [])] + ["bus " + str((a.get("tension_bus_V") or ["?"] * 3)[1]) + " V"],
           [b["charge"] + (f" ×{b['quantite']}" if b["quantite"] > 1 else "") for b in a.get("bilan", [])]]
    w, h_ligne = 300, 34
    haut = max(len(c) for c in col) * h_ligne + 60
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{len(col) * w}" height="{haut}" font-family="sans-serif" font-size="11">',
           '<rect width="100%" height="100%" fill="#fbfbf8"/>']
    titres = ["Source", "Protection, coupure", "Rails", "Charges"]
    for i, c in enumerate(col):
        x = i * w + 10
        out.append(f'<text x="{x}" y="20" font-weight="bold">{titres[i]}</text>')
        for j, t in enumerate(c):
            y = 36 + j * h_ligne
            t = str(t).replace("&", "&amp;").replace("<", "&lt;")[:46]
            out.append(f'<rect x="{x}" y="{y}" width="{w - 40}" height="24" rx="4" fill="#fff" stroke="#556"/>')
            out.append(f'<text x="{x + 6}" y="{y + 16}">{t}</text>')
            if i:
                out.append(f'<line x1="{x - 30}" y1="{48}" x2="{x}" y2="{y + 12}" stroke="#99a"/>')
    out.append("</svg>")
    return "\n".join(out)


# --------------------------------------------------------------------------- passage au moteur d'assemblages

FORMES = {"moteur_brushless": "cylindre", "helice": "cylindre", "motoreducteur": "cylindre", "roue": "cylindre",
          "roulement": "cylindre"}


def composants_a_integrer(dossier: dict[str, Any]) -> list[dict[str, Any]]:
    """Composants physiques que la structure doit loger, avec forme d'enveloppe, cotes et trous réels."""
    out = []
    for ss in dossier["sous_systemes"]:
        for c in ss["composants"]:
            env = c.get("enveloppe_mm")
            if not env or c["role"] in ("fils et connecteurs",):
                continue
            cat_ = c.get("categorie") or "carte_electronique"
            forme = FORMES.get(cat_, "cylindre" if len(env) == 2 else "bloc")
            out.append({"role": c["role"], "ref": c["ref"], "quantite": c["quantite"], "categorie": cat_, "forme": forme,
                        "dimensions_mm": [round(float(x), 1) for x in env], "trous_existants": c.get("trous"),
                        "masse_g": c["masse_g"], "reference": c.get("reference") or c["ref"]})
    return out


def consigne_pour_lecture(dossier: dict[str, Any]) -> str:
    """Texte joint à la demande pour la lecture mécanique : composants dimensionnés à loger tels quels."""
    lignes = ["COMPOSANTS DIMENSIONNÉS PAR LE CALCUL (à intégrer tels quels : origine achete, categorie, dimensions = "
              "enveloppe réelle, quantite, trous_existants si donnés, reference) :"]
    for c in composants_a_integrer(dossier):
        t = c["trous_existants"]
        trous = ""
        if t:
            trous = f", trous {t.get('vis')} " + ("entraxe " + "×".join(f"{x:g}" for x in t["entraxe_mm"]) if t.get("entraxe_mm")
                                                  else f"cercle Ø{t.get('diametre_cercle_mm')}") + f" ×{t.get('nombre')}"
        lignes.append(f"- {c['role']} ×{c['quantite']} : {c['ref']} ; categorie {c['categorie']}, forme {c['forme']}, "
                      f"dimensions_mm {c['dimensions_mm']}{trous}")
    if dossier.get("contraintes_structure"):
        lignes.append("CONTRAINTES DE STRUCTURE : " + " ".join(dossier["contraintes_structure"]))
    return "\n".join(lignes)


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _sans_accents(t)).strip()


def _pieces_lues(exigences: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(pièce brute, pièce normalisée) : la lecture libre du modèle (clés manquantes, catégorie à déduire) est lue par
    le même normaliseur que le moteur d'assemblages, pour juger ce que le moteur construira vraiment."""
    from application.engineering_assembly import ErreurConception, normaliser
    brutes = [p for p in exigences.get("pieces") or [] if isinstance(p, dict)]
    try:
        norm = normaliser(json.loads(json.dumps(exigences)))["pieces"]
    except (ErreurConception, Exception):  # noqa: BLE001 — lecture hors contrat : jugée sur ses clés brutes
        norm = []
    if len(norm) != len(brutes):
        norm = [{"id": p.get("id") or p.get("nom"), "origine": p.get("origine"), "categorie": p.get("categorie"),
                 "forme": p.get("forme"), "dims": p.get("dimensions_mm"), "reference": p.get("reference", "")} for p in brutes]
    return list(zip(brutes, norm))


def _quantite(brute: dict[str, Any], norm: dict[str, Any]) -> int:
    m = norm.get("motif") or brute.get("motif") or {}
    return int(m.get("nombre") or brute.get("quantite") or 1)


def ecarts_composants(exigences: dict[str, Any], dossier: dict[str, Any]) -> list[str]:
    """Composants dimensionnés absents de la lecture mécanique, en quantité insuffisante, de forme ou de cotes fausses."""
    ecarts = []
    lues = _pieces_lues(exigences)
    for c in composants_a_integrer(dossier):
        if c["categorie"] == "carte_electronique" and c["masse_g"] < 3.0:
            continue        # petits modules (régulateur, capteur de 1 g) : logés sur une carte, pas des pièces
        cands = [(b, n) for b, n in lues if n.get("origine") == "achete" and (
            n.get("categorie") == c["categorie"] or _norm(c["ref"])[:14] in _norm(f"{n.get('reference', '')} {n.get('nom', '')} {n.get('id', '')}"))]
        if c["categorie"] == "carte_electronique":
            # les cartes s'empilent ou se regroupent : il suffit d'une pièce carte (ou de même référence) par rôle
            cands = [(b, n) for b, n in cands if _norm(c["ref"])[:14] in _norm(f"{n.get('reference', '')} {n.get('nom', '')} {n.get('id', '')}")] or cands
        if not cands:
            ecarts.append(f"le composant {c['role']} ({c['ref']}, ×{c['quantite']}) manque : ajoute une pièce origine achete, "
                          f"categorie {c['categorie']}, forme {c['forme']}, dimensions_mm {c['dimensions_mm']}")
            continue
        if c["categorie"] == "carte_electronique":
            continue
        q = sum(_quantite(b, n) for b, n in cands)
        if q < c["quantite"]:
            ecarts.append(f"{c['role']} : {q} exemplaire(s) dans la lecture, {c['quantite']} dimensionnés")
        for b, n in cands:
            if n.get("forme") and n.get("forme") != c["forme"]:
                ecarts.append(f"{n.get('id')} : forme {n.get('forme')} ; {c['ref']} est un {c['forme']} de dimensions_mm {c['dimensions_mm']}")
    return ecarts


def appliquer_conception(exigences: dict[str, Any], dossier: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Impose aux pièces achetées de la lecture la référence, la forme, les cotes et les trous des composants
    dimensionnés de même catégorie. Rend (exigences, décisions)."""
    ex = json.loads(json.dumps(exigences))
    decisions = []
    par_cat = {}
    for c in composants_a_integrer(dossier):
        if c["categorie"] != "carte_electronique":
            par_cat.setdefault(c["categorie"], c)
    brutes = [p for p in ex.get("pieces") or [] if isinstance(p, dict)]
    for b, n in zip(brutes, [n for _, n in _pieces_lues(ex)]):
        c = par_cat.get(n.get("categorie"))
        if c is None or n.get("origine") != "achete":
            continue
        avant = b.get("dimensions_mm") or n.get("dims")
        b["dimensions_mm"] = list(c["dimensions_mm"])
        b["forme"] = c["forme"]
        b["origine"] = "achete"
        b["categorie"] = c["categorie"]
        b["reference"] = c["reference"] if c["categorie"] == "helice" else c["ref"]
        if c.get("trous_existants"):
            b["trous_existants"] = dict(c["trous_existants"])
        if c["categorie"] == "helice":
            pales = next((x.get("pales") for ss in dossier["sous_systemes"] for x in ss["composants"] if x["ref"] == c["ref"]), None)
            if pales:
                b.setdefault("parametres", {})["nombre_pales"] = pales
        b.setdefault("parametres", {})["masse_g"] = c["masse_g"]        # masse de fiche : pas un bloc d'acier
        decisions.append(f"{n.get('id')} : {c['ref']} (cotes {avant} → {b['dimensions_mm']})")
    if dossier.get("organes_usage"):
        ex["organes_usage"] = dossier["organes_usage"]       # ports, trappe et arrêt à percer dans le carénage
    return ex, decisions


def reboucler_masse(cdc: dict[str, Any], dossier: dict[str, Any], masses_assemblage_g: dict[str, float],
                    ids_achetes: set[str]) -> dict[str, Any]:
    """Refait la conception avec la masse de la structure réellement conçue (pièces fabriquées et quincaillerie)."""
    m_struct = sum(m for pid, m in masses_assemblage_g.items() if pid not in ids_achetes)
    nouveau = concevoir_projet(cdc, masse_structure_mesuree_g=m_struct)
    nouveau["rebouclage"] = {"masse_structure_estimee_g": dossier.get("masse_structure_g"), "masse_structure_mesuree_g": round(m_struct, 1),
                             "conforme_avant": dossier.get("conforme"), "conforme_apres": nouveau.get("conforme")}
    return nouveau


# --------------------------------------------------------------------------- lecture par le modèle local

def fonctions_non_demandees(demande: str, cdc: dict[str, Any]) -> list[dict[str, Any]]:
    """Fonctions dont la citation n'est pas un passage de la demande (vide ou inventée) : ajouts de l'ingénieur."""
    t = " ".join(_sans_accents(demande).split())
    out = []
    for f in cdc.get("fonctions") or []:
        c = " ".join(_sans_accents(f.get("citation") or "").strip(" «»\"'.").split())
        if "citation" in f and (len(c) < 3 or c not in t):
            out.append(f)
    return out


def sans_ajouts_qui_empechent(demande: str, cdc: dict[str, Any], d: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Un ajout non demandé ne doit pas faire échouer ce qui est demandé : si le projet n'est pas conforme et qu'il le
    devient sans ses fonctions non demandées, elles sont retirées et rendues en options chiffrées."""
    ajouts = fonctions_non_demandees(demande, cdc)
    if d.get("conforme") or not ajouts:
        return cdc, d
    ids = {f.get("id") for f in ajouts}
    cdc2 = json.loads(json.dumps(cdc))
    cdc2["fonctions"] = [f for f in cdc2.get("fonctions") or [] if f.get("id") not in ids]
    if not cdc2["fonctions"]:
        return cdc, d
    d2 = concevoir_projet(cdc2)
    if not d2.get("conforme"):
        return cdc, d
    pourquoi = " ; ".join(d.get("ecarts") or [v["critere"] for v in d.get("verifications") or [] if not v.get("ok")])[:400]
    d2["options_non_retenues"] = [{"fonction": f.get("id"), "type": f.get("type"), "description": f.get("description"),
                                   "raison": f"non demandée ; avec elle le projet n'est pas conforme : {pourquoi}"}
                                  for f in ajouts]
    cdc2.setdefault("hypotheses", []).append("fonctions non demandées retirées (le projet n'était pas conforme avec "
                                             "elles) : " + ", ".join(sorted(str(i) for i in ids)))
    return cdc2, d2


def lire_cahier_des_charges(demande: str, *, interroger: Callable[[list[dict[str, str]]], str] | None = None,
                            modele: str | None = None, reparations: int = 3,
                            journal: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Cahier des charges lu par le modèle local, vérifié (contrat, fidélité aux grandeurs, faisabilité chiffrée) ;
    chaque écart lui revient avec le remède chiffré. Jamais de cahier inventé si le modèle est injoignable."""
    from application import engineering_requirements as req
    demande = " ".join(str(demande or "").split())
    journal = journal if journal is not None else []
    if not demande:
        return {"ok": False, "raison": "demande vide"}
    choix = {"modele": modele or "fourni"}
    if interroger is None:
        try:
            req.faire_place_pour(modele)
        except Exception as exc:  # noqa: BLE001 — la libération est un secours
            journal.append({"memoire_gpu": repr(exc)[:200]})
        choix = req.choisir_modele(modele)
        if not choix["ok"]:
            return {"ok": False, "raison": choix["raison"]}
        nom = choix["modele"]

        # le délai n'est qu'un garde-fou contre un appel mort : un modèle en partie sur le processeur a dépassé 20 min
        # sur un seul tour (banc du 06/12) ; il ne doit jamais couper une lecture qui avance
        delai = float(os.environ.get("AURORA_CONCEPTION_DELAI_S", "5400"))

        def interroger(messages):  # noqa: E306
            return req._interroger(nom, messages, timeout_s=delai, format_impose=SCHEMA_JSON)
    messages = [{"role": "system", "content": CONSIGNE}, {"role": "user", "content": demande}]
    derniere = None
    for tour in range(reparations + 1):
        try:
            texte = interroger(messages)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "raison": f"modèle indisponible : {exc}", "modele": choix.get("modele")}
        brut = req._extraire(texte)
        journal.append({"tour": tour + 1, "reponse": brut if brut is not None else texte[:2000]})
        if brut is None:
            ecart = "la réponse n'est pas un objet JSON"
        elif brut.get("projet") is False:
            return {"ok": True, "projet": False, "cahier": brut, "tours": tour + 1, "modele": choix.get("modele")}
        else:
            try:
                cdc, _ = normaliser_cahier(brut)
                corrections = ajuster_a_la_demande(demande, cdc)
                if corrections:
                    journal[-1]["corrections"] = corrections
                ecarts = verifier_cahier_fidele(demande, cdc)
                if not ecarts:
                    d = concevoir_projet(cdc)
                    cdc, d = sans_ajouts_qui_empechent(demande, cdc, d)
                    # infaisable au catalogue : le modèle peut avoir mal lu (unité, ordre de grandeur) ; l'écart chiffré
                    # lui revient une fois, puis le verdict est rendu tel quel (une demande impossible reste impossible)
                    if not d["faisable"] and tour < reparations and not any(j.get("infaisable_signale") for j in journal):
                        journal[-1]["infaisable_signale"] = True
                        ecarts = [f"avec ces chiffres la conception est impossible : {' ; '.join(d['ecarts'])[:600]}. Vérifie "
                                  "chaque unité et chaque ordre de grandeur ; si la demande les impose, renvoie le même cahier."]
                    else:
                        return {"ok": True, "projet": True, "cahier": cdc, "conception": d, "tours": tour + 1,
                                "modele": choix.get("modele")}
                ecart = " ; ".join(ecarts)
            except ErreurCahier as exc:
                ecart = str(exc)
        if derniere == ecart and brut is not None:
            if journal and journal[-1].get("infaisable_signale") is None and "impossible" in (ecart or ""):
                pass
        repete = ecart == derniere
        derniere = ecart
        journal[-1]["ecart"] = ecart
        consigne = "Ton cahier des charges a ces défauts ; corrige-les et renvoie le JSON complet : " + ecart
        if repete:
            consigne += " — C'est le même défaut qu'au tour précédent : applique exactement la correction chiffrée indiquée."
        messages = messages + [{"role": "assistant", "content": texte[:12000]}, {"role": "user", "content": consigne}]
    # dernier recours : le cahier est-il conforme au contrat mais infaisable ? alors rendre le verdict chiffré
    return {"ok": False, "raison": f"cahier hors contrat après {reparations + 1} essais : {derniere}", "modele": choix.get("modele")}


def depuis_demande(demande: str, *, sortie: Path | None = None, modele: str | None = None, assembler: bool = True,
                   rendre_f3d: bool = False, interroger: Callable | None = None, interroger_assemblage: Callable | None = None,
                   explorer: bool = True) -> dict[str, Any]:
    """Toute la chaîne d'ingénieur : cahier des charges → dimensionnement → lecture mécanique sous contrainte des
    composants dimensionnés → conception de l'assemblage → rebouclage de la masse mesurée → dossier."""
    from application import engineering_assembly_pipeline as pipe
    journal: list[dict[str, Any]] = []
    lec = lire_cahier_des_charges(demande, interroger=interroger, modele=modele, journal=journal)
    sortie = Path(sortie) if sortie else pipe.dossier_de_sortie("conception_" + demande[:30])
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "journal").mkdir(exist_ok=True)
    (sortie / "journal" / "lecture_cahier.json").write_text(json.dumps(journal, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if not lec.get("ok"):
        return {"ok": False, "raison": lec.get("raison"), "dossier": str(sortie)}
    if not lec.get("projet"):
        return {"ok": False, "hors_portee": True, "raison": "la demande ne décrit pas un objet technique", "dossier": str(sortie)}
    cdc, d = lec["cahier"], lec["conception"]
    concepts = None
    if explorer:
        # plusieurs architectures dimensionnées et comparées : la meilleure qui garde le principe demandé est retenue,
        # les principes nouveaux qui font mieux sont rendus comme propositions chiffrées
        concepts = explorer_concepts(cdc)
        if concepts.get("dossier_recommande") and concepts["recommandee"] != "lecture du cahier":
            d = concepts["dossier_recommande"]
            cdc = d["cahier_des_charges"]
        (sortie / "concepts.json").write_text(json.dumps({k: v for k, v in concepts.items() if k != "dossier_recommande"},
                                                         ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    res: dict[str, Any] = {"ok": d["conforme"], "dossier": str(sortie), "conception": d, "tours_cahier": lec["tours"],
                           "concepts": None if concepts is None else {k: concepts[k] for k in
                                                                      ("recommandee", "front_pareto", "propositions_innovantes", "justification")}}
    if assembler and d["faisable"] and any(ss.get("geometrie") for ss in d.get("sous_systemes") or []):
        # robot à pattes : mis en volume directement depuis le dossier calculé (géométrie, actionneurs, tubes), puis
        # vérifié en 3D (chocs, débattements, appuis, centre de gravité, masse rendue au bouclage)
        from application import engineering_mise_en_volume as mv
        rv = mv.mettre_en_volume(d, sortie / "maquette_3d", rendre_f3d=rendre_f3d)
        res.update({"assemblage": {"verdict": "conforme" if rv["verification"]["ok"] else "non conforme",
                                   "controles": {c["controle"]: c["ok"] for c in rv["verification"]["controles"]},
                                   "fichiers": rv["fichiers"], "rebouclage": rv["rebouclage"]},
                    "conception": rv["conception"], "ok": rv["conception"]["conforme"] and rv["verification"]["ok"]})
    elif assembler and d["faisable"]:
        from application.engineering_requirements import lire_exigences
        demande_meca = demande + "\n\n" + consigne_pour_lecture(d)
        verif_base = pipe.verifier_fidele(demande)

        def verifier(ex):
            e = ecarts_composants(ex, d)
            if e:
                return "Composants dimensionnés : " + " ; ".join(e[:6])
            ex2, _ = appliquer_conception(ex, d)
            return verif_base(ex2)
        verifier.remede = getattr(verif_base, "remede", None)
        jm: list[dict[str, Any]] = []
        kw = {"interroger": interroger_assemblage} if interroger_assemblage else {"modele": modele}
        lecture = lire_exigences(demande_meca, verifier=verifier, journal=jm, reparations=3, **kw)
        (sortie / "journal" / "lecture_exigences.json").write_text(json.dumps(jm, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        if lecture.get("ok") and lecture.get("assemblage"):
            ex, decisions = appliquer_conception(lecture["exigences"], d)
            (sortie / "exigences.json").write_text(json.dumps(ex, ensure_ascii=False, indent=2), encoding="utf-8")
            rapport = pipe.concevoir(ex, sortie / "assemblage", demande=demande, rendre_f3d=rendre_f3d)
            masses = {p["id"]: p["masse_g"] or 0.0 for p in rapport.get("pieces") or []}
            achetes = {p["id"] for p in rapport.get("pieces") or [] if p.get("origine") == "achete"}
            if masses:
                d = reboucler_masse(cdc, d, masses, achetes)
            d["acces"] = ((rapport.get("controles") or {}).get("acces") or {}).get("organes") or []
            res.update({"assemblage": {"verdict": rapport.get("verdict"), "decisions_composants": decisions,
                                       "fichiers": rapport.get("fichiers"),
                                       "controles": {k: v.get("ok") for k, v in (rapport.get("controles") or {}).items()}},
                        "conception": d, "ok": d["conforme"] and rapport.get("verdict") == "conforme"})
        else:
            res.update({"assemblage": {"verdict": "lecture refusée", "raison": lecture.get("raison")}, "ok": False})
    from application import engineering_dynamique as dyn
    d_avant = res["conception"]
    res["conception"] = dyn.reboucler(d_avant)
    if res["conception"].get("dynamique"):
        res["ok"] = bool(res["ok"]) and res["conception"]["conforme"]
    res["fichiers"] = ecrire_dossier(res["conception"], sortie, compiler_firmware=True)
    # recette finale : échelle demandée, fonctionnement vérifié, dossier complet
    from application import engineering_recette as rc
    res["recette"] = rc.recette(demande, res)
    res["fichiers"].update(rc.ecrire_recette(res["recette"], sortie))
    res["ok"] = bool(res["ok"]) and res["recette"]["verdict"] == "prêt"
    return res


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Concevoir un projet en ingénieur : cahier des charges, dimensionnement, électricité, dossier")
    a.add_argument("--demande")
    a.add_argument("--cahier", help="cahier des charges JSON déjà écrit (sinon lu par le modèle local)")
    a.add_argument("--sortie")
    a.add_argument("--modele")
    a.add_argument("--sans-assemblage", action="store_true")
    a.add_argument("--rendu", action="store_true")
    args = a.parse_args()
    if args.cahier:
        d = concevoir_projet(json.loads(Path(args.cahier).read_text(encoding="utf-8")))
        from application import engineering_dynamique as dyn
        d = dyn.reboucler(d)
        sortie = Path(args.sortie or "conception_sortie")
        f = ecrire_dossier(d, sortie)
        print(json.dumps({"conforme": d["conforme"], "resume": d["resume"], "ecarts": d["ecarts"], "fichiers": f}, ensure_ascii=False, indent=2))
        return 0 if d["conforme"] else 2
    if not args.demande:
        a.error("--demande ou --cahier")
    r = depuis_demande(args.demande, sortie=Path(args.sortie) if args.sortie else None, modele=args.modele,
                       assembler=not args.sans_assemblage, rendre_f3d=args.rendu)
    print(json.dumps({k: v for k, v in r.items() if k != "conception"} | {"resume": (r.get("conception") or {}).get("resume")},
                     ensure_ascii=False, indent=2, default=str))
    return 0 if r.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
