"""Lecture réelle du run n° 3 (modèle local) : quatre bras écrits en deux paires, supports posés sur une paire.

Lois générales exercées, sans valeur propre au drone :
- motif polaire réparti par angle sur les exemplaires de plusieurs pièces répétées ;
- motif polaire posé contre un flanc : rayonne sur la face (ses exemplaires ne s'empilent pas) ;
- rayon intérieur calculé sur TOUTES les pièces qui rayonnent autour du même centre ;
- pièce rayonnante qui démarre hors de l'empreinte d'une pièce centrée sur la même face ;
- motif de trous d'un composant tourné à l'écart des autres appuis de la pièce qui le porte ;
- refus lisible quand deux pièces répétées en nombres différents sont reliées.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

import numpy as np  # noqa: E402

from application.engineering_assembly import (ErreurConception, boite_englobante, decomposer_contenants,  # noqa: E402
                                              developper_motifs, normaliser, placer, vers_trimesh)
from application.engineering_assembly_pipeline import concevoir, verifier_fidele  # noqa: E402

DONNEES = json.loads((Path(__file__).parent / "fixtures" / "lecture_drone_run3_paires_de_bras.json").read_text(encoding="utf-8"))
DEMANDE, LECTURE = DONNEES["demande"], DONNEES["lecture"]


def _corrigee():
    """La correction que le refus demande au modèle : une désignation d'hélice qui concorde avec ses 100 mm."""
    lecture = copy.deepcopy(LECTURE)
    for p in lecture["pieces"]:
        if p.get("nom") == "helice_1":
            p["reference"] = "4045"
    return lecture


def _place(lecture):
    decisions: list = []
    g = decomposer_contenants(developper_motifs(normaliser(copy.deepcopy(lecture)), decisions), decisions)
    return g, placer(g, decisions), decisions


def _angle(solide) -> float:
    v = vers_trimesh(solide).vertices[:, :2].mean(axis=0)
    return float(np.degrees(np.arctan2(v[1], v[0])))


def test_supports_repartis_par_angle_sur_les_deux_paires_de_bras():
    decisions: list = []
    g = developper_motifs(normaliser(copy.deepcopy(LECTURE)), decisions)
    pieces = {p["id"]: p for p in g["pieces"]}
    hotes = [pieces[f"support_moteur_{k}"]["position"]["par_rapport_a"] for k in range(1, 5)]
    assert sorted(hotes) == ["bras_arriere_droite_1", "bras_arriere_droite_2", "bras_avant_gauche_1", "bras_avant_gauche_2"]
    for k, h in enumerate(hotes, 1):
        assert pieces[h]["_motif_angle"] % 360 == pytest.approx((45 + 90 * (k - 1)) % 360)
    liens = [l["entre"] for l in g["liaisons"] if "support_moteur" in l["id"] and "bras" in l["id"]]
    assert sorted(liens) == sorted([[h, f"support_moteur_{k}"] for k, h in enumerate(hotes, 1)])
    assert any("répartis par angle" in d["decision"] for d in decisions)


def test_quatre_bras_distincts_hors_de_la_batterie():
    _, pieces, decisions = _place(_corrigee())
    bras = [p for k, p in pieces.items() if k.startswith("bras_")]
    assert sorted(round(_angle(p.solide)) % 360 for p in bras) == [45, 135, 225, 315]
    for i, a in enumerate(bras):
        for b in bras[i + 1:]:
            assert (a.solide ^ b.solide).volume() < 0.01
    batterie = boite_englobante(pieces["batterie_lipo_1300mah"].solide)
    chassis = boite_englobante(pieces["chassis_central"].solide)
    assert batterie[0][2] == pytest.approx(chassis[1][2])            # restée sur le dessus, comme lue
    for p in bras:
        assert (p.solide ^ pieces["batterie_lipo_1300mah"].solide).volume() < 0.01
        assert np.linalg.norm(vers_trimesh(p.solide).vertices[:, :2], axis=1).max() == pytest.approx(180.0, abs=0.5)
    texte = json.dumps(decisions, ensure_ascii=False)
    assert "rayonne sur le dessus" in texte and "les 4 pièces se chevaucheraient" in texte and "hors de son empreinte" in texte


def test_seule_la_contradiction_de_taille_revient_au_modele():
    """Sans taille dans la demande, la désignation « 10x4.5 » fait foi (tailles_des_designations, 05/12) : la lecture
    réelle du run 3 passe telle quelle. Avec une taille dans la demande, seule la contradiction revient."""
    assert verifier_fidele(DEMANDE)(copy.deepcopy(LECTURE)) is None
    assert verifier_fidele(DEMANDE + " et des hélices de 10 pouces")(copy.deepcopy(LECTURE)) == (
        "la taille « 10x4.5 » de helice_1 annonce un diamètre de 254 mm mais dimensions_mm en donne 100 : accorde le "
        "diamètre à la taille (ou la taille au diamètre), puis place les supports en conséquence")
    assert verifier_fidele(DEMANDE)(_corrigee()) is None


def test_lecture_corrigee_concue_conforme_motif_moteur_hors_du_bras(tmp_path):
    rapport = concevoir(_corrigee(), tmp_path, demande=DEMANDE, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}


def test_motifs_de_tailles_differentes_refus_lisible():
    lecture = copy.deepcopy(LECTURE)
    for p in lecture["pieces"]:
        if p.get("nom") == "support_moteur":
            p["motif"] = {"type": "polaire", "nombre": 4, "angle_depart_deg": 0}   # angles hors des bras
    with pytest.raises(ErreurConception, match=r"nombres différents \(.*: 2, .*: 4\).*même nombre"):
        developper_motifs(normaliser(lecture), [])
