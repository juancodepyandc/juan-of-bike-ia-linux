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


def _epaisseurs(p: Piece, mesh, n: int = 600) -> np.ndarray:
    """Épaisseur locale mesurée par rayons : depuis des points de la surface, vers l'intérieur, distance à la sortie."""
    solide = p.final
    if solide is None or len(mesh.faces) == 0:
        return np.array([])
    pts, fid = mesh.sample(n, return_index=True, seed=7) if "seed" in mesh.sample.__code__.co_varnames else \
        mesh.sample(n, return_index=True)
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
    res = [imprimabilite_piece(p) for p in pieces.values() if _imprimee(p) and p.final is not None]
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
