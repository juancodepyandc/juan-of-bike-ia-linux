"""Liaisons : dimensionnement par règles et usinages produits sur LES DEUX pièces.

Chaque liaison part d'une interface MESURÉE entre deux solides (faces en contact ou face à face)
et décide comme un ingénieur : type de vis selon la matière qui reçoit le filet, diamètre selon
les distances au bord et l'effort, longueur prise dans la série normalisée, jeu selon le procédé.
Elle rend les enlèvements et ajouts de matière de chaque pièce, la quincaillerie normalisée posée
en place, les interférences VOULUES (ajustements serrés, déformation d'un clip) pour que le contrôle
puisse les distinguer d'une collision, les contraintes de montage et les calculs justificatifs.

Les efforts calculés sont des estimations de conception (méthodes usuelles, coefficients de
sécurité explicites) : aucune résistance n'est certifiée sans essai.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from application import engineering_standards as normes
from application.engineering_assembly import (COTES, ErreurConception, Interface, Piece, boite_englobante, cone,  # noqa: E501
                                              cylindre, extrusion_profil, interface_principale, prisme_hexagonal,
                                              profondeur, rotation_z, union, volume)

G = 9.81


@dataclass
class Resultat:
    id: str
    type: str
    entre: list[str]
    ajouts: dict[str, list[Any]] = field(default_factory=dict)
    retraits: dict[str, list[Any]] = field(default_factory=dict)
    quincaillerie: list[Piece] = field(default_factory=list)
    cinematique: dict[str, Any] | None = None
    interferences: list[dict[str, Any]] = field(default_factory=list)
    elastiques: list[dict[str, Any]] = field(default_factory=list)
    trous: list[dict[str, Any]] = field(default_factory=list)
    contraintes: list[dict[str, Any]] = field(default_factory=list)
    calculs: dict[str, Any] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    etapes: list[str] = field(default_factory=list)
    interface: dict[str, Any] = field(default_factory=dict)
    trous_existants: set[str] = field(default_factory=set)   # achats dont on ne modélise que des trous déclarés

    def ajouter(self, piece: str, solide) -> None:
        self.ajouts.setdefault(piece, []).append(solide)

    def retirer(self, piece: str, solide) -> None:
        self.retraits.setdefault(piece, []).append(solide)


# --------------------------------------------------------------------------- outils communs

def mat(p: Piece) -> dict[str, Any]:
    return normes.MATIERES[p.matiere]


def proc(p: Piece) -> dict[str, Any]:
    return normes.PROCEDES[p.procede]


def famille(p: Piece) -> str:
    return mat(p)["famille"]


def cyl_entre(p0, p1, rayon: float, nseg: int | None = None):
    p0, p1 = np.asarray(p0, dtype=float), np.asarray(p1, dtype=float)
    axe = p1 - p0
    h = float(np.linalg.norm(axe))
    return cylindre(rayon, h, axe / h, (p0 + p1) / 2.0, nseg)


def ligament_min(p: Piece, d: float) -> float:
    k = {"metal": 1.0, "composite": 1.0, "bois": 0.6, "polymere": 0.5}[famille(p)]
    return max(proc(p)["paroi_min"], k * d)


def dans_la_masse(p: Piece) -> bool:
    """Le procédé de p sait-il produire un élément saillant (nœud, bossage, taquet) d'un seul tenant ?
    Impression, moulage, usinage : oui. Bois, plaque découpée, tôle : on le taille à part et on le colle."""
    return bool(proc(p)["imprime"]) or p.procede in ("usinage", "moulage")


def piece_rapportee(id_: str, nom: str, solide, hote: Piece, approche, liaison: str, groupe: str | None = None) -> Piece:
    """Petite pièce taillée à part et collée sur son hôte (même matière), prémontée avant l'assemblage."""
    q = quincaillerie(id_, nom, solide, hote.matiere,
                      article(f"{nom} en {normes.MATIERES[hote.matiere]['nom']}, collé sur {hote.nom}", "pièce rapportée", 0.0),
                      hote.id, approche, liaison, origine="procede", groupe=groupe)
    q.procede = hote.procede
    return q


def masse_piece(p: Piece) -> float:
    return volume(p.solide) * mat(p)["densite"] * 1e-3


def effort(liaison: dict[str, Any], *pieces: Piece) -> tuple[float, str]:
    if liaison.get("effort_N"):
        return float(liaison["effort_N"]), "effort donné par la demande"
    poids = max(masse_piece(p) for p in pieces) * 1e-3 * G
    f = max(20.0, 3.0 * poids)
    return f, f"hypothèse : max(20 N, 3 × poids de la pièce la plus lourde = {poids:.1f} N)"


def direction_plan(itf: Interface, cote: str | None) -> np.ndarray | None:
    if not cote or cote not in COTES:
        return None
    s = COTES[cote]
    v = np.array([float(s @ itf.e1), float(s @ itf.e2)])
    n = float(np.linalg.norm(v))
    return v / n if n > 0.3 else None


def restreindre_bord(region, itf: Interface, cote: str | None, bande: float):
    from shapely.geometry import Polygon
    d = direction_plan(itf, cote)
    if d is None or region.is_empty:
        return region
    xs = np.array(region.exterior.coords if region.geom_type == "Polygon" else
                  [c for g in region.geoms for c in g.exterior.coords])
    proj = xs @ d
    seuil = float(proj.max()) - bande
    grand = 1e5
    t = np.array([-d[1], d[0]])
    demi = Polygon([tuple(d * seuil + t * grand), tuple(d * seuil - t * grand),
                    tuple(d * (seuil + grand) - t * grand), tuple(d * (seuil + grand) + t * grand)])
    r = region.intersection(demi)
    return r if not r.is_empty else region


def retirer_exclusions(region, itf: Interface, liaison: dict[str, Any], marge: float):
    """Enlève de la région les zones où une autre liaison a déjà posé un article ou un perçage."""
    from shapely.geometry import MultiPoint
    from shapely.ops import unary_union
    zones = []
    for solide in liaison.get("_exclusions") or []:
        m = solide.to_mesh64()
        v = np.asarray(m.vert_properties, dtype=float)[:, :3]
        if len(v) < 3:
            continue
        pts = [itf.plan(q) for q in v]
        zones.append(MultiPoint(pts).convex_hull.buffer(marge))
    if not zones:
        return region
    reste = region.difference(unary_union(zones))
    return reste


def repartir(region, n: int) -> list[tuple[float, float]]:
    """n points dans une région 2D : le long de sa ligne médiane si elle est mince, en grille sinon."""
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    if region.is_empty or n <= 0:
        return []
    if n == 1:
        q = region.representative_point() if not region.contains(region.centroid) else region.centroid
        return [(q.x, q.y)]
    rect = region.minimum_rotated_rectangle
    coins = np.array(rect.exterior.coords[:4]) if rect.geom_type == "Polygon" else None
    if coins is None:
        q = region.representative_point()
        return [(q.x, q.y)] * n
    a1, a2 = coins[1] - coins[0], coins[2] - coins[1]
    long_, court = (a1, a2) if np.linalg.norm(a1) >= np.linalg.norm(a2) else (a2, a1)
    L, l = float(np.linalg.norm(long_)), float(np.linalg.norm(court))
    centre = coins.mean(axis=0)
    u = long_ / max(L, 1e-9)
    w = court / max(l, 1e-9)
    largeur_moyenne = region.area / max(1e-9, region.length / 2.0)
    anneau = region.geom_type == "Polygon" and len(region.interiors) > 0
    if anneau or (largeur_moyenne < 0.2 * L and l > 0.5 * L):
        # anneau ou cadre : abscisse curviligne le long du contour extérieur
        # région d'un seul tenant ou morcelée par les zones déjà occupées : contours mis bout à bout
        contours = [g.exterior for g in getattr(region, "geoms", [region]) if g.geom_type == "Polygon"]
        total = sum(c.length for c in contours)
        pts = []
        for k in range(n):
            reste = (k + 0.5) / n * total
            for c in contours:
                if reste <= c.length or c is contours[-1]:
                    pts.append(c.interpolate(min(reste, c.length)))
                    break
                reste -= c.length
        sortie = []
        for q in pts:
            if not region.contains(q):
                q = nearest_points(region, q)[0]
            sortie.append((q.x, q.y))
        return sortie
    if L / max(l, 1e-9) >= 2.0 or n <= 3:
        pts = [centre + u * (-L / 2 + L * (k + 0.5) / n) for k in range(n)]
    else:
        nx = math.ceil(math.sqrt(n * L / max(l, 1e-9)))
        ny = math.ceil(n / nx)
        pts = []
        for i in range(nx):
            for j in range(ny):
                if len(pts) < n:
                    pts.append(centre + u * (-L / 2 + L * (i + 0.5) / nx) + w * (-l / 2 + l * (j + 0.5) / ny))
    sortie = []
    for q in pts:
        point = Point(float(q[0]), float(q[1]))
        if not region.contains(point):
            point = nearest_points(region, point)[0]
        sortie.append((point.x, point.y))
    return sortie


def longueur_utile(region) -> float:
    rect = region.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return 0.0
    c = np.array(rect.exterior.coords[:4])
    return float(max(np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])))


def article(nom: str, norme: str, d: float, longueur: float | None = None, **autres) -> dict[str, Any]:
    a = {"norme": norme, "d": d, "longueur": longueur, "designation": nom}
    a.update(autres)
    return a


def quincaillerie(id_: str, nom: str, solide, matiere: str, art: dict[str, Any], hote: str, approche, liaison: str,
                  origine: str = "standard", groupe: str | None = None, rang: int = 0) -> Piece:
    """Article posé en place. `groupe` réunit les articles d'un même point de fixation, `rang` dit
    dans quel ordre ils se posent (rondelle sous tête, vis, rondelle, écrou)."""
    art = {**art, "groupe": groupe or id_, "rang": rang}
    p = Piece(id=id_, nom=nom, forme="bloc", dims=[1, 1, 1], matiere=matiere, procede="achat", origine=origine)
    p.solide = solide
    p.article = art
    p.hote = hote
    p.approche = np.asarray(approche, dtype=float)
    p.liaison = liaison
    return p


def _tete_iso4762(d: float, appui, axe):
    dk, k, s, t, _ = normes.ISO4762[d]
    axe = np.asarray(axe, dtype=float)
    tete = cyl_entre(appui, np.asarray(appui) - axe * k, dk / 2.0)
    empreinte = prisme_hexagonal(s, 2 * t, axe, np.asarray(appui) - axe * k)
    return tete - empreinte


def _tete_fraisee(dk: float, d: float, k: float, sommet, axe):
    axe = np.asarray(axe, dtype=float)
    return cone(dk / 2.0, d / 2.0, k, axe, sommet)


# --------------------------------------------------------------------------- vis

def _ombres_cote_tete(a: Piece, b: Piece, n: np.ndarray, pieces: dict[str, Piece]) -> list:
    """Pièces en appui sur la face de A opposée à B (celle où les têtes s'engagent), A étant fabriquée."""
    if a.origine == "achete":
        return []
    ombres = []
    for q in pieces.values():
        if q.id in (a.id, b.id) or q.est_quincaillerie:
            continue
        itf_q = interface_principale(a, q)
        if itf_q is not None and itf_q.ecart <= 1e-3 and float(itf_q.normale @ (-np.asarray(n, dtype=float))) > 0.9:
            ombres.append(q.solide)
    return ombres


