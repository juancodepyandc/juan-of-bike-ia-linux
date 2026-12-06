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
branche écrit une vérification (`sous_systeme: faisceau`). La masse des fils et connecteurs du dossier est recalculée
sur ces longueurs (même formule que le dimensionnement), et la masse totale suit.

Bus CAN (`bus_can`) : les actionneurs CAN sont chaînés membre par membre, de la racine vers le bout (chaque actionneur
a une entrée et une sortie CAN : pas de talon), et les membres remplissent les bus du brochage dans l'ordre, au plus
`noeuds_max` nœuds par bus. Longueur d'un bus : carte de commande → premier nœud, puis nœud à nœud le long du membre
(différence des chemins mesurés depuis la carte) ; un passage d'un membre à l'autre repasse par la racine. Contrôles :
longueur ≤ `LONGUEUR_CAN_MAX_M` au débit du bus (ISO 11898-2 : 40 m à 1 Mbit/s, retard de propagation), talons ≤
0,3 m, terminaison 120 Ω à la carte et au dernier nœud.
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
# longueur de bus CAN admise selon le débit (ISO 11898-2, retard de propagation aller-retour ≤ un bit) : 40 m à 1 Mbit/s
LONGUEUR_CAN_MAX_M = {1_000_000: 40.0, 500_000: 100.0, 250_000: 250.0, 125_000: 500.0}
TALON_CAN_MAX_M = 0.3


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
    # masse des fils et connecteurs recalculée sur les longueurs mesurées (même formule que le dimensionnement)
    masse_fils = None
    for ss in d.get("sous_systemes") or []:
        for c in ss.get("composants") or []:
            if c.get("role") == "fils et connecteurs":
                avant = float(c.get("masse_g") or 0.0)
                fils_g = sum(float(f.get("longueur_m", 0)) * f.get("quantite", 1) * 2
                             * next(x["section_mm2"] for x in sections if x["awg"] == f["awg"]) * 8.96 * 1.3
                             for f in a["fils"])
                c["masse_g"] = round(fils_g + 15.0, 1)
                c["source"] = "masse du cuivre des fils mesurés sur la maquette × 1,3 (isolant) + connecteurs"
                masse_fils = {"avant_g": avant, "mesuree_g": c["masse_g"]}
                if d.get("masse_totale_g"):
                    d["masse_totale_g"] = round(float(d["masse_totale_g"]) + c["masse_g"] - avant, 1)
    can = bus_can(d, mq)
    for b in can.get("bus") or []:
        verifs.append({"critere": f"faisceau : bus CAN n° {b['bus']} ({b['noeuds']} nœuds), longueur ≤ {b['longueur_max_m']:g} m "
                                  f"à {b['debit_bit_s'] // 1000} kbit/s (m)", "valeur": b["longueur_m"],
                       "seuil": b["longueur_max_m"], "sens": "<=", "unite": "m", "ok": b["ok"], "sous_systeme": "faisceau"})
    if can.get("non_places"):
        verifs.append({"critere": "faisceau : chaque actionneur CAN sur un bus du brochage (nœuds hors bus)",
                       "valeur": len(can["non_places"]), "seuil": 0, "sens": "<=", "unite": "", "ok": False,
                       "sous_systeme": "faisceau"})
    cuivre = sum(2 * i["longueur_m"] for b in branches for i in b["instances"])
    masse_g = sum(2 * i["longueur_m"] * next(x["section_mm2"] for x in sections if x["awg"] == b["awg"]) * 8.96
                  for b in branches for i in b["instances"])
    out = {"distribution_mm": [round(float(x), 1) for x in dist], "mou": MOU, "branches": branches,
           "non_localises": non_localises, "cuivre_m": round(cuivre, 2), "masse_cuivre_g": round(masse_g, 1),
           "sections_augmentees": [b["vers"] for b in branches if b["awg"] != b["awg_avant"]],
           "masse_fils": masse_fils, "bus_can": can}
    d["faisceau"] = out
    d.setdefault("verifications", [])
    d["verifications"] = [v for v in d["verifications"] if v.get("sous_systeme") != "faisceau"] + verifs
    d["conforme"] = bool(d.get("conforme")) and all(v["ok"] for v in verifs)
    return out


