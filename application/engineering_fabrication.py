"""Fabricabilité réelle des pièces : impression 3D (orientation, porte-à-faux, supports, épaisseurs, plateau, découpe
par un vrai slicer quand il est installé) et fonctionnement au sol d'un véhicule à roues (appuis, garde au sol).

Outil appelé sur chaque conception par le vérificateur : chaque défaut revient au modèle avec un remède chiffré.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from application import engineering_standards as normes
from application.engineering_assembly import Piece, boite_englobante, vers_trimesh

# Plateau par défaut : Prusa MK4 (250×210×220), l'imprimante à matériel libre de référence ; une pièce qui y tient
# tient aussi sur une Bambu P1S/X1 (256³). Une Ender 3 (220×220×250) ou toute autre machine : AURORA_PLATEAU_MM.
PLATEAU_MM = tuple(float(x) for x in os.environ.get("AURORA_PLATEAU_MM", "250x210x220").lower().split("x"))
ANGLE_PORTE_A_FAUX_DEG = 45.0          # règle FDM : au-delà de 45° sous l'horizontale, il faut un support
PONT_MAX_MM = 10.0                     # un pont horizontal court s'imprime sans support (règle courante)
TOLERANCE_PAROI = 0.95                 # une paroi n'est « mince » que sous 95 % du minimum du procédé
PART_MINCE_MAX = 0.01                  # au plus 1 % de la surface sous la paroi minimale du procédé
SUPPORT_RELATIF_MAX = 0.35             # volume de support / volume de la pièce au-delà duquel l'orientation est mauvaise
ORIENTATIONS = {"dessous en bas": np.eye(3),
                "dessus en bas": np.diag([1.0, -1.0, -1.0]),
                "avant en bas": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float),
                "arriere en bas": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=float),
                "gauche en bas": np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], dtype=float),
                "droite en bas": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], dtype=float)}


def _imprimee(p: Piece) -> bool:
    return p.origine == "fabrique" and bool(normes.PROCEDES.get(p.procede, {}).get("imprime"))


def _epaisseurs(p: Piece, mesh, n: int = 4000) -> np.ndarray:
    """Épaisseur locale mesurée par rayons : depuis des points de la surface, vers l'intérieur, distance à la sortie.

    4000 points : la part de paroi mince est jugée contre 1 % ; avec 600 points son écart-type (≈ 0,4 point)
    faisait basculer le verdict selon le tirage (base du serre-pièce : 0,5 à 1,2 % pour une vraie part ≈ 0,7 %).
    Le lancer de rayons coûte ≈ 0,1 s par pièce à ce nombre."""
    solide = p.final
    if solide is None or len(mesh.faces) == 0:
        return np.array([])
    # Points tirés avec une graine fixe : Trimesh.sample n'en prend pas (le test sur ses paramètres retombait
    # toujours sur un tirage au hasard, et le verdict de paroi mince changeait d'un calcul à l'autre).
    import trimesh.sample as _echantillon
    pts, fid = _echantillon.sample_surface(mesh, n, seed=7)[:2]
    normales = mesh.face_normals[fid]
    portee = float(np.max(mesh.extents)) * 1.5
    ep = []
    for x, nrm in zip(pts, normales):
        o = x - nrm * 1e-3
        hits = solide.ray_cast(tuple(map(float, o)), tuple(map(float, o - nrm * portee)))
        if hits:                              # distance rendue en fraction du segment lancé
            ep.append(float(np.linalg.norm(np.asarray(hits[0].position, dtype=float) - o)))
    return np.asarray(ep)


def evaluer_orientation(mesh, R: np.ndarray) -> dict[str, Any]:
    m = mesh.copy()
    T = np.eye(4)
    T[:3, :3] = R
    m.apply_transform(T)
    zmin = float(m.bounds[0][2])
    n = m.face_normals
    c = m.triangles_center
    aire = m.area_faces
    seuil = -math.cos(math.radians(90.0 - ANGLE_PORTE_A_FAUX_DEG))      # n_z < −sin(45°)
    sur_plateau = (c[:, 2] <= zmin + 0.2) & (n[:, 2] < -0.99)
    surplomb = (n[:, 2] < seuil) & ~sur_plateau
    # un plafond horizontal court (pont) s'imprime sans support : écarté si sa plus grande dimension ≤ PONT_MAX_MM
    if np.any(surplomb):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        idx = np.nonzero(surplomb)[0]
        local = -np.ones(len(m.faces), dtype=np.int64)
        local[idx] = np.arange(len(idx))
        adj = m.face_adjacency
        adj = adj[surplomb[adj[:, 0]] & surplomb[adj[:, 1]]]
        g = coo_matrix((np.ones(len(adj)), (local[adj[:, 0]], local[adj[:, 1]])), shape=(len(idx), len(idx)))
        _, comp = connected_components(g, directed=False)
        for k in np.unique(comp):
            faces = idx[comp == k]
            pts = m.vertices[m.faces[faces].ravel()]
            ext = pts.max(axis=0) - pts.min(axis=0)
            if np.all(n[faces, 2] < -0.99) and sorted(ext[:2])[0] <= PONT_MAX_MM:
                surplomb[faces] = False
    hauteur = np.clip(c[:, 2] - zmin, 0.0, None)
    support = float(np.sum(aire[surplomb] * hauteur[surplomb] * np.abs(n[surplomb, 2])))
    ext = m.extents
    tient = any(ext[0] <= a + 1e-6 and ext[1] <= b + 1e-6 for a, b in ((PLATEAU_MM[0], PLATEAU_MM[1]), (PLATEAU_MM[1], PLATEAU_MM[0]))) \
        and ext[2] <= PLATEAU_MM[2] + 1e-6
    return {"aire_porte_a_faux_mm2": round(float(np.sum(aire[surplomb])), 1), "volume_support_mm3": round(support, 1),
            "aire_au_plateau_mm2": round(float(np.sum(aire[sur_plateau])), 1),
            "encombrement_mm": [round(float(x), 1) for x in ext], "tient_sur_plateau": bool(tient)}


def imprimabilite_piece(p: Piece) -> dict[str, Any]:
    mesh = vers_trimesh(p.final)
    vol = float(abs(mesh.volume)) or 1.0
    essais = {nom: evaluer_orientation(mesh, R) for nom, R in ORIENTATIONS.items()}
    # orientation retenue : tient sur le plateau, puis le moins de support, puis la plus grande surface collée au plateau
    nom, meilleure = min(essais.items(), key=lambda kv: (not kv[1]["tient_sur_plateau"], round(kv[1]["volume_support_mm3"] / vol, 3),
                                                       -kv[1]["aire_au_plateau_mm2"]))
    proc = normes.PROCEDES[p.procede]
    ep = _epaisseurs(p, mesh)
    # tolérance de 5 % : une paroi dessinée À la cote minimale, mesurée par lancer de rayons sur un maillage facetté,
    # ressort à ±quelques centièmes ; seule une paroi franchement sous le minimum est un défaut
    seuil = TOLERANCE_PAROI * proc["paroi_min"]
    sous = ep[ep < seuil] if len(ep) else ep
    mince = float(len(sous) / len(ep)) if len(ep) else 0.0
    defauts = []
    if not meilleure["tient_sur_plateau"]:
        defauts.append("plateau")
    sans_support = p.procede == "impression_sls"       # poudre : la pièce est portée par la poudre
    rel = meilleure["volume_support_mm3"] / vol
    avertissements = []
    if not sans_support and rel > SUPPORT_RELATIF_MAX:
        # une pièce qui demande des supports s'imprime quand même et fonctionne : avertissement (coût, état de
        # surface), pas un refus
        avertissements.append("supports")
    if mince > PART_MINCE_MAX:
        defauts.append("paroi_mince")
    return {"piece": p.id, "procede": p.procede, "orientation": nom, **meilleure,
            "support_relatif": round(rel, 3) if not sans_support else 0.0,
            "epaisseur_min_mm": round(float(np.percentile(ep, 1)), 2) if len(ep) else None,
            "epaisseur_parois_minces_mm": round(float(np.median(sous)), 2) if len(sous) else None,
            "part_sous_paroi_min": round(mince, 4), "paroi_min_mm": proc["paroi_min"],
            "orientations": essais, "defauts": defauts, "avertissements": avertissements, "ok": not defauts}


# --------------------------------------------------------------------------- slicer réel (optionnel)

def trouver_slicer() -> str | None:
    """PrusaSlicer (CLI) si installé : variable AURORA_SLICER, PATH, ou extraction locale de l'AppImage."""
    cands = [os.environ.get("AURORA_SLICER"), shutil.which("prusa-slicer"), shutil.which("PrusaSlicer")]
    racine = Path.home() / ".local" / "share" / "auroraia" / "external"
    cands += [str(x) for x in sorted(racine.glob("PrusaSlicer*/squashfs-root/usr/bin/prusa-slicer"))]
    cands += [str(x) for x in sorted(racine.glob("PrusaSlicer*/prusa-slicer"))]
    return next((c for c in cands if c and Path(c).exists()), None)


