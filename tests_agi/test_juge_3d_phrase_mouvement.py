"""Juge texte↔mouvement (juge_3d/phrase_mouvement.py) : faux évaluateur injecté, aucun modèle chargé."""
from __future__ import annotations

import numpy as np

from juge_3d import phrase_mouvement as pm


class FauxEvaluateur:
    """Plonge chaque mouvement et chaque phrase sur un vecteur choisi : la phrase k et le mouvement k coïncident."""
    nom = "faux"

    def __init__(self, ordre_mouvements, ordre_textes, disponible=True):
        self.m, self.t, self.ok = ordre_mouvements, ordre_textes, disponible

    def disponible(self):
        return (True, "") if self.ok else (False, "absent")

    def plonger(self, mouvements, textes):
        base = np.eye(8)
        return {"ok": True, "mouvements": {i: base[self.m[i]].tolist() for i in mouvements},
                "textes": [base[self.t[x]].tolist() for x in textes], "jetons": [[x] for x in textes],
                "images_utilisees": {i: 40 for i in mouvements}}


def _bvh_gabarit(chemin, n=50, pas=1 / 30):
    """BVH au gabarit de MoMask (22 articulations), immobile."""
    lignes = ["HIERARCHY"]
    for k, nom in enumerate(pm.GABARIT):
        lignes += ["%s %s" % ("ROOT" if k == 0 else "JOINT", nom), "{", "OFFSET 0 %f 0" % (1.0 if k == 0 else 0.05),
                   "CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if k == 0
                   else "CHANNELS 3 Zrotation Yrotation Xrotation"]
    lignes += ["End Site", "{", "OFFSET 0 0.05 0", "}"] + ["}"] * len(pm.GABARIT)
    largeur = 6 + 3 * (len(pm.GABARIT) - 1)
    lignes += ["MOTION", "Frames: %d" % n, "Frame Time: %f" % pas]
    lignes += [" ".join(["0"] * largeur)] * n
    chemin.write_text("\n".join(lignes) + "\n")
    return chemin


def test_positions_au_gabarit_et_reechantillonnage(tmp_path):
    pos, limites = pm.positions_humanml3d(_bvh_gabarit(tmp_path / "a.bvh", n=60))
    assert pos.shape[1:] == (22, 3) and abs(len(pos) - 40) <= 1
    assert any("rééchantillonné" in x for x in limites)


def test_squelette_hors_gabarit_non_mesurable(tmp_path):
    from test_juge_3d_source_mouvement import ecrire_bvh, mouvement_lisse
    b = ecrire_bvh(tmp_path / "x.bvh", mouvement_lisse(n=10))
    r = pm.mesurer({"x": b}, ["a person walks"], FauxEvaluateur({"x": 0}, {"a person walks": 0}))
    assert not r["mesurable"] and "gabarit" in r["non_mesurables"]["x"]


def test_fiabilite_separe_et_classe(tmp_path):
    ids = ["d%d" % k for k in range(5)]
    bvhs = {d: _bvh_gabarit(tmp_path / (d + ".bvh")) for d in ids}
    textes = {d: "phrase %d" % k for k, d in enumerate(ids)}
    juste = FauxEvaluateur({d: k for k, d in enumerate(ids)}, {textes[d]: k for k, d in enumerate(ids)})
    f = pm.fiabilite(bvhs, textes, juste)
    assert f["separe"] and f["rangs_1"] == 5, f["motif"]
    aveugle = FauxEvaluateur({d: 7 for d in ids}, {textes[d]: k for k, d in enumerate(ids)})
    g = pm.fiabilite(bvhs, textes, aveugle)
    assert not g["separe"]
    c = pm.classer_par_la_phrase({"bon": bvhs["d1"], "mauvais": bvhs["d2"]}, "phrase 1",
                                 FauxEvaluateur({"bon": 1, "mauvais": 2}, {"phrase 1": 1}))
    assert c["rang"] == {"bon": 1, "mauvais": 2}


def test_evaluateur_absent_le_dit(tmp_path):
    r = pm.mesurer({"a": _bvh_gabarit(tmp_path / "a.bvh")}, ["x"], FauxEvaluateur({}, {}, disponible=False))
    assert not r["mesurable"] and r["motif"] == "absent"
