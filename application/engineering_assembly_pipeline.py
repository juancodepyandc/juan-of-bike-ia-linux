"""Conception d'un assemblage de bout en bout, de la demande en français aux fichiers vérifiés.

    python -m application.engineering_assembly_pipeline --demande "une boîte en bois avec un couvercle à charnière"

Étapes : lecture des exigences (modèle local) → graphe d'assemblage (motifs, décomposition par
procédé) → placement par contacts → liaisons dimensionnées par règles avec leurs usinages sur les
deux pièces → solides finaux → contrôles mesurés → exports (STL, glTF articulé et animé, vue
éclatée, coupe, dossier) → rendus f3d. Le verdict ne passe que si tous les contrôles passent ;
sinon le dossier dit précisément ce qui manque. Sorties sous `application/output/3d/assemblages/`.
"""
from __future__ import annotations

import argparse
import copy
import re
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from application import engineering_standards as normes  # noqa: E402
from application.engineering_assembly import (ErreurConception, Piece, boite_englobante, decomposer_contenants,  # noqa: E402
                                              developper_motifs, interface_principale, liaisons_portees_par_un_tiers,
                                              normaliser, placer, volume,
                                              _slug)
from application.engineering_assembly_checks import (balayage_charnieres, construire, controle_interferences,  # noqa: E402
                                                      controle_volumes_balayes,
                                                      controle_ligaments, controle_quincaillerie, controle_solides,
                                                      corps_rigides, gamme_de_montage, masse_et_stabilite,
                                                      pieces_flottantes, registre, vecteurs_eclates)
from application.engineering_mates import cyl_entre, generer, ligament_min  # noqa: E402
from application import engineering_style as habillage  # noqa: E402

SORTIES = RACINE / "application" / "output" / "3d" / "assemblages"
SCHEMA_RAPPORT = "aurora.assemblage.v1"


def _aabb(s) -> np.ndarray:
    return boite_englobante(s)


def _chevauche(a, b, marge=0.0) -> bool:
    return bool(np.all(a[0] - marge <= b[1]) and np.all(b[0] - marge <= a[1]))


OUTILLEES = ("vis", "boulon_ecrou", "colle", "soudure", "emmanchement", "queue_aronde")


