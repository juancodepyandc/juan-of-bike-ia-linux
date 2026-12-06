"""Passe StableMotion (stablemotion_nettoyage.py) : correspondance topologique, réécriture exacte, garde du jugement.

Squelette humanoïde de 22 articulations construit ici, aux noms neutres et à l'ordre mélangé : la correspondance
vers SMPL ne doit rien lire des noms. Le modèle n'est chargé que par le dernier test, sauté sans ses poids.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

import stablemotion_nettoyage as sn
import transfert_mouvement as tm

# (nom neutre, rôle SMPL, parent (nom), décalage) — Y haut, face +Z, gauche +X ; ordre du fichier mélangé
SQUELETTE = [
    ("b", "pelvis", None, (0.0, 0.95, 0.0)),
    ("r1", "r_hip", "b", (-0.09, -0.05, 0.0)), ("r2", "r_knee", "r1", (0.0, -0.4, 0.0)),
    ("r3", "r_ankle", "r2", (0.0, -0.4, 0.0)), ("r4", "r_foot", "r3", (0.0, -0.05, 0.12)),
    ("s1", "spine1", "b", (0.0, 0.1, 0.0)), ("s2", "spine2", "s1", (0.0, 0.14, 0.0)),
    ("s3", "spine3", "s2", (0.0, 0.06, 0.0)),
    ("gc", "l_collar", "s3", (0.07, 0.12, 0.0)), ("gs", "l_shoulder", "gc", (0.1, 0.03, 0.0)),
    ("ge", "l_elbow", "gs", (0.26, 0.0, 0.0)), ("gw", "l_wrist", "ge", (0.25, 0.0, 0.0)),
    ("n", "neck", "s3", (0.0, 0.21, 0.0)), ("h", "head", "n", (0.0, 0.09, 0.03)),
    ("dc", "r_collar", "s3", (-0.07, 0.12, 0.0)), ("ds", "r_shoulder", "dc", (-0.1, 0.03, 0.0)),
    ("de", "r_elbow", "ds", (-0.26, 0.0, 0.0)), ("dw", "r_wrist", "de", (-0.25, 0.0, 0.0)),
    ("l1", "l_hip", "b", (0.09, -0.05, 0.0)), ("l2", "l_knee", "l1", (0.0, -0.4, 0.0)),
    ("l3", "l_ankle", "l2", (0.0, -0.4, 0.0)), ("l4", "l_foot", "l3", (0.0, -0.05, 0.12)),
]
ROLES_SMPL = ["pelvis", "l_hip", "r_hip", "spine1", "l_knee", "r_knee", "spine2", "l_ankle", "r_ankle", "spine3",
              "l_foot", "r_foot", "neck", "l_collar", "r_collar", "head", "l_shoulder", "r_shoulder", "l_elbow",
              "r_elbow", "l_wrist", "r_wrist"]


def ecrire_bvh(chemin: Path, images: list[dict], pas: float = 0.05) -> Path:
    """`images` : {nom: (rz, ry, rx) degrés, "_racine": (x, y, z)} ; canaux Zrotation Yrotation Xrotation."""
    enfants = {n: [m for m, _, p, _ in SQUELETTE if p == n] for n, *_ in SQUELETTE}
    info = {n: o for n, _, _, o in SQUELETTE}
    ordre: list[str] = []
    lignes = ["HIERARCHY"]

    def bloc(n: str, prof: int) -> None:
        t = "\t" * prof
        racine = prof == 0
        lignes.append("%s%s %s" % (t, "ROOT" if racine else "JOINT", n))
        lignes.append(t + "{")
        lignes.append("%s\tOFFSET %.6f %.6f %.6f" % ((t,) + tuple(info[n])))
        lignes.append(t + ("\tCHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if racine
                           else "\tCHANNELS 3 Zrotation Yrotation Xrotation"))
        ordre.append(n)
        for e in enfants[n]:
            bloc(e, prof + 1)
        if not enfants[n]:
            lignes.extend([t + "\tEnd Site", t + "\t{", t + "\t\tOFFSET 0.000000 0.050000 0.000000", t + "\t}"])
        lignes.append(t + "}")

    bloc("b", 0)
    lignes += ["MOTION", "Frames: %d" % len(images), "Frame Time: %.6f" % pas]
    for im in images:
        v = []
        for n in ordre:
            if n == "b":
                v += list(im.get("_racine", (0.0, 0.0, 0.0)))
            v += list(im.get(n, (0.0, 0.0, 0.0)))
        lignes.append(" ".join("%.6f" % x for x in v))
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def _mouvement(n: int = 60, pas: float = 0.05) -> list[dict]:
    images = []
    for k in range(n):
        a = 25.0 * math.sin(2 * math.pi * 0.7 * k * pas)
        images.append({"_racine": (0.0, 0.0, 0.3 * k * pas), "l1": (0.0, 0.0, a), "r1": (0.0, 0.0, -a),
                       "l2": (0.0, 0.0, max(0.0, -a)), "r2": (0.0, 0.0, max(0.0, a)), "gs": (-a, 0.0, 0.0),
                       "ds": (a, 0.0, 0.0), "ge": (0.0, 20.0 + 0.3 * a, 0.0), "s2": (0.0, 0.2 * a, 0.0)})
    return images


def test_correspondance_par_la_topologie_et_la_geometrie(tmp_path):
    b = tm.lire_bvh(ecrire_bvh(tmp_path / "m.bvh", _mouvement(4)))
    repos = tm.cinematique_bvh(b)["positions_repos"]
    ordre, motif = sn.correspondance_smpl(list(b["parents"]), repos)
    assert motif is None
    role = {n: r for n, r, _, _ in SQUELETTE}
    assert [role[b["noms"][j]] for j in ordre] == ROLES_SMPL


def test_correspondance_refuse_un_squelette_qui_n_est_pas_smpl():
    ordre, motif = sn.correspondance_smpl([-1, 0, 1, 0, 3], np.zeros((5, 3)))
    assert ordre is None and "22" in motif


def test_reecriture_sur_le_squelette_exacte(tmp_path):
    src = ecrire_bvh(tmp_path / "m.bvh", _mouvement())
    b = tm.lire_bvh(src)
    cin = tm.cinematique_bvh(b)
    # inchangé : le BVH réécrit est le même mouvement
    sn.ecrire_sur_squelette(b, cin["rotations"], cin["positions"], cin["positions"], tmp_path / "id.bvh", 0.05)
    c1 = tm.cinematique_bvh(tm.lire_bvh(tmp_path / "id.bvh"))
    assert np.abs(c1["positions"] - cin["positions"]).max() < 1e-4
    assert np.abs(c1["rotations"] - cin["rotations"]).max() < 1e-3
    # positions voulues atteignables (même squelette, autre pose) : atteintes exactement
    autre = tm.cinematique_bvh(tm.lire_bvh(ecrire_bvh(tmp_path / "a.bvh", _mouvement()[::-1])))
    sn.ecrire_sur_squelette(b, cin["rotations"], cin["positions"], autre["positions"], tmp_path / "v.bvh", 0.05)
    c2 = tm.cinematique_bvh(tm.lire_bvh(tmp_path / "v.bvh"))
    assert np.abs(c2["positions"] - autre["positions"]).max() < 1e-3


def test_rotations_smpl_portent_chaque_segment_sur_sa_mesure():
    rng = np.random.default_rng(0)
    j = rng.normal(size=(24, 3)) * 0.2
    parents = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19, 20, 21]
    cible = np.cumsum(rng.normal(size=(5, 22, 3)), axis=0) * 0.05 + j[None, :22]
    g = sn.rotations_smpl(cible, j, parents)
    p = sn._cinematique(g, j, parents, cible[:, 0])
    for k in range(1, 22):
        if k in (1, 2, 3, 12, 13, 14):    # enfants d'un nœud à trois branches : alignement de Kabsch, non exact
            continue
        d1 = p[:, k] - p[:, parents[k]]
        d0 = cible[:, k] - cible[:, parents[k]]
        cos = np.sum(d1 * d0, -1) / np.linalg.norm(d1, axis=-1) / np.linalg.norm(d0, axis=-1)
        assert cos.min() > 1 - 1e-9, k


def test_un_saut_ecrase_est_un_refus():
    avant = {"francs": [], "penetration_max_sur_taille": 0.01, "tremblement": 0.01, "glissement_tailles_s": 0.05,
             "glissement_p95_tailles_s": 0.1, "saut_max_deg": 10.0, "temps_en_l_air": 0.2}
    mieux_au_sol = dict(avant, penetration_max_sur_taille=0.0, glissement_tailles_s=0.01, temps_en_l_air=0.1)
    assert any("saut écrasé" in x for x in sn._pire(avant, mieux_au_sol))
    assert sn._pire(avant, dict(avant, glissement_tailles_s=0.01)) == []
    assert sn._meilleur(avant, dict(avant, glissement_tailles_s=0.01))


@pytest.mark.skipif(not (sn.STABLEMOTION / sn.POINT_DE_CONTROLE).is_file(), reason="poids StableMotion absents")
def test_aller_retour_sans_diffusion_rend_le_clip(tmp_path):
    src = ecrire_bvh(tmp_path / "m.bvh", _mouvement(130))
    b = tm.lire_bvh(src)
    cin = tm.cinematique_bvh(b)
    r = sn.reparer_positions(cin["positions"], list(b["parents"]), cin["positions_repos"], sn.Modele("cpu"),
                             sans_diffusion=True)
    assert r["ok"] and r["fenetres"] == 2
    h = np.ptp(cin["positions_repos"][:, 1])
    assert np.abs(r["positions"] - cin["positions"]).max() / h < 1e-3