def liaison_vis(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """A (côté tête) vissé dans B (qui reçoit le filet). La normale de l'interface va de A vers B."""
    r = Resultat(liaison["id"], "vis", [a.id, b.id])
    n = itf.normale
    F, source_F = effort(liaison, a, b)
    existants = b.trous_existants if b.origine == "achete" else None     # côté B : filets du composant
    fam_b = famille(b)
    if existants or (a.origine == "achete" and a.trous_existants):
        fabriquee = a if existants else b
        liaison = {**liaison, "_appuis_voisins": _appuis_voisins(fabriquee, {a.id, b.id}, pieces)}
    if existants:
        mode = "filetage_existant"
    elif fam_b == "bois":
        mode = "bois"
    elif fam_b == "polymere":
        mode = "insert" if liaison.get("demontable") and proc(b)["imprime"] else "autotaraudeuse"
    elif fam_b == "metal":
        mode = "taraudage"
    else:
        raise ErreurConception(f"{liaison['id']} : on ne taraude pas {mat(b)['nom']} ; utiliser un boulon et un écrou")
    # Diamètre proportionné aux pièces (règle d'atelier : d ≈ 0,3 × l'épaisseur en bois, 0,4 × ailleurs),
    # puis les plus proches au-dessus, enfin au-dessous si la place manque.
    centre = itf.monde(*_centre(itf))
    t_ref = min(profondeur(a.solide, centre, -n), profondeur(b.solide, centre + n * itf.ecart, n) + itf.ecart)
    if mode == "bois":
        serie = sorted(normes.DIN7997)
        cible = t_ref * 0.3
    elif mode == "filetage_existant":
        d_impose = _diametre_vis(existants.get("vis"))
        serie = [d_impose] if d_impose else [3.0]
        cible = serie[0]
    elif a.origine == "achete" and a.trous_existants and _diametre_vis(a.trous_existants.get("vis")):
        # trous de passage déclarés par le composant (carte, platine) : leur taille de vis s'impose
        serie = [_diametre_vis(a.trous_existants.get("vis"))]
        cible = serie[0]
    elif liaison.get("_diametres"):
        # diamètres imposés par la pièce qui loge la tête (puits d'une coque taillé pour une tête donnée)
        serie = sorted(float(d) for d in liaison["_diametres"])
        cible = serie[-1]
    else:
        serie = [d for d in normes.DIAMETRES if d >= 2.0]
        cible = min(12.0, max(2.5, 0.4 * t_ref))
    candidats = [d for d in serie if d >= cible - 1e-9] + sorted([d for d in serie if d < cible - 1e-9], reverse=True)
    raisons = []
    # La tête s'engage et se serre par la face de A opposée à B : une pièce posée en appui sur cette face (le moteur
    # sur son support) recouvre les têtes placées sous son empreinte — ni la vis ni l'outil n'y passent une fois elle
    # en place, et un sous-ensemble prémonté ne change rien quand elle est fixée à A. Les têtes vont hors de son
    # empreinte quand la face le permet ; sinon la pose d'origine reste (et le contrôle de montage le dit).
    # Run réel du 06/12 (drone) : vis support–bras au centre du support, sous le moteur.
    ombres = _ombres_cote_tete(a, b, n, pieces) if not existants else []
    essais_liaison = ([{**liaison, "_exclusions": list(liaison.get("_exclusions") or []) + ombres}] if ombres else []) + \
        ([] if ombres and liaison.get("_tetes_degagees") else [liaison])
    choix = {}
    for l_essai in essais_liaison:
        raisons = []
        for d in candidats:
            choix = _essayer_vis(l_essai, a, b, itf, d, mode, F, existants)
            if choix.get("ok"):
                break
            raisons.append((d, f"M{d:g} : {choix['raison']}" if mode != "bois" else f"Ø{d:g} : {choix['raison']}"))
        if choix.get("ok"):
            if l_essai is not liaison:
                r.decisions.append({"sujet": liaison["id"], "decision": "têtes hors de l'empreinte des pièces posées "
                                    f"sur {a.nom}", "raison": "la vis et l'outil doivent atteindre la tête une fois "
                                    "ces pièces en place"})
            break
    bossages = []
    if not choix.get("ok") and not existants and a.origine == "fabrique" and b.origine == "fabrique" \
            and getattr(itf.polygone, "geom_type", "") == "Polygon" and len(itf.polygone.interiors) > 0:
        # Interface en cadre (rebord d'un bac sous son couvercle) trop mince pour une vis : bossages fondus dans les
        # angles intérieurs de B, de la face d'appui jusqu'au fond, comme sur tout boîtier imprimé ou moulé. Chaque
        # bossage est tangent aux deux parois de son angle ; un bossage qui toucherait une autre pièce est refusé.
        # Run réel du 06/12 (boîtier ABS imprimé) : parois de 3 mm, « aucune vis ne convient ».
        rect = itf.polygone.minimum_rotated_rectangle
        coins = [np.asarray(c, dtype=float) for c in list(rect.exterior.coords)[:4]]
        milieu = np.mean(coins, axis=0)
        bas, haut = _etendue_selon(b.solide, n)
        plan_b = float(itf.origine @ n) + itf.ecart
        autres = [q for q in pieces.values() if q.id not in (a.id, b.id) and not q.est_quincaillerie
                  and q.solide is not None]
        solide_b = b.solide
        for d in sorted(candidats):
            Rb = d + 2.5                       # paroi d'au moins 1,6 mm autour d'un insert ou d'un filet formé
            essai = []
            for k_c, c in enumerate(coins):
                e1 = coins[(k_c + 1) % 4] - c
                e2 = coins[(k_c - 1) % 4] - c
                u_c = c + Rb * e1 / np.linalg.norm(e1) + Rb * e2 / np.linalg.norm(e2)
                if np.linalg.norm(u_c - milieu) >= np.linalg.norm(c - milieu):
                    break
                P0 = itf.monde(float(u_c[0]), float(u_c[1]), itf.ecart)
                essai.append(cyl_entre(P0, P0 + n * max(1.0, haut - plan_b - 1e-3), Rb))
            if len(essai) != 4 or any(volume(bo ^ q.solide) > 0.01 for bo in essai for q in autres):
                continue
            b.solide = union([solide_b] + essai)
            try:
                itf_b = interface_principale(a, b)
                if itf_b is None:
                    continue
                l_b = {**liaison, "nombre": int(liaison.get("nombre") or 4)}
                choix = _essayer_vis(l_b, a, b, itf_b, d, mode, F, existants)
            finally:
                b.solide = solide_b
            if choix.get("ok"):
                itf, bossages = itf_b, essai
                for bo in essai:
                    r.ajouter(b.id, bo)
                r.decisions.append({"sujet": liaison["id"], "decision": f"4 bossages d'angle Ø{2 * Rb:g} mm dans {b.nom}",
                                    "raison": f"le rebord de {b.nom} est trop mince pour une vis M{d:g} : la vis prend "
                                              "dans un bossage fondu aux deux parois de chaque angle"})
                break
            raisons.append((d, f"M{d:g} avec bossages d'angle : {choix['raison']}"))
    if not choix.get("ok"):
        # les plus petits diamètres essayés : c'est leur refus qui dit ce qui manque (les grands échouent a fortiori)
        plus_petits = [x for _, x in sorted(raisons)[:3]]
        raise ErreurConception(f"{liaison['id']} : aucune vis ne convient ({' ; '.join(plus_petits)})")
    r.decisions.append({"sujet": liaison["id"], "decision": choix["resume"], "raison": choix["justification"]})
    r.calculs.update({"effort_N": round(F, 1), "source_effort": source_F, **choix["calculs"]})
    if mode == "filetage_existant":
        r.trous_existants.add(b.id)
    if a.origine == "achete":
        r.trous_existants.add(a.id)
    if choix.get("renfort") is not None:
        (cu, cv), rayon = choix["renfort"]
        C0 = itf.monde(cu, cv)
        r.ajouter(a.id, cyl_entre(C0 + n * 0.0, C0 - n * choix["ep_renfort"], rayon))
        r.calculs["renfort_diametre_mm"] = round(2 * rayon, 2)
        r.decisions.append({"sujet": liaison["id"], "decision": f"platine de renfort Ø{2 * rayon:.0f} mm ajoutée à {a.nom}",
                            "raison": f"le motif de fixation imposé par {b.nom} sort de {a.nom} : il faut de la matière autour de chaque trou"})
    if isinstance(choix.get("degagement"), (int, float)) and choix["degagement"] > 0:
        C1 = itf.monde(*itf.plan(np.asarray(b.centre, dtype=float)))
        r.retirer(a.id, cyl_entre(C1 + n * 1.0, C1 - n * (profondeur(a.solide, C1, -n) + 1.0), choix["degagement"] / 2.0))
    if a.origine == "achete" and not a.trous_existants:
        r.decisions.append({"sujet": liaison["id"], "decision": f"trous de fixation aux coins de {a.nom}",
                            "raison": "composant sans motif de fixation déclaré : positions à vérifier sur la pièce réelle"})
    # géométrie
    for k, (u, v) in enumerate(choix["points"]):
        P = itf.monde(u, v)
        ep_a = profondeur(a.solide, P, -n)
        dos = P - n * ep_a                       # face d'appui de la tête sur A
        g = choix
        # A : passage, lamage ou fraisure
        r.retirer(a.id, cyl_entre(dos - n * 1.0, P + n * 0.5, g["r_passage"]))
        # perçage simple : de l'interface jusqu'au lamage (le lamage est du côté de la tête, au dos de A)
        r.trous.append({"piece": a.id, "centre": P.tolist(), "axe": (-n).tolist(), "rayon": g["r_passage"],
                        "de": 0.0, "a": ep_a - g["noyage"] - (g["k"] if g["tete"] in ("ISO 10642", "DIN 7997") else 0.0),
                        "liaison": liaison["id"], "debouchant": True})
        if g["tete"] in ("ISO 4762",) and g["noyage"] > 0:
            r.retirer(a.id, cyl_entre(dos - n * 1.0, dos + n * g["noyage"], g["r_lamage"]))
        if g["tete"] in ("ISO 10642", "DIN 7997"):
            # fraisure à 90° plus large de 0,1 mm au rayon que la tête posée 0,2 mm sous la surface
            rk = g["dk"] / 2.0 + 0.3
            r.retirer(a.id, cone(rk, g["r_passage"], rk - g["r_passage"], n, dos))
            r.retirer(a.id, cyl_entre(dos - n * 1.0, dos + n * 0.01, rk))
        # B : bossage si écart, puis avant-trou / taraudage / logement d'insert
        face_b = P + n * itf.ecart
        if itf.ecart > 1e-3:
            r.ajouter(b.id, cyl_entre(P, face_b + n * 0.3, g["r_bossage"]))
        prof_trou = g["prof_trou"]
        r.retirer(b.id, cyl_entre(P - n * 0.5, P + n * prof_trou, g["r_trou_b"]))
        r.trous.append({"piece": b.id, "centre": P.tolist(), "axe": n.tolist(), "rayon": g["r_trou_b"],
                        "de": itf.ecart, "a": prof_trou, "liaison": liaison["id"], "bossage": itf.ecart > 1e-3})
        # quincaillerie
        appui = dos + n * g["noyage"]            # face d'appui sous tête (après noyage)
        if g["tete"] == "ISO 4762":
            tete = _tete_iso4762(d, appui, n)
            fut = cyl_entre(appui - n * 0.01, appui + n * g["L"], g["r_fut"])
        elif g["tete"] == "ISO 7380":
            dk, kk, _s = normes.ISO7380[d]
            tete = cone(dk / 2.0, dk * 0.3, kk, -n, appui)
            fut = cyl_entre(appui - n * 0.01, appui + n * g["L"], g["r_fut"])
        else:
            sommet = dos + n * 0.2               # tête fraisée affleurante (0,2 mm sous la surface)
            tete = _tete_fraisee(g["dk"], g["r_fut"] * 2.0, g["k"], sommet, n)
            fut = cyl_entre(sommet + n * (g["k"] - 0.01), sommet + n * g["L"], g["r_fut"])
        vis = union([tete, fut])
        art = article(g["designation"], g["norme"], d, g["L"], classe=g.get("classe"))
        r.quincaillerie.append(quincaillerie(f"{liaison['id']}_vis_{k + 1}", g["nom_vis"], vis,
                                             g["matiere_vis"], art, a.id, -n, liaison["id"],
                                             groupe=f"{liaison['id']}#{k + 1}", rang=1))
        if mode == "insert":
            Li, OD, logement = g["insert"]
            debut = P + n * 0.0
            insert = cyl_entre(debut, debut + n * Li, logement / 2.0 - 0.02) - cyl_entre(
                debut - n * 1, debut + n * (Li + 1), g["r_fut"] + 0.03)
            art_i = article(f"insert fileté M{normes.format_mm(d)} × {normes.format_mm(Li)} (à chaud)", "insert à chaud", d, Li, od=OD)
            r.quincaillerie.append(quincaillerie(f"{liaison['id']}_insert_{k + 1}", f"insert M{d:g}", insert, "laiton",
                                                 art_i, b.id, -n, liaison["id"], groupe=f"{liaison['id']}#{k + 1}", rang=0))
    r.etapes.append(choix["etape"])
    r.interface = _resume_interface(itf)
    return r


def _diametre_vis(texte: Any) -> float | None:
    import re
    if isinstance(texte, (int, float)) and float(texte) in normes.FILETAGE:
        return float(texte)
    m = re.search(r"m\s*(\d+(?:[.,]\d)?)", str(texte or "").lower())
    if m:
        d = float(m.group(1).replace(",", "."))
        return d if d in normes.FILETAGE else None
    return None


def _essayer_vis(liaison, a: Piece, b: Piece, itf: Interface, d: float, mode: str, F: float,
                 existants: dict[str, Any] | None) -> dict[str, Any]:
    """Essaie un diamètre : rend le dimensionnement complet, ou la raison du refus."""
    n = itf.normale
    pa, pb = proc(a), proc(b)
    comp_a = pa["compensation_trou"]
    # 1. trous : passage dans A, trou récepteur dans B
    if mode == "bois":
        r_passage = (d + 0.5) / 2.0 + comp_a / 2.0
        dur = mat(b)["densite"] > 0.55 or b.matiere in ("mdf", "contreplaque")
        avant_trou = round(d * (0.7 if dur else 0.6) * 2) / 2
        r_trou_b = avant_trou / 2.0
    else:
        r_passage = normes.trou_passage(d, "moyen") / 2.0 + comp_a / 2.0
        if mode in ("taraudage", "filetage_existant"):
            r_trou_b = normes.FILETAGE[d][1] / 2.0
        elif mode == "autotaraudeuse":
            r_trou_b = 0.85 * d / 2.0 + pb["compensation_trou"] / 4.0
        else:
            if d not in normes.INSERTS_CHAUD:
                return {"ok": False, "raison": "pas d'insert à chaud de ce diamètre"}
            r_trou_b = normes.INSERTS_CHAUD[d][2] / 2.0
    insert_choisi = None
    # 2. tête, choisie sur l'épaisseur de A au centre de l'interface
    centre = itf.monde(*_centre(itf))
    ep_centre = profondeur(a.solide, centre, -n)
    paroi_sous_tete = max(pa["paroi_min"], 0.5 * d)
    k = 0.0
    if mode == "bois":
        dk = normes.DIN7997[d]
        k = (dk - d) / 2.0
        tete, norme, noyage, r_tete = "DIN 7997", "DIN 7997", 0.0, dk / 2.0 + 0.3
    else:
        k4762 = normes.ISO4762[d][1]
        if ep_centre >= k4762 + 0.4 + paroi_sous_tete:
            tete, norme, noyage = "ISO 4762", "ISO 4762", k4762 + 0.4
            dk = normes.ISO4762[d][0]
            r_tete = (normes.ISO4762[d][4] + 0.2 + comp_a) / 2.0
        elif d in normes.ISO10642 and ep_centre >= normes.ISO10642[d][1] + paroi_sous_tete:
            tete, norme, noyage = "ISO 10642", "ISO 10642", 0.0
            dk, k = normes.ISO10642[d][0], normes.ISO10642[d][1]
            r_tete = dk / 2.0 + 0.3
        elif d in normes.ISO7380:
            tete, norme, noyage = "ISO 7380", "ISO 7380", 0.0
            dk = normes.ISO7380[d][0]
            r_tete = dk / 2.0
        else:
            tete, norme, noyage = "ISO 4762", "ISO 4762", 0.0
            dk = normes.ISO4762[d][0]
            r_tete = dk / 2.0
    # 3. distances au bord : trou, tête noyée, bossage
    marge = max(r_passage + ligament_min(a, d), r_trou_b + ligament_min(b, d),
                (r_tete + 0.5 * pa["paroi_min"]) if noyage > 0 or k > 0 else 0.0)
    r_bossage = 0.0
    if itf.ecart > 1e-3:
        if b.origine != "fabrique":
            return {"ok": False, "raison": f"{b.nom} est acheté : on ne peut pas y ajouter de bossage"}
        r_bossage = r_trou_b + max(pb["paroi_min"] * 1.3, 0.6 * d)
        marge = max(marge, r_bossage + 0.5)
    motif_a = a.trous_existants if a.origine == "achete" else None
    renfort = None
    if existants or motif_a:
        porteur = b if existants else a
        points = _points_motif(existants or motif_a, itf, porteur, liaison.get("_appuis_voisins"))
        if not points:
            return {"ok": False, "raison": "motif de trous existants illisible"}
        nombre = len(points)
        region = None
        if existants:
            # le motif est imposé par le composant : la pièce fabriquée doit l'entourer de matière
            from shapely.geometry import Point
            besoin = r_passage + ligament_min(a, d)
            face_a = itf.face_a if itf.face_a is not None else itf.polygone
            if any(not face_a.buffer(-besoin + 0.05).contains(Point(q)) for q in points):
                if a.origine != "fabrique":
                    return {"ok": False, "raison": f"le motif de {b.nom} déborde de {a.nom}, qui n'est pas modifiable"}
                centre_m = np.mean(np.array(points), axis=0)
                rayon = max(math.dist(q, centre_m) for q in points) + besoin + 1.0
                renfort = (tuple(centre_m), rayon)
    elif a.origine == "achete":
        # composant sans motif déclaré (carte, module) : une vis à chaque coin, à vérifier sur la pièce réelle
        region = itf.polygone.buffer(-(marge - 0.05))
        if region.is_empty:
            return {"ok": False, "raison": f"{a.nom} trop petit pour des trous de fixation M{d:g}"}
        rect = region.minimum_rotated_rectangle
        coins = list(rect.exterior.coords)[:4] if rect.geom_type == "Polygon" else []
        points = [(float(x), float(y)) for x, y in coins] if len(coins) == 4 and region.area > 1.0 else repartir(region, 2)
        nombre = len(points)
    else:
        region = itf.polygone.buffer(-(marge - 0.05))
        if region.is_empty:
            return {"ok": False, "raison": f"interface trop étroite ({marge:.1f} mm du bord exigés)"}
        region = restreindre_bord(region, itf, liaison.get("bord"), max(3 * marge, 15.0))
        region = retirer_exclusions(region, itf, liaison, marge)
        if region.is_empty:
            return {"ok": False, "raison": "interface déjà occupée par d'autres fixations"}
        L_utile = longueur_utile(region) + 2 * marge
        espacement = min(160.0, max(40.0, 25.0 * d))
        nombre = int(liaison.get("nombre") or max(2 if L_utile >= 4 * marge else 1, math.ceil(L_utile / espacement)))
        points = repartir(region, nombre)
    # 4. profondeurs réelles aux points retenus (sous un renfort : épaisseur de A au centre du motif)
    if renfort is not None:
        ep_a = profondeur(a.solide, itf.monde(*renfort[0]), -n)
    else:
        ep_a = min(profondeur(a.solide, itf.monde(u, v), -n) for u, v in points)
    ep_b = min(profondeur(b.solide, itf.monde(u, v, itf.ecart), n) for u, v in points)
    exige_a = noyage + paroi_sous_tete * (1.0 if noyage else 0.0) + 0.2
    if ep_a < exige_a:
        return {"ok": False, "raison": f"{a.nom} trop mince sous la tête ({ep_a:.1f} mm, au moins {exige_a:.1f} mm pour "
                                       f"loger la tête M{d:g}) : épaissis {a.nom} ou pose la tête sur une face plus épaisse"}
    disponible_b = ep_b + itf.ecart
    if mode == "bois":
        e_min, e_cible = 3.0 * d, 5.0 * d
        e_max = disponible_b - max(2.0, pb["paroi_min"] * 0.5)
    elif mode == "insert":
        Li = None
        prise_i = ep_a - 0.2 if tete in ("ISO 10642", "DIN 7997") else ep_a - noyage
        for L_ins, OD_ins, log_ins in normes.INSERTS_VARIANTES[d]:
            if disponible_b < L_ins + pb["paroi_min"]:
                continue
            em, ec, ex = 0.8 * L_ins, L_ins, min(L_ins + 0.8, disponible_b - pb["paroi_min"])
            plage_i = normes.PLAGE_LONGUEURS[norme].get(d)
            if normes.longueur_normalisee(normes.SERIE_LONGUEURS, prise_i + em, prise_i + ex, plage_i):
                Li, insert_choisi = L_ins, (L_ins, OD_ins, log_ins)
                e_min, e_cible, e_max = em, ec, ex
                break
        if Li is None:
            return {"ok": False, "raison": f"{b.nom} : aucun insert M{d:g} du catalogue ni vis normalisée ne tient dans "
                                           f"{disponible_b:.1f} mm"}
    elif mode == "autotaraudeuse":
        e_min, e_cible = 2.0 * d, 2.5 * d
        e_max = disponible_b - pb["paroi_min"]
    elif mode == "taraudage":
        coef = 1.5 if b.matiere.startswith("aluminium") else 1.0
        e_min, e_cible = coef * d, coef * d + 2 * normes.FILETAGE[d][0]
        e_max = disponible_b - pb["paroi_min"]
    else:
        declare = existants.get("profondeur_mm")
        e_max = float(declare) if isinstance(declare, (int, float)) and declare > 0 else 1.5 * d
        e_min, e_cible = min(1.0 * d, e_max), min(1.5 * d, e_max)
    if e_max < e_min:
        return {"ok": False, "raison": f"{b.nom} n'offre que {disponible_b:.1f} mm pour le filet (≥ {e_min:.1f} mm requis)"}
    # 5. longueur normalisée (une vis fraisée se mesure tête comprise)
    prise = ep_a - 0.2 if tete in ("ISO 10642", "DIN 7997") else ep_a - noyage
    if mode == "bois":
        serie, plage = normes.SERIE_VIS_BOIS, None
    else:
        serie, plage = normes.SERIE_LONGUEURS, normes.PLAGE_LONGUEURS[norme].get(d)
    L = normes.longueur_normalisee(serie, prise + e_cible, prise + e_max, plage) or \
        normes.longueur_normalisee(serie, prise + e_min, prise + e_max, plage)
    if L is None and tete == "ISO 4762" and noyage > 0 and mode != "bois":
        # aucune longueur normalisée pour cette prise : on approfondit le lamage (la tête descend dans A) jusqu'à
        # la première longueur de la série qui tient, en gardant la paroi minimale sous la tête
        noyage_max = ep_a - paroi_sous_tete - 0.2
        essai = noyage
        while L is None and essai + 0.1 <= noyage_max:
            essai += 0.1
            p_ = ep_a - essai
            L = normes.longueur_normalisee(serie, p_ + e_cible, p_ + e_max, plage) or \
                normes.longueur_normalisee(serie, p_ + e_min, p_ + e_max, plage)
        if L is not None:
            noyage, prise = round(essai, 2), ep_a - essai
    if L is None:
        return {"ok": False, "raison": f"aucune longueur de la série entre {prise + e_min:.1f} et {prise + e_max:.1f} mm"}
    engagement = L - prise
    # 6. capacité par vis (estimations de conception, coefficients explicites)
    if mode == "bois":
        cap, methode = normes.arrachement_bois(d, engagement, mat(b)["densite"]) / 2.0, "EN 1995 éq. 8.40a (Rk / 2)"
    elif mode == "insert":
        Li, OD = insert_choisi[0], insert_choisi[1]
        tau = normes.resistance_effective(b.matiere, b.procede, "cisaillement")
        cap, methode = normes.arrachement_plastique(OD, Li, tau) / 2.5, "cisaillement du plastique autour de l'insert (/ 2,5)"
    elif mode == "autotaraudeuse":
        tau = normes.resistance_effective(b.matiere, b.procede, "cisaillement")
        cap, methode = normes.arrachement_plastique(d, engagement, tau) / 2.5, "cisaillement du filet formé (/ 2,5)"
    else:
        tau = normes.resistance_effective(b.matiere, b.procede, "cisaillement") if b.origine != "achete" else 100.0
        cap = min(normes.capacite_traction_vis(d, "8.8"), normes.arrachement_plastique(d, engagement, tau)) / 2.0
        methode = "min(charge d'épreuve 8.8, arrachement du filet) / 2"
    if not existants:
        while nombre * cap < F and nombre < 16:
            nombre += 1
            points = repartir(region, nombre)
        if nombre * cap < F:
            return {"ok": False, "raison": f"capacité {cap:.0f} N par vis insuffisante pour {F:.0f} N"}
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                if math.dist(points[i], points[j]) < 2 * marge:
                    return {"ok": False, "raison": "vis trop rapprochées pour cette interface"}
    classe = "8.8" if mode != "bois" else "acier zingué"
    if mode == "bois":
        designation = f"vis à bois tête fraisée Ø{normes.format_mm(d)}×{L} (DIN 7997)"
        nom_vis = f"vis à bois {normes.format_mm(d)}×{L}"
        r_fut = min(normes.NOYAU_VIS_BOIS * d, r_trou_b * 2.0 - 0.04) / 2.0
    else:
        designation = normes.designation_vis(norme, d, L, classe)
        nom_vis = f"vis M{normes.format_mm(d)}×{L}"
        r_fut = min(normes.diametre_noyau(d), r_trou_b * 2.0 - 0.04) / 2.0
    marge_fond = 2.0 if mode == "bois" else 1.0
    if mode == "filetage_existant":
        prof_trou = e_max
    else:
        prof_trou = min(e_max, engagement + marge_fond)
    justification = {
        "bois": f"{b.nom} est en {mat(b)['nom']} : vis à bois avec avant-trou Ø{2 * r_trou_b:.1f} mm, tête fraisée affleurante",
        "insert": f"{b.nom} est imprimé et la liaison est démontable : insert laiton posé à chaud, la vis ne s'use pas dans le plastique",
        "autotaraudeuse": f"{b.nom} est en {mat(b)['nom']} : vis qui forme son filet dans un avant-trou Ø{2 * r_trou_b:.2f} mm",
        "taraudage": f"{b.nom} est en {mat(b)['nom']} : trou taraudé M{d:g} (perçage Ø{2 * r_trou_b:.2f} mm)",
        "filetage_existant": f"{b.nom} est un composant acheté avec ses trous taraudés : filet engagé de {engagement:.1f} mm au plus {e_max:.1f} mm",
    }[mode]
    resume = f"{nombre} × {designation}" + (f" + insert M{d:g}" if mode == "insert" else "")
    etape = (f"Fixer {a.nom} sur {b.nom} : {nombre} × {designation}"
             + (f", inserts M{d:g} posés à chaud dans {b.nom} au préalable" if mode == "insert" else "")
             + (f", avant-trous Ø{2 * r_trou_b:.1f} mm" if mode in ("bois", "autotaraudeuse") else "")
             + (f", taraudage M{d:g}" if mode == "taraudage" else "") + ".")
    if renfort is not None:
        resume += f" ; platine de renfort Ø{2 * renfort[1]:.0f} mm sur {a.nom}"
    return {"ok": True, "points": points, "renfort": renfort, "ep_renfort": ep_a if renfort is not None else None,
            "insert": insert_choisi if mode == "insert" else None,
            "degagement": (existants or {}).get("degagement_central_mm"), "r_passage": r_passage, "r_trou_b": r_trou_b, "r_lamage": r_tete,
            "r_bossage": r_bossage, "noyage": noyage, "tete": tete, "norme": norme, "dk": dk, "k": k, "L": L,
            "r_fut": r_fut, "prof_trou": prof_trou, "designation": designation, "nom_vis": nom_vis, "classe": classe,
            "matiere_vis": "acier_zingue", "resume": resume, "justification": justification, "etape": etape,
            "calculs": {"mode": mode, "diametre_mm": d, "longueur_mm": L, "nombre": nombre, "engagement_mm": round(engagement, 2),
                        "capacite_par_vis_N": round(cap, 1), "capacite_totale_N": round(cap * nombre, 1),
                        "methode_capacite": methode, "trou_passage_mm": round(2 * r_passage, 2),
                        "trou_recepteur_mm": round(2 * r_trou_b, 2), "tete": tete,
                        "marge_bord_mm": round(marge, 2), "bossage": itf.ecart > 1e-3}}


def _appuis_voisins(fabriquee: Piece, exclus: set[str], pieces: dict[str, Piece]) -> list[np.ndarray]:
    """Empreintes (points du monde) des autres pièces en contact avec une pièce fabriquée : là où elle reçoit
    déjà, ou recevra, d'autres fixations."""
    sortie = []
    if fabriquee.solide is None:
        return sortie
    bf = boite_englobante(fabriquee.solide)
    for p in pieces.values():
        if p.id in exclus or p.est_quincaillerie or p.solide is None:
            continue
        bp = boite_englobante(p.solide)
        if np.any(bp[0] > bf[1] + 0.5) or np.any(bf[0] > bp[1] + 0.5):
            continue
        itf = interface_principale(fabriquee, p)
        if itf is None or itf.ecart > 1e-3:
            continue
        for poly in getattr(itf.polygone, "geoms", [itf.polygone]):
            sortie.append(np.array([itf.monde(u, v) for u, v in poly.exterior.coords]))
    return sortie


def _points_motif(existants: dict[str, Any], itf: Interface, b: Piece,
                  voisins: list[np.ndarray] | None = None) -> list[tuple[float, float]]:
    """Trous existants d'un composant acheté (entraxe carré/rectangulaire ou cercle) dans le plan. Le motif du
    fabricant tourne librement autour de l'axe du composant : parmi les orientations qui tiennent dans la face,
    celle qui éloigne le plus ses trous des autres appuis de la pièce qui le porte (un bras sous un support moteur
    reçoit ses propres vis), puis celle qui laisse le plus de matière."""
    centre = np.asarray(b.centre, dtype=float)
    u0, v0 = itf.plan(centre)
    entraxe = existants.get("entraxe_mm")
    pts = []
    if isinstance(entraxe, (int, float)):
        entraxe = [float(entraxe), float(entraxe)]
    if isinstance(entraxe, list) and len(entraxe) == 2 and all(isinstance(x, (int, float)) and x > 0 for x in entraxe):
        a_, b_ = float(entraxe[0]) / 2.0, float(entraxe[1]) / 2.0
        pts = [(-a_, -b_), (a_, -b_), (a_, b_), (-a_, b_)]
    diam = existants.get("diametre_cercle_mm")
    if not pts and isinstance(diam, (int, float)) and diam > 0:
        nb = int(existants.get("nombre") or 4)
        pts = [(diam / 2 * math.cos(2 * math.pi * k / nb), diam / 2 * math.sin(2 * math.pi * k / nb)) for k in range(nb)]
    if not pts:
        return []
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    zones = []
    for pts_v in voisins or []:
        poly = Polygon([itf.plan(q) for q in pts_v])
        if poly.is_valid and poly.area > 1e-6:
            zones.append(poly)
    appuis = unary_union(zones) if zones else None
    meilleur, score = None, None
    for angle in (0.0, 45.0, 90.0, 22.5, 67.5):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        cand = [(u0 + x * c - y * s, v0 + x * s + y * c) for x, y in pts]
        sc = min(itf.polygone.boundary.distance(Point(q)) if itf.polygone.contains(Point(q)) else -1.0 for q in cand)
        eloigne = min(50.0, min(appuis.distance(Point(q)) for q in cand)) if appuis is not None else 0.0
        cle = (sc > 0.5, round(eloigne, 2), sc)
        if score is None or cle > score:
            meilleur, score = cand, cle
    return meilleur


# --------------------------------------------------------------------------- boulon + écrou

def liaison_boulon(liaison: dict[str, Any], pile: list[Piece], pieces: dict[str, Piece]) -> Resultat:
    """Boulon traversant une pile de pièces (côté tête = première), écrou sur la dernière."""
    r = Resultat(liaison["id"], "boulon_ecrou", [p.id for p in pile])
    itfs = []
    for x, y in zip(pile, pile[1:]):
        itf = interface_principale(x, y)
        if itf is None or itf.ecart > 1e-3:
            raise ErreurConception(f"{liaison['id']} : {x.nom} et {y.nom} ne sont pas en contact")
        itfs.append(itf)
    n = itfs[0].normale
    if any(abs(float(i.normale @ n)) < 0.999 for i in itfs):
        raise ErreurConception(f"{liaison['id']} : les contacts de la pile ne sont pas parallèles")
    ref = itfs[0]
    # région commune dans le repère de la première interface
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    commun = ref.polygone
    for itf in itfs[1:]:
        polys = []
        for poly in getattr(itf.polygone, "geoms", [itf.polygone]):
            pts = [ref.plan(itf.monde(u, v)) for u, v in poly.exterior.coords]
            polys.append(Polygon(pts))
        commun = commun.intersection(unary_union(polys))
    if commun.is_empty:
        raise ErreurConception(f"{liaison['id']} : aucune zone commune à toute la pile")
    F, source_F = effort(liaison, *pile)
    tete_p, dernier = pile[0], pile[-1]
    achats = [p for p in pile if p.origine == "achete"]
    motif_achat = next((p for p in achats if p.trous_existants), None)
    if any(not p.trous_existants for p in achats):
        nom = next(p.nom for p in achats if not p.trous_existants)
        raise ErreurConception(f"{liaison['id']} : on ne perce pas un composant acheté ({nom}) sans trous de fixation déclarés")
    if motif_achat:
        r.trous_existants.update(p.id for p in achats)
    c0 = ref.monde(*_centre(ref))
    epaisseurs_c = [profondeur(tete_p.solide, c0, -n)]
    for p in pile[1:]:
        epaisseurs_c.append(profondeur(p.solide, c0 + n * sum(epaisseurs_c[1:]), n))
    t_min = max(1.0, min(epaisseurs_c))
    cible = min(12.0, max(2.5, min(t_min, 3.0 + 0.25 * t_min)))
    serie = [x for x in normes.DIAMETRES if x >= 2.0]
    for d in [x for x in serie if x >= cible - 1e-9] + sorted([x for x in serie if x < cible - 1e-9], reverse=True):
        r_pass = max(normes.trou_passage(d, "moyen") / 2.0 + proc(p)["compensation_trou"] / 2.0 for p in pile)
        marge = r_pass + max(ligament_min(p, d) for p in pile)
        s_ecrou, m_ecrou = normes.ISO4032[d]
        marge = max(marge, s_ecrou / math.sqrt(3) + 0.6)
        region = commun.buffer(-(marge - 0.05))
        if region.is_empty:
            continue
        region = restreindre_bord(region, ref, liaison.get("bord"), max(3 * marge, 15.0))
        region = retirer_exclusions(region, ref, liaison, marge)
        if region.is_empty:
            continue
        if motif_achat:
            if _diametre_vis(motif_achat.trous_existants.get("vis")) not in (None, d):
                continue
            pts = _points_motif(motif_achat.trous_existants, ref, motif_achat)
            nombre = len(pts)
        L_utile = longueur_utile(region) + 2 * marge
        nombre = liaison.get("nombre") or max(2 if L_utile >= 4 * marge else 1, math.ceil(L_utile / min(160.0, max(40.0, 25.0 * d))))
        cap = normes.capacite_traction_vis(d, "8.8") / 2.0
        appui_mou = [p for p in pile if famille(p) in ("bois", "polymere")]
        if appui_mou:
            sigma = min(normes.resistance_effective(p.matiere, p.procede) for p in appui_mou)
            d1, d2, _h = normes.ISO7089[d]
            cap = min(cap, math.pi / 4 * (d2 * d2 - d1 * d1) * sigma / 2.0)
        if not motif_achat:
            while nombre * cap < F and nombre < 16:
                nombre += 1
            pts = repartir(region, int(nombre))
        if len(pts) < nombre or any(math.dist(pts[i], pts[j]) < 2 * marge for i in range(len(pts)) for j in range(i + 1, len(pts))):
            continue
        epaisseurs = []
        for u, v in pts:
            P = ref.monde(u, v)
            ep0 = profondeur(tete_p.solide, P, -n)
            total = ep0
            for p in pile[1:]:
                total += profondeur(p.solide, P + n * (total - ep0), n)
            epaisseurs.append((ep0, total))
        ep_tete, total = min(e[0] for e in epaisseurs), max(e[1] for e in epaisseurs)
        k = normes.ISO4762[d][1]
        noyage = k + 0.4 if ep_tete >= k + 0.4 + max(proc(tete_p)["paroi_min"], 0.5 * d) else 0.0
        rondelle_tete = noyage == 0.0 and famille(tete_p) in ("bois", "polymere")
        ep_dernier = profondeur(dernier.solide, ref.monde(*pts[0]) + n * (total - ep_tete) - n * 1e-3, -n)
        piege = proc(dernier)["imprime"] and ep_dernier >= m_ecrou + 0.3 + proc(dernier)["paroi_min"]
        d1, d2, h_r = normes.ISO7089[d]
        prise = total - noyage + (h_r if rondelle_tete else 0.0)
        besoin = prise + (0.0 if piege else h_r + m_ecrou) + 2 * normes.FILETAGE[d][0]
        if piege:
            besoin = total - noyage - 0.3 + 2 * normes.FILETAGE[d][0]
        plage = normes.PLAGE_LONGUEURS["ISO 4762"].get(d)
        L = normes.longueur_normalisee(normes.SERIE_LONGUEURS, besoin, besoin + 1.2 * d + 6, plage)
        if L is None:
            continue
        break
    else:
        raise ErreurConception(f"{liaison['id']} : aucun boulon ne tient dans la zone commune de la pile")
    designation = normes.designation_vis("ISO 4762", d, L, "8.8")
    for i, (u, v) in enumerate(pts):
        P = ref.monde(u, v)
        dos = P - n * profondeur(tete_p.solide, P, -n)
        bout = dos + n * total
        for p in pile:
            r.retirer(p.id, cyl_entre(dos - n * 1.0, bout + n * 1.0, r_pass))
            r.trous.append({"piece": p.id, "centre": P.tolist(), "axe": n.tolist(), "rayon": r_pass, "liaison": liaison["id"],
                            "traversant": True})
        if noyage:
            r.retirer(tete_p.id, cyl_entre(dos - n, dos + n * noyage, (normes.ISO4762[d][4] + 0.2) / 2.0))
        appui = dos + n * noyage
        hardware = []
        if rondelle_tete:
            rond = cyl_entre(dos - n * h_r, dos, d2 / 2.0) - cyl_entre(dos - n * (h_r + 1), dos + n, d1 / 2.0)
            hardware.append(("rondelle_tete", rond, article(f"rondelle ISO 7089 – {normes.format_mm(d)}", "ISO 7089", d), -n, tete_p.id, 0))
            appui = dos - n * h_r
        vis = union([_tete_iso4762(d, appui, n), cyl_entre(appui - n * 0.01, appui + n * L, normes.diametre_noyau(d) / 2.0)])
        hardware.append(("vis", vis, article(designation, "ISO 4762", d, L, classe="8.8"), -n, tete_p.id, 1))
        s, m = normes.ISO4032[d]
        if piege:
            fond_piege = bout - n * 0.3
            r.retirer(dernier.id, prisme_hexagonal(s + 0.3, m + 0.6, n, fond_piege - n * (m / 2.0) + n * 0.3))
            r.retirer(dernier.id, prisme_hexagonal(s + 0.3, 2.0, n, bout + n * 0.9))
            ecrou_c = fond_piege - n * (m / 2.0)
        else:
            rond = cyl_entre(bout, bout + n * h_r, d2 / 2.0) - cyl_entre(bout - n, bout + n * (h_r + 1), d1 / 2.0)
            hardware.append(("rondelle", rond, article(f"rondelle ISO 7089 – {normes.format_mm(d)}", "ISO 7089", d), n, dernier.id, 2))
            ecrou_c = bout + n * (h_r + m / 2.0)
        ecrou = prisme_hexagonal(s, m, n, ecrou_c) - cyl_entre(ecrou_c - n * m, ecrou_c + n * m, d / 2.0)
        hardware.append(("ecrou", ecrou, article(f"écrou hexagonal ISO 4032 – M{normes.format_mm(d)} – 8", "ISO 4032", d), n, dernier.id, 3))
        for nom, solide, art, approche, hote, rang in hardware:
            r.quincaillerie.append(quincaillerie(f"{liaison['id']}_{nom}_{i + 1}", f"{nom.split('_')[0]} M{d:g}", solide,
                                                 "acier_zingue", art, hote, approche, liaison["id"],
                                                 groupe=f"{liaison['id']}#{i + 1}", rang=rang))
    r.calculs.update({"effort_N": round(F, 1), "source_effort": source_F, "diametre_mm": d, "longueur_mm": L,
                      "nombre": len(pts), "capacite_par_boulon_N": round(cap, 1),
                      "methode_capacite": "min(charge d'épreuve 8.8, matage sous rondelle) / 2",
                      "ecrou_noye": piege, "epaisseur_serree_mm": round(total, 2)})
    r.decisions.append({"sujet": liaison["id"], "decision": f"{len(pts)} × {designation} + écrous ISO 4032",
                        "raison": "pile traversée de part en part : boulon et écrou"
                                  + (" logé dans une empreinte hexagonale imprimée" if piege else " sur rondelle")})
    r.etapes.append(f"Boulonner {' / '.join(p.nom for p in pile)} : {len(pts)} × {designation}, écrous M{d:g}"
                    + (" glissés dans leurs empreintes" if piege else " sur rondelles") + ".")
    r.interface = _resume_interface(ref)
    return r


# --------------------------------------------------------------------------- emmanchement (tourillons, goupilles)

def liaison_emmanchement(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Goupilles ou tourillons perpendiculaires à l'interface, à cheval sur les deux pièces."""
    r = Resultat(liaison["id"], "emmanchement", [a.id, b.id])
    n = itf.normale
    bois = famille(a) == "bois" and famille(b) == "bois"
    serrage = 0.0 if bois else max(proc(a)["serrage"], proc(b)["serrage"])
    F, source_F = effort(liaison, a, b)
    if bois:
        candidats = sorted({d for d, _ in normes.DIN68150}, reverse=True)
    else:
        candidats = sorted(normes.ISO2338, reverse=True)
    raisons = []
    for d in candidats:
        marge = d / 2.0 + max(ligament_min(a, d) if not bois else proc(a)["paroi_min"],
                              ligament_min(b, d) if not bois else proc(b)["paroi_min"])
        region = itf.polygone.buffer(-(marge - 0.05))
        region = retirer_exclusions(region, itf, liaison, marge) if not region.is_empty else region
        if region.is_empty:
            raisons.append(f"Ø{d:g} : interface trop étroite")
            continue
        L_utile = longueur_utile(region) + 2 * marge
        nombre = liaison.get("nombre") or max(2 if L_utile >= 3 * marge else 1, math.ceil(L_utile / (120.0 if bois else 60.0)))
        pts = repartir(region, int(nombre))
        if any(math.dist(pts[i], pts[j]) < 2 * marge for i in range(len(pts)) for j in range(i + 1, len(pts))):
            nombre = 1
            pts = repartir(region, 1)
        ep_a = min(profondeur(a.solide, itf.monde(u, v), -n) for u, v in pts)
        ep_b = min(profondeur(b.solide, itf.monde(u, v), n) for u, v in pts)
        max_a = ep_a - (proc(a)["paroi_min"] if ep_a < 4 * d else 0.0) - 1.0
        max_b = ep_b - (proc(b)["paroi_min"] if ep_b < 4 * d else 0.0) - 1.0
        if bois:
            longueurs = sorted(L for dd, L in normes.DIN68150 if dd == d)
        else:
            lo, hi = normes.ISO2338[d]
            longueurs = [L for L in normes.SERIE_GOUPILLES if lo <= L <= hi]
        choix = None
        e_min = 1.2 * d                          # enfoncement minimal de chaque côté
        for L in sorted(longueurs, reverse=True):
            e_b = min(max_b, L - e_min)
            e_a = L - e_b
            if e_a > max_a:
                e_a = max_a
                e_b = L - e_a
            if e_b >= e_min and e_a >= e_min and e_a <= max_a + 1e-9 and e_b <= max_b + 1e-9:
                choix = (L, e_a, e_b)
                break
        if choix is None:
            raisons.append(f"Ø{d:g} : profondeurs {ep_a:.1f}/{ep_b:.1f} mm insuffisantes")
            continue
        break
    else:
        raise ErreurConception(f"{liaison['id']} : aucun tourillon ni goupille ne convient ({' ; '.join(raisons[-3:])})")
    L, e_a, e_b = choix
    trou = d - serrage
    for k, (u, v) in enumerate(pts):
        P = itf.monde(u, v)
        r.retirer(a.id, cyl_entre(P + n * 0.5, P - n * (e_a + 1.0), trou / 2.0))
        r.retirer(b.id, cyl_entre(P - n * 0.5, P + n * (e_b + 1.0), trou / 2.0))
        r.trous.append({"piece": a.id, "centre": P.tolist(), "axe": (-n).tolist(), "rayon": trou / 2.0, "de": 0.0,
                        "a": e_a + 1.0, "liaison": liaison["id"]})
        r.trous.append({"piece": b.id, "centre": P.tolist(), "axe": n.tolist(), "rayon": trou / 2.0, "de": 0.0,
                        "a": e_b + 1.0, "liaison": liaison["id"]})
        rayon_cheville = d / 2.0 - (0.02 if serrage == 0 else 0.0)
        cheville = cyl_entre(P - n * e_a, P + n * e_b, rayon_cheville)
        if bois:
            art = article(f"tourillon hêtre cannelé Ø{d:g}×{L} (DIN 68150)", "DIN 68150", d, L)
            nom, matiere_ = f"tourillon {d:g}×{L}", "hetre"
        else:
            art = article(f"goupille cylindrique ISO 2338 – {normes.format_mm(d)} m6 × {L} – acier", "ISO 2338", d, L)
            nom, matiere_ = f"goupille {d:g}×{L}", "acier"
        hote = a.id
        r.quincaillerie.append(quincaillerie(f"{liaison['id']}_{'tourillon' if bois else 'goupille'}_{k + 1}", nom, cheville,
                                             matiere_, art, hote, n, liaison["id"]))
        if serrage > 0:
            for p, e in ((a, e_a), (b, e_b)):
                r.interferences.append({"pieces": [f"{liaison['id']}_goupille_{k + 1}", p.id], "nature": "serrage",
                                        "volume_attendu_mm3": math.pi * d * (serrage / 2.0) * e,
                                        "liaison": liaison["id"]})
    tau = 4.0 if bois else min(normes.resistance_effective(p.matiere, p.procede, "cisaillement") for p in (a, b))
    cap = math.pi * d * min(e_a, e_b) * tau * (0.5 if bois else 0.3) / 2.0
    r.calculs.update({"effort_N": round(F, 1), "source_effort": source_F, "diametre_mm": d, "longueur_mm": L,
                      "nombre": len(pts), "enfoncement_mm": [round(e_a, 2), round(e_b, 2)],
                      "serrage_diametral_mm": serrage, "trou_mm": round(trou, 3),
                      "capacite_estimee_N": round(cap * len(pts), 1)})
    r.decisions.append({"sujet": liaison["id"], "decision": f"{len(pts)} × {'tourillon' if bois else 'goupille'} Ø{d:g}×{L}",
                        "raison": ("bois sur bois : tourillons collés, trous au diamètre nominal (le hêtre gonfle à la colle)"
                                   if bois else f"ajustement serré de {serrage:.2f} mm au diamètre ({normes.PROCEDES[a.procede]['nom']})")})
    # Les goupilles posées dans A imposent l'approche de B selon leur axe.
    # `approche` : direction d'où arrive la pièce (elle part de +D·approche et rejoint sa place).
    r.contraintes.append({"piece": b.id, "par_rapport_a": a.id, "approche": n.tolist(), "exacte": True})
    r.contraintes.append({"piece": a.id, "par_rapport_a": b.id, "approche": (-n).tolist(), "exacte": True})
    r.etapes.append(f"Emmancher {len(pts)} {'tourillons' if bois else 'goupilles'} Ø{d:g}×{L} entre {a.nom} et {b.nom}"
                    + (" (encollés)" if bois else " à la presse") + ".")
    r.interface = _resume_interface(itf)
    return r


# --------------------------------------------------------------------------- colle

ADHESIFS = {
    ("bois", "bois"): ("colle vinylique D3", 3.0),
    ("polymere", "polymere"): ("époxy bicomposant", 5.0),
    ("metal", "metal"): ("époxy structurale", 15.0),
}


def _plots_de_collage(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]):
    """Faces à coller écartées (carte tenue à 10 mm du fond « sur entretoises ») : la pièce fabriquée dont le procédé
    produit un élément saillant d'un seul tenant (dans_la_masse) porte des plots cylindriques jusqu'à l'autre, et l'on
    colle sur leur sommet. Plots aux quatre coins de l'interface (un seul si elle est petite), jamais contre une autre
    pièce. None si aucune des deux pièces ne peut les porter ou si l'écart dépasse 60 mm."""
    if itf.ecart > 60.0:
        return None
    n = np.asarray(itf.normale, dtype=float)                 # de A vers B
    for hote, vers_hote in ((b, 1.0), (a, -1.0)):
        if hote.origine != "fabrique" or not dans_la_masse(hote):
            continue
        rp = max(3.0, 2.0 * float(proc(hote)["paroi_min"]), itf.ecart / 6.0)
        region = itf.polygone.buffer(-(rp + 1.0))
        if region.is_empty:
            continue
        nombre = 4 if region.area >= (6.0 * rp) ** 2 else 1
        autres = [q for q in pieces.values() if q.id not in (a.id, b.id) and not q.est_quincaillerie and q.solide is not None]
        exclusions = list(liaison.get("_exclusions") or [])
        solides = []
        for u, v in repartir(region, nombre):
            P = itf.monde(u, v)                              # sur la face de A
            if vers_hote > 0:
                s = cyl_entre(P, P + n * (itf.ecart + 0.3), rp)
            else:
                s = cyl_entre(P - n * 0.3, P + n * itf.ecart, rp)
            if any(volume(s ^ q.solide) > 0.01 for q in autres) or any(volume(s ^ x) > 0.01 for x in exclusions):
                continue
            solides.append(s)
        if solides:
            return hote, solides, rp
    return None


def liaison_colle(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    r = Resultat(liaison["id"], "colle", [a.id, b.id])
    fa, fb = famille(a), famille(b)
    nom, tau = ADHESIFS.get((fa, fb)) or ADHESIFS.get((fb, fa)) or ("époxy bicomposant", 5.0)
    tau = min(tau, normes.resistance_effective(a.matiere, a.procede, "cisaillement"),
              normes.resistance_effective(b.matiere, b.procede, "cisaillement"))
    F, source_F = effort(liaison, a, b)
    plots = None
    if itf.ecart > 0.5:
        plots = _plots_de_collage(liaison, a, b, itf, pieces)
        if plots is None:
            raise ErreurConception(f"{liaison['id']} : on ne colle pas deux faces écartées de {itf.ecart:.1f} mm")
        hote, solides, rp = plots
        for s in solides:
            r.ajouter(hote.id, s)
        r.decisions.append({"sujet": liaison["id"], "decision": f"{len(solides)} plot(s) Ø{2 * rp:g} mm venus de "
                            f"{hote.nom}, collés sous l'autre pièce", "hypothese": True,
                            "raison": f"les faces à coller sont écartées de {itf.ecart:.1f} mm (pièce tenue à distance, "
                                      f"sur entretoises) : {hote.nom} est {normes.PROCEDES[hote.procede]['nom']}, "
                                      "les plots en sortent d'un seul tenant, comme les bossages d'une vis"})
    aire = itf.aire if plots is None else len(plots[1]) * math.pi * plots[2] ** 2
    capacite = aire * tau / 3.0
    r.calculs.update({"adhesif": nom, "aire_collee_mm2": round(aire, 1), "cisaillement_retenu_MPa": tau,
                      "capacite_estimee_N": round(capacite, 1), "effort_N": round(F, 1), "source_effort": source_F,
                      "coefficient_securite": 3.0})
    if capacite < F:
        r.decisions.append({"sujet": liaison["id"], "decision": "collage seul insuffisant",
                            "raison": f"{capacite:.0f} N < {F:.0f} N : prévoir une fixation mécanique en plus"})
    r.decisions.append({"sujet": liaison["id"], "decision": f"collage {nom} sur {aire:.0f} mm²",
                        "raison": "surface d'appui mesurée sur l'interface des deux pièces"})
    r.etapes.append(f"Encoller l'interface {a.nom} / {b.nom} ({nom}, {aire:.0f} mm²), presser jusqu'à la prise.")
    r.interface = _resume_interface(itf)
    return r


# --------------------------------------------------------------------------- soudure

def liaison_soudure(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Cordons d'angle le long des arêtes rentrantes de l'interface (A porte, B posé dessus)."""
    from shapely.geometry import Point
    r = Resultat(liaison["id"], "soudure", [a.id, b.id])
    fa, fb = mat(a).get("soudage"), mat(b).get("soudage")
    if not fa or fa != fb:
        raise ErreurConception(f"{liaison['id']} : {mat(a)['nom']} et {mat(b)['nom']} ne se soudent pas ensemble")
    if itf.ecart > 0.3:
        raise ErreurConception(f"{liaison['id']} : les pièces ne se touchent pas")
    n = itf.normale
    t_min = min(profondeur(a.solide, itf.monde(*_centre(itf)), -n), profondeur(b.solide, itf.monde(*_centre(itf)), n))
    gorge = min(0.7 * t_min, max(3.0, 0.5 * t_min)) if t_min >= 4 else 0.7 * t_min
    cote = gorge * math.sqrt(2.0)
    face_a = itf.face_a
    lignes = []
    for poly in getattr(itf.polygone, "geoms", [itf.polygone]):
        coords = list(poly.exterior.coords)
        oriente = 1.0 if poly.exterior.is_ccw else -1.0
        for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
            seg = np.array([x1 - x0, y1 - y0])
            L = float(np.linalg.norm(seg))
            if L < 2 * cote:
                continue
            t = seg / L
            dehors = np.array([t[1], -t[0]]) * oriente      # normale sortante (contour anti-horaire)
            milieu = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
            test = milieu + dehors * (cote * 0.5 + 0.05)
            if face_a.contains(Point(*test)) and not itf.face_b.contains(Point(*test)):
                lignes.append((np.array([x0, y0]), np.array([x1, y1]), dehors))
    if not lignes:
        raise ErreurConception(f"{liaison['id']} : aucune arête rentrante à souder (pièces bout à bout : chanfreiner en V)")
    longueur = 0.0
    for k, (p0, p1, dehors) in enumerate(lignes):
        P0, P1 = itf.monde(*p0), itf.monde(*p1)
        axe = (P1 - P0) / np.linalg.norm(P1 - P0)
        o = itf.e1 * dehors[0] + itf.e2 * dehors[1]
        # profil triangulaire (o, n) extrudé le long de l'arête
        M = np.eye(4)
        M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = o, n, axe, P0
        if np.linalg.det(M[:3, :3]) < 0:
            M[:3, 0] = -o
            profil = [(0.0, 0.0), (-cote, 0.0), (0.0, cote)]
        else:
            profil = [(0.0, 0.0), (cote, 0.0), (0.0, cote)]
        L = float(np.linalg.norm(P1 - P0))
        cordon = extrusion_profil(profil, L, M)
        longueur += L
        r.quincaillerie.append(quincaillerie(f"{liaison['id']}_cordon_{k + 1}", f"cordon de soudure a{gorge:.1f}",
                                             cordon, a.matiere, article(f"cordon d'angle a = {gorge:.1f} mm, L = {L:.0f} mm",
                                                                         "cordon de soudure", gorge, L),
                                             a.id, n, liaison["id"], origine="procede"))
    fu = {"acier": 360.0, "inox": 520.0, "aluminium": 180.0}.get(fa, 300.0)
    f_vw = fu / (math.sqrt(3) * 0.8 * 1.25)
    cap = gorge * longueur * f_vw
    F, source_F = effort(liaison, a, b)
    r.calculs.update({"gorge_mm": round(gorge, 2), "longueur_cordons_mm": round(longueur, 1), "f_vw_MPa": round(f_vw, 1),
                      "capacite_estimee_N": round(cap, 0), "methode": "EN 1993-1-8 méthode simplifiée",
                      "effort_N": round(F, 1), "source_effort": source_F})
    r.decisions.append({"sujet": liaison["id"], "decision": f"{len(lignes)} cordon(s) d'angle a{gorge:.1f}",
                        "raison": f"même famille soudable ({fa}) ; gorge ≈ 0,7 × épaisseur la plus mince ({t_min:.1f} mm)"})
    r.etapes.append(f"Pointer puis souder {b.nom} sur {a.nom} : cordons d'angle a{gorge:.1f} sur {longueur:.0f} mm.")
    r.interface = _resume_interface(itf)
    return r


def _centre(itf: Interface) -> tuple[float, float]:
    q = itf.polygone.representative_point()
    return q.x, q.y


# --------------------------------------------------------------------------- queue d'aronde

def liaison_queue_aronde(liaison: dict[str, Any], parent: Piece, enfant: Piece, itf: Interface,
                         pieces: dict[str, Piece]) -> Resultat:
    """Tenon trapézoïdal sur l'enfant (normale de l'interface : parent → enfant), rainure dans le parent."""
    r = Resultat(liaison["id"], "queue_aronde", [parent.id, enfant.id])
    if itf.ecart > 1e-3:
        raise ErreurConception(f"{liaison['id']} : pièces non jointives")
    jeu = proc(parent)["queue_aronde"]
    if jeu is None:
        raise ErreurConception(f"{liaison['id']} : la queue d'aronde ne se fait pas en {normes.PROCEDES[parent.procede]['nom']}")
    n = itf.normale          # du parent vers l'enfant
    rect = itf.polygone.minimum_rotated_rectangle
    c = np.array(rect.exterior.coords[:4])
    a1, a2 = c[1] - c[0], c[2] - c[1]
    long_, court = (a1, a2) if np.linalg.norm(a1) >= np.linalg.norm(a2) else (a2, a1)
    s2 = long_ / np.linalg.norm(long_)
    largeur = float(np.linalg.norm(court))
    longueur = float(np.linalg.norm(long_))
    centre2 = c.mean(axis=0)
    s = itf.e1 * s2[0] + itf.e2 * s2[1]                  # direction de glissement
    t = np.cross(n, s)                                   # travers
    ep_parent = profondeur(parent.solide, itf.monde(*centre2), -n)
    if famille(parent) == "bois":
        alpha = math.degrees(math.atan(1 / 8.0)) if mat(parent)["densite"] > 0.6 else math.degrees(math.atan(1 / 6.0))
    else:
        alpha = 15.0
    paroi = proc(parent)["paroi_min"]
    h = min(ep_parent / 3.0, 0.45 * largeur)
    w_racine = 0.5 * largeur
    w_tete = w_racine + 2 * h * math.tan(math.radians(alpha))
    lig = (largeur - w_tete) / 2.0 - jeu
    if h < 1.5 * proc(parent)["detail_min"] or ep_parent - h < paroi or lig < proc(enfant)["paroi_min"] * 0.5:
        raise ErreurConception(f"{liaison['id']} : queue d'aronde impossible ({largeur:.1f} × {ep_parent:.1f} mm disponibles)")
    O = itf.monde(*centre2) - s * (longueur / 2.0)
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = t, -n, s, O
    if np.linalg.det(M[:3, :3]) < 0:
        M[:3, 0] = -t
    # profil (travers, profondeur dans le parent) ; profondeur 0 = interface
    tenon = [(-w_racine / 2, -0.02), (w_racine / 2, -0.02), (w_tete / 2, h), (-w_tete / 2, h)]
    rainure = [(-w_racine / 2 - jeu, -0.5), (w_racine / 2 + jeu, -0.5), (w_tete / 2 + jeu, h + jeu), (-w_tete / 2 - jeu, h + jeu)]
    M_r = M.copy()
    M_r[:3, 3] = O - s * 1.0
    r.ajouter(enfant.id, extrusion_profil(tenon, longueur, M))
    r.retirer(parent.id, extrusion_profil(rainure, longueur + 2.0, M_r))
    r.contraintes.append({"piece": enfant.id, "par_rapport_a": parent.id, "glissement": s.tolist(), "exacte": True})
    r.calculs.update({"angle_deg": round(alpha, 2), "profondeur_mm": round(h, 2), "largeur_racine_mm": round(w_racine, 2),
                      "largeur_tete_mm": round(w_tete, 2), "jeu_par_flanc_mm": jeu, "longueur_mm": round(longueur, 1)})
    r.decisions.append({"sujet": liaison["id"], "decision": f"queue d'aronde glissée {alpha:.1f}°, profondeur {h:.1f} mm",
                        "raison": ("pente 1:8 (bois dur)" if alpha < 8 else "pente 1:6 (résineux)" if alpha < 12 else "pente 15° (pièce non bois)")})
    r.etapes.append(f"Glisser {enfant.nom} dans la rainure en queue d'aronde de {parent.nom}.")
    r.interface = _resume_interface(itf)
    return r


# --------------------------------------------------------------------------- aimants

def _taquet_aimants(liaison, a: Piece, b: Piece, itf: Interface, F: float, jeu_poche: float, retrait: float):
    """Élargit localement la pièce fabriquée la plus étroite (taquet collé côté intérieur) pour un aimant.

    Le côté intérieur est celui où l'autre pièce continue au-delà de l'interface (un couvercle qui
    couvre toute la caisse) ; le taquet affleure la face de contact et descend sous elle.
    """
    rect = itf.polygone.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return None
    c = np.array(rect.exterior.coords[:4])
    a1, a2 = c[1] - c[0], c[2] - c[1]
    long_, court = (a1, a2) if np.linalg.norm(a1) >= np.linalg.norm(a2) else (a2, a1)
    largeur = float(np.linalg.norm(court))
    w = court / largeur
    t = long_ / np.linalg.norm(long_)
    centre2 = c.mean(axis=0)
    cibles = []
    for porteur, autre_face, sens in ((b, itf.face_a, 1.0), (a, itf.face_b, -1.0)):
        if porteur.origine != "fabrique" or autre_face is None:
            continue
        g = np.array(autre_face.centroid.coords[0])
        dedans = w if float((g - centre2) @ w) >= 0 else -w
        cibles.append((porteur, dedans, sens))
    for porteur, dedans, sens in cibles:
        paroi = max(proc(porteur)["paroi_min"], 2.0)
        candidats = []
        for d, h in normes.AIMANTS:
            f_paire = normes.force_aimants(d, h, 2 * retrait + itf.ecart)
            nombre = max(2 if longueur_utile(itf.polygone) > 6 * d else 1, math.ceil(2.0 * F / f_paire))
            if nombre <= 4:
                candidats.append((nombre, d * d * h, d, h, f_paire))
        # le moins d'aimants possible, puis le plus petit qui suffit
        for nombre, _, d, h, f_paire in sorted(candidats):
            centre_bord = restreindre_bord(itf.polygone, itf, liaison.get("bord"), largeur + 1.0)
            lignes = repartir(centre_bord.buffer(-0.01) if not centre_bord.is_empty else itf.polygone, nombre)
            pts = []
            for q in lignes:
                q = np.array(q)
                axe_long = float((q - centre2) @ t)
                # poche entièrement dans le taquet : à une paroi de la face intérieure du panneau
                pts.append(tuple(centre2 + t * axe_long + dedans * (largeur / 2.0 + paroi + d / 2.0)))
            # l'aimant de l'autre pièce doit tenir dans son épaisseur
            autre = a if porteur is b else b
            ep_autre = min(profondeur(autre.solide, itf.monde(*q, 0.0 if autre is a else itf.ecart), -itf.normale if autre is a else itf.normale)
                           for q in pts)
            if ep_autre < h + retrait + proc(autre)["paroi_min"]:
                continue
            solides = []
            hauteur = h + retrait + paroi + 1.0
            for q in pts:
                q = np.array(q)
                cote_pad = d + 2 * paroi
                debut = largeur / 2.0 - (0.0 if not dans_la_masse(porteur) else 0.3)
                fin = largeur / 2.0 + d + 2 * paroi
                centre_pad = centre2 + t * float((q - centre2) @ t) + dedans * ((debut + fin) / 2.0)
                M = np.eye(4)
                n = itf.normale * sens
                M[:3, 0] = itf.e1 * t[0] + itf.e2 * t[1]
                M[:3, 1] = itf.e1 * dedans[0] + itf.e2 * dedans[1]
                M[:3, 2] = np.cross(M[:3, 0], M[:3, 1])
                if float(M[:3, 2] @ n) < 0:
                    M[:3, 1] = -M[:3, 1]
                    M[:3, 2] = -M[:3, 2]
                base = itf.monde(*centre_pad, 0.0 if porteur is a else itf.ecart)
                M[:3, 3] = base + n * (hauteur / 2.0)
                from application.engineering_assembly import boite as _boite, matrice_vers_3x4
                solides.append(_boite([cote_pad, fin - debut, hauteur]).transform(matrice_vers_3x4(M)))
            return {"piece": porteur, "solides": solides, "choix": (d, h, f_paire, pts), "largeur": largeur}
    return None


def liaison_aimant(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    r = Resultat(liaison["id"], "aimant", [a.id, b.id])
    n = itf.normale
    F, source_F = effort(liaison, a, b)
    if not liaison.get("effort_N"):
        F, source_F = max(4.0, 0.5 * masse_piece(b) * 1e-3 * G * 4), "hypothèse : maintien de fermeture (≥ 4 N)"
    jeu_poche = max(proc(a)["aimant"], proc(b)["aimant"])
    retrait = 0.3
    options = []
    for d, h in normes.AIMANTS:
        marge = d / 2.0 + jeu_poche + max(proc(a)["paroi_min"], proc(b)["paroi_min"]) * 0.75
        region = itf.polygone.buffer(-(marge - 0.05))
        if region.is_empty:
            continue
        region = restreindre_bord(region, itf, liaison.get("bord"), max(3 * marge, 20.0))
        region = retirer_exclusions(region, itf, liaison, marge)
        if region.is_empty:
            continue
        q = repartir(region, 1)[0]
        ep_a = profondeur(a.solide, itf.monde(*q), -n)
        ep_b = profondeur(b.solide, itf.monde(*q, itf.ecart), n)
        if ep_a < h + retrait + proc(a)["paroi_min"] or ep_b < h + retrait + proc(b)["paroi_min"]:
            continue
        f_paire = normes.force_aimants(d, h, 2 * retrait + itf.ecart)
        n_min = 2 if longueur_utile(region) > 4 * marge else 1
        nombre = int(liaison.get("nombre") or max(n_min, math.ceil(2.0 * F / f_paire)))
        if nombre > 6:
            continue
        pts = repartir(region, nombre)
        if any(math.dist(pts[i], pts[j]) < 2 * marge for i in range(len(pts)) for j in range(i + 1, len(pts))):
            continue
        options.append((nombre, f_paire, d, h, f_paire, pts))
    meilleurs = None
    taquet = None
    if options:
        # le moins d'aimants possible, puis le plus petit aimant qui suffit (fermeture franche sans excès)
        options.sort(key=lambda o: (o[0], o[1]))
        _, _, d, h, f_paire, pts = options[0]
        meilleurs = (d, h, f_paire, pts)
    else:
        taquet = _taquet_aimants(liaison, a, b, itf, F, jeu_poche, retrait)
        if taquet:
            d, h, f_paire, pts = taquet["choix"]
            meilleurs = (d, h, f_paire, pts)
            porteur_t = taquet["piece"]
            for k_t, solide in enumerate(taquet["solides"]):
                if dans_la_masse(porteur_t):
                    r.ajouter(porteur_t.id, solide)
                else:
                    # bois, plaque : taquet taillé à part, collé contre le panneau ; la poche est dans le taquet
                    taquet.setdefault("rapportes", []).append(
                        piece_rapportee(f"{liaison['id']}_taquet_{k_t + 1}", f"taquet d'aimant {k_t + 1}", solide, porteur_t,
                                        itf.normale * (1.0 if porteur_t is a else -1.0), liaison["id"]))
            r.decisions.append({"sujet": liaison["id"], "decision": f"{len(taquet['solides'])} taquet(s) collé(s) contre {taquet['piece'].nom}",
                                "raison": f"la tranche ({taquet['largeur']:.1f} mm) est trop étroite pour loger un aimant : "
                                          "un taquet intérieur élargit localement l'appui"})
    if not meilleurs:
        raise ErreurConception(f"{liaison['id']} : aucun aimant de catalogue ne tient dans l'interface")
    d, h, f_paire, pts = meilleurs
    rapportes = (taquet or {}).get("rapportes") or []
    for k, (u, v) in enumerate(pts):
        P = itf.monde(u, v)
        for p, sens, decal in ((a, -n, 0.0), (b, n, itf.ecart)):
            base = P + n * decal
            poche = cyl_entre(base - sens * 0.5, base + sens * (h + retrait), (d + jeu_poche) / 2.0)
            porteur_poche = p.id
            if rapportes and p is taquet["piece"]:
                bloc = rapportes[k]
                bloc.solide = bloc.solide - poche
                porteur_poche = bloc.id            # la poche est dans le taquet, pas dans le panneau
            else:
                r.retirer(p.id, poche)
            r.trous.append({"piece": porteur_poche, "centre": base.tolist(), "axe": sens.tolist(), "rayon": (d + jeu_poche) / 2.0,
                            "de": 0.0, "a": h + retrait, "liaison": liaison["id"]})
            aimant = cyl_entre(base + sens * retrait, base + sens * (retrait + h), d / 2.0)
            art = article(f"aimant néodyme N42 disque Ø{d}×{h} mm, nickelé", "aimant N42", float(d), float(h), h=h)
            r.quincaillerie.append(quincaillerie(f"{liaison['id']}_aimant_{p.id}_{k + 1}", f"aimant {d}×{h}", aimant, "neodyme",
                                                 art, p.id, -sens, liaison["id"]))
    r.quincaillerie.extend(rapportes)
    r.calculs.update({"aimant": f"Ø{d}×{h} N42", "paires": len(pts), "force_par_paire_N": round(f_paire, 2),
                      "force_totale_N": round(f_paire * len(pts), 2), "ecart_entre_aimants_mm": round(2 * retrait + itf.ecart, 2),
                      "effort_N": round(F, 1), "source_effort": source_F,
                      "methode": "champ axial du cylindre aimanté + pression de Maxwell (±50 %)"})
    r.decisions.append({"sujet": liaison["id"], "decision": f"{len(pts)} paire(s) d'aimants Ø{d}×{h} N42",
                        "raison": f"≈ {f_paire:.1f} N par paire à {2 * retrait + itf.ecart:.1f} mm d'écart, coefficient 2 sur {F:.1f} N"})
    r.etapes.append(f"Coller les aimants Ø{d}×{h} dans leurs logements de {a.nom} et {b.nom} (époxy), "
                    "en ATTRACTION : présenter chaque paire avant collage.")
    r.interface = _resume_interface(itf)
    return r


# --------------------------------------------------------------------------- sangle (composant tenu sans usinage)

def _etendue_selon(solide, u: np.ndarray) -> tuple[float, float]:
    from application.engineering_assembly import vers_trimesh
    x = np.asarray(vers_trimesh(solide).vertices, dtype=float) @ np.asarray(u, dtype=float)
    return float(x.min()), float(x.max())


def _pave(origine, x, y, z, xs, ys, zs):
    """Pavé orienté : x ∈ xs, y ∈ ys, z ∈ zs dans le repère (origine ; x, y, z) orthonormé direct."""
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2] = x, y, z
    M[:3, 3] = np.asarray(origine, dtype=float) + z * zs[0]
    rect = [(xs[0], ys[0]), (xs[1], ys[0]), (xs[1], ys[1]), (xs[0], ys[1])]
    return extrusion_profil(rect, zs[1] - zs[0], M)


def liaison_sangle(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Sangle auto-agrippante de A sur B. Si B n'offre aucune face libre autour de A (A logé dans un bac serré, B plus
    étroit que la boucle), la boucle embrasse A et B ensemble et traverse la pièce C sur laquelle B repose, du côté
    opposé à A (le bac d'une batterie se sangle à travers le châssis). C est fabriquée, en appui franc sur B ; A n'est
    jamais entamé, B non plus."""
    try:
        return _sangle_sur(liaison, a, b, itf, pieces)
    except ErreurConception as echec:
        n = np.asarray(itf.normale, dtype=float)
        for c in sorted(pieces.values(), key=lambda q: q.id):
            if c.id in (a.id, b.id) or c.est_quincaillerie or c.origine == "achete" or c.solide is None:
                continue
            itf_c = interface_principale(b, c)
            if itf_c is None or itf_c.ecart > 1e-3 or float(np.asarray(itf_c.normale, dtype=float) @ n) < 0.9:
                continue
            ensemble = copy.copy(a)
            ensemble.solide, ensemble.nom = a.solide + b.solide, f"{a.nom} dans {b.nom}"
            try:
                r = _sangle_sur(liaison, ensemble, c, itf_c, {k: q for k, q in pieces.items() if k != b.id})
            except ErreurConception:
                continue
            r.entre = [a.id, b.id]
            r.decisions.append({"sujet": liaison["id"], "decision": f"sangle passée autour de {a.nom} et de {b.nom}, "
                                f"fentes dans {c.nom}", "raison": f"{b.nom} n'offre pas de face libre autour de "
                                f"{a.nom} : {str(echec)[:200]}"})
            return r
        raise


def _sangle_sur(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Sangle auto-agrippante : A (souvent un composant acheté sans trous : batterie, réservoir, module) est plaqué sur
    B par une boucle qui passe sur A, traverse B par deux fentes juste à côté de A et se referme sous B.

    Seul B est usiné (deux fentes par sangle, ligament contrôlé jusqu'au bord de la face) ; A n'est jamais entamé.
    La direction de la boucle et sa position sont choisies pour ne toucher aucune autre pièce ni les zones déjà
    occupées par d'autres fixations ; la sangle se pose souple (enfilée puis refermée), sans trajet rectiligne.
    """
    from shapely.geometry import box as rectangle
    r = Resultat(liaison["id"], "sangle", [a.id, b.id])
    n = np.asarray(itf.normale, dtype=float)            # de A (tenu) vers B (porteur)
    ep, jeu, jeu_fente = normes.SANGLE_EPAISSEUR, 0.5, 0.5
    autres = [p for p in pieces.values() if not p.est_quincaillerie and p.id not in (a.id, b.id) and p.solide is not None]
    exclusions = list(liaison.get("_exclusions") or [])
    lig = ligament_min(b, ep + 2 * jeu_fente)
    face_b = itf.face_b if itf.face_b is not None else itf.polygone
    o = itf.origine
    w0, w1 = _etendue_selon(a.solide, -n)               # hauteur de A au-dessus de la face (vers -n)
    hauteur_a = w1 + float(o @ n)
    essais = []
    for d in (itf.e1, itf.e2):
        d = np.asarray(d, dtype=float)
        t = np.cross(d, -n)                               # repère direct (d, -n, t) : -n monte vers A
        d0, d1 = _etendue_selon(a.solide, d)
        t0, t1 = _etendue_selon(a.solide, t)
        od, ot = float(o @ d), float(o @ t)
        d0, d1, t0, t1 = d0 - od, d1 - od, t0 - ot, t1 - ot
        portee_t = t1 - t0
        nombre = 2 if portee_t >= 60.0 else 1
        largeurs = [L for L in normes.SANGLE_LARGEURS if L <= (0.3 if nombre == 2 else 0.6) * portee_t]
        if not largeurs:
            essais.append(f"{a.nom} trop étroit ({portee_t:.0f} mm) pour la plus petite sangle ({normes.SANGLE_LARGEURS[0]} mm)")
            continue
        # fentes de part et d'autre de A, dans la face de B
        xi0, xi1 = d0 - jeu, d1 + jeu                   # intérieur de la boucle
        xe0, xe1 = xi0 - ep, xi1 + ep                   # extérieur
        # la bande libre se cherche : largeurs de la plus large à la plus étroite, sangles écartées ou rapprochées
        # symétriquement puis décalées ensemble, pour passer entre les pièces voisines (bras, supports)
        if nombre == 2:
            ecarts_f = sorted((0.1 + 0.025 * i for i in range(13)), key=lambda f_: (abs(f_ - 0.25), f_))
            positions = [[t0 + f_ * portee_t + dc, t1 - f_ * portee_t + dc]
                         for f_ in ecarts_f for dc in (0.0, 0.08 * portee_t, -0.08 * portee_t, 0.16 * portee_t, -0.16 * portee_t)]
        else:
            positions = [[0.5 * (t0 + t1) + (k_ // 2) * 0.08 * portee_t * (1 if k_ % 2 else -1)] for k_ in range(9)]
        candidats_s = [(lg, c_) for lg in reversed(largeurs) for c_ in positions]
        for largeur, centres in candidats_s:
            if any(c - largeur / 2 < t0 - 1e-6 or c + largeur / 2 > t1 + 1e-6 for c in centres):
                continue
            if len(centres) == 2 and centres[1] - centres[0] < largeur + 2 * jeu_fente + lig:
                continue
            # le plan d'interface a pour coordonnées (e1, e2) ; d vaut e1 ou e2 : passer en coordonnées du polygone
            def plan(xd, xt):
                P = o + d * xd + t * xt
                return itf.plan(P)
            fentes_ok, raison = True, ""
            for c in centres:
                for xa, xb in ((xe0 - jeu_fente, xi0 + jeu_fente), (xi1 - jeu_fente, xe1 + jeu_fente)):
                    coins = [plan(xa, c - largeur / 2 - jeu_fente), plan(xb, c + largeur / 2 + jeu_fente)]
                    us, vs = zip(*coins)
                    fente = rectangle(min(us), min(vs), max(us), max(vs))
                    if not face_b.buffer(-lig + 0.05).contains(fente):
                        fentes_ok, raison = False, (f"{b.nom} ne dépasse pas assez de {a.nom} pour y percer les fentes de la "
                                                     f"sangle : il faut {ep + 2 * jeu_fente + lig:.1f} mm de face libre de "
                                                     "chaque côté de la pièce tenue")
            if not fentes_ok:
                essais.append(raison)
                continue
            # épaisseur de B au droit des fentes (traversée complète)
            epaisseurs = [profondeur(b.solide, o + d * x + t * c + n * 1e-3, n)
                          for c in centres for x in (0.5 * (xe0 + xi0), 0.5 * (xi1 + xe1))]
            e_b = max(epaisseurs) + 1e-3                  # mesurée depuis 1 µm sous la face
            if e_b <= 0 or e_b > 120.0:
                essais.append(f"{b.nom} n'a pas de traversée nette au droit des fentes")
                continue
            bas, haut = -(e_b + ep), hauteur_a + ep        # selon -n, origine sur la face de contact
            boucles, fentes = [], []
            for c in centres:
                ts = (c - largeur / 2, c + largeur / 2)
                ext = _pave(o, d, -n, t, (xe0, xe1), (bas, haut), ts)
                inte = _pave(o, d, -n, t, (xi0, xi1), (bas + ep, haut - ep), (ts[0] - 1, ts[1] + 1))
                boucles.append(ext - inte)
                for xa, xb in ((xe0 - jeu_fente, xi0 + jeu_fente), (xi1 - jeu_fente, xe1 + jeu_fente)):
                    fentes.append(_pave(o, d, -n, t, (xa, xb), (-(e_b + 1.0), 1.0),
                                        (ts[0] - jeu_fente, ts[1] + jeu_fente)))
            gene = None
            for boucle in boucles:
                bb = boite_englobante(boucle)
                for p in autres:
                    pb = boite_englobante(p.solide)
                    if np.all(bb[0] <= pb[1]) and np.all(pb[0] <= bb[1]) and volume(boucle ^ p.solide) > 0.01:
                        gene = p.nom
                for x in exclusions:
                    if volume(boucle ^ x) > 0.01:
                        gene = gene or "une fixation déjà posée"
            if gene:
                essais.append(f"la sangle toucherait {gene}")
                continue
            if volume(boucles[0] ^ a.solide) > 0.01:
                essais.append(f"la sangle pénètre {a.nom}")
                continue
            longueur_dev = 2 * ((xe1 - xe0) + (haut - bas)) + 40.0       # boucle + recouvrement auto-agrippant
            for k, (boucle, c) in enumerate(zip(boucles, centres)):
                art = article(f"sangle auto-agrippante {largeur} mm, polyamide, longueur ≥ {math.ceil(longueur_dev / 10) * 10:.0f} mm",
                              "sangle auto-agrippante", float(largeur), float(math.ceil(longueur_dev / 10) * 10), e=ep)
                r.quincaillerie.append(quincaillerie(f"{liaison['id']}_sangle_{k + 1}", f"sangle {largeur} mm", boucle,
                                                     "nylon_pa12", art, b.id, -n, liaison["id"]))
            for f in fentes:
                r.retirer(b.id, f)
            F, source_F = effort(liaison, a)
            r.calculs.update({"sangles": len(centres), "largeur_mm": largeur, "epaisseur_mm": ep,
                              "longueur_developpee_mm": round(longueur_dev, 1), "fentes": len(fentes),
                              "fente_mm": [round(ep + 2 * jeu_fente, 2), round(largeur + 2 * jeu_fente, 2)],
                              "ligament_fente_mm": round(lig, 2), "effort_N": round(F, 1), "source_effort": source_F,
                              "capacite": "à vérifier sur la fiche de la sangle (aucune valeur supposée)"})
            r.decisions.append({"sujet": liaison["id"], "decision": f"{len(centres)} sangle(s) auto-agrippante(s) de {largeur} mm",
                                "raison": f"{a.nom} est tenu sans être usiné ; la boucle traverse {b.nom} par {len(fentes)} fente(s) "
                                          f"de {ep + 2 * jeu_fente:.1f} × {largeur + 2 * jeu_fente:.1f} mm"})
            r.etapes.append(f"Enfiler la sangle dans les fentes de {b.nom}, la passer sur {a.nom} et la refermer en tension.")
            r.interface = _resume_interface(itf)
            return r
    raise ErreurConception(f"{liaison['id']} : aucune sangle possible — " + " ; ".join(dict.fromkeys(essais)))


# --------------------------------------------------------------------------- clip (crochet en porte-à-faux)

def liaison_clip(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Crochets sur A (qui ferme) plongeant dans la cavité de B, becs dans des fenêtres de la paroi de B."""
    from shapely.geometry import Point
    r = Resultat(liaison["id"], "clip", [a.id, b.id])
    eps = mat(a)["clip"]
    if not eps or eps < 0.01:
        raise ErreurConception(f"{liaison['id']} : {mat(a)['nom']} ne supporte pas la flexion d'un clip")
    if itf.ecart > 1e-3:
        raise ErreurConception(f"{liaison['id']} : les pièces ne se touchent pas")
    n = itf.normale                       # de A vers B : le crochet plonge selon +n
    trous = [ring for poly in getattr(itf.polygone, "geoms", [itf.polygone]) for ring in poly.interiors]
    if not trous:
        raise ErreurConception(f"{liaison['id']} : {b.nom} n'a pas de cavité sous {a.nom} pour loger un crochet")
    anneau = max(trous, key=lambda ring: abs(_aire_anneau(ring)))
    coords = list(anneau.coords)
    segments_ = []
    for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L > 8.0:
            segments_.append((np.array([x0, y0]), np.array([x1, y1]), L))
    segments_.sort(key=lambda s: -s[2])
    if not segments_:
        raise ErreurConception(f"{liaison['id']} : bord de cavité trop court pour un crochet")
    longs = [segments_[0]]
    for s in segments_[1:]:
        t0 = (longs[0][1] - longs[0][0]) / longs[0][2]
        t1 = (s[1] - s[0]) / s[2]
        if abs(float(t0 @ t1)) > 0.99 and abs(s[2] - longs[0][2]) < 0.2 * longs[0][2]:
            longs.append(s)
            break
    from shapely.geometry import Polygon
    poly_cavite = Polygon(anneau)
    jeu = proc(a)["clip"] or 0.3
    paroi_b = []
    pc = proc(a)
    E = mat(a)["module"]
    for (p0, p1, L) in longs:
        t2 = (p1 - p0) / L
        dedans = np.array([-t2[1], t2[0]])
        milieu = (p0 + p1) / 2.0
        if not poly_cavite.contains(Point(*(milieu + dedans * 0.5))):
            dedans = -dedans
        # épaisseur de la paroi de B derrière ce bord, profondeur libre de la cavité
        Pm = itf.monde(*milieu)
        mur = itf.e1 * (-dedans[0]) + itf.e2 * (-dedans[1])
        ep_mur = profondeur(b.solide, Pm + n * 1.0 + mur * 0.01, mur) + 0.01
        libre = min(profondeur_libre(q, itf.monde(*(milieu + dedans * 3.0)), n)
                    for q in pieces.values() if q.id != a.id and q.solide is not None)
        paroi_b.append((p0, p1, L, t2, dedans, ep_mur, libre))
    calculs = []
    for (p0, p1, L, t2, dedans, ep_mur, libre) in paroi_b:
        l = min(22.0, max(8.0, 0.6 * libre))
        if libre < 8.0 + 2.0:
            raise ErreurConception(f"{liaison['id']} : cavité trop peu profonde ({libre:.1f} mm) pour un crochet")
        y = min(1.0, 0.6 * ep_mur)
        h_min = max(pc["paroi_min"], 1.5 * pc["detail_min"])
        h = None
        while y >= 0.5:
            h_eps = 0.8 * eps * l * l / (1.5 * y)
            h = min(h_eps, 0.35 * l, 4.0)
            if h >= h_min:
                break
            y -= 0.1
        if h is None or h < h_min:
            raise ErreurConception(f"{liaison['id']} : déformation admissible de {mat(a)['nom']} trop faible pour un crochet")
        b_l = min(15.0, max(6.0, 0.15 * L))
        lip = y / math.tan(math.radians(30.0))
        nombre = 1 if L < 100 else 2
        res = normes.clip_cantilever(l, h, b_l, y, E, 30.0, 0.4)
        calculs.append({"longueur_mm": round(l, 2), "epaisseur_mm": round(h, 2), "largeur_mm": round(b_l, 2),
                        "contre_depouille_mm": round(y, 2), "deformation": round(res["deformation"], 4),
                        "deformation_admissible": eps, "effort_emboitement_N": round(res["effort_emboitement_N"], 1),
                        "nombre": nombre, "paroi_mm": round(ep_mur, 2)})
        retenue = 45.0 if liaison.get("demontable") else 90.0
        for k in range(nombre):
            f = (k + 1) / (nombre + 1)
            c2 = p0 + (p1 - p0) * f
            # repère : x = dedans (vers la cavité), y = profondeur (+n), z = le long du bord
            Xd = itf.e1 * dedans[0] + itf.e2 * dedans[1]
            Z = np.cross(Xd, n)
            O = itf.monde(*c2) - Z * (b_l / 2.0)
            M = np.eye(4)
            M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = Xd, n, Z, O
            if np.linalg.det(M[:3, :3]) < 0:
                M[:3, 2] = -Z
                M[:3, 3] = itf.monde(*c2) + Z * (b_l / 2.0)
            poutre = [(jeu, -0.4), (jeu + h, -0.4), (jeu + h, l), (jeu, l)]
            d_ret = l - lip
            if retenue >= 89:
                bec = [(jeu + 0.01, d_ret), (jeu - y, d_ret), (jeu + 0.01, l)]
            else:
                bec = [(jeu + 0.01, d_ret - y), (jeu - y, d_ret), (jeu + 0.01, l)]
            r.ajouter(a.id, extrusion_profil(poutre, b_l, M))
            levre = extrusion_profil(bec, b_l, M)
            r.ajouter(a.id, levre)
            r.elastiques.append({"piece": a.id, "solide": levre, "contre": b.id, "liaison": liaison["id"]})
            # fenêtre traversant la paroi de B, avec jeu
            haut = (d_ret - jeu - (y if retenue < 89 else 0.0))
            fen = [(0.5, haut), (-ep_mur - 1.0, haut), (-ep_mur - 1.0, l + jeu + 0.6), (0.5, l + jeu + 0.6)]
            Mf = M.copy()
            Mf[:3, 3] = M[:3, 3] - M[:3, 2] * jeu
            r.retirer(b.id, extrusion_profil(fen, b_l + 2 * jeu, Mf))
            if haut < proc(b)["paroi_min"]:
                raise ErreurConception(f"{liaison['id']} : la fenêtre du crochet entamerait le bord de {b.nom}")
    r.contraintes.append({"piece": a.id, "par_rapport_a": b.id, "approche": (-n).tolist(), "exacte": True})
    r.calculs.update({"crochets": calculs, "methode": "poutre encastrée de section constante : ε = 1,5 y h / l²"})
    nb = sum(c["nombre"] for c in calculs)
    r.decisions.append({"sujet": liaison["id"], "decision": f"{nb} crochet(s) en porte-à-faux, fenêtres dans {b.nom}",
                        "raison": f"{mat(a)['nom']} admet ε = {eps:.1%} en flexion répétée ; "
                                  f"ε calculée {max(c['deformation'] for c in calculs):.2%}"})
    r.etapes.append(f"Clipser {a.nom} sur {b.nom} : pousser jusqu'au déclic ({nb} crochet(s) ; "
                    "démontage en poussant les becs par les fenêtres).")
    r.interface = _resume_interface(itf)
    return r


def _aire_anneau(ring) -> float:
    c = list(ring.coords)
    return 0.5 * sum(c[i][0] * c[i + 1][1] - c[i + 1][0] * c[i][1] for i in range(len(c) - 1))


def profondeur_libre(p: Piece, point, direction, maximum: float = 500.0) -> float:
    """Distance libre (sans matière de p) depuis `point` selon `direction`."""
    d = np.asarray(direction, dtype=float)
    p0 = np.asarray(point, dtype=float) + d * 1e-3
    hits = p.solide.ray_cast(tuple(map(float, p0)), tuple(map(float, p0 + d * maximum)))
    return float(hits[0].distance) * maximum if hits else maximum


# --------------------------------------------------------------------------- charnière à broche

def liaison_charniere(liaison: dict[str, Any], fixe: Piece, mobile: Piece, itf: Interface,
                      pieces: dict[str, Piece]) -> Resultat:
    """Charnière à nœuds alternés et broche : nœuds et âmes sur les deux pièces, broche normalisée.

    L'axe longe le bord `bord` de l'interface, à un rayon de nœud à l'extérieur des faces : chaque
    point de la pièce mobile reste à au moins un rayon de l'axe, si bien que la rotation ne fait
    entrer ni la pièce dans les nœuds fixes ni l'âme mobile dans la pièce fixe (vérifié ensuite par
    balayage réel de l'angle).
    """
    r = Resultat(liaison["id"], "charniere", [fixe.id, mobile.id])
    if itf.ecart > 1e-3:
        raise ErreurConception(f"{liaison['id']} : les pièces doivent être en contact")
    n = itf.normale                          # de la pièce fixe vers la pièce mobile
    bord = liaison.get("bord") or "arriere"
    d2 = direction_plan(itf, bord)
    if d2 is None:
        raise ErreurConception(f"{liaison['id']} : le bord « {bord} » n'est pas dans le plan de l'interface")
    sortie = itf.e1 * d2[0] + itf.e2 * d2[1]  # direction vers l'extérieur, dans le plan
    axe = np.cross(n, sortie)
    axe /= np.linalg.norm(axe)
    # bord extérieur : plus loin des deux pièces dans la direction `sortie`, au plan de l'interface
    proj = lambda s: max(float(v @ sortie) for v in _sommets(s))
    face_fixe, face_mobile = proj(fixe.solide), proj(mobile.solide)
    limite = max(face_fixe, face_mobile)
    # étendue le long de l'axe : celle de l'interface
    xs = [itf.monde(*c) for poly in getattr(itf.polygone, "geoms", [itf.polygone]) for c in poly.exterior.coords]
    t_axe = [float(x @ axe) for x in xs]
    t0, t1 = min(t_axe), max(t_axe)
    longueur_bord = t1 - t0
    ep_mob = profondeur(mobile.solide, itf.monde(*_centre(itf)), n)
    ep_fix = _epaisseur_bord(fixe, itf, sortie, n)
    pc = proc(fixe)
    paroi = max(pc["paroi_min"], proc(mobile)["paroi_min"]) * (0.8 if famille(fixe) == "bois" else 1.0)
    rayon = max(0.5 * min(ep_mob, ep_fix) + 0.5, 2.0 + paroi)
    rayon = min(rayon, 0.75 * max(ep_mob, ep_fix))
    goupilles = [dd for dd in sorted(normes.ISO2338) if dd <= min(2 * (rayon - paroi), rayon) + 1e-9]
    if not goupilles:
        raise ErreurConception(f"{liaison['id']} : nœuds trop petits pour une broche normalisée")
    d_broche = goupilles[-1]
    # nombre de charnières et nœuds
    if longueur_bord > 160.0:
        longueur = min(0.3 * longueur_bord, 90.0)
        centres = [t0 + 0.16 * longueur_bord + longueur / 2, t1 - 0.16 * longueur_bord - longueur / 2]
    else:
        longueur = 0.8 * longueur_bord
        centres = [(t0 + t1) / 2.0]
    jeu_ax = pc["axial"]
    lo, hi = normes.ISO2338[d_broche]
    if longueur > hi:
        longueur = float(hi)                 # une charnière ne dépasse pas la plus longue broche normalisée
    nb_noeuds = max(3, min(9, int(round(longueur / (2.5 * rayon)))))
    if nb_noeuds % 2 == 0:
        nb_noeuds += 1
    l_noeud = (longueur - (nb_noeuds - 1) * jeu_ax) / nb_noeuds
    if l_noeud < 2 * pc["detail_min"]:
        raise ErreurConception(f"{liaison['id']} : nœuds trop courts")
    L_broche = normes.plus_grande_longueur(normes.SERIE_GOUPILLES, longueur - 0.5, (lo, hi))
    if L_broche is None or L_broche < longueur - 0.5 * l_noeud - 1e-9:
        L_broche = normes.longueur_normalisee(normes.SERIE_GOUPILLES, longueur - 0.5 * l_noeud, longueur, (lo, hi))
    if L_broche is None:
        raise ErreurConception(f"{liaison['id']} : aucune broche ISO 2338 Ø{d_broche:g} de longueur ≈ {longueur:.0f} mm")
    serrage = pc["serrage"]
    jeu_rot = proc(mobile)["rotation"]
    pivot_plan = limite + rayon                              # position de l'axe le long de `sortie`
    origine_plan = itf.origine + n * 0.0
    # point de l'axe : sur le plan de l'interface, à `pivot_plan` selon `sortie`
    base_axe = origine_plan + sortie * (pivot_plan - float(origine_plan @ sortie))
    base_axe = base_axe - axe * float(base_axe @ axe)
    cinematiques = []
    for i_c, c in enumerate(centres):
        A0 = base_axe + axe * (c - longueur / 2.0)
        for k in range(nb_noeuds):
            s0 = k * (l_noeud + jeu_ax)
            P0, P1 = A0 + axe * s0, A0 + axe * (s0 + l_noeud)
            noeud = cyl_entre(P0, P1, rayon)
            pour_fixe = k % 2 == 0                           # nœuds extrêmes sur la pièce fixe
            # âme : de la face extérieure de la pièce jusqu'à l'axe, du côté de la pièce concernée
            cote = -n if pour_fixe else n
            cible = fixe if pour_fixe else mobile
            rapporte = not dans_la_masse(cible)
            ame = _ame(P0, P1, sortie, cote, rayon, face_fixe if pour_fixe else face_mobile, pivot_plan,
                       recouvrement=0.0 if rapporte else 0.4)
            alesage = (d_broche - serrage) / 2.0 if pour_fixe else (d_broche + jeu_rot) / 2.0
            perce = cyl_entre(P0 - axe * 0.2, P1 + axe * 0.2, alesage)
            porteur = cible.id
            if rapporte:
                # bois, plaque, tôle : le nœud est taillé à part, collé sur la face, percé avec les autres
                bloc = union([noeud, ame]) - perce
                q = piece_rapportee(f"{liaison['id']}_noeud_{i_c + 1}_{k + 1}", f"nœud de charnière {k + 1}", bloc, cible,
                                    sortie, liaison["id"])
                r.quincaillerie.append(q)
                porteur = q.id
            else:
                r.ajouter(cible.id, union([noeud, ame]))
                r.retirer(cible.id, perce)
            r.trous.append({"piece": cible.id, "centre": ((P0 + P1) / 2).tolist(), "axe": axe.tolist(), "rayon": alesage,
                            "de": -l_noeud / 2, "a": l_noeud / 2, "liaison": liaison["id"], "noeud": True})
            if pour_fixe and serrage > 0:
                r.interferences.append({"pieces": [f"{liaison['id']}_broche_{i_c + 1}", porteur], "nature": "serrage",
                                        "volume_attendu_mm3": math.pi * d_broche * (serrage / 2.0) * l_noeud,
                                        "liaison": liaison["id"], "cumul": True})
        debut = A0 + axe * ((longueur - L_broche) / 2.0)
        broche = cyl_entre(debut, debut + axe * L_broche, d_broche / 2.0 - (0.02 if serrage == 0 else 0.0))
        art = article(f"goupille cylindrique ISO 2338 – {normes.format_mm(d_broche)} m6 × {L_broche} – acier (broche)",
                      "ISO 2338", d_broche, L_broche)
        r.quincaillerie.append(quincaillerie(f"{liaison['id']}_broche_{i_c + 1}", f"broche Ø{d_broche:g}×{L_broche}", broche,
                                             "acier", art, fixe.id, axe, liaison["id"]))
    # sens d'ouverture : la rotation éloigne le centre de la pièce mobile de l'interface (+n)
    pivot = base_axe + axe * float(np.mean(centres))
    centre_mob = np.asarray(mobile.centre, dtype=float)
    from application.engineering_assembly import rotation_axe
    essai = rotation_axe(axe, math.radians(3.0), pivot)
    tourne = essai[:3, :3] @ centre_mob + essai[:3, 3]
    signe = 1.0 if float((tourne - centre_mob) @ n) > 0 else -1.0
    amplitude = float(liaison.get("amplitude_deg") or 105.0)
    r.cinematique = {"type": "charniere", "fixe": fixe.id, "mobile": mobile.id, "axe": (axe * signe).tolist(),
                     "pivot": pivot.tolist(), "amplitude_demandee_deg": amplitude, "cote": bord}
    r.calculs.update({"rayon_noeud_mm": round(rayon, 2), "broche": f"Ø{d_broche:g}×{L_broche}", "noeuds_par_charniere": nb_noeuds,
                      "longueur_noeud_mm": round(l_noeud, 2), "jeu_axial_mm": jeu_ax, "jeu_rotation_diametral_mm": jeu_rot,
                      "serrage_broche_mm": serrage, "charnieres": len(centres)})
    r.decisions.append({"sujet": liaison["id"],
                        "decision": f"{len(centres)} charnière(s) à {nb_noeuds} nœuds, broche ISO 2338 Ø{d_broche:g}×{L_broche}",
                        "raison": f"axe sur le bord {bord}, à un rayon ({rayon:.1f} mm) hors des faces ; broche "
                                  + ("serrée dans les nœuds fixes" if serrage > 0 else "collée dans les nœuds fixes")
                                  + f", jeu de {jeu_rot:.2f} mm dans les nœuds mobiles"})
    r.etapes.append(f"Présenter {mobile.nom} sur {fixe.nom}, nœuds alternés, puis enfoncer la broche Ø{d_broche:g} "
                    f"({len(centres)} charnière(s)).")
    r.interface = _resume_interface(itf)
    return r


# --------------------------------------------------------------------------- fermeture à loquet

VARIANTES_LOQUET = ("moraillon", "grenouillere", "crochet")
PROPORTION_LOQUET = 0.3
ANGLE_DEFAIT_DEG = {"moraillon": 110.0, "grenouillere": 120.0, "crochet": 120.0}


def _borne(x: float, bas: float, haut: float) -> float:
    return max(bas, min(haut, x))


class _Facade:
    """Repère local d'une fermeture posée sur le joint de deux pièces : t le long du joint, f vers l'extérieur
    (normale de la façade), n de la pièce fixe A vers la pièce mobile B. Origine : sur le joint, au nu de la
    façade la plus saillante."""

    def __init__(self, a: Piece, b: Piece, itf: Interface, bord: str, t_centre: float | None = None):
        self.a, self.b, self.itf = a, b, itf
        n = itf.normale / np.linalg.norm(itf.normale)
        d2 = direction_plan(itf, bord)
        if d2 is None:
            raise ErreurConception(f"le bord « {bord} » n'est pas dans le plan du joint")
        f = itf.e1 * d2[0] + itf.e2 * d2[1]
        f = f - n * float(f @ n)
        f /= np.linalg.norm(f)
        t = np.cross(n, f)
        self.n, self.f, self.t = n, f, t / np.linalg.norm(t)
        c = itf.monde(*_centre(itf))
        xs = [itf.monde(*q) for poly in getattr(itf.polygone, "geoms", [itf.polygone]) for q in poly.exterior.coords]
        ts = [float((x - c) @ self.t) for x in xs]
        self.t_min, self.t_max = min(ts), max(ts)
        if t_centre is not None:
            c = c + self.t * t_centre
        f0 = max(float(v @ f) for v in np.vstack([_sommets(a.solide), _sommets(b.solide)]))
        self.O = c + f * (f0 - float(c @ f))
        # nu de chaque façade et hauteur de façade disponible de part et d'autre du joint
        self.fa, self.fb = self.nu(a, -1.0), self.nu(b, 1.0 + itf.ecart)
        if self.fa is None or self.fb is None:
            raise ErreurConception("pas de façade au droit du joint")
        self.ha = profondeur(a.solide, self.P(0.0, self.fa - 0.3, -0.05), -n)
        self.hb = profondeur(b.solide, self.P(0.0, self.fb - 0.3, itf.ecart + 0.05), n)

    def P(self, tt: float, ff: float, nn: float) -> np.ndarray:
        return self.O + self.t * tt + self.f * ff + self.n * nn

    def nu(self, piece: Piece, nn: float, tt: float = 0.0) -> float | None:
        p0 = self.P(tt, 80.0, nn)
        p1 = self.P(tt, -400.0, nn)
        hits = piece.solide.ray_cast(tuple(map(float, p0)), tuple(map(float, p1)))
        return None if not hits else 80.0 - float(hits[0].distance) * 480.0

    def pave(self, ts, fs, ns):
        return _pave(self.O, self.f, self.t, self.n, fs, ts, ns)

    def cyl_t(self, t0: float, t1: float, ff: float, nn: float, r: float):
        return cyl_entre(self.P(t0, ff, nn), self.P(t1, ff, nn), r)

    def cyl_f(self, f0: float, f1: float, tt: float, nn: float, r: float):
        return cyl_entre(self.P(tt, f0, nn), self.P(tt, f1, nn), r)


def _vis_de_platine(fa: _Facade, hote: Piece, cote: float, tt: float, nn: float, nu: float, e: float,
                    ligne: tuple[float, float], largeur: float, hauteur: float) -> dict[str, Any]:
    """Vis à tête fraisée qui tient une platine de fermeture sur sa pièce : bois → vis à bois DIN 7997, sinon
    ISO 10642 dans un taraudage. Diamètre le plus fort que la platine (tête) et la pièce (ligament aux bords de la
    façade, profondeur disponible) acceptent."""
    bois = famille(hote) == "bois"
    S = fa.P(tt, nu + e, nn)
    profond = profondeur(hote.solide, fa.P(tt, nu, nn), -fa.f)
    bord = min(abs(nn - ligne[0]), abs(ligne[1] - nn))
    tables = sorted(normes.DIN7997.items(), reverse=True) if bois else \
        sorted(((d, v[0]) for d, v in normes.ISO10642.items()), reverse=True)
    for d, dk in tables:
        if dk > min(largeur, hauteur) - 0.6 or bord < d / 2.0 + ligament_min(hote, d):
            continue
        k = (dk - d) / 2.0
        if bois:
            serie = [L for L in normes.SERIE_VIS_BOIS if e + 2.0 * d <= L <= e + profond - 1.5]
            L = next((x for x in serie if x - e >= 4.0 * d), serie[-1] if serie else None)
        else:
            lo, hi = normes.PLAGE_LONGUEURS["ISO 10642"].get(d, (0, 0))
            serie = [L for L in normes.SERIE_LONGUEURS if lo <= L <= hi and e + 1.5 * d <= L <= e + profond - 1.0]
            L = next((x for x in serie if x - e >= 2.0 * d), serie[-1] if serie else None)
        if L is None:
            continue
        tete = cone(dk / 2.0, d / 2.0, k, -fa.f, S)
        tige = cyl_entre(S - fa.f * (k - 0.01), S - fa.f * L, d / 2.0)
        vis = union([tete, tige])
        logement = union([cone(dk / 2.0 + 0.15, d / 2.0 + 0.05, k + 0.15, -fa.f, S + fa.f * 0.15),
                          cyl_entre(S + fa.f * 0.2, S - fa.f * L, (d + 0.1) / 2.0)])
        if bois:
            art = article(f"vis à bois tête fraisée Ø{normes.format_mm(d)}×{L} (DIN 7997)", "DIN 7997", d, L)
        else:
            art = article(f"vis à tête fraisée ISO 10642 – M{normes.format_mm(d)} × {L} – 8.8", "ISO 10642", d, L,
                          classe="8.8")
        trou = {"piece": hote.id, "centre": fa.P(tt, nu, nn).tolist(), "axe": (-fa.f).tolist(), "rayon": (d + 0.1) / 2.0,
                "de": 0.0, "a": L - e, "taraude": not bois}
        return {"vis": vis, "logement": logement, "article": art, "trou": trou, "d": d, "L": L, "dk": dk}
    raise ErreurConception(f"aucune vis ne tient la platine sur {hote.nom} (façade de {hauteur:.1f} mm, {profond:.1f} mm "
                           "de matière)")


def _tete_min(hote: Piece) -> float:
    return min(normes.DIN7997.values()) if famille(hote) == "bois" else min(v[0] for v in normes.ISO10642.values())


def _moraillon(fa: _Facade, S: float) -> dict[str, Any]:
    """Patte à fente articulée sur une platine vissée à B, qui coiffe un piton vissé à A (cadenassable)."""
    e = _borne(0.03 * S, 1.0, 2.5)
    j, ja = 0.4, 0.3
    # anse et fente d'abord (elles fixent la largeur utile), puis la patte assez large pour garder deux montants
    # pleins de part et d'autre de la fente
    rl = _borne(0.06 * S, 1.2, 3.5)
    ws = _borne(0.1 * S, 4.0, 14.0)
    montant = max(2.5, 1.5 * e)
    wl = max(_borne(0.32 * S, 12.0, 40.0), ws + 4 * rl + 2 * j + 2 * montant)
    lk = wl / 4.0
    fl0 = max(fa.fa + e, fa.fb) + j                     # dos de la patte : devant la platine du piton
    f_ax = fl0 + e / 2.0
    rp = max(1.2 * e + 0.2, f_ax - fa.fb - e + 0.2)
    if f_ax - rp < max(fa.fa, fa.fb) + 0.15:
        raise ErreurConception("les façades sont trop décalées pour l'enroulement de la patte")
    n_ax = rp + 0.3
    n_haut = fa.hb - 0.5
    ww = _tete_min(fa.b) + 2.0
    if n_haut - (n_ax + rp + j) < 1.0 or n_haut - 0.3 < _tete_min(fa.b) + 1.0:
        raise ErreurConception(f"façade de {fa.b.nom} trop basse ({fa.hb:.1f} mm) pour la platine")
    rpin = 0.45 * rp
    t_c = wl / 2.0 - lk - ja
    # platine (B) : ailes vissées hors de la patte, bandeau au-dessus des nœuds, nœud central et broche
    platine = union([fa.pave((-(wl / 2 + ja + ww), -(wl / 2 + ja)), (fa.fb, fa.fb + e), (0.3, n_haut)),
                     fa.pave((wl / 2 + ja, wl / 2 + ja + ww), (fa.fb, fa.fb + e), (0.3, n_haut)),
                     fa.pave((-(wl / 2 + ja), wl / 2 + ja), (fa.fb, fa.fb + e), (n_ax + rp + j, n_haut)),
                     fa.pave((-t_c + 0.05, t_c - 0.05), (fa.fb, f_ax - 0.6 * rp), (n_ax + 0.6 * rp, n_ax + rp + j)),
                     fa.cyl_t(-t_c, t_c, f_ax, n_ax, rp)])
    platine = platine - fa.cyl_t(-t_c - 1, t_c + 1, f_ax, n_ax, rpin + 0.05)
    broche = fa.cyl_t(-wl / 2 + 0.2, wl / 2 - 0.2, f_ax, n_ax, rpin)
    # piton (A) : platine et anse en U qui traverse la fente
    n_s = n_ax - 0.68 * S
    hb = max(_tete_min(fa.a) + 2.0, 0.22 * S, 2 * rl + 2.0)
    f_out = fl0 + e + rl + 2.5
    piton = union([fa.pave((-(wl / 2 + ja + ww), wl / 2 + ja + ww), (fa.fa, fa.fa + e), (n_s - hb / 2, n_s + hb / 2)),
                   fa.cyl_f(fa.fa + e - 0.2, f_out, -(ws / 2 + rl), n_s, rl),
                   fa.cyl_f(fa.fa + e - 0.2, f_out, ws / 2 + rl, n_s, rl),
                   fa.cyl_t(-(ws / 2 + rl), ws / 2 + rl, f_out, n_s, rl)])
    # patte (B, mobile) : fente dimensionnée pour que l'anse la traverse pendant toute la rotation
    n_bas = n_ax - S
    r_min = (n_ax - n_s) - rl - j
    r_max = math.hypot(f_out + rl - f_ax, n_ax - n_s + rl) + j
    if n_ax - r_max - n_bas < 0.12 * wl:
        raise ErreurConception("patte trop courte pour sa fente")
    fente = fa.pave((-(ws / 2 + 2 * rl + j), ws / 2 + 2 * rl + j), (fl0 - 1, fl0 + e + 1), (n_ax - r_max, n_ax - r_min))
    # les voiles qui relient un nœud à sa plaque s'arrêtent avant l'axe et en retrait de ses joues : aucune face ne
    # passe par l'axe du perçage ni ne coïncide avec la joue du nœud (sinon arêtes non variétés à l'export)
    patte = union([fa.pave((-wl / 2, wl / 2), (fl0, fl0 + e), (n_bas, n_ax - 0.6 * rp)),
                   fa.cyl_t(-wl / 2, -wl / 2 + lk, f_ax, n_ax, rp), fa.cyl_t(wl / 2 - lk, wl / 2, f_ax, n_ax, rp)])
    patte = patte - fa.pave((-(t_c + ja), t_c + ja), (fl0 - 1, f_ax + rp + 1), (n_ax - rp - j, n_ax + rp + 1)) - fente
    patte = patte - fa.cyl_t(-wl / 2 - 1, wl / 2 + 1, f_ax, n_ax, rpin + 0.15)
    if n_bas < -(fa.ha - 0.5) or n_s - hb / 2 < -(fa.ha - 0.5):
        raise ErreurConception(f"façade de {fa.a.nom} trop basse ({fa.ha:.1f} mm) pour le piton")
    vis = [(fa.b, 1.0, s_ * (wl / 2 + ja + ww / 2), (0.3 + n_haut) / 2, fa.fb, (0.0, fa.hb), ww, n_haut - 0.3, "platine")
           for s_ in (-1, 1)]
    vis += [(fa.a, -1.0, s_ * (wl / 2 + ja + ww / 2), n_s, fa.fa, (-fa.ha, 0.0), ww, hb, "piton") for s_ in (-1, 1)]
    return {"fixe": [("piton", piton)], "mobile_porte": [("platine", platine)], "pivotant": ("patte", patte),
            "broche": broche, "porteur": "platine", "hote_pivotant": fa.b, "pivot": (f_ax, n_ax), "sonde": -10.0, "vis": vis, "e": e,
            "cotes": {"patte_mm": round(S, 1), "largeur_mm": round(wl, 1), "anse_mm": round(ws, 1)}}


def _levier(fa: _Facade, S: float, variante: str) -> dict[str, Any]:
    """Levier (grenouillère) ou crochet articulé sur une platine vissée à A, qui coiffe le bec d'un crampon vissé à B."""
    if variante == "grenouillere":
        wh, eh, e = _borne(0.4 * S, 8.0, 30.0), _borne(0.07 * S, 1.5, 3.5), _borne(0.05 * S, 1.0, 2.0)
    else:
        wh, eh, e = _borne(0.14 * S, 3.0, 7.0), _borne(0.06 * S, 1.2, 2.5), _borne(0.04 * S, 1.0, 1.8)
    j, ja = 0.4, 0.3
    lp, tl = max(1.5, 0.1 * S), max(1.5, 0.07 * S)
    ww_b, ww_a = _tete_min(fa.b) + 2.0, _tete_min(fa.a) + 2.0
    # crampon (B) : platine à ailes et bec en saillie
    nc0, nc1 = 0.3, fa.hb - 0.5
    if nc1 - nc0 < max(tl + 0.5, _tete_min(fa.b) + 1.0):
        raise ErreurConception(f"façade de {fa.b.nom} trop basse ({fa.hb:.1f} mm) pour le crampon")
    nl0 = nc0
    crampon = union([fa.pave((-(wh / 2 + 0.5 + ww_b), wh / 2 + 0.5 + ww_b), (fa.fb, fa.fb + e), (nc0, nc1)),
                     fa.pave((-(wh / 2 + 0.5), wh / 2 + 0.5), (fa.fb + e - 0.1, fa.fb + e + lp), (nl0, nl0 + tl))])
    # crochet ou levier (A, pivotant) : barre devant le bec, bout replié par-dessus
    f_bar0 = max(fa.fb + e + lp, fa.fa + e) + j
    n_tt = nl0 + tl + j + eh
    n_p = n_tt - S
    f_ax = f_bar0 + eh / 2.0
    rp = max(eh / 2.0 + 0.8, 1.5)
    rpin = 0.45 * rp
    levier = union([fa.pave((-wh / 2 + 0.05, wh / 2 - 0.05), (f_bar0, f_bar0 + eh), (n_p + 0.6 * rp, n_tt)),
                    fa.pave((-wh / 2, wh / 2), (fa.fb + e + j, f_bar0 + eh), (nl0 + tl + j, n_tt)),
                    fa.cyl_t(-wh / 2, wh / 2, f_ax, n_p, rp)])
    if variante == "grenouillere":
        levier = union([levier, fa.pave((-wh / 2, wh / 2), (f_bar0 + eh - 0.1, f_bar0 + 1.8 * eh), (n_p + 0.15 * S, n_p + 0.45 * S))])
    levier = levier - fa.cyl_t(-wh / 2 - 1, wh / 2 + 1, f_ax, n_p, rpin + 0.15)
    # platine (A) : chape de deux oreilles, broche, ailes vissées
    lg = max(1.5, e)
    hbp = max(2 * rp + 2.0, ww_a)
    t_o = wh / 2 + ja + lg
    base = union([fa.pave((-(t_o + ww_a), t_o + ww_a), (fa.fa, fa.fa + e), (n_p - hbp / 2, n_p + hbp / 2)),
                  fa.pave((-t_o + 0.05, -(wh / 2 + ja) - 0.05), (fa.fa + e - 0.1, f_ax - 0.6 * rp), (n_p - rp, n_p + rp)),
                  fa.pave((wh / 2 + ja + 0.05, t_o - 0.05), (fa.fa + e - 0.1, f_ax - 0.6 * rp), (n_p - rp, n_p + rp)),
                  fa.cyl_t(-t_o, -(wh / 2 + ja), f_ax, n_p, rp), fa.cyl_t(wh / 2 + ja, t_o, f_ax, n_p, rp)])
    base = base - fa.cyl_t(-t_o - 1, t_o + 1, f_ax, n_p, rpin + 0.05)
    broche = fa.cyl_t(-t_o + 0.2, t_o - 0.2, f_ax, n_p, rpin)
    if n_p - hbp / 2 < -(fa.ha - 0.5) or n_p + hbp / 2 > -0.3:
        raise ErreurConception(f"{'levier' if variante == 'grenouillere' else 'crochet'} de {S:g} mm : la platine ne tient "
                               f"pas sur la façade de {fa.a.nom} ({fa.ha:.1f} mm sous le joint)")
    nom_mob, nom_fixe = ("levier", "platine du levier") if variante == "grenouillere" else ("crochet", "platine du crochet")
    vis = [(fa.b, 1.0, s_ * (wh / 2 + 0.5 + ww_b / 2), (nc0 + nc1) / 2, fa.fb, (0.0, fa.hb), ww_b, nc1 - nc0, "crampon")
           for s_ in (-1, 1)]
    vis += [(fa.a, -1.0, s_ * (t_o + ww_a / 2), n_p, fa.fa, (-fa.ha, 0.0), ww_a, hbp, nom_fixe) for s_ in (-1, 1)]
    return {"fixe": [(nom_fixe, base)], "mobile_porte": [("crampon", crampon)], "pivotant": (nom_mob, levier),
            "broche": broche, "porteur": nom_fixe, "hote_pivotant": fa.a, "pivot": (f_ax, n_p), "sonde": 10.0, "vis": vis, "e": e,
            "cotes": {"levier_mm": round(S, 1), "largeur_mm": round(wh, 1), "bec_mm": round(lp, 1)}}


def _ordre_variantes(liaison: dict[str, Any], a: Piece) -> list[str]:
    voulue = liaison.get("variante")
    if famille(a) == "bois":
        ordre = ["moraillon", "crochet", "grenouillere"]
    elif famille(a) == "metal":
        ordre = ["grenouillere", "crochet", "moraillon"]
    else:
        ordre = ["crochet", "grenouillere", "moraillon"]
    return ([voulue] if voulue in VARIANTES_LOQUET else []) + [v for v in ordre if v != voulue]


def liaison_loquet(liaison: dict[str, Any], a: Piece, b: Piece, itf: Interface, pieces: dict[str, Piece]) -> Resultat:
    """Fermeture à loquet VISIBLE en façade, à cheval sur le joint de A (fixe) et B (mobile), du côté `bord`
    (à l'opposé de la charnière). Moraillon, grenouillère ou loquet à crochet, choisi selon la matière (le bois
    prend un moraillon, le métal une grenouillère) puis la taille du commerce proportionnée à l'objet que les façades
    acceptent. L'élément pivotant (patte, levier, crochet) est vérifié sur toute sa course de défait : il ne
    heurte ni les pièces ni sa contrepartie, et sa position défaite est celle que le balayage d'ouverture
    utilise ; il ne doit pas gêner l'ouverture."""
    r = Resultat(liaison["id"], "loquet", [a.id, b.id])
    if itf.ecart > 1e-3:
        raise ErreurConception(f"{liaison['id']} : les pièces doivent être en contact")
    bord = liaison.get("bord") or "avant"
    if a.origine == "achete" or b.origine == "achete":
        raise ErreurConception(f"{liaison['id']} : un loquet se visse sur des pièces fabriquées")
    fa0 = _Facade(a, b, itf, bord)
    longueur = fa0.t_max - fa0.t_min
    positions = [0.0] if longueur <= 450.0 else [-longueur / 4.0, longueur / 4.0]
    echecs: list[str] = []
    # taille proportionnée à l'objet : la taille du commerce la plus proche de 30 % de la plus petite de ses
    # dimensions au droit du joint (longueur du joint, hauteur des deux façades) ; les autres en repli
    cible = PROPORTION_LOQUET * min(longueur, fa0.ha + fa0.hb)
    for variante in _ordre_variantes(liaison, a):
        tailles = sorted(normes.LOQUETS[variante], key=lambda x: (abs(x - cible), -x))
        for S in tailles:
            if S > 0.35 * longueur:
                continue
            try:
                plans = [_plan_loquet(_Facade(a, b, itf, bord, tc), variante, float(S), liaison) for tc in positions]
            except ErreurConception as exc:
                echecs.append(f"{variante} {S} mm : {exc}")
                continue
            matiere = "laiton" if famille(a) == "bois" else "acier_zingue"
            vis_mat = "laiton" if matiere == "laiton" else "acier_zingue"
            for k_l, (fa, plan) in enumerate(plans):
                suffixe = f"_{k_l + 1}" if len(plans) > 1 else ""
                noms_fixes = {nom for nom, _ in plan["fixe"]}
                nom_piv, piv = plan["pivotant"]
                # platines et contreparties (rang 0), organe pivotant (rang 1, posé sur sa platine), broche enfilée
                # le long de l'axe (rang 2), vis des platines (rang 1)
                elements = [(nom, so, fa.a if nom in noms_fixes else fa.b, fa.f, 0) for nom, so in plan["fixe"] + plan["mobile_porte"]]
                elements += [(nom_piv, piv, plan["hote_pivotant"], fa.f, 1),
                             (f"broche de {nom_piv}", plan["broche"], plan["hote_pivotant"], fa.t, 2)]
                for nom, solide, hote, approche, rang in elements:
                    for v in plan["vis_calc"]:
                        if v["partie"] == nom:
                            solide = solide - v["logement"]
                    art = article(f"{variante} {S:g} mm en {normes.MATIERES[matiere]['nom']} — {nom}", "loquet", float(S),
                                  variante=variante)
                    q = quincaillerie(f"{liaison['id']}{suffixe}_{_slug_local(nom)}", f"{nom} ({variante} {S:g})", solide,
                                      matiere, art, hote.id, approche, liaison["id"],
                                      groupe=f"{liaison['id']}{suffixe}_{hote.id}", rang=rang)
                    if nom == nom_piv:
                        q.pose_defaite = plan["defait"]
                        q.defaite = plan["defaite"]
                    r.quincaillerie.append(q)
                for k_v, v in enumerate(plan["vis_calc"]):
                    r.retirer(v["hote"].id, v["logement"])
                    r.trous.append({**v["trou"], "liaison": liaison["id"]})
                    r.quincaillerie.append(quincaillerie(f"{liaison['id']}{suffixe}_vis_{k_v + 1}", v["article"]["designation"],
                                                         v["vis"], vis_mat, v["article"], v["hote"].id, fa.f, liaison["id"],
                                                         groupe=f"{liaison['id']}{suffixe}_{v['hote'].id}", rang=1))
            plan0 = plans[0][1]
            vis0 = plan0["vis_calc"][0]["article"]["designation"]
            r.calculs.update({"variante": variante, "taille_mm": S, "loquets": len(plans), **plan0["cotes"],
                              "angle_defait_deg": ANGLE_DEFAIT_DEG[variante], "course_libre": True, "vis": vis0,
                              "matiere": matiere})
            if echecs:
                r.calculs["tailles_ecartees"] = echecs[:6]
            r.decisions.append({"sujet": liaison["id"], "decision": f"{len(plans)} {variante}(s) de {S:g} mm en "
                                                                    f"{normes.MATIERES[matiere]['nom']}, sur le joint côté {bord}",
                                "raison": f"fermeture visible demandée ; {variante} pour {famille(a)}, taille du commerce la plus "
                                          f"proche de {PROPORTION_LOQUET:.0%} de l'objet au droit du joint ({cible:.0f} mm : "
                                          f"{fa0.ha:.0f} mm sous le joint, {fa0.hb:.0f} mm au-dessus, joint de {longueur:.0f} mm) ; "
                                          f"{plan0['pivotant'][0]} libre sur {ANGLE_DEFAIT_DEG[variante]:g}° de course, "
                                          "défait il laisse l'ouverture libre"})
            r.etapes.append(f"Visser le {variante} sur le joint côté {bord} : {plan0['pivotant'][0]} et sa platine sur "
                            f"{plan0['hote_pivotant'].nom}, la contrepartie en face ({vis0}).")
            r.interface = _resume_interface(itf)
            return r
    raise ErreurConception(f"{liaison['id']} : aucune fermeture à loquet ne tient sur ce joint — " + " | ".join(echecs[-4:]))


def _slug_local(texte: str) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def _plan_loquet(fa: _Facade, variante: str, S: float, liaison: dict[str, Any]) -> tuple[_Facade, dict[str, Any]]:
    """Géométrie d'un loquet dans sa façade, vis comprises, vérifiée au repos et sur sa course de défait."""
    from application.engineering_assembly import matrice_vers_3x4, rotation_axe
    plan = _moraillon(fa, S) if variante == "moraillon" else _levier(fa, S, variante)
    calc = []
    for hote, cote_, tt, nn, nu, ligne, largeur, hauteur, partie in plan["vis"]:
        v = _vis_de_platine(fa, hote, cote_, tt, nn, nu, plan["e"], ligne, largeur, hauteur)
        v.update({"hote": hote, "partie": partie})
        calc.append(v)
    plan["vis_calc"] = calc
    nom_piv, pivotant = plan["pivotant"]
    for nom, so in plan["fixe"] + plan["mobile_porte"] + [plan["pivotant"], ("broche", plan["broche"])]:
        if len(so.decompose()) != 1:
            raise ErreurConception(f"{nom} en {len(so.decompose())} morceaux")
    statiques = [so for _, so in plan["fixe"] + plan["mobile_porte"]]
    obstacles = union([fa.a.solide, fa.b.solide] + statiques + [plan["broche"]] + [v["vis"] for v in calc])
    if volume(pivotant ^ obstacles) > 0.05:
        raise ErreurConception(f"{nom_piv} en interférence au repos")
    for so in statiques:
        if volume(so ^ union([fa.a.solide, fa.b.solide])) > 0.05:
            raise ErreurConception("platine en interférence avec la façade")
    f_ax, n_ax = plan["pivot"]
    axe, pivot = fa.t, fa.P(0.0, f_ax, n_ax)
    sonde = fa.P(0.0, f_ax, n_ax + plan["sonde"])
    M = rotation_axe(axe, math.radians(5.0), pivot)
    tourne = M[:3, :3] @ sonde + M[:3, 3]
    signe = 1.0 if float((tourne - sonde) @ fa.f) > 0 else -1.0
    angle = ANGLE_DEFAIT_DEG[variante]
    pas = 4.0
    theta = pas
    while theta <= angle + 1e-9:
        M = rotation_axe(axe, math.radians(signe * theta), pivot)
        v = volume(pivotant.transform(matrice_vers_3x4(M)) ^ obstacles)
        if v > 0.05:
            raise ErreurConception(f"{nom_piv} heurte la façade ou sa contrepartie à {theta:.0f}° de sa course "
                                   f"({v:.1f} mm³)")
        theta += pas
    M = rotation_axe(axe, math.radians(signe * angle), pivot)
    plan["defait"] = pivotant.transform(matrice_vers_3x4(M))
    plan["defaite"] = {"axe": np.asarray(axe, dtype=float).tolist(), "pivot": np.asarray(pivot, dtype=float).tolist(),
                       "angle_deg": signe * angle}
    return fa, plan


def _sommets(solide) -> np.ndarray:
    m = solide.to_mesh64()
    return np.asarray(m.vert_properties, dtype=float)[:, :3]


def _epaisseur_bord(p: Piece, itf: Interface, sortie: np.ndarray, n: np.ndarray) -> float:
    """Épaisseur de la paroi de `p` au bord de l'interface, mesurée vers l'intérieur depuis sa face extérieure."""
    pts = [itf.monde(*c) for poly in getattr(itf.polygone, "geoms", [itf.polygone]) for c in poly.exterior.coords]
    extreme = max(float(q @ sortie) for q in pts)
    milieu = itf.monde(*_centre(itf))
    surface = milieu + sortie * (extreme - float(milieu @ sortie)) - n * 1.0
    return profondeur(p.solide, surface, -sortie)


def _ame(P0, P1, sortie, cote, rayon, limite, pivot_plan, recouvrement: float = 0.4):
    """Âme qui relie un nœud à sa pièce : de la face extérieure (`limite`) à l'axe, d'un seul côté du plan.
    `recouvrement` : pénétration dans la pièce pour une fusion ; 0 pour un nœud rapporté (posé sur la face)."""
    P0, P1 = np.asarray(P0), np.asarray(P1)
    axe = (P1 - P0) / np.linalg.norm(P1 - P0)
    largeur = pivot_plan - limite + recouvrement
    centre = (P0 + P1) / 2.0 - sortie * (largeur / 2.0) + np.asarray(cote) * (rayon / 2.0)
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2] = sortie, np.asarray(cote), axe
    if np.linalg.det(M[:3, :3]) < 0:
        M[:3, 0] = -sortie
    M[:3, 3] = centre
    from application.engineering_assembly import boite, matrice_vers_3x4
    return boite([largeur, rayon, float(np.linalg.norm(P1 - P0))]).transform(matrice_vers_3x4(M))


# --------------------------------------------------------------------------- résumé

def _resume_interface(itf: Interface) -> dict[str, Any]:
    c = itf.polygone.centroid
    return {"normale": [round(float(x), 6) for x in itf.normale], "centre": [round(float(x), 3) for x in itf.monde(c.x, c.y)],
            "aire_mm2": round(itf.aire, 2), "ecart_mm": round(itf.ecart, 3)}


# --------------------------------------------------------------------------- répartiteur

# Repli d'un ingénieur quand une liaison est impossible ici : même fonction, autre moyen.
REPLIS = {"loquet": ["clip"], "clip": ["aimant", "vis"], "queue_aronde": ["emmanchement"], "soudure": ["boulon_ecrou", "vis"],
          "aimant": ["clip", "vis"], "emmanchement": ["vis"], "vis": ["boulon_ecrou"], "boulon_ecrou": ["vis"],
          "colle": [], "charniere": [], "sangle": []}
GENERATEURS = {"vis": liaison_vis, "emmanchement": liaison_emmanchement, "colle": liaison_colle,
               "soudure": liaison_soudure, "queue_aronde": liaison_queue_aronde, "aimant": liaison_aimant,
               "clip": liaison_clip, "charniere": liaison_charniere, "sangle": liaison_sangle, "loquet": liaison_loquet}


def profondeur_arbre(pid: str, pieces: dict[str, Piece], memo: dict[str, int] | None = None) -> int:
    memo = {} if memo is None else memo
    if pid in memo:
        return memo[pid]
    p = pieces.get(pid)
    pos = (p.position or {}) if p else {}
    ref = pos.get("_contenant") or pos.get("par_rapport_a")
    memo[pid] = 0
    if ref and ref != pid:
        ref_id = ref if ref in pieces else next((q.id for q in pieces.values() if q.base_id == ref), None)
        memo[pid] = 1 + (profondeur_arbre(ref_id, pieces, memo) if ref_id else 0)
    return memo[pid]


def _membres(ref: str, pieces: dict[str, Piece]) -> list[str]:
    if ref in pieces:
        return [ref]
    return [p.id for p in pieces.values() if p.base_id == ref and not p.est_quincaillerie]


def _vers_bord(itf: Interface, bord: str) -> float:
    c = itf.polygone.centroid
    return float(itf.monde(c.x, c.y) @ COTES[bord])


def _roles(type_: str, x: Piece, y: Piece, pieces: dict[str, Piece]) -> tuple[Piece, Piece]:
    dx, dy = profondeur_arbre(x.id, pieces), profondeur_arbre(y.id, pieces)
    parent, enfant = (x, y) if dx <= dy else (y, x)
    if type_ == "vis":
        itf = interface_principale(x, y)
        for achat, autre in ((y, x), (x, y)):
            if not (achat.trous_existants and achat.origine == "achete") or itf is None:
                continue
            # trous déclarés aussi profonds que la pièce (ou pièce mince : carte, platine) = trous de PASSAGE :
            # la tête est de son côté ; trous borgnes = filets du composant : la vis vient de l'autre pièce
            sens = itf.normale if achat is y else -itf.normale
            c = itf.monde(*_centre(itf)) + (itf.normale * itf.ecart if achat is y else np.zeros(3))
            epaisseur = profondeur(achat.solide, c, sens)
            declare = achat.trous_existants.get("profondeur_mm")
            passage = epaisseur <= 3.0 or (isinstance(declare, (int, float)) and declare >= 0.9 * epaisseur)
            return (achat, autre) if passage else (autre, achat)
        if itf is None:
            return parent, enfant
        c = itf.monde(*_centre(itf))
        ex = profondeur(x.solide, c, -itf.normale)
        ey = profondeur(y.solide, c + itf.normale * itf.ecart, itf.normale)
        if abs(ex - ey) < 1e-6:
            return enfant, parent
        return (x, y) if ex < ey else (y, x)          # la tête du côté de la pièce la plus mince
    if type_ == "clip":
        if y.forme == "bac" and x.forme != "bac":
            return x, y
        if x.forme == "bac" and y.forme != "bac":
            return y, x
        return enfant, parent
    if type_ == "sangle":
        # A = la pièce tenue (un composant acheté s'il y en a un), B = la pièce qui porte la sangle
        if x.origine == "achete" and y.origine != "achete":
            return x, y
        if y.origine == "achete" and x.origine != "achete":
            return y, x
        return enfant, parent
    if type_ in ("queue_aronde", "charniere", "soudure", "emmanchement", "colle", "aimant", "loquet"):
        return parent, enfant
    return x, y


def generer(liaison: dict[str, Any], pieces: dict[str, Piece]) -> list[Resultat]:
    """Produit la ou les liaisons réelles (avec repli justifié) pour une liaison demandée."""
    type_ = liaison["type"]
    if type_ == "charniere" and not liaison.get("bord"):
        liaison = {**liaison, "bord": "arriere"}
    candidats = [_membres(e, pieces) for e in liaison["entre"]]
    if any(not c for c in candidats):
        raise ErreurConception(f"{liaison['id']} : pièce inconnue dans {liaison['entre']}")
    if type_ == "boulon_ecrou" or not any(len(c) > 1 for c in candidats):
        paires = [[c[0] for c in candidats]]
    else:
        # une référence à un contenant décomposé vise ses panneaux réellement en contact
        fixes = [c[0] for c in candidats if len(c) == 1]
        multiples = [c for c in candidats if len(c) > 1]
        if len(fixes) != 1 or len(multiples) != 1:
            raise ErreurConception(f"{liaison['id']} : liaison entre deux ensembles de panneaux non gérée")
        autre = pieces[fixes[0]]
        contacts = []
        for m in multiples[0]:
            itf = interface_principale(autre, pieces[m])
            if itf is not None and itf.ecart <= 1e-3:
                contacts.append((m, itf))
        if not contacts:
            raise ErreurConception(f"{liaison['id']} : {autre.nom} ne touche aucun panneau de {liaison['entre']}")
        bord = liaison.get("bord")
        if bord:
            meilleur = max(contacts, key=lambda c: _vers_bord(c[1], bord))
            paires = [[autre.id, meilleur[0]]]
        elif type_ in ("vis", "colle"):
            paires = [[autre.id, m] for m, _ in contacts]
        else:
            paires = [[autre.id, max(contacts, key=lambda c: c[1].aire)[0]]]
    resultats: list[Resultat] = []
    for k, paire in enumerate(paires):
        l = {**liaison, "id": liaison["id"] if len(paires) == 1 else f"{liaison['id']}_{k + 1}", "entre": paire}
        resultats.append(_generer_avec_replis(l, pieces))
    return resultats


def _generer_avec_replis(liaison: dict[str, Any], pieces: dict[str, Piece]) -> Resultat:
    essais = [liaison["type"]] + REPLIS.get(liaison["type"], [])
    if not liaison.get("demontable"):
        essais = [t for t in essais if t != "aimant" or t == liaison["type"]]
    membres = [pieces[e] for e in liaison["entre"] if e in pieces]
    if liaison.get("demontable") and "sangle" not in essais and len(membres) == 2 and \
            any(p.origine == "achete" and not p.trous_existants for p in membres) and \
            any(p.origine == "fabrique" for p in membres):
        # un composant acheté sans trous déclarés ne se visse, ne se perce ni ne se poche : démontable, il se sangle
        essais.append("sangle")
    echecs = []
    for type_ in essais:
        l = {**liaison, "type": type_}
        try:
            r = _generer_type(l, pieces)
        except ErreurConception as exc:
            echecs.append(f"{type_} : {exc}")
            continue
        if type_ != liaison["type"]:
            r.decisions.insert(0, {"sujet": liaison["id"], "decision": f"{liaison['type']} remplacé par {type_}",
                                   "raison": echecs[-1] if echecs else ""})
        r.calculs["type_demande"] = liaison["type"]
        if echecs:
            r.calculs["replis"] = echecs
        return r
    raise ErreurConception(f"{liaison['id']} : aucune réalisation possible — " + " | ".join(echecs))


def liaison_fournisseur(liaison: dict[str, Any], membres: list[Piece]) -> Resultat:
    """Deux composants achetés s'assemblent comme le prévoit leur fabricant (écrou d'arbre, clip d'origine…) :
    rien n'est usiné, l'étape est consignée et la liaison compte comme rigide."""
    r = Resultat(liaison["id"], "fournisseur", [p.id for p in membres])
    noms = " et ".join(p.nom for p in membres)
    r.decisions.append({"sujet": liaison["id"], "decision": f"liaison du fabricant entre {noms} ({liaison['type']} demandé)",
                        "raison": "deux composants achetés : on suit leur notice, aucun usinage"})
    r.calculs.update({"type_demande": liaison["type"], "mode": "selon la notice du fabricant"})
    r.etapes.append(f"Assembler {noms} selon la notice du fabricant.")
    return r


def _arbre_coaxial(arbre: Piece, autre: Piece) -> tuple[np.ndarray, float, float] | None:
    """Arbre fabriqué (cylindre) dans le prolongement d'une autre pièce de même axe : (axe unitaire orienté vers
    l'autre, abscisse de la face d'extrémité de l'arbre de ce côté, écart entre cette face et l'autre), sinon None."""
    if arbre.origine != "fabrique" or arbre.forme != "cylindre" or autre.axe != arbre.axe:
        return None
    k = "xyz".index(arbre.axe)
    u = rotation_z(arbre.orientation_deg)[:3, :3] @ np.eye(3)[k]
    if abs(float(u @ (rotation_z(autre.orientation_deg)[:3, :3] @ np.eye(3)[k]))) < 0.99:
        return None
    dc = np.asarray(autre.centre, dtype=float) - np.asarray(arbre.centre, dtype=float)
    s = 1.0 if float(dc @ u) >= 0 else -1.0
    u = u * s
    if float(np.linalg.norm(dc - u * float(dc @ u))) > 0.25 * float(arbre.dims[0]) + 0.05:
        return None
    (bmin, bmax) = boite_englobante(arbre.final if arbre.final is not None else arbre.solide)
    fin = max(float(np.asarray(bmin) @ u), float(np.asarray(bmax) @ u))
    (amin, amax) = boite_englobante(autre.final if autre.final is not None else autre.solide)
    debut = min(float(np.asarray(amin) @ u), float(np.asarray(amax) @ u))
    return u, fin, debut - fin


def liaison_ecrou_arbre(liaison: dict[str, Any], sur: Piece, arbre: Piece, u: np.ndarray, fin: float,
                        pieces: dict[str, Piece]) -> Resultat:
    """Composant acheté qui se monte sur un arbre (hélice) au bout d'un arbre fabriqué : comme sur un vrai bateau,
    l'arbre est fileté en bout et le moyeu, alésé par son fabricant au diamètre du filet, est serré par un écrou
    autofreiné ISO 10511 sur rondelle ISO 7089. On ne modélise du composant que son alésage existant ; l'arbre
    (fabriqué) reçoit le tenon fileté qui traverse le moyeu et porte l'écrou."""
    D = float(arbre.dims[0])
    # filet plus fin que l'arbre d'au moins 1 mm : l'épaulement qui reste en bout d'arbre est la butée du moyeu
    d = max([x for x in normes.ISO10511 if x <= D - 1.0 + 1e-9] or [min(normes.ISO10511)])
    if d > D - 1.0 + 1e-9:
        raise ErreurConception(f"{liaison['id']} : arbre Ø{D:g} trop fin pour un épaulement et le plus petit écrou d'arbre M{d:g}")
    s_e, m_e = normes.ISO10511[d]
    rond = normes.ISO7089.get(d)
    h_r = float(rond[2]) if rond else 0.0
    (bmin, bmax) = boite_englobante(sur.final if sur.final is not None else sur.solide)
    a0 = min(float(np.asarray(bmin) @ u), float(np.asarray(bmax) @ u))
    a1 = max(float(np.asarray(bmin) @ u), float(np.asarray(bmax) @ u))
    k = int(np.argmax(np.abs(u)))
    axe_pt = np.asarray(arbre.centre, dtype=float).copy()
    axe_pt[k] = 0.0
    p = lambda x: axe_pt + u * x                     # point de l'axe à l'abscisse x (u est un axe du repère)
    debut, bout = min(fin, a0), a1 + h_r + m_e + max(1.0, 0.3 * d)
    r = Resultat(liaison["id"], "ecrou_arbre", [sur.id, arbre.id])
    r.ajouter(arbre.id, cyl_entre(p(fin - 0.05), p(bout), d / 2.0))
    r.retirer(sur.id, cyl_entre(p(a0 - 0.5), p(a1 + 0.5), d / 2.0 + 0.05))
    r.trous_existants.add(sur.id)
    rondelle = cyl_entre(p(a1), p(a1 + h_r), float(rond[1]) / 2.0) - cyl_entre(p(a1 - 1), p(a1 + h_r + 1), float(rond[0]) / 2.0) \
        if rond else None
    c_e = a1 + h_r + m_e / 2.0
    ecrou = prisme_hexagonal(s_e, m_e, u, p(c_e)) - cyl_entre(p(c_e - m_e), p(c_e + m_e), d / 2.0)
    if rondelle is not None:
        r.quincaillerie.append(quincaillerie(f"{liaison['id']}_rondelle", f"rondelle M{d:g}", rondelle, "inox",
                                             article(f"rondelle ISO 7089 – {normes.format_mm(d)} – inox", "ISO 7089", d),
                                             sur.id, u, liaison["id"], rang=0))
    r.quincaillerie.append(quincaillerie(f"{liaison['id']}_ecrou", f"écrou M{d:g}", ecrou, "inox",
                                         article(f"écrou hexagonal bas autofreiné ISO 10511 – M{normes.format_mm(d)} – inox",
                                                 "ISO 10511", d), sur.id, u, liaison["id"], rang=1))
    r.decisions.append({"sujet": liaison["id"], "decision": f"{sur.nom} serrée en bout de {arbre.nom} : filet M{normes.format_mm(d)}, "
                                                            "écrou autofreiné ISO 10511 sur rondelle",
                        "raison": f"{sur.nom} est vendue alésée pour un arbre ; on ne l'usine pas. L'arbre fabriqué "
                                  f"(Ø{D:g}) reçoit en bout un tenon fileté M{normes.format_mm(d)} qui traverse le moyeu ; "
                                  "l'épaulement de l'arbre est la butée du moyeu et transmet la poussée"
                                  + (f" ({liaison['type']} demandé)" if liaison["type"] not in ("vis", "ecrou_arbre") else "")})
    r.calculs.update({"type_demande": liaison["type"], "filet": f"M{normes.format_mm(d)}", "diametre_arbre_mm": D,
                      "longueur_tenon_mm": round(bout - fin, 2), "ecrou": f"ISO 10511 M{normes.format_mm(d)} (s {s_e:g}, m {m_e:g})"})
    r.etapes.append(f"Fileter le bout de {arbre.nom} en M{normes.format_mm(d)} sur {bout - fin:.0f} mm, enfiler {sur.nom}, "
                    f"poser la rondelle et serrer l'écrou autofreiné M{normes.format_mm(d)}.")
    return r


def liaison_accouplement(liaison: dict[str, Any], moteur: Piece, arbre: Piece, ecart: float) -> Resultat:
    """Moteur acheté qui entraîne un arbre fabriqué dans son prolongement : accouplement rigide du commerce à vis
    pointeau (alésages : arbre du moteur / arbre entraîné), logé dans l'écart entre les deux. Rien n'est usiné sur le
    moteur ; l'arbre reçoit un méplat pour la vis pointeau."""
    D = float(arbre.dims[0])
    r = Resultat(liaison["id"], "accouplement", [moteur.id, arbre.id])
    r.decisions.append({"sujet": liaison["id"], "decision": f"accouplement rigide à vis pointeau entre {moteur.nom} et {arbre.nom}",
                        "raison": "un moteur du commerce entraîne un arbre dans son prolongement par un accouplement ; "
                                  "on n'usine pas le moteur" + (f" ({liaison['type']} demandé)" if liaison["type"] != "accouplement" else "")})
    r.calculs.update({"type_demande": liaison["type"], "diametre_arbre_mm": D, "ecart_mm": round(max(ecart, 0.0), 2),
                      "mode": "accouplement rigide du commerce, vis pointeau M3 sur méplat"})
    r.etapes.append(f"Accoupler {arbre.nom} (Ø{D:g}, méplat pour la vis pointeau) à l'arbre de {moteur.nom} par un "
                    "accouplement rigide, puis serrer les vis pointeau.")
    return r


def _generer_type(liaison: dict[str, Any], pieces: dict[str, Piece]) -> Resultat:
    type_ = liaison["type"]
    membres = [pieces[e] for e in liaison["entre"]]
    from application.engineering_composants import MOTEURS, SUR_ARBRE
    if len(membres) == 2:
        for x, y in (membres, membres[::-1]):
            # un ARBRE, pas un support rond : nettement plus fin que le composant qu'il porte ou qui l'entraîne
            if x.origine == "achete" and (x.categorie in SUR_ARBRE or (x.categorie in MOTEURS and x.categorie != "servomoteur")) \
                    and y.origine == "fabrique" and float(y.dims[0]) < 0.5 * float(x.dims[0]):
                co = _arbre_coaxial(y, x)
                if co is not None and co[2] <= 1.0 + 1e-6 and co[2] >= -0.5 * float(y.dims[-1]):
                    if x.categorie in SUR_ARBRE:
                        return liaison_ecrou_arbre(liaison, x, y, co[0], co[1], pieces)
                    return liaison_accouplement(liaison, x, y, co[2])
    if all(p.origine == "achete" for p in membres) and (
            not any(p.trous_existants for p in membres[1:]) or any(p.categorie in SUR_ARBRE for p in membres)):
        # une hélice se monte sur l'arbre de son moteur (écrou d'arbre), pas dans ses trous de fixation d'embase
        return liaison_fournisseur(liaison, membres)
    if type_ == "boulon_ecrou":
        pile = list(membres)
        if len(pile) == 2:
            a, b = _roles("vis", pile[0], pile[1], pieces)
            pile = [a, b]
        else:
            itf = interface_principale(pile[0], pile[1])
            n = itf.normale if itf is not None else np.array([0.0, 0.0, 1.0])
            if abs(n[2]) > 0.7:
                pile.sort(key=lambda p: -float(p.centre[2]))   # tête en haut
            else:
                pile.sort(key=lambda p: float(np.asarray(p.centre) @ n))
        return _sans_usiner_les_achats(liaison_boulon(liaison, pile, pieces), pieces)
    if len(membres) != 2:
        raise ErreurConception(f"{liaison['id']} : deux pièces attendues")
    a, b = _roles(type_, membres[0], membres[1], pieces)
    itf_ab = interface_principale(a, b)
    if type_ == "vis" and not liaison.get("_tetes_degagees") and a.origine == "fabrique" and b.origine == "fabrique" \
            and itf_ab is not None and itf_ab.ecart <= 1e-3 and _ombres_cote_tete(a, b, itf_ab.normale, pieces):
        # têtes recouvertes du côté choisi (pièce posée sur la face de A) : la vis retournée, tête du côté de B et
        # filet dans A, avant de garder des têtes inaccessibles. Run réel du 06/12 (drone) : support 30 × 30 sous un
        # moteur Ø22 et ses 4 vis, la vis support–bras vient par-dessous le bras.
        for x, y in ((a, b), (b, a)):
            itf_xy = interface_principale(x, y)
            if itf_xy is None or itf_xy.ecart > 1e-3:
                continue
            try:
                r = _sans_usiner_les_achats(liaison_vis({**liaison, "_tetes_degagees": True}, x, y, itf_xy, pieces), pieces)
            except ErreurConception:
                continue
            if (x, y) != (a, b):
                r.decisions.append({"sujet": liaison["id"], "decision": f"vis retournée : tête du côté de {x.nom}",
                                    "raison": f"la face de {y.nom} côté tête est recouverte par une pièce posée dessus"})
            return r
    itf = interface_principale(a, b)
    if itf is None:
        raise ErreurConception(f"{liaison['id']} : {a.nom} et {b.nom} ne se touchent ni ne se font face")
    if itf.ecart > 1e-3 and type_ not in ("vis", "aimant", "colle"):
        raise ErreurConception(f"{liaison['id']} : {a.nom} et {b.nom} sont écartées de {itf.ecart:.1f} mm")
    return _sans_usiner_les_achats(GENERATEURS[type_](liaison, a, b, itf, pieces), pieces)


def _sans_usiner_les_achats(r: Resultat, pieces: dict[str, Piece]) -> Resultat:
    """Un composant acheté ne se perce, ne se poche ni ne se rallonge : seuls ses trous existants sont modélisés."""
    for pid in set(r.retraits) | set(r.ajouts):
        p = pieces.get(pid)
        if p is not None and p.origine == "achete" and (pid in r.ajouts or pid not in r.trous_existants):
            raise ErreurConception(f"{r.id} : on n'usine pas le composant acheté « {p.nom} » ; choisir une liaison qui "
                                   "n'entame que les pièces fabriquées, ou déclarer ses trous de fixation")
    return r