def fermetures_sans_outil(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Une liaison entre deux pièces déjà reliées par une articulation est une FERMETURE : elle doit
    s'ouvrir sans outil, sinon elle bloque l'articulation. Vis, colle ou soudure y deviennent un aimant
    (un clip si la matière le permet, choisi ensuite par les replis)."""
    articulees = {frozenset(l["entre"]) for l in graphe["liaisons"] if l["type"] == "charniere"}
    for l in graphe["liaisons"]:
        if l["type"] in OUTILLEES and frozenset(l["entre"]) in articulees:
            ancien = l["type"]
            l["type"] = "aimant"
            l["demontable"] = True
            decisions.append({"sujet": l["id"], "decision": f"{ancien} remplacé par une fermeture sans outil (aimant)",
                              "raison": "ces deux pièces sont déjà reliées par une charnière : une liaison outillée les rendrait "
                                        "solidaires et bloquerait l'ouverture"})
        elif l["type"] in ("aimant", "clip", "loquet") and frozenset(l["entre"]) in articulees:
            l["demontable"] = True
    # un loquet se pose du côté qui s'ouvre : à l'opposé de l'axe de la charnière qui relie les mêmes pièces
    from application.engineering_assembly import OPPOSE
    axes = {frozenset(l["entre"]): l.get("bord") or "arriere" for l in graphe["liaisons"] if l["type"] == "charniere"}
    for l in graphe["liaisons"]:
        axe = axes.get(frozenset(l["entre"]))
        if l["type"] == "loquet" and axe and l.get("bord") in (None, axe) and OPPOSE.get(axe):
            l["bord"] = OPPOSE[axe]
            decisions.append({"sujet": l["id"], "decision": f"loquet posé côté {l['bord']}",
                              "raison": f"la charnière est côté {axe} : la fermeture se pose sur le bord qui s'ouvre"})
    return graphe


def generer_liaisons(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]):
    """Chaque liaison, en évitant les zones déjà occupées par les fixations et perçages précédents."""
    resultats, erreurs = [], []
    occupes: list[tuple[Any, np.ndarray]] = []
    percages: list[tuple[str, Any, np.ndarray]] = []         # (pièce, perçage, boîte) des liaisons déjà posées
    structure = {k: v for k, v in pieces.items() if not v.est_quincaillerie}

    def motif_impose(l: dict[str, Any]) -> bool:
        return any(getattr(pieces.get(e), "origine", None) == "achete" and getattr(pieces.get(e), "trous_existants", None)
                   for e in l["entre"])
    # une liaison dont le motif est imposé par un composant acheté (trous du fabricant) ne peut pas se déplacer :
    # elle passe d'abord, les fixations libres se placent ensuite hors de ses perçages
    for liaison in sorted(graphe["liaisons"], key=lambda l: 0 if motif_impose(l) else 1):
        exclusions: list[Any] = []
        accepte = None
        for essai in range(4):
            try:
                rs = generer({**liaison, "_exclusions": exclusions}, pieces)
            except ErreurConception as exc:
                if essai == 0:
                    erreurs.append({"liaison": liaison["id"], "type": liaison["type"], "entre": liaison["entre"],
                                    "raison": str(exc)})
                else:
                    accepte = accepte_precedent
                break
            conflits = []
            for r in rs:
                # un trou garde un anneau de matière (ligament) : un perçage voisin de la même pièce qui l'entame est
                # un conflit, comme un chevauchement
                for t in r.trous:
                    p_t = pieces.get(t["piece"])
                    if p_t is None or p_t.est_quincaillerie or p_t.origine == "achete":
                        continue
                    axe_t, c_t = np.asarray(t["axe"], dtype=float), np.asarray(t["centre"], dtype=float)
                    de_t, a_t = float(t.get("de", 0.0)), float(t.get("a", 0.0))
                    if a_t - de_t < 0.6:
                        continue
                    e_t = 0.5 * ligament_min(p_t, 2 * float(t["rayon"]))
                    anneau = cyl_entre(c_t + axe_t * de_t, c_t + axe_t * a_t, float(t["rayon"]) + e_t)
                    ba = _aabb(anneau)
                    for (pid_o, o, bo) in percages:
                        if pid_o == p_t.id and _chevauche(ba, bo) and volume(anneau ^ o) > 0.01:
                            conflits.append(o)
                nouveaux = [q.solide for q in r.quincaillerie] + [c for cs in r.retraits.values() for c in cs]
                # une tête, un écrou ou une rondelle ne se pose pas dans une AUTRE pièce (un bloc posé sur la face)
                autres = [(p.solide, _aabb(p.solide)) for p in structure.values() if p.id not in r.entre]
                for s in nouveaux:
                    bs = _aabb(s)
                    for (o, bo) in occupes:
                        if _chevauche(bs, bo) and volume(s ^ o) > 0.01:
                            conflits.append(o)
                for q in r.quincaillerie:
                    bq = _aabb(q.solide)
                    for (o, bo) in autres:
                        if _chevauche(bq, bo) and volume(q.solide ^ o) > 0.01:
                            conflits.append(o)
            accepte_precedent = rs
            if not conflits:
                accepte = rs
                break
            exclusions = exclusions + conflits
            if essai == 3:
                accepte = rs
                decisions.append({"sujet": liaison["id"], "decision": "fixations conservées malgré un chevauchement",
                                  "raison": "aucune autre place dans l'interface ; voir le contrôle d'interférence"})
        if not accepte:
            continue
        if exclusions:
            decisions.append({"sujet": liaison["id"], "decision": "fixations déplacées",
                              "raison": f"{len(exclusions)} zone(s) déjà occupée(s) par d'autres liaisons évitée(s)"})
        for r in accepte:
            resultats.append(r)
            decisions.extend(r.decisions)
            for q in r.quincaillerie:
                pieces[q.id] = q
                occupes.append((q.solide, _aabb(q.solide)))
            for pid_r, cs in r.retraits.items():
                for c in cs:
                    occupes.append((c, _aabb(c)))
                    percages.append((pid_r, c, _aabb(c)))
    return resultats, erreurs


def nomenclature(pieces: dict[str, Piece], masses: dict[str, float]) -> dict[str, Any]:
    fabriquees, achetees, quinc, rapportees = [], [], {}, {}
    for p in pieces.values():
        if p.origine == "procede" and (p.article or {}).get("norme") == "pièce rapportée":
            cle = p.nom.rstrip("0123456789 ").strip() + f" ({normes.MATIERES[p.matiere]['nom']}), collé sur " + \
                (pieces[p.hote].nom if p.hote in pieces else "?")
            dims = [round(float(x), 1) for x in (boite_englobante(p.final)[1] - boite_englobante(p.final)[0])]
            item = rapportees.setdefault(cle, {"designation": cle, "quantite": 0, "dimensions_hors_tout_mm": dims, "pieces": []})
            item["quantite"] += 1
            item["pieces"].append(p.id)
            continue
        if p.est_quincaillerie:
            cle = p.article["designation"] if p.article else p.nom
            item = quinc.setdefault(cle, {"designation": cle, "quantite": 0, "norme": (p.article or {}).get("norme"),
                                          "matiere": normes.MATIERES[p.matiere]["nom"], "pieces": []})
            item["quantite"] += 1
            item["pieces"].append(p.id)
            continue
        dims = [round(float(x), 1) for x in (boite_englobante(p.final)[1] - boite_englobante(p.final)[0])]
        ligne = {"id": p.id, "nom": p.nom, "matiere": normes.MATIERES[p.matiere]["nom"],
                 "procede": normes.PROCEDES[p.procede]["nom"], "dimensions_hors_tout_mm": dims,
                 "masse_g": masses.get(p.id), "reference": p.reference or None}
        (achetees if p.origine == "achete" else fabriquees).append(ligne)
    return {"fabriquees": fabriquees, "achetees": achetees, "rapportees": sorted(rapportees.values(), key=lambda x: x["designation"]),
            "quincaillerie": sorted(quinc.values(), key=lambda x: x["designation"])}


def _racine_reelle(graphe: dict[str, Any], pieces: dict[str, Piece]) -> str:
    r = graphe["racine"]
    if r in pieces:
        return r
    membres = [p for p in pieces.values() if p.base_id == r and not p.est_quincaillerie]
    fond = [p for p in membres if p.id.endswith("_fond")]
    return (fond or sorted(membres, key=lambda p: -volume(p.solide)))[0].id


CONTROLES_DE_LECTURE = ("liaisons_realisees", "pieces_fixees", "interferences", "montage", "cinematique", "ligaments")


def calculer(exigences: dict[str, Any], demande: str = "") -> dict[str, Any]:
    """Toute la conception et tous les contrôles mesurés, sans aucun fichier écrit (≈ 10 s sans rendu).

    Partagé par `concevoir` (qui exporte ensuite) et par le vérificateur de lecture : une lecture n'est acceptée
    que si la conception qu'elle produit passe les mêmes contrôles que le verdict final.
    """
    decisions: list[dict[str, Any]] = []
    if demande and not exigences.get("_demande"):
        exigences = dict(exigences, _demande=demande)       # la normalisation lit aussi la demande (fixations comptées)
    for rep in exigences.get("_reparations") or []:
        decisions.append({"sujet": rep["piece"], "decision": f"cotes portées de {rep['avant']} à {rep['apres']} mm",
                          "hypothese": True, "raison": f"réparation déterministe : {rep['raison']}"})
    graphe = fermetures_sans_outil(normaliser(exigences), decisions)
    graphe["organes_usage"] = exigences.get("organes_usage") or []
    graphe = developper_motifs(graphe, decisions)
    graphe = decomposer_contenants(graphe, decisions)
    pieces = placer(graphe, decisions)
    liaisons_portees_par_un_tiers(graphe, pieces, decisions)
    resultats, erreurs = generer_liaisons(graphe, pieces, decisions)
    # la demande voyage avec la lecture (`_demande`, posée par le vérificateur et par `concevoir`) : même style partout
    demande = demande or str(exigences.get("_demande") or "")
    style = habillage.choisir_style(demande, exigences)
    _habiller(graphe, pieces, resultats, style, decisions)
    racine = _racine_reelle(graphe, pieces)
    construire(pieces, resultats)
    galbe = habillage.galber(pieces, style, decisions)
    detourage = habillage.detourer(pieces, style, decisions)
    allegement = habillage.alleger(pieces, style, decisions)
    for p in pieces.values():
        f = habillage.finition(p, style)
        p.parametres = {**(p.parametres or {}), "livree": style["livree"], **({"finition": f} if f else {})}
    from application.engineering_fabrication import tronconner
    troncons = tronconner(pieces, decisions)
    solides = controle_solides(pieces)
    reg = registre(resultats)
    interferences = controle_interferences(pieces, reg)
    quinc = controle_quincaillerie(pieces)
    ligaments = controle_ligaments(pieces, resultats)
    flottantes = pieces_flottantes(pieces, resultats, racine)
    # l'objet porté posé par gravité ne flotte pas s'il repose : son appui est mesuré par les objets portés
    from application.engineering_objets_portes import poses_par_gravite
    poses = poses_par_gravite(demande, pieces) if demande else set()
    flottantes = [x for x in flottantes if x not in poses]
    try:
        cinematique = corps_rigides(pieces, resultats)
        cine_erreur = None
    except ErreurConception as exc:
        cinematique = {"corps": {p: [p] for p in pieces}, "racine_de": {p: p for p in pieces}, "articulations": []}
        cine_erreur = str(exc)
    charnieres = balayage_charnieres(pieces, cinematique, reg)
    gamme = gamme_de_montage(pieces, resultats, racine, reg, poses_gravite=poses)
    masse = masse_et_stabilite(pieces)
    controles = {
        "solides_fermes": {"ok": all(s["ferme"] for s in solides), "pieces": solides},
        "interferences": interferences,
        "quincaillerie_normalisee": quinc,
        "ligaments": ligaments,
        "liaisons_realisees": {"ok": not erreurs, "erreurs": erreurs, "realisees": len(resultats)},
        "pieces_fixees": {"ok": not flottantes, "non_fixees": flottantes},
        "cinematique": {"ok": cine_erreur is None and all(c["amplitude_retenue_deg"] >= 15.0 for c in charnieres),
                        "erreur": cine_erreur, "charnieres": charnieres},
        "montage": {"ok": gamme["ok"], "blocages": gamme["blocages"], "etapes": len(gamme["etapes"])},
        "stabilite": {"ok": True, **{k: v for k, v in masse.items() if k != "masses_g"}},
        "volumes_balayes": controle_volumes_balayes(pieces, resultats),
        "propulsion": habillage.controle_propulsion(pieces, demande, exigences, masse.get("masse_totale_g")),
        "acces": habillage.controle_acces(pieces, resultats),
        "pilotage": habillage.controle_pilotage(pieces, resultats, demande, exigences),
    }
    calcul = {"graphe": graphe, "pieces": pieces, "resultats": resultats, "erreurs": erreurs, "racine": racine,
              "style": {k: v for k, v in style.items() if k != "mots"}, "allegement": allegement, "detourage": detourage, "galbe": galbe,
              "troncons": troncons, "demande": demande, "decisions": decisions, "cinematique": cinematique, "gamme": gamme, "masse": masse,
              "controles": controles, "registre": reg}
    valider_physique(calcul)
    return calcul


CONTROLES_PHYSIQUES = ("resistance", "vol", "imprimabilite", "roulage")


def pieces_mobiles(calcul: dict[str, Any]) -> set[str]:
    """Pièces qui bougent par rapport à la racine : au-delà d'une liaison de mouvement (pivot, glissière, hélicoïdale,
    charnière) en partant de la racine par les liaisons fixes."""
    from application.engineering_assembly import TYPES_MOUVEMENT
    racine = calcul.get("racine")
    liaisons = [l for l in calcul["graphe"].get("liaisons", []) if isinstance(l, dict) and len(l.get("entre") or []) == 2]
    if racine is None:
        return set()
    fixes = {racine}
    pile = [racine]
    while pile:
        x = pile.pop()
        for l in liaisons:
            if x in l["entre"] and l.get("type") not in (*TYPES_MOUVEMENT, "charniere"):
                y = l["entre"][1] if l["entre"][0] == x else l["entre"][0]
                if y not in fixes:
                    fixes.add(y)
                    pile.append(y)
    relies = {x for l in liaisons for x in l["entre"]}
    return {k for k in calcul["pieces"] if k in relies and k not in fixes}


def valider_physique(calcul: dict[str, Any]) -> None:
    """Validation physique (engineering_physique, engineering_fabrication) : résistance par éléments finis, vol,
    imprimabilité, roulage, stabilité au repos d'un objet posé. Lancée seulement sur une conception géométriquement
    conforme : tant qu'une pièce flotte ou en pénètre une autre, les efforts calculés ne voudraient rien dire."""
    import os
    from application import engineering_physique as physique
    controles = calcul["controles"]
    if os.environ.get("AURORA_SANS_PHYSIQUE"):        # banc : verdict géométrique seul (cliquet du corpus)
        for k in CONTROLES_PHYSIQUES:
            controles[k] = {"ok": True, "applicable": False, "raison": "non évalué : AURORA_SANS_PHYSIQUE"}
        return
    if not all(c["ok"] for k, c in controles.items() if k not in CONTROLES_PHYSIQUES):
        for k in CONTROLES_PHYSIQUES:
            controles[k] = {"ok": True, "applicable": False, "raison": "non évalué : contrôles géométriques en échec"}
        return
    controles.update(physique.valider(calcul))
    phys = calcul["physique"]
    calcul["masse"] = {**calcul["masse"], "masses_g": {**calcul["masse"]["masses_g"], **phys["masses_g"]},
                       "masse_totale_g": phys["masse_totale_g"], "centre_gravite_mm": phys["centre_gravite_mm"],
                       "provenance_masses": phys["provenance_masses"]}
    # un objet PASSIF posé (meuble, rangement, support) doit tenir debout seul : la stabilité devient exigée. Un engin
    # volant ou un objet fixé ne pose pas ; un appareil actif (télécommande, robot) relève de son équilibre dynamique
    reelle = masse_et_stabilite(calcul["pieces"], phys["masses_g"], pieces_mobiles(calcul))
    controles["stabilite"].update({k: v for k, v in reelle.items() if k != "masses_g"})
    if (controles.get("propulsion") or {}).get("flottaison") is not None:
        # flottaison refaite avec les masses de la validation physique (composants du commerce, matières réelles)
        from application import engineering_style as habillage
        controles["propulsion"] = habillage.controle_propulsion(calcul["pieces"], calcul.get("demande") or "",
                                                                calcul["graphe"], reelle["masse_totale_g"])
    if phys["contexte"]["type"] == "sol" and not phys["contexte"].get("actif"):
        stab = controles["stabilite"]
        stab["exigee"] = True
        stab["ok"] = bool(stab.get("stable_au_repos", True)) or stab.get("marge_stabilite_mm") is None


