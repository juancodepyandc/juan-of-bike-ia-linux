"""Voie nappe de la physique secondaire (`physique_nappe.py`) sur le pan cousu à deux bras du banc synthétique.

La nappe (treillis de particules, un os par particule, peau aux quatre plus proches) doit :
- être portée par l'ancêtre commun des deux bras ;
- ne plus suivre rigidement un membre éloigné ;
- ne pas s'étirer plus que la peau d'origine (contrat du juge, partie par partie) ;
- ne pas trembler ;
- produire, pour une livraison statique, un drapé au repos relu par l'instrument.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import physique_nappe as pn  # noqa: E402
import physique_secondaire as ps  # noqa: E402
from juge_3d import secondaire  # noqa: E402
from test_juge_3d_secondaire import cape_sur_deux_bras  # noqa: E402


def test_le_tirage_couvre_la_partie_au_pas_demande():
    rng = np.random.default_rng(0)
    pts = rng.uniform(0.0, 1.0, size=(4000, 3)) * np.array([1.0, 1.0, 0.0])
    tires = pn._tirage_le_plus_eloigne(pts, 0.1, 10_000)
    d = np.min(np.linalg.norm(pts[:, None] - pts[tires][None], axis=-1), axis=1)
    assert d.max() <= 0.1 + 1e-12
    # Les tirés sont espacés d'au moins le pas (tirage du plus éloigné).
    dd = np.linalg.norm(pts[tires][:, None] - pts[tires][None], axis=-1) + np.eye(len(tires)) * 9
    assert dd.min() > 0.1 - 1e-12


def test_un_pan_cousu_a_deux_bras_par_la_nappe(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "cape.glb")
    sortie = tmp_path / "cape_nappe.glb"
    rapport = ps.animer(source, sortie, voie="nappe")
    assert rapport["modifie"] is True, rapport.get("motif")
    partie = rapport["parties"][0]
    assert partie["nappe"]["porteur_commun"] == "os_2"
    assert partie["nappe"]["epingles"] >= 1 and partie["nappe"]["particules"] > partie["nappe"]["epingles"]
    avant, apres = rapport["avant"], rapport["apres"]
    assert apres["rigide_membre_eloigne"] < avant["rigide_membre_eloigne"]
    assert apres["etirement_p99"] <= avant["etirement_p99"] + 1e-6
    assert apres["inversions_excedent"] <= max(avant["inversions_excedent"], 0.0) + 0.05
    mesure = secondaire.mesurer(sortie)
    assert mesure["nombre_de_parties"] == 1
    assert mesure["parties"][0]["sommets"] == partie["sommets"]
    peau = secondaire.lire_peau(sortie)
    assert secondaire.secondaires(peau).sum() == rapport["ecriture"]["os_ajoutes"]


def test_une_livraison_statique_recoit_un_drape_par_la_nappe(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "statique.glb", battement=0.0)
    sortie = tmp_path / "statique_nappe.glb"
    rapport = ps.animer(source, sortie, voie="nappe")
    assert rapport["simulation"]["statique"] is True and rapport["simulation"]["voie"] == "nappe"
    assert rapport["modifie"] is True, rapport.get("motif")
    peau = secondaire.lire_peau(sortie)
    assert not peau["animations"]