def _carte_de_commande(d: dict[str, Any], mq):
    ref = next((ss["brochage"].get("microcontroleur") for ss in d.get("sous_systemes") or []
                if isinstance(ss.get("brochage"), dict)), None)
    cartes = [p for p in mq.pieces if p.categorie == "carte_electronique"]
    return next((p for p in cartes if ref and p.reference == ref), None) or (cartes[0] if cartes else None)


def bus_can(d: dict[str, Any], mq) -> dict[str, Any]:
    """Tracé des bus CAN des actionneurs sur la maquette (voir l'en-tête du module)."""
    lignes = [l for ss in d.get("sous_systemes") or [] if isinstance(ss.get("brochage"), dict)
              for l in ss["brochage"].get("table") or [] if l.get("can")]
    noms_can = [c["nom"] for ss in d.get("sous_systemes") or [] for c in ss.get("consommateurs") or []
                if "can" in (c.get("signaux") or {})]
    if not lignes or not noms_can:
        return {"bus": [], "non_places": []}
    carte = _carte_de_commande(d, mq)
    if carte is None:
        return {"bus": [], "non_places": [], "note": "carte de commande absente de la maquette"}
    depart = _centre(carte)
    # nœuds : carters des actionneurs CAN, avec leur chemin depuis la carte et leur membre (première articulation)
    noeuds = []
    for nom in noms_can:
        cle = _cle(nom)
        cands = [p for p in mq.pieces if cle and cle in _cle(p.nom)]
        portes = [p for p in cands if p.nom.endswith("_carter")] or cands
        if portes:
            rang = min(_cle(p.nom).index(cle) for p in portes)
            portes = [p for p in portes if _cle(p.nom).index(cle) == rang]
        for p in portes:
            l_mm, trav = _chemin(mq, p, depart)
            noeuds.append({"piece": p.nom, "chemin_mm": l_mm, "membre": trav[0] if trav else p.corps, "profondeur": len(trav)})
    membres: dict[str, list[dict[str, Any]]] = {}
    for n in noeuds:
        membres.setdefault(n["membre"], []).append(n)
    ordre = [sorted(v, key=lambda n: (n["profondeur"], n["chemin_mm"])) for _, v in sorted(membres.items())]
    bus = []
    non_places = []
    k = 0
    for ligne in lignes:
        cap = int(ligne["can"].get("noeuds_max") or 0)
        debit = int(ligne["can"].get("debit_bit_s") or 1_000_000)
        pris = []
        while ordre and cap:
            membre = ordre[0]
            place = cap - len(pris)
            if place <= 0:
                break
            pris += membre[:place]
            if len(membre) > place:
                ordre[0] = membre[place:]
            else:
                ordre.pop(0)
        if not pris:
            continue
        k += 1
        longueur = pris[0]["chemin_mm"]
        for a_, b_ in zip(pris, pris[1:]):
            meme = a_["membre"] == b_["membre"]
            longueur += abs(b_["chemin_mm"] - a_["chemin_mm"]) if meme else a_["chemin_mm"] + b_["chemin_mm"]
        l_m = round(longueur * (1 + MOU) / 1000.0, 3)
        l_max = next((v for deb, v in sorted(LONGUEUR_CAN_MAX_M.items()) if debit <= deb), 40.0)
        bus.append({"bus": k, "indice": int(ligne.get("indice") or k), "broches": ligne.get("broches"), "debit_bit_s": debit, "noeuds": len(pris),
                    "ordre": [n["piece"] for n in pris], "longueur_m": l_m, "longueur_max_m": l_max,
                    "talon_max_m": 0.0, "terminaisons": ["carte de commande", pris[-1]["piece"]],
                    "ok": l_m <= l_max})
    for membre in ordre:
        non_places += [n["piece"] for n in membre]
    return {"bus": bus, "non_places": non_places, "talon_max_admis_m": TALON_CAN_MAX_M,
            "hypothese": "actionneurs à deux connecteurs CAN (entrée, sortie) : chaînage sans talon"}