def _habiller(graphe, pieces, resultats, style, decisions) -> None:
    """Carénage (engineering_style.habiller) : chaque coque est fixée (vis dimensionnées par le moteur de liaisons)
    avant que la suivante ne choisisse ses bossages, qui évitent donc ces vis. Une coque dont la fixation échoue est
    retirée : l'habillage n'empêche jamais une conception qui passait sans lui."""
    def fixer(liaison) -> bool:
        avant = set(pieces)
        try:
            rs = habillage.concevoir_fixation_coque(liaison, pieces)
        except ErreurConception as exc:
            for k in set(pieces) - avant:
                del pieces[k]
            del pieces[liaison["entre"][1]]
            graphe["liaisons"].remove(liaison)
            graphe["pieces"] = [p for p in graphe["pieces"] if p.get("id") != liaison["entre"][1]]
            decisions.append({"sujet": "carénage", "decision": f"{liaison['entre'][1]} retirée",
                              "raison": f"sa fixation n'a pas pu être conçue : {exc}"})
            return False
        for r in rs:
            decisions.extend(r.decisions)
            for q in r.quincaillerie:
                pieces[q.id] = q
        resultats.extend(rs)
        return True
    avant = len(resultats)
    habillage.habiller(graphe, pieces, style, decisions, fixer=fixer)
    # une coque retirée après coup (nouvel essai avec une seule coque) emporte ses vis
    presentes = {l["id"] for l in graphe["liaisons"]}
    resultats[avant:] = [r for r in resultats[avant:] if any(r.id.startswith(f"{x}_") for x in presentes)]


def _cle_exigences(exigences: dict[str, Any]) -> str:
    return json.dumps(exigences, ensure_ascii=False, sort_keys=True, default=str)


# Dernier calcul du vérificateur : la lecture acceptée est conçue une seule fois (le vérificateur l'a déjà fait).
_DERNIER_CALCUL: dict[str, Any] = {}
# Remèdes chiffrés de la dernière lecture vérifiée (clé de ses exigences) : rendus au modèle quand sa lecture revient
# inchangée après un écart (le constat seul ne lui a pas suffi, run drone n° 4 du 05/12 : tours 2 et 3 identiques).
_DERNIERS_REMEDES: dict[str, list[str]] = {}


def concevoir(exigences: dict[str, Any], dossier: Path, *, demande: str = "", rendre_f3d: bool = True) -> dict[str, Any]:
    """Conçoit, contrôle et exporte. Rend le rapport (aussi écrit dans `rapport.json`)."""
    from application import engineering_assembly_export as export
    t0 = time.time()
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    if demande and not exigences.get("_demande"):
        exigences = dict(exigences, _demande=demande)     # même clé que le vérificateur, même conception
    cle = _cle_exigences(exigences)
    calcul = _DERNIER_CALCUL.pop(cle, None) or calculer(exigences)
    _DERNIER_CALCUL.clear()
    graphe, pieces, resultats = calcul["graphe"], calcul["pieces"], calcul["resultats"]
    decisions, cinematique, gamme, masse = calcul["decisions"], calcul["cinematique"], calcul["gamme"], calcul["masse"]
    controles = calcul["controles"]
    ecarts = vecteurs_eclates(pieces, gamme)
    nomen = nomenclature(pieces, masse["masses_g"])
    verdict = all(c["ok"] for c in controles.values())
    # exports
    chemins_stl = export.exporter_stl(pieces, dossier)
    extras = {"aurora_assemblage": {"schema": SCHEMA_RAPPORT, "titre": graphe["titre"], "demande": demande,
                                    "verdict": "conforme" if verdict else "non_conforme", "unites": "glTF en mètres ; cotes en mm",
                                    "etapes": [{"numero": e["numero"], "texte": e["texte"], "pieces": e["pieces"]}
                                               for e in gamme["etapes"]],
                                    "liaisons": [{"id": r.id, "type": r.type, "entre": r.entre} for r in resultats]}}
    modele = dossier / "modele"
    chrono = export.ecrire_gltf(modele / "assemblage.glb", pieces, cinematique, gamme, ecarts, extras)
    export.ecrire_gltf(modele / "eclate.glb", pieces, cinematique, gamme, ecarts, extras, eclate=True, animer=False)
    coupe = None
    plan = export.plan_de_coupe(pieces)
    if plan is not None:
        coupe = dossier / "travail" / "coupe.glb"
        en_coupe = export.solides_en_coupe(pieces, plan[0], plan[1])
        gardees = {k: v for k, v in en_coupe.items() if not v.is_empty()}
        sous = {k: pieces[k] for k in gardees}
        cine_coupe = {"corps": {k: [k] for k in sous}, "racine_de": {k: k for k in sous}, "articulations": []}
        gamme_coupe = {"ordre": list(sous), "etapes": [], "support": {}, "approches": {}}
        export.ecrire_gltf(coupe, sous, cine_coupe, gamme_coupe, {}, {"aurora_coupe": {"origine_mm": plan[0].tolist(),
                                                                                       "normale": plan[1].tolist()}},
                           animer=False, solides=gardees)
    relecture = export.relire(modele / "assemblage.glb")
    formats = _exporter_formats(pieces, modele / "formats")
    apercus = export.rendre(dossier / "apercus", modele / "assemblage.glb", modele / "eclate.glb", coupe, chrono,
                            normale_coupe=None if plan is None else plan[1]) if rendre_f3d else {}
    rapport = {
        "schema": SCHEMA_RAPPORT, "demande": demande, "titre": graphe["titre"], "verdict": "conforme" if verdict else "non_conforme",
        "duree_s": round(time.time() - t0, 2), "fonctions": graphe["fonctions"], "hypotheses": graphe["hypotheses"],
        "decisions": decisions,
        "pieces": [{"id": p.id, "nom": p.nom, "matiere": p.matiere, "procede": p.procede, "origine": p.origine,
                    "forme": p.forme, "dimensions": p.dims, "masse_g": masse["masses_g"].get(p.id),
                    "stl": chemins_stl.get(p.id), "designation": (p.article or {}).get("designation")}
                   for p in pieces.values()],
        "liaisons": [{"id": r.id, "type": r.type, "type_demande": r.calculs.get("type_demande"), "entre": r.entre,
                      "interface": r.interface, "calculs": r.calculs, "etapes": r.etapes,
                      "cinematique": r.cinematique} for r in resultats],
        "nomenclature": nomen, "gamme": gamme["etapes"], "controles": controles, "relecture_glb": relecture,
        "chronologie_animation": chrono,
        "formats": formats,
        "fichiers": {"assemblage": str(modele / "assemblage.glb"), "eclate": str(modele / "eclate.glb"),
                     "coupe": str(coupe) if coupe else None, "apercus": apercus, "dossier": str(dossier)},
        "limites": ["Efforts et capacités : estimations de conception (méthodes et coefficients indiqués), aucune résistance certifiée.",
                    "Filets modélisés au diamètre du noyau (filetage cosmétique) ; jeux à calibrer par un essai réel du procédé.",
                    "Gamme de montage : translations rectilignes balayées ; aucun trajet avec rotation, aucune déformation sauf les becs de clip déclarés.",
                    "Composants achetés : enveloppes et motifs de fixation supposés, à vérifier sur la fiche du fabricant."],
    }
    (dossier / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=_json), encoding="utf-8")
    ecrire_dossier(dossier, rapport)
    return rapport


