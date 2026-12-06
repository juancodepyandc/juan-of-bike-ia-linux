"""Appuis plantés (appuis_mouvement.py) : un pied qui glisse pendant son appui est planté, rien d'autre ne bouge.

Squelette et écrivain de BVH du test du juge (test_juge_3d_source_mouvement) : aucun modèle n'est chargé.
"""
from __future__ import annotations

import math

import numpy as np

import appuis_mouvement as am
import transfert_mouvement as tm
from juge_3d import source_mouvement as sm

from test_juge_3d_source_mouvement import NOMS, ecrire_bvh, mouvement_lisse


def _debout_qui_glisse(n: int = 120, pas: float = 1.0 / 30.0, glisse_m: float = 0.25) -> list[dict]:
    """Debout, pieds au sol, bras qui se balancent ; la racine glisse de `glisse_m` sur le clip sans que les jambes ne
    compensent : les deux pieds au sol glissent de la vitesse de la racine (le défaut des générateurs)."""
    images = mouvement_lisse(n=n, pas=pas)
    for k, im in enumerate(images):
        im["_racine"] = (glisse_m * k / (n - 1), -0.03, 0.0)
        for nom in ("LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg"):
            im[nom] = (0.0, 0.0, 0.0)
        im["LeftLeg"] = (0.0, 0.0, 12.0)
        im["RightLeg"] = (0.0, 0.0, 12.0)
        im["LeftUpLeg"] = (0.0, 0.0, -6.0)
        im["RightUpLeg"] = (0.0, 0.0, -6.0)
    return images


def _sans_jambes(n: int = 90) -> list[dict]:
    images = mouvement_lisse(n=n)
    for im in images:
        for nom in ("LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg"):
            im[nom] = (0.0, 0.0, 0.0)
    return images


def test_chaine_d_appui_reconnue_par_la_structure(tmp_path):
    b = tm.lire_bvh(ecrire_bvh(tmp_path / "s.bvh", mouvement_lisse(n=4)))
    repos = tm.cinematique_bvh(b)["positions_repos"]
    pied = NOMS.index("LeftFoot")
    h, k, a = am.chaine_d_appui(pied, b["parents"], repos)
    assert [NOMS[h], NOMS[k], NOMS[a]] == ["LeftUpLeg", "LeftLeg", "LeftFoot"]
    assert am.chaine_d_appui(NOMS.index("Hips"), b["parents"], repos) is None


def test_glissement_reduit_et_reste_du_corps_intact(tmp_path):
    src = ecrire_bvh(tmp_path / "glisse.bvh", _debout_qui_glisse())
    avant = sm.mesurer(src)
    r = am.nettoyer_appuis(src, tmp_path / "plante.bvh")
    assert r["fait"], r["motif"]
    assert r["verrous"] >= 1 and set(r["appuis"]) >= {"LeftFoot", "RightFoot"}
    g0 = avant["mesures"]["sol"]["glissement"]["vitesse_moyenne_tailles_s"]
    g1 = r["apres"]["glissement_tailles_s"]
    assert g1 < 0.5 * g0, (g0, g1)
    assert r["ecart_hors_membres_max_sur_taille"] <= r["descente_bassin_max_sur_taille"] + 1e-6
    assert r["rotation_monde_des_pieds_gardee"]
    assert r["adopte"], r["motif"]
    # longueurs d'os exactes et aucun saut ajouté
    b = tm.lire_bvh(tmp_path / "plante.bvh")
    p = tm.cinematique_bvh(b)["positions"]
    for j, q in enumerate(b["parents"]):
        if q >= 0:
            assert np.allclose(np.linalg.norm(p[:, j] - p[:, q], axis=1), np.linalg.norm(b["decalages"][j]), atol=1e-4)
    assert not r["apres"]["francs"]


def test_mouvement_sans_glissement_presque_inchange(tmp_path):
    src = ecrire_bvh(tmp_path / "bras.bvh", _sans_jambes())
    r = am.nettoyer_appuis(src, tmp_path / "bras_plante.bvh")
    if r["fait"]:
        assert r["ecart_membres_max_sur_taille"] < 0.01 and r["adopte"]


