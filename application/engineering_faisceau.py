"""Faisceau de puissance tiré de la maquette 3D : longueur réelle de chaque branche et chute de tension.

Le dimensionnement électrique (`engineering_conception.architecture_electrique`) suppose une longueur de branche
(demi-somme des deux plus grandes cotes du cahier). Une fois la machine mise en volume, `faisceau(d, mq)` mesure :

- le point de distribution : le centre de la batterie (le bornier de distribution est posé contre elle, à
  `LONGUEUR_TRONC_M` du pack, comme le tronc du dimensionnement) ;
- pour chaque charge du bilan (actionneur, axe, rail via son régulateur), les pièces de la maquette qui la portent
  (nom normalisé contenu dans le nom de la pièce ; carter d'abord) ;
- le chemin du câble : distribution → point de chaque articulation traversée (de la racine vers la pièce) → pièce,
  segments mesurés en distance de Manhattan (un faisceau suit les parois et les axes, il ne traverse pas en diagonale),
  plus une boucle de service à chaque articulation traversée : rayon de passage (demi-cote du carter de l'articulation)
  × débattement (plage de la liaison, π/2 si elle n'en a pas), et `MOU` de longueur pour les attaches et les
  connecteurs ;
- la chute de tension aller-retour sur la branche la plus longue (tronc compris) ; au-delà de 3 % de la tension
  nominale, la section monte jusqu'à tenir, et le dossier le dit.

Le résultat va dans `d["faisceau"]`, les fils de l'architecture prennent les longueurs et sections mesurées, et chaque
branche écrit une vérification (`sous_systeme: faisceau`).
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import numpy as np

from application import engineering_catalogue as cat

MOU = 0.10                    # 10 % de longueur en plus : attaches, rayons de courbure, sorties de connecteurs
CHUTE_MAX = 0.03              # chute admise par branche, en fraction de la tension nominale (critère du chantier)
DEBATTEMENT_DEFAUT_RAD = math.pi / 2


def _cle(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(.*?\)", "", t)
    t = re.sub(r"\b(actionneur|de|du|des|la|le|via)\b", " ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def _manhattan(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(np.asarray(a, float) - np.asarray(b, float)).sum())


def _centre(p) -> np.ndarray:
    bb = p.forme.bounding_box()
    return np.array([(bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2])


def _chemin(mq, piece, depart: np.ndarray) -> tuple[float, list[str]]:
    """Longueur (mm) du câble de `depart` à la pièce en passant par chaque articulation motorisée traversée."""
    parent = {}
    for li in mq.liaisons:
        if li.nom == "rotule" or li.enfant in parent:        # biellettes passives : le câble ne les suit pas
            continue
        parent[li.enfant] = li
    chaine = []
    corps = piece.corps
    while corps in parent and len(chaine) < 32:
        chaine.append(parent[corps])
        corps = parent[corps].parent
    chaine.reverse()
    noms = {p.nom: p for p in mq.pieces}
    longueur, pos, traverses = 0.0, np.asarray(depart, float), []
    for li in chaine:
        longueur += _manhattan(pos, li.point)
        pos = np.asarray(li.point, float)
        suffixe = li.enfant.rsplit("_", 1)[-1] if "_" in li.enfant else ""
        carter = noms.get(f"{li.nom}_{suffixe}_carter")
        rayon = (min(carter.forme.bounding_box().size.X, carter.forme.bounding_box().size.Y,
                     carter.forme.bounding_box().size.Z) / 2) if carter is not None else 20.0
        plage = (math.radians(li.plage_deg[1] - li.plage_deg[0]) if li.plage_deg else DEBATTEMENT_DEFAUT_RAD)
        longueur += rayon * abs(plage)
        traverses.append(li.nom + (f"_{suffixe}" if suffixe else ""))
    longueur += _manhattan(pos, _centre(piece))
    return longueur, traverses


def faisceau(d: dict[str, Any], mq) -> dict[str, Any]:
    a = d.get("architecture_electrique") or {}
    if not a.get("fils"):
        return {"branches": [], "note": "pas d'architecture électrique"}
    batt = next((p for p in mq.pieces if (p.categorie or "").startswith("batterie")), None)
    if batt is None:
        batt = next((p for p in mq.pieces if p.nom.startswith("source_d_energie")), None)
    if batt is None:
        return {"branches": [], "note": "batterie absente de la maquette : longueurs du dimensionnement conservées"}
    dist = _centre(batt)
    v_nom = float(a["tension_bus_V"][1])
    tronc = a["fils"][0]
    s_tronc = next(x["section_mm2"] for x in cat.AWG if x["awg"] == tronc["awg"])
    chute_tronc = 2 * float(tronc["longueur_m"]) * cat.RESISTIVITE_CUIVRE / s_tronc * float(tronc["courant_A"])
    sections = sorted(cat.AWG, key=lambda x: x["section_mm2"])
    branches, verifs, non_localises = [], [], []
    for f in a["fils"][1:]:
        if f.get("de") != "distribution":
            continue
        cle = _cle(f["vers"])
        cands = [p for p in mq.pieces if cle and cle in _cle(p.nom)]
        portes = [p for p in cands if p.nom.endswith("_carter")] or cands
        if portes:      # la charge nommée le plus tôt dans le nom (« rail 12V » : son régulateur, pas celui qu'il alimente)
            rang = min(_cle(p.nom).index(cle) for p in portes)
            portes = [p for p in portes if _cle(p.nom).index(cle) == rang]
        if not portes:
            non_localises.append(f["vers"])
            continue
        inst = []
        for p in portes:
            l_mm, trav = _chemin(mq, p, dist)
            inst.append({"piece": p.nom, "longueur_m": round(l_mm * (1 + MOU) / 1000.0, 3), "articulations": trav})
        l_max = max(i["longueur_m"] for i in inst)
        i_b = float(f["courant_A"])
        awg_avant = f["awg"]
        s = next(x for x in sections if x["awg"] == awg_avant)

        def chute(sec: dict[str, Any]) -> float:
            return chute_tronc + 2 * l_max * cat.RESISTIVITE_CUIVRE / sec["section_mm2"] * i_b
        while chute(s) > CHUTE_MAX * v_nom and s is not sections[-1]:
            s = sections[sections.index(s) + 1]
        ok = chute(s) <= CHUTE_MAX * v_nom
        f.update({"longueur_m": l_max, "awg": s["awg"], "chute_V": round(chute(s), 3), "longueur_mesuree": True})
        branches.append({"vers": f["vers"], "instances": inst, "longueur_max_m": l_max, "awg": s["awg"], "awg_avant": awg_avant,
                         "courant_A": i_b, "chute_V": round(chute(s), 3), "chute_max_V": round(CHUTE_MAX * v_nom, 3), "ok": ok})
        verifs.append({"critere": f"faisceau : chute vers {f['vers']} sur {l_max:.2f} m mesurés ≤ 3 % (V)",
                       "valeur": round(chute(s), 3), "seuil": round(CHUTE_MAX * v_nom, 3), "sens": "<=", "unite": "V",
                       "ok": ok, "sous_systeme": "faisceau"})
    cuivre = sum(2 * i["longueur_m"] for b in branches for i in b["instances"])
    masse_g = sum(2 * i["longueur_m"] * next(x["section_mm2"] for x in sections if x["awg"] == b["awg"]) * 8.96
                  for b in branches for i in b["instances"])
    out = {"distribution_mm": [round(float(x), 1) for x in dist], "mou": MOU, "branches": branches,
           "non_localises": non_localises, "cuivre_m": round(cuivre, 2), "masse_cuivre_g": round(masse_g, 1),
           "sections_augmentees": [b["vers"] for b in branches if b["awg"] != b["awg_avant"]]}
    d["faisceau"] = out
    d.setdefault("verifications", [])
    d["verifications"] = [v for v in d["verifications"] if v.get("sous_systeme") != "faisceau"] + verifs
    d["conforme"] = bool(d.get("conforme")) and all(v["ok"] for v in verifs)
    return out