FORMATS_LIVRES = ("step", "3mf", "obj", "usdz")


def _exporter_formats(pieces: dict[str, Any], dossier: Path) -> dict[str, Any]:
    """Ensemble livré aussi en STEP (B-rep nommé, faces planes exactes), 3MF, OBJ et USDZ ; chaque fichier est relu et
    comparé à l'original (pièces, volume, boîte englobante). Un format qui échoue est noté, les autres restent livrés."""
    from application import engineering_formats as fmt
    t0 = time.time()
    try:
        r = fmt.aller_retour(fmt.objets_depuis_pieces(pieces), dossier, FORMATS_LIVRES)
    except Exception as e:      # noqa: BLE001 — l'échange de formats ne doit jamais casser la conception
        return {"ok": False, "erreur": f"{type(e).__name__}: {e}"}
    n = r["reference"]["pieces"]
    ok = all(v["pieces_relues"] == n and v["ecart_volume_pct"] <= 0.1 and v["ecart_boite_mm"] <= 0.01 for v in r["formats"].values())
    faces = r.get("bilan_step") or {}
    return {"ok": ok, "duree_s": round(time.time() - t0, 2), "fichiers": {k: v["fichier"] for k, v in r["formats"].items()},
            "controle": {k: {x: v[x] for x in ("pieces_relues", "ecart_volume_pct", "ecart_boite_mm")} for k, v in r["formats"].items()},
            "step_faces": sum(x["faces"] for x in faces.values()), "step_faces_planes": sum(x["planes"] for x in faces.values())}


def _json(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def ecrire_dossier(dossier: Path, rapport: dict[str, Any]) -> None:
    L = [f"# {rapport['titre']}", "", f"Demande : « {rapport['demande']} »" if rapport["demande"] else "",
         f"Verdict des contrôles : **{rapport['verdict'].replace('_', ' ')}**", ""]
    if rapport["fonctions"]:
        L += ["## Fonctions", *[f"- {f}" for f in rapport["fonctions"]], ""]
    L += ["## Pièces fabriquées", "| Pièce | Matière | Procédé | Hors-tout (mm) | Masse (g) |", "|---|---|---|---|---:|"]
    for p in rapport["nomenclature"]["fabriquees"]:
        L.append(f"| {p['nom']} | {p['matiere']} | {p['procede']} | {' × '.join(f'{x:g}' for x in p['dimensions_hors_tout_mm'])} | {p['masse_g']} |")
    if rapport["nomenclature"]["achetees"]:
        L += ["", "## Composants achetés"] + [f"- {p['nom']} ({p['reference'] or 'référence à choisir'}) : "
                                              f"{' × '.join(f'{x:g}' for x in p['dimensions_hors_tout_mm'])} mm"
                                              for p in rapport["nomenclature"]["achetees"]]
    if rapport["nomenclature"].get("rapportees"):
        L += ["", "## Pièces rapportées (taillées à part et collées)", "| Qté | Pièce | Hors-tout (mm) |", "|---:|---|---|"]
        L += [f"| {q['quantite']} | {q['designation']} | {' × '.join(f'{x:g}' for x in q['dimensions_hors_tout_mm'])} |"
              for q in rapport["nomenclature"]["rapportees"]]
    L += ["", "## Quincaillerie (normalisée)", "| Qté | Désignation |", "|---:|---|"]
    L += [f"| {q['quantite']} | {q['designation']} |" for q in rapport["nomenclature"]["quincaillerie"]]
    L += ["", "## Liaisons et dimensionnement"]
    for l in rapport["liaisons"]:
        c = l["calculs"]
        resume = ", ".join(f"{k} = {v}" for k, v in c.items() if k not in ("replis", "crochets", "type_demande")
                           and not isinstance(v, (dict, list)))
        titre = l["type"] + (f" (demandé : {l['type_demande']})" if l.get("type_demande") and l["type_demande"] != l["type"] else "")
        L.append(f"- **{l['id']}** — {titre} entre {', '.join(l['entre'])} : {resume}")
    L += ["", "## Décisions d'ingénierie"] + [f"- {d['sujet']} : {d['decision']} — {d['raison']}" for d in rapport["decisions"]]
    L += ["", "## Gamme de montage"] + [f"{e['numero']}. {e['texte']}" for e in rapport["gamme"]]
    L += ["", "## Contrôles mesurés"]
    for nom, c in rapport["controles"].items():
        L.append(f"- {nom.replace('_', ' ')} : {'conforme' if c['ok'] else 'NON CONFORME'}")
    if rapport["hypotheses"]:
        L += ["", "## Hypothèses"] + [f"- {h}" for h in rapport["hypotheses"]]
    L += ["", "## Limites"] + [f"- {x}" for x in rapport["limites"]]
    (dossier / "DOSSIER.md").write_text("\n".join(L) + "\n", encoding="utf-8")


NOMBRES_ECRITS = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10,
                  "douze": 12, "seize": 16, "vingt": 20, "paire": 2, "double": 2}
UNITES = ("mm", "cm", "m", "km", "kg", "g", "n", "v", "a", "w", "h", "s", "°", "%", "l", "ml", "x", "×",
          # tailles en pouces (« hélices de 10 pouces ») et grandeurs de composants : des cotes, pas des quantités
          "pouce", "pouces", "po", "in", "inch", "inches", "mah", "kv", "rpm", "tr", "nm")