def decouper(p: Piece, orientation: str, slicer: str, *, temps_max_s: float = 240.0) -> dict[str, Any]:
    """Découpe réelle de la pièce dans son orientation retenue : temps d'impression, filament, et refus du slicer."""
    mesh = vers_trimesh(p.final)
    T = np.eye(4)
    T[:3, :3] = ORIENTATIONS[orientation]
    mesh.apply_transform(T)
    with tempfile.TemporaryDirectory() as d:
        stl, gcode = Path(d) / f"{p.id}.stl", Path(d) / f"{p.id}.gcode"
        mesh.export(stl)
        cmd = [slicer, "--export-gcode", "--center", f"{PLATEAU_MM[0] / 2:g},{PLATEAU_MM[1] / 2:g}",
               "--bed-shape", f"0x0,{PLATEAU_MM[0]:g}x0,{PLATEAU_MM[0]:g}x{PLATEAU_MM[1]:g},0x{PLATEAU_MM[1]:g}",
               "--max-print-height", f"{PLATEAU_MM[2]:g}", "--layer-height", "0.2", "--perimeters", "3",
               "--fill-density", "25%", "--support-material", "--support-material-auto",
               "--filament-diameter", "1.75", "--nozzle-diameter", "0.4", "--output", str(gcode), str(stl)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=temps_max_s, env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": None, "erreur": repr(exc)[:200]}
        if r.returncode != 0 or not gcode.exists():
            return {"ok": False, "erreur": (r.stderr or r.stdout)[-400:]}
        texte = gcode.read_text(errors="ignore")[-20000:]
        temps = re.search(r"estimated printing time \(normal mode\) = ([^\n]+)", texte)
        grammes = re.search(r"filament used \[g\] = ([\d.]+)", texte)
        return {"ok": True, "temps_impression": temps.group(1).strip() if temps else None,
                "filament_g": float(grammes.group(1)) if grammes else None}


def imprimabilite(pieces: dict[str, Piece], *, slicer: bool = True) -> dict[str, Any]:
    import dataclasses
    res = []
    for p in pieces.values():
        if not _imprimee(p) or p.final is None:
            continue
        troncons = (p.parametres or {}).get("troncons")
        if troncons:
            # pièce imprimée en tronçons (tronconner) : chaque tronçon est une impression à part entière
            for k, s_ in enumerate(troncons):
                r = imprimabilite_piece(dataclasses.replace(p, final=s_, id=f"{p.id}_t{k + 1}"))
                r["troncon_de"] = p.id
                res.append(r)
        else:
            res.append(imprimabilite_piece(p))
    chemin = trouver_slicer() if slicer else None
    if chemin:
        for r in res:
            r["slicer"] = decouper(pieces[r["piece"]], r["orientation"], chemin)
            if r["slicer"].get("ok") is False:
                r["defauts"].append("slicer")
                r["ok"] = False
    return {"ok": all(r["ok"] for r in res), "applicable": bool(res), "plateau_mm": list(PLATEAU_MM),
            "slicer": chemin, "pieces": res,
            "regles": {"angle_porte_a_faux_deg": ANGLE_PORTE_A_FAUX_DEG, "pont_max_mm": PONT_MAX_MM,
                       "support_relatif_max": SUPPORT_RELATIF_MAX}}


# --------------------------------------------------------------------------- tronçons d'une pièce trop grande

# Diamètres de pions cylindriques ISO 8734 (goupilles de centrage) essayés au joint, du plus gros au plus petit
PIONS_ISO_8734 = (8.0, 6.0, 5.0, 4.0, 3.0, 2.5, 2.0, 1.5)
JEU_PION_IMPRIME = 0.2                 # perçage imprimé : Ø + 0,2 mm pour un pion collé
TRONCONS_MAX = 12


def _tient(solide) -> bool:
    m = vers_trimesh(solide)
    return any(evaluer_orientation(m, R)["tient_sur_plateau"] for R in ORIENTATIONS.values())


def _vers_axe_z(axe: int) -> np.ndarray:
    """Matrice (3×4) qui amène l'axe local `axe` sur Z (rotation propre)."""
    P = np.zeros((3, 4))
    autres = [i for i in range(3) if i != axe]
    P[0, autres[0]], P[1, autres[1]], P[2, axe] = 1.0, 1.0, 1.0
    if np.linalg.det(P[:, :3]) < 0:
        P[0, autres[0]] = -1.0
    return P


def _points_de_pions(section, d: float, paroi: float) -> list[tuple[float, float]]:
    """Un ou deux centres de pions dans la section du joint, chacun entouré d'au moins une paroi minimale, aussi
    écartés que possible (deux pions bloquent aussi la rotation autour de l'axe de coupe)."""
    from shapely.geometry import Polygon, MultiPolygon, LineString
    from shapely.ops import unary_union
    polys = [Polygon(q) for q in section.to_polygons() if len(q) >= 3]
    if not polys:
        return []
    aire = unary_union([q.buffer(0) for q in polys if q.area > 0] or [Polygon()])
    trous = [q for q in polys if q.exterior.is_ccw is False]
    zone = aire.buffer(-(d / 2.0 + paroi), join_style=1)
    if zone.is_empty:
        return []
    parts = list(zone.geoms) if isinstance(zone, MultiPolygon) else [zone]
    zone = max(parts, key=lambda g: g.area)
    x0, y0, x1, y1 = zone.bounds
    if x1 - x0 >= y1 - y0:
        coupe = LineString([((x0 + x1) / 2, y0 - 1), ((x0 + x1) / 2, y1 + 1)])
    else:
        coupe = LineString([(x0 - 1, (y0 + y1) / 2), (x1 + 1, (y0 + y1) / 2)])
    from shapely.ops import split
    moities = [g for g in split(zone, coupe).geoms if g.area > 0]
    pts = [g.representative_point() for g in moities] if len(moities) >= 2 else [zone.representative_point()]
    if len(pts) == 2 and pts[0].distance(pts[1]) < 2.5 * d:
        pts = [zone.representative_point()]
    return [(float(q.x), float(q.y)) for q in pts[:2]]


def tronconner(pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Une pièce imprimée plus grande que le plateau s'imprime en tronçons réels : coupes droites perpendiculaires à
    sa plus grande dimension, aussi peu nombreuses que possible, déplacées pour ne traverser ni perçage ni
    quincaillerie ; chaque joint est collé et centré par des pions ISO 8734 logés dans des perçages des deux tronçons
    (le plus gros pion que la section entoure d'une paroi minimale du procédé), ou simplement collé bout à bout
    quand la section est une paroi trop mince pour un pion. Les tronçons (`parametres["troncons"]`) sont ceux que le
    contrôle d'imprimabilité juge ; la pièce montée reste l'union des tronçons."""
    from application.engineering_assembly import manifold, volume
    m3 = manifold()
    bilan: dict[str, Any] = {}
    for p in pieces.values():
        if not _imprimee(p) or p.final is None or p.final.is_empty() or _tient(p.final):
            continue
        T = p.repere()
        Tinv = np.linalg.inv(T)
        loc = p.final.transform(Tinv[:3, :4])
        b = boite_englobante(loc)
        ext = b[1] - b[0]
        axe = int(np.argmax(ext))
        P = _vers_axe_z(axe)
        Pinv = np.linalg.inv(np.vstack([P, [0, 0, 0, 1]]))[:3, :4]
        z = loc.transform(P)                       # pièce couchée : l'axe de coupe est Z
        bz = boite_englobante(z)
        lo, hi = float(bz[0][2]), float(bz[1][2])
        usinages = p.usinages.transform(Tinv[:3, :4]).transform(P) if p.usinages is not None and not p.usinages.is_empty() else None
        autres = []                                # ce qui traverse la pièce (vis, inserts) : une coupe l'évite
        bp = boite_englobante(p.final)
        for q in pieces.values():
            if q.id == p.id or q.final is None or q.final.is_empty() or not q.est_quincaillerie:
                continue
            bq = boite_englobante(q.final)
            if np.all(bq[0] <= bp[1] + 0.5) and np.all(bq[1] >= bp[0] - 0.5):
                autres.append(q.final.transform(Tinv[:3, :4]).transform(P))
        genants = [g for g in ([usinages] if usinages is not None else []) + autres]
        paroi = float(normes.PROCEDES[p.procede]["paroi_min"])
        choix = None
        for n in range(2, TRONCONS_MAX + 1):
            pas = (hi - lo) / n
            coupes = []
            for k in range(1, n):
                c0 = lo + k * pas
                retenue = None
                for dz in sorted(np.linspace(-0.2 * pas, 0.2 * pas, 17), key=abs):
                    c = c0 + float(dz)
                    tranche = m3.Manifold.cube((1e4, 1e4, 2.0), True).translate((0.0, 0.0, c))
                    if all((g ^ tranche).is_empty() for g in genants):
                        retenue = c
                        break
                if retenue is None:
                    break
                coupes.append(retenue)
            if len(coupes) != n - 1:
                continue
            bornes = [lo - 1.0] + coupes + [hi + 1.0]
            morceaux = [z ^ m3.Manifold.cube((1e4, 1e4, bornes[k + 1] - bornes[k]), True).translate(
                (0.0, 0.0, (bornes[k] + bornes[k + 1]) / 2.0)) for k in range(n)]
            if any(mc.is_empty() or len(mc.decompose()) != 1 for mc in morceaux):
                continue
            if all(_tient(mc) for mc in morceaux):
                choix = (coupes, morceaux)
                break
        if choix is None:
            continue
        coupes, morceaux = choix
        joints = []
        for k, c in enumerate(coupes):
            section = z.slice(c)
            pion, centres = None, []
            for d in PIONS_ISO_8734:
                centres = _points_de_pions(section, d, paroi)
                prof = min(2.0 * d, 0.45 * min(c - (coupes[k - 1] if k else lo), (coupes[k + 1] if k + 1 < len(coupes) else hi) - c))
                if centres and prof >= 1.5 * d:
                    pion = (d, prof)
                    break
            if pion is None:
                joints.append({"coupe_mm": round(c - lo, 1), "assemblage": "collé bout à bout"})
                continue
            d, prof = pion
            trous = m3.Manifold.batch_boolean([m3.Manifold.cylinder(2 * prof, (d + JEU_PION_IMPRIME) / 2.0,
                                                                     (d + JEU_PION_IMPRIME) / 2.0, 32, True)
                                               .translate((x, y, c)) for x, y in centres], m3.OpType.Add)
            morceaux[k] = morceaux[k] - trous
            morceaux[k + 1] = morceaux[k + 1] - trous
            joints.append({"coupe_mm": round(c - lo, 1), "assemblage": "collé, centré par pions",
                           "pions": {"norme": "ISO 8734", "nombre": len(centres), "diametre_mm": d,
                                     "longueur_mm": float(2 * math.floor(prof)), "designation":
                                         f"ISO 8734 - {d:g} x {2 * math.floor(prof):g} - A - St"}})
        retour = T @ np.vstack([Pinv, [0, 0, 0, 1]])
        troncons = [mc.transform(retour[:3, :4]) for mc in morceaux]
        p.parametres = {**(p.parametres or {}), "troncons": troncons, "joints": joints}
        bilan[p.id] = {"troncons": len(troncons), "axe": "xyz"[axe], "longueur_mm": round(hi - lo, 1), "joints": joints}
    if bilan:
        decisions.append({"sujet": "fabrication", "decision": f"{len(bilan)} pièce(s) imprimée(s) en tronçons",
                          "raison": "plus grande(s) que le plateau "
                                    f"{PLATEAU_MM[0]:g}×{PLATEAU_MM[1]:g}×{PLATEAU_MM[2]:g} mm : "
                                    + " ; ".join(f"{k} en {v['troncons']} tronçons ("
                                                 + ", ".join(sorted({j['assemblage'] + (f" Ø{j['pions']['diametre_mm']:g} ×{j['pions']['nombre']}" if 'pions' in j else '') for j in v['joints']}))
                                                 + ")" for k, v in bilan.items())
                                    + " ; coupes hors perçages et quincaillerie"})
    return bilan


# --------------------------------------------------------------------------- véhicule à roues

GARDE_AU_SOL_MIN_MM = 5.0
ECART_APPUI_MAX_MM = 0.5


def roulage(pieces: dict[str, Piece], cg: np.ndarray | None) -> dict[str, Any]:
    """Un objet à roues roule si toutes ses roues touchent le même plan, que rien d'autre ne frotte au sol (garde au
    sol) et que le centre de gravité tombe dans le polygone des appuis."""
    roues = [p for p in pieces.values() if p.categorie == "roue" and p.final is not None]
    if len(roues) < 2:
        return {"ok": True, "applicable": False}
    bas_roues = {p.id: float(boite_englobante(p.final)[0][2]) for p in roues}
    sol = min(bas_roues.values())
    ids_roues = {p.id for p in roues}
    lies_aux_roues = set()
    for p in pieces.values():
        if p.est_quincaillerie and p.hote in ids_roues:
            lies_aux_roues.add(p.id)
    autres = [(p.id, float(boite_englobante(p.final)[0][2])) for p in pieces.values()
              if p.id not in ids_roues and p.id not in lies_aux_roues and p.final is not None]
    garde = min((z - sol for _, z in autres), default=float("inf"))
    frotte = sorted(pid for pid, z in autres if z - sol < GARDE_AU_SOL_MIN_MM)
    en_l_air = sorted(pid for pid, z in bas_roues.items() if z - sol > ECART_APPUI_MAX_MM)
    from shapely.geometry import MultiPoint, Point
    contacts = [np.asarray(p.centre, dtype=float)[:2] for p in roues if p.id not in en_l_air]
    marge = None
    if cg is not None and len(contacts) >= 3:
        poly = MultiPoint([tuple(c) for c in contacts]).convex_hull
        if poly.area > 0:
            q = Point(float(cg[0]), float(cg[1]))
            marge = poly.exterior.distance(q) * (1 if poly.contains(q) else -1)
    defauts = []
    if en_l_air:
        defauts.append("roue_en_l_air")
    if frotte:
        defauts.append("garde_au_sol")
    if marge is not None and marge <= 0:
        defauts.append("basculement")
    return {"ok": not defauts, "applicable": True, "defauts": defauts, "garde_au_sol_mm": round(garde, 1) if math.isfinite(garde) else None,
            "pieces_au_sol": frotte, "roues_en_l_air": {k: round(bas_roues[k] - sol, 1) for k in en_l_air},
            "marge_basculement_mm": None if marge is None else round(marge, 1),
            "seuils": {"garde_au_sol_min_mm": GARDE_AU_SOL_MIN_MM, "ecart_appui_max_mm": ECART_APPUI_MAX_MM}}