def test_corps_qui_coule_est_releve_avant_le_verrou(tmp_path):
    images = _debout_qui_glisse(glisse_m=0.0)
    for k, im in enumerate(images):
        x, y, z = im["_racine"]
        im["_racine"] = (x, y - 0.15 * k / (len(images) - 1), z)      # le corps s'enfonce de 15 cm sur le clip
    src = ecrire_bvh(tmp_path / "coule.bvh", images)
    avant = sm.mesurer(src)
    assert "derive_verticale" in {d["type"] for d in avant["defauts"]}
    r = am.nettoyer_appuis(src, tmp_path / "releve.bvh")
    assert r["derive_du_sol"]["corrigee"] and r["fait"]
    assert "derive_verticale" not in r["apres"]["francs"], r["apres"]
    assert r["adopte"], r["motif"]


def test_banc_ecarte_la_convention_de_comparaison(tmp_path):
    """La convention transposée (« _rotations_t ») n'est pas un candidat : le banc ne la passe pas."""
    d = tmp_path / "src"
    d.mkdir()
    ecrire_bvh(d / "x_rotations.bvh", mouvement_lisse(n=30))
    ecrire_bvh(d / "x_rotations_t.bvh", mouvement_lisse(n=30))
    b = am.banc(d, tmp_path / "sortie")
    assert b["fichiers"] == 1


def _sauts(n: int = 120, pas: float = 1.0 / 30.0) -> list[dict]:
    """Debout, puis des sauts sur place : la racine monte en parabole de 25 cm, le corps passe ~60 % du clip en l'air ;
    aux appuis, la racine tremble verticalement de ±8 mm (pieds qui s'enfoncent et flottent, défaut des générateurs)."""
    images = _debout_qui_glisse(n=n, pas=pas, glisse_m=0.0)
    periode = 30
    for k, im in enumerate(images):
        x, y, z = im["_racine"]
        phase = k % periode
        vol = 0.25 * math.sin(math.pi * (phase - 12) / 18) if phase >= 12 else 0.0
        bruit = 0.008 * math.sin(2.3 * k) if phase < 12 else 0.0
        im["_racine"] = (x, y + vol + bruit, z)
    return images


def test_sol_d_un_clip_de_sauts_aux_appuis_et_non_en_l_air(tmp_path):
    src = ecrire_bvh(tmp_path / "sauts.bvh", _sauts())
    b = tm.lire_bvh(src)
    c = tm.cinematique_bvh(b)
    pos = c["positions"]
    h = float(np.ptp(c["positions_repos"] @ am.HAUT))
    bas = (pos @ am.HAUT).min(axis=1)
    sol = sm.hauteur_du_sol(pos, float(b["pas_s"]), h)
    # le sol est à la hauteur des pieds posés (au tremblement près), pas à la médiane de tout le clip (en l'air)
    assert sol < float(np.median(bas)) - 0.02
    assert abs(sol - float(np.percentile(bas, 20))) < 0.012


def test_appuis_poses_sur_le_sol_sans_enfoncement_residuel(tmp_path):
    src = ecrire_bvh(tmp_path / "sauts.bvh", _sauts())
    r = am.nettoyer_appuis(src, tmp_path / "sauts_poses.bvh")
    assert r["fait"] and r["adopte"], r["motif"]
    assert r["avant"]["penetration_max_sur_taille"] > 0.003
    assert r["apres"]["penetration_max_sur_taille"] < 0.1 * r["avant"]["penetration_max_sur_taille"], r["apres"]
    assert r["essais_de_pose"] and r["lissage_contact"] is not None
    # les sauts ne sont pas aplatis : la racine monte autant qu'avant
    p0 = tm.cinematique_bvh(tm.lire_bvh(src))["positions"]
    p1 = tm.cinematique_bvh(tm.lire_bvh(tmp_path / "sauts_poses.bvh"))["positions"]
    racine = tm.lire_bvh(src)["parents"].index(-1)
    assert abs(np.ptp(p1[:, racine, 1]) - np.ptp(p0[:, racine, 1])) < 0.03