def nombres_d_exemplaires(demande: str) -> set[int]:
    """Quantités écrites dans la demande (« quatre supports », « 4 pieds »), hors cotes suivies d'une unité."""
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", demande.lower()).encode("ascii", "ignore").decode()
    trouves: set[int] = set()
    for m in re.finditer(r"\b(\d{1,2}|[a-z]+)\b(?=(\s*[a-z°%×]*))", t):
        mot, suite = m.group(1), m.group(2).strip()
        if mot.isdigit():
            if suite and suite.split()[0] in UNITES:
                continue
            # rapport ou nombre décimal (échelle 1/10, 1:10, 2,5 ou 2.5) : un rapport n'est pas une quantité
            avant, apres = t[max(0, m.start() - 2):m.start()], t[m.end():m.end() + 2]
            if re.search(r"\d\s*[/:.,]$", avant) or re.match(r"^\s*[/:]\s*\d|^[.,]\d|^\s*(\"|'')", apres):
                continue
            n = int(mot)
        else:
            n = NOMBRES_ECRITS.get(mot, 0)
        if 2 <= n <= 64:
            trouves.add(n)
    return trouves


def quantites_lues(exigences: dict[str, Any]) -> set[int]:
    """Nombres d'exemplaires lus : quantite ou motif d'une pièce, et pièces identiques écrites une à une (même forme,
    mêmes cotes, même catégorie : quatre roues nommées roue_avant_gauche… sont quatre exemplaires d'une roue)."""
    q: set[int] = set()
    identiques: dict[str, int] = {}
    for p in exigences.get("pieces") or []:
        if not isinstance(p, dict):
            continue
        m = p.get("motif") if isinstance(p.get("motif"), dict) else {}
        quantite = 1
        for v in (m.get("nombre"), p.get("quantite")):
            if isinstance(v, int) and not isinstance(v, bool) and v >= 2:
                q.add(v)
                quantite = max(quantite, v)
        trous = p.get("trous_existants") if isinstance(p.get("trous_existants"), dict) else {}
        if isinstance(trous.get("nombre"), int) and not isinstance(trous.get("nombre"), bool) and trous["nombre"] >= 2:
            q.add(trous["nombre"])                         # « fixé au mur par deux vis » : deux trous de fixation
        dims = p.get("dimensions_mm")
        if isinstance(dims, list) and dims:
            signature = json.dumps([p.get("forme"), [round(float(x), 1) for x in dims if isinstance(x, (int, float))],
                                    p.get("categorie"), p.get("origine")], ensure_ascii=False)
            identiques[signature] = identiques.get(signature, 0) + quantite
    q.update(n for n in identiques.values() if n >= 2)
    from application.engineering_assembly import _liaisons_declarees
    for l in _liaisons_declarees(exigences):
        n = l.get("nombre") if isinstance(l, dict) else None
        if isinstance(n, int) and not isinstance(n, bool) and n >= 2:
            q.add(n)                                       # « fixé par deux vis » : la liaison porte le nombre
    return q


def verifier_fidele(demande: str):
    """Vérificateur de lecture : constructible ET fidèle aux quantités écrites dans la demande."""
    def verifier(exigences: dict[str, Any]) -> str | None:
        from application.engineering_assembly import fixations_comptees
        manquants = sorted(nombres_d_exemplaires(demande) - quantites_lues(exigences)
                           - set(fixations_comptees(demande, exigences).values()))
        if manquants:
            return (f"la demande mentionne {', '.join(map(str, manquants))} exemplaire(s) identique(s) mais aucune pièce n'a "
                    "cette quantité : donne quantite (et un motif) à la pièce concernée")
        from application.engineering_objets_portes import ecarts_de_lecture
        portes = ecarts_de_lecture(demande, exigences)
        if portes:
            return " ; ".join(portes)
        ecart = verifier_constructible(dict(exigences, _demande=demande) if demande else exigences)
        return reparer_si_unique(exigences, demande, ecart)

    def remede(exigences: dict[str, Any]) -> str | None:
        return remede_de_lecture(dict(exigences, _demande=demande) if demande else exigences)
    verifier.remede = remede  # type: ignore[attr-defined]
    return verifier


def _remede_contact(pieces: dict[str, Piece], a: str, b: str, racine: str | None) -> str:
    """Deux pièces liées qui ne se touchent pas : la distance mesurée entre leurs boîtes, l'axe et le côté où l'une se
    trouve par rapport à l'autre, et la position à écrire pour les mettre en contact (run réel n° 5 du drone :
    deux tours perdus sur « corrige leurs positions » sans chiffre)."""
    pa, pb = pieces[a], pieces[b]
    bouge, fixe = (pb, pa) if (pa.base_id or pa.id) == racine else (pa, pb)
    bm, bf = boite_englobante(bouge.solide), boite_englobante(fixe.solide)
    ecart = np.maximum(bf[0] - bm[1], bm[0] - bf[1])          # > 0 : vide entre les boîtes selon cet axe
    i = int(np.argmax(ecart))
    centre_m, centre_f = (bm[0] + bm[1]) / 2.0, (bf[0] + bf[1]) / 2.0
    signe = 1 if float(centre_m[i] - centre_f[i]) >= 0 else -1
    cote = COTE_DE_DIRECTION[(i, signe)]
    nm, nf = bouge.base_id or bouge.id, fixe.base_id or fixe.id
    if ecart[i] <= 0:
        return (f"{nm} et {nf} se croisent sans face commune ; pose {nm} contre une face de {nf} : position "
                f'{{"par_rapport_a": "{nf}", "cote": "{cote}"}}')
    return (f"{nm} est à {float(ecart[i]):.0f} mm de {nf}, côté « {cote} » selon {'xyz'[i]} ; pose-la contre lui : "
            f'position {{"par_rapport_a": "{nf}", "cote": "{cote}"}} (ou centre_sur une pièce qui touche {nf})')


def remede_de_lecture(exigences: dict[str, Any]) -> str | None:
    """Remède concret et chiffré de la dernière vérification de cette lecture (None s'il n'y en a pas)."""
    remedes = _DERNIERS_REMEDES.get(_cle_exigences(exigences)) or []
    return " ; ".join(remedes) or None


# Réparation déterministe : la seule réparation possible d'un écart, quand elle ne fait qu'agrandir des cotes d'une
# pièce fabriquée pour respecter une règle de conception (paroi de chape, tablette sous un objet porté), est appliquée
# par le moteur comme hypothèse tracée au lieu de refuser. Jamais une cote écrite dans la demande, jamais un
# déplacement, jamais un choix entre plusieurs remèdes (ces écarts reviennent au modèle comme avant). Les réparations
# ne sont gardées que si la lecture devient conforme ; sinon elle est rendue intacte avec son premier écart.
_REMEDE_DETERMINISTE: list[dict[str, Any]] = []
MAX_REPARATIONS = 4


def _noter_remede(remede: dict[str, Any] | None) -> None:
    _REMEDE_DETERMINISTE.clear()
    if remede:
        _REMEDE_DETERMINISTE.append(remede)


def _nombres_ecrits(demande: str) -> list[float]:
    return [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", demande or "")]


def appliquer_reparation(exigences: dict[str, Any], remede: dict[str, Any], demande: str) -> bool:
    """Agrandit les cotes du remède sur la pièce de la lecture (en place) ; False si une condition manque."""
    from application.engineering_assembly import _slug
    pieces = [p for p in exigences.get("pieces") or [] if isinstance(p, dict)
              and _slug(str(p.get("id") or p.get("nom") or "")) == remede.get("piece")]
    if len(pieces) != 1:
        return False
    p = pieces[0]
    dims = p.get("dimensions_mm")
    if not isinstance(dims, list) or _slug(str(p.get("origine", ""))) in ("achete", "achat", "commerce", "acheter"):
        return False
    ecrits = _nombres_ecrits(demande)
    nouvelles = list(dims)
    for i, v in (remede.get("cotes") or {}).items():
        i = int(i)
        if i >= len(dims) or not isinstance(dims[i], (int, float)) or float(v) <= float(dims[i]) + 1e-6:
            return False
        if any(abs(float(dims[i]) - x) < 1e-6 for x in ecrits):
            return False                                   # cote fixée par la demande : l'écart revient au modèle
        nouvelles[i] = float(v)
    p["dimensions_mm"] = nouvelles
    exigences.setdefault("_reparations", []).append(
        {"piece": remede["piece"], "avant": [float(x) for x in dims], "apres": nouvelles, "raison": remede.get("raison", "")})
    return True


def reparer_si_unique(exigences: dict[str, Any], demande: str, ecart: str | None) -> str | None:
    """Applique les réparations déterministes successives ; garde la lecture réparée seulement si elle passe."""
    if not ecart or not _REMEDE_DETERMINISTE:
        return ecart
    sauvegarde = copy.deepcopy({k: v for k, v in exigences.items()})
    courant = ecart
    for _ in range(MAX_REPARATIONS):
        remede = _REMEDE_DETERMINISTE[0] if _REMEDE_DETERMINISTE else None
        if not remede or not appliquer_reparation(exigences, remede, demande):
            break
        courant = verifier_constructible(dict(exigences, _demande=demande) if demande else exigences)
        if not courant:
            return None
    exigences.clear()
    exigences.update(sauvegarde)
    return ecart


def verifier_constructible(exigences: dict[str, Any]) -> str | None:
    """Refus d'une lecture valide au contrat mais impossible à assembler : message pour le modèle."""
    _REMEDE_DETERMINISTE.clear()
    try:
        decisions: list[dict[str, Any]] = []
        g = decomposer_contenants(developper_motifs(normaliser(exigences), decisions), decisions)
        pieces = placer(g, decisions)
        liaisons_portees_par_un_tiers(g, pieces, decisions)
    except ErreurConception as exc:
        _noter_remede(getattr(exc, "remede", None))
        return str(exc)
    lies = {e for l in g["liaisons"] for e in l["entre"]}
    bases = {p.base_id for p in pieces.values() if p.base_id}
    sans = [p.id for p in pieces.values() if p.id not in lies and (p.base_id not in lies) and p.id != g["racine"]
            and p.base_id != g["racine"]]
    # L'objet porté que la demande nomme (l'enceinte d'un support) peut reposer par gravité sans aucune fixation : il
    # n'a pas besoin d'une liaison, son appui sur la matière est mesuré par le contrôle des objets portés.
    from application.engineering_objets_portes import poses_par_gravite
    poses = poses_par_gravite(str(exigences.get("_demande") or ""), pieces)
    sans = [x for x in sans if x not in poses]
    ecarts = []
    if sans:
        ecarts.append(f"ces pièces n'ont aucune liaison : {', '.join(sorted({pieces[x].base_id or x for x in sans}))}")
    for l in g["liaisons"]:
        membres = [[e] if e in pieces else [p.id for p in pieces.values() if p.base_id == e] for e in l["entre"]]
        if len(membres) >= 2 and all(membres[:2]):
            touche = any(interface_principale(pieces[x], pieces[y]) is not None for x in membres[0] for y in membres[1])
            if not touche:
                ecarts.append(f"la liaison {l['type']} entre {l['entre'][0]} et {l['entre'][1]} relie deux pièces qui ne se "
                              "touchent pas : " + _remede_contact(pieces, membres[0][0], membres[1][0], g.get("racine")))
    del bases
    if not ecarts:
        # conception complète à blanc (mêmes contrôles que le verdict final) : ce qui échouerait plus tard est
        # expliqué au modèle maintenant, dans les noms de SA lecture, tous les défauts distincts en une fois
        cle = _cle_exigences(exigences)
        try:
            calcul = calculer(copy.deepcopy(exigences))
        except ErreurConception as exc:
            _noter_remede(getattr(exc, "remede", None))
            return str(exc)
        ecarts.extend(ecarts_de_conception(calcul))
        if exigences.get("_demande"):
            from application.engineering_objets_portes import ecarts_de_conception as ecarts_objets
            ecarts.extend(ecarts_objets(str(exigences["_demande"]), dict(exigences, _liaisons_normalisees=calcul["graphe"]["liaisons"]),
                                        calcul["pieces"]))
        _DERNIER_CALCUL.clear()
        _DERNIERS_REMEDES.clear()
        if ecarts and len(ecarts) == 1:
            _noter_remede(getattr(ecarts[0], "remede", None))
        if ecarts:
            _DERNIERS_REMEDES[cle] = remedes_chiffres(calcul)
        if not ecarts:
            _DERNIER_CALCUL[cle] = calcul
    return " ; ".join(ecarts) or None


MAX_ECARTS = 6


def _noms_de_lecture(pieces: dict[str, Piece], graphe: dict[str, Any]):
    """Remplace dans un texte les identifiants d'exemplaires (bras_3, vis_bras_support_2) par ceux que la lecture a
    écrits (bras, vis_bras_support) : le modèle ne connaît que les siens."""
    import re
    table: dict[str, str] = {}
    for p in pieces.values():
        if p.base_id and p.base_id != p.id and not p.est_quincaillerie:
            table[p.id] = p.base_id
    for l in graphe.get("liaisons", []):
        if l.get("base_id") and l["base_id"] != l["id"]:
            table[l["id"]] = l["base_id"]
    if not table:
        return lambda t: t
    motif = re.compile(r"(?<![\w])(" + "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True)) + r")(?![\w])")
    return lambda t: motif.sub(lambda m: table[m.group(1)], str(t))


def ecarts_de_conception(calcul: dict[str, Any]) -> list[str]:
    """Contrôles en échec que la lecture peut corriger, traduits en consignes pour le modèle, sans doublon d'exemplaire.

    Solides fermés et articles normalisés relèvent du moteur, pas de la lecture : ils restent dans le verdict mais ne
    sont pas renvoyés (le modèle ne peut rien y changer)."""
    pieces, graphe, controles = calcul["pieces"], calcul["graphe"], calcul["controles"]
    resultats = {r.id: r for r in calcul["resultats"]}
    lire = _noms_de_lecture(pieces, graphe)

    def base(pid: str) -> str:
        p = pieces.get(pid)
        return (p.base_id or p.id) if p is not None else pid

    def nom(pid: str) -> str:
        p = pieces.get(pid)
        if p is None:
            return pid
        if p.est_quincaillerie:
            r = resultats.get(p.liaison or "")
            article = (p.article or {}).get("designation") or p.nom
            if r is not None:
                return f"la fixation {article} de la liaison {r.type} entre {', '.join(dict.fromkeys(base(e) for e in r.entre))}"
            return f"la fixation {article}"
        return base(pid)

    def paire(a: str, b: str) -> tuple[str, str]:
        """Deux exemplaires de la même pièce sont nommés chacun (numéro et position), pas « helice et helice »."""
        if base(a) == base(b) and a != b and a in pieces and b in pieces:
            return exemplaire(pieces, a), exemplaire(pieces, b)
        return nom(a), nom(b)

    sortie: list[str] = []

    def ajouter(texte: str) -> None:
        texte = lire(texte)
        if texte not in sortie:
            sortie.append(texte)

    # une pièce dont la liaison a échoué flotte et ne se monte pas : conséquences de cet échec, pas des défauts de plus
    consequences = {base(x) for e in controles["liaisons_realisees"]["erreurs"] for x in e["entre"]}
    for e in controles["liaisons_realisees"]["erreurs"]:
        conseil = _conseil_geometrique(e["entre"], pieces)
        ajouter(f"liaison {e['type']} entre {', '.join(dict.fromkeys(base(x) for x in e['entre']))} impossible : "
                f"{lire(e['raison'])[:320]}{conseil}")
    flottantes = sorted({base(p) for p in controles["pieces_fixees"]["non_fixees"] if not pieces[p].est_quincaillerie}
                        - consequences)
    if flottantes:
        ajouter(f"ces pièces ne tiennent à rien une fois conçues (aucune liaison réalisée ne les relie à la base) : "
                f"{', '.join(flottantes)}")
    for c in controles["interferences"]["collisions"]:
        a, b = c["pieces"]
        na, nb = paire(a, b)
        ajouter(f"{na} et {nb} se pénètrent ({c['volume_mm3']:.0f} mm³) : déplace l'une des deux pièces "
                "(cote, décalage, alignement) ou change la liaison qui pose cette fixation")
    for bl in controles["montage"]["blocages"]:
        if "piece" in bl:
            q = bl["piece"]
            r_q = resultats.get(getattr(pieces.get(q), "liaison", None) or "")
            if bl["raison"].startswith("fixation jamais posée") and r_q is not None and \
                    {base(x) for x in r_q.entre} & consequences:
                continue
            if bl["raison"] == "outil sans accès":
                ajouter(f"{nom(q)} est inaccessible à l'outil (obstacle à {bl.get('obstacle_a_mm', 0):.0f} mm de la tête) : "
                        "la tête doit rester accessible une fois les pièces en place ; place la liaison sur une face "
                        "dégagée, change de type de liaison ou déplace la pièce qui gêne")
            elif bl["raison"] == "trajet d'insertion bloqué":
                gene = base(bl["bloque_par"]) if bl.get("bloque_par") in pieces else bl.get("bloque_par")
                ajouter(f"{nom(q)} ne peut pas être posée : {gene} barre son trajet d'insertion à {bl.get('a_mm', 0):.0f} mm ; "
                        "la tête doit arriver par une face dégagée : change le côté ou le type de la liaison, ou déplace "
                        f"{gene}")
            else:
                ajouter(f"{nom(q)} : {bl['raison']}")
        else:
            restant = sorted({base(p) for p in bl.get("pieces", []) if p in pieces and not pieces[p].est_quincaillerie}
                             - consequences)
            if restant:
                ajouter(f"montage impossible : {', '.join(restant)} ne rejoint sa place par aucune translation depuis "
                        "l'extérieur (enfermée par ses voisines ou sans appui sur une pièce déjà posée) : change sa position "
                        "ou celle des pièces qui l'entourent")
    cine = controles["cinematique"]
    if cine.get("erreur"):
        ajouter(f"cinématique impossible : {cine['erreur']}")
    for ch in cine.get("charnieres", []):
        if ch["amplitude_retenue_deg"] < 15.0:
            ajouter(f"la charnière {ch['liaison']} ne s'ouvre que de {ch['amplitude_retenue_deg']:.0f}° (collision au "
                    "balayage) : mets-la sur le bord où la pièce mobile peut tourner librement")
    # taille fixée (désignation lue, chiffre de la demande) qui contredit le diamètre lu : la lecture se contredit
    from application.engineering_composants import TOURNANTES, diametres_de_taille, taille_imposee
    for d in graphe["pieces"]:
        p = pieces.get(d["id"]) or next((q for q in pieces.values() if q.base_id == d["id"]), None)
        if p is None or p.categorie not in TOURNANTES:
            continue
        fixee = taille_imposee(p.categorie, graphe.get("demande") or "", d.get("nom"), d.get("reference"), d.get("fonction"))
        annonces = diametres_de_taille(fixee) if fixee else []
        if annonces and not any(abs(x - p.dims[0]) <= 0.15 * x for x in annonces):
            ajouter(f"la taille « {fixee} » de {d['id']} annonce un diamètre de "
                    f"{' ou '.join(f'{x:.0f}' for x in annonces)} mm mais dimensions_mm en donne {p.dims[0]:g} : accorde "
                    "le diamètre à la taille (ou la taille au diamètre), puis place les supports en conséquence")
    for remede in (controles.get("acces") or {}).get("remedes") or []:
        ajouter(remede)
    pilotage = controles.get("pilotage") or {}
    if not pilotage.get("ok", True):
        for remede in pilotage.get("remedes") or []:
            ajouter(remede)
    propulsion = controles.get("propulsion") or {}
    if not propulsion.get("ok", True):
        ajouter(propulsion["remede"])
    balayes = controles.get("volumes_balayes") or {}
    for c in balayes.get("paires", []):
        a, b = c["pieces"]
        gardee = next((d["taille_fixee"] for d in calcul.get("decisions") or []
                       if d.get("sujet") == base(a) and d.get("taille_fixee")), None)
        remede = (f"la taille fixée « {gardee} » est gardée : écarte leurs supports (bras plus longs ou plus "
                  "espacés)" if gardee else
                  f"écarte leurs supports (bras plus longs ou plus espacés) ou réduis le diamètre de {base(a)}")
        na, nb = paire(a, b)
        ajouter(f"les volumes balayés de {na} et {nb} (pièces tournantes) se recouvrent de "
                f"{c['recouvrement_mm']:.0f} mm, jeu de {c['jeu_mm']:.0f} mm compris (axes à {c['distance_mm']:.0f} mm) : "
                + remede)
    for c in balayes.get("obstacles", []):
        ajouter(f"le volume balayé par {base(c['piece'])} (pièce tournante, jeu de {c['jeu_mm']:.0f} mm) touche "
                f"{nom(c['gene'])} : éloigne {base(c['piece'])} de cette pièce ou réduis son diamètre")
    for d in controles["ligaments"]["defauts"]:
        if d.get("defaut") == "trou borgne débouchant":
            ajouter(f"un logement de la liaison {d['liaison']} perce {base(d['piece'])} (profondeur {d['profondeur_mm']} mm) : "
                    f"épaissis {base(d['piece'])}")
        else:
            ajouter(f"un trou de la liaison {d['liaison']} est trop près du bord de {base(d['piece'])} : il faut "
                    f"{d['ligament_exige_mm']} mm de matière autour d'un trou de rayon {d['rayon_mm']} mm ; élargis ou "
                    f"épaissis {base(d['piece'])}")
    if calcul.get("physique") is not None:
        from application.engineering_physique import ecarts_physiques
        for e in ecarts_physiques(calcul, nom)[0]:
            ajouter(e)
    return sortie[:MAX_ECARTS]


def exemplaire(pieces: dict[str, Piece], pid: str) -> str:
    """« helice n° 3 (axe en x=-50, y=50 mm) » : l'exemplaire désigné sans réutiliser l'identifiant interne (que la
    lecture ne connaît pas), avec sa place mesurée."""
    p = pieces[pid]
    b = p.base_id or p.id
    num = p.id[len(b) + 1:] if p.id.startswith(b + "_") else p.id
    x, y = (float(v) for v in np.asarray(p.centre, dtype=float)[:2])
    return f"{b} n° {num} (centre en x={x:.0f}, y={y:.0f} mm)"


COTE_DE_DIRECTION = {(0, 1): "droite", (0, -1): "gauche", (1, 1): "arriere", (1, -1): "avant", (2, 1): "dessus",
                     (2, -1): "dessous"}


def remedes_chiffres(calcul: dict[str, Any]) -> list[str]:
    """Remèdes concrets et chiffrés des écarts géométriques, calculés sur les solides construits.

    - Pièces tournantes d'une même pièce trop proches (volumes balayés ou pénétration) : les n exemplaires en
      couronne régulière autour du centre de la base, orientations radiales à 180/n + k·360/n degrés (bras en X pour
      quatre), axes à au moins ρ = (D + jeu) / (2 sin(π/n)) du centre, soit D + jeu entre deux axes voisins.
    - Deux pièces qui se pénètrent : la plus petite translation selon un axe du monde qui les sépare (recouvrement des
      boîtes englobantes + 2 mm), dite en côté de la lecture (droite, avant, dessus…).
    """
    from application.engineering_composants import TOURNANTES, jeu_rotor
    pieces, graphe, controles = calcul["pieces"], calcul["graphe"], calcul["controles"]
    sortie: list[str] = []
    rotors_serres: dict[str, list[float]] = {}
    paires = [(c["pieces"], c.get("distance_mm")) for c in (controles.get("volumes_balayes") or {}).get("paires", [])]
    paires += [(c["pieces"], None) for c in controles["interferences"]["collisions"]]
    for (a, b), dist in paires:
        pa, pb = pieces.get(a), pieces.get(b)
        if pa is None or pb is None or pa.categorie not in TOURNANTES or (pa.base_id or pa.id) != (pb.base_id or pb.id):
            continue
        if dist is None:
            dist = float(np.linalg.norm(np.asarray(pa.centre, dtype=float)[:2] - np.asarray(pb.centre, dtype=float)[:2]))
        rotors_serres.setdefault(pa.base_id or pa.id, []).append(float(dist))
    racine = graphe.get("racine")
    for b, distances in rotors_serres.items():
        exemplaires = [p for p in pieces.values() if (p.base_id or p.id) == b and not p.est_quincaillerie]
        n = len(exemplaires)
        D = max(float(p.dims[0]) for p in exemplaires)
        d_min = D + jeu_rotor(D)
        rho = d_min / (2.0 * np.sin(np.pi / n)) if n >= 2 else d_min / 2.0
        angles = ", ".join(f"{(180.0 / n + k * 360.0 / n) % 360:g}°" for k in range(n))
        sortie.append(f"place les {n} {b} en couronne régulière autour du centre de {racine} : orientations radiales "
                      f"à {angles}" + (" (bras en X)" if n == 4 else "") +
                      f", axes à au moins {np.ceil(rho):.0f} mm du centre (rayon_extremite_mm ≥ {np.ceil(rho):.0f} sur "
                      f"les pièces qui les portent) ; ou écarte les axes de deux {b} voisins d'au moins {np.ceil(d_min):.0f} mm "
                      f"(aujourd'hui {min(distances):.0f} mm) : Ø{D:g} mm + jeu {jeu_rotor(D):.0f} mm")
    for c in controles["interferences"]["collisions"]:
        a, b = c["pieces"]
        pa, pb = pieces.get(a), pieces.get(b)
        if pa is None or pb is None or (pa.categorie in TOURNANTES and (pa.base_id or pa.id) == (pb.base_id or pb.id)):
            continue
        if pb.est_quincaillerie and not pa.est_quincaillerie:
            pa, pb = pb, pa
        ba, bb = boite_englobante(pa.solide), boite_englobante(pb.solide)
        recouvre = np.minimum(ba[1], bb[1]) - np.maximum(ba[0], bb[0])
        if np.any(recouvre <= 0):
            continue
        i = int(np.argmin(recouvre))
        signe = 1 if float((ba[0][i] + ba[1][i]) - (bb[0][i] + bb[1][i])) >= 0 else -1
        bouge = pb if pa.est_quincaillerie or (pa.base_id or pa.id) == racine else pa
        if bouge is pb:
            signe = -signe
        cote = COTE_DE_DIRECTION[(i, signe)]
        sortie.append(f"déplace {bouge.base_id or bouge.id} de {np.ceil(recouvre[i] + 2.0):.0f} mm vers « {cote} » "
                      f"(decalage_mm ou une autre cote) : elle recouvre {(pb if bouge is pa else pa).base_id or (pb if bouge is pa else pa).id} "
                      f"de {recouvre[i]:.1f} mm selon {'xyz'[i]}")
    if calcul.get("physique") is not None:
        from application.engineering_physique import ecarts_physiques

        def nom(pid: str) -> str:
            p = pieces.get(pid)
            return (p.base_id or p.id) if p is not None else pid
        sortie.extend(ecarts_physiques(calcul, nom)[1])
    return list(dict.fromkeys(sortie))[:MAX_ECARTS]


def _conseil_geometrique(entre: list[str], pieces: dict[str, Piece]) -> str:
    """Ce que mesure le moteur entre deux pièces, traduit en correction de position pour le modèle."""
    membres = [[e] if e in pieces else [p.id for p in pieces.values() if p.base_id == e] for e in entre[:2]]
    if len(membres) < 2 or not membres[0] or not membres[1]:
        return ""
    itf = interface_principale(pieces[membres[0][0]], pieces[membres[1][0]])
    if itf is None:
        return " — elles ne se touchent pas : rapproche-les (cote, centre_sur)"
    rect = itf.polygone.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return ""
    c = np.array(rect.exterior.coords[:4])
    cotes = sorted([float(np.linalg.norm(c[1] - c[0])), float(np.linalg.norm(c[2] - c[1]))])
    if cotes[0] < 8.0:
        return (f" — elles ne se touchent que sur {cotes[0]:.0f} × {cotes[1]:.0f} mm (chant contre chant) : pose l'une SUR "
                "l'autre (cote dessus ou dessous, avec recouvrement) pour une vraie surface d'appui où fixer")
    if itf.ecart > 1e-3:
        return f" — elles sont écartées de {itf.ecart:.1f} mm"
    return ""


def dossier_de_sortie(titre: str) -> Path:
    stamp = time.strftime("%m%d%H%M")
    return SORTIES / f"{_slug(titre)[:40]}_{stamp}_{uuid.uuid4().hex[:6]}"


def depuis_demande(demande: str, *, dossier: Path | None = None, modele: str | None = None,
                   rendre_f3d: bool = True) -> dict[str, Any]:
    from application.engineering_requirements import lire_exigences
    journal: list[dict[str, Any]] = []
    lecture = lire_exigences(demande, modele=modele, verifier=verifier_fidele(demande), journal=journal, reparations=3)
    if not lecture.get("ok"):
        # l'échec est un résultat : son journal (réponses du modèle et écarts) reste consultable
        dossier = Path(dossier) if dossier else dossier_de_sortie("lecture_refusee_" + demande[:30])
        (dossier / "journal").mkdir(parents=True, exist_ok=True)
        (dossier / "journal" / "lecture_exigences.json").write_text(
            json.dumps({"modele": lecture.get("modele"), "raison": lecture.get("raison"), "journal": journal},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": False, "raison": lecture.get("raison"), "dossier": str(dossier), "journal_lecture": journal}
    if not lecture.get("assemblage"):
        return {"ok": False, "hors_portee": True, "raison": "la demande ne décrit pas un objet à concevoir en pièces assemblées",
                "lecture": lecture}
    exigences = lecture["exigences"]
    dossier = Path(dossier) if dossier else dossier_de_sortie(exigences.get("titre") or demande)
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "prompt").mkdir(exist_ok=True)
    if not (dossier / "prompt" / "prompt.txt").is_file():      # l'interface a pu l'écrire avec sa session
        (dossier / "prompt" / "prompt.txt").write_text(f"run_id={dossier.name}\n{demande}\n", encoding="utf-8")
    (dossier / "journal").mkdir(exist_ok=True)
    (dossier / "journal" / "lecture_exigences.json").write_text(
        json.dumps({"modele": lecture.get("modele"), "tours": lecture.get("tours"), "journal": journal},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (dossier / "exigences.json").write_text(json.dumps(exigences, ensure_ascii=False, indent=2), encoding="utf-8")
    rapport = concevoir(exigences, dossier, demande=demande, rendre_f3d=rendre_f3d)
    rapport["modele_lecture"] = lecture.get("modele")
    return {"ok": rapport["verdict"] == "conforme", "rapport": rapport, "dossier": str(dossier)}


def main() -> int:
    a = argparse.ArgumentParser(description="Concevoir un assemblage (pièces, liaisons, fixations) depuis une demande")
    a.add_argument("--demande", help="demande en français")
    a.add_argument("--exigences", help="exigences JSON déjà lues (sinon lecture par le modèle local)")
    a.add_argument("--sortie", help="dossier de sortie (défaut : application/output/3d/assemblages/…)")
    a.add_argument("--modele", help="modèle Ollama préféré")
    a.add_argument("--sans-rendu", action="store_true")
    args = a.parse_args()
    if args.exigences:
        exigences = json.loads(Path(args.exigences).read_text(encoding="utf-8"))
        dossier = Path(args.sortie) if args.sortie else dossier_de_sortie(exigences.get("titre") or "assemblage")
        rapport = concevoir(exigences, dossier, demande=args.demande or "", rendre_f3d=not args.sans_rendu)
        res = {"ok": rapport["verdict"] == "conforme", "dossier": str(dossier), "rapport": rapport}
    elif args.demande:
        res = depuis_demande(args.demande, dossier=Path(args.sortie) if args.sortie else None, modele=args.modele,
                             rendre_f3d=not args.sans_rendu)
    else:
        a.error("--demande ou --exigences requis")
        return 2
    rapport = res.get("rapport") or {}
    print(json.dumps({"ok": res.get("ok"), "raison": res.get("raison"), "dossier": res.get("dossier"),
                      "verdict": rapport.get("verdict"),
                      "controles": {k: v.get("ok") for k, v in (rapport.get("controles") or {}).items()},
                      "fichiers": rapport.get("fichiers")}, ensure_ascii=False, indent=2, default=_json))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
