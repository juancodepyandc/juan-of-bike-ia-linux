"""Mettre un GLB à la cote réelle demandée : exact, sans toucher à la géométrie, rejouable."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import echelle_reelle  # noqa: E402
from juge_3d import verdict  # noqa: E402
from monde import glb_lecture  # noqa: E402
from test_fragments_flottants import _ecrire, _sphere  # noqa: E402

VIDE = {"schema": "x", "ratchet_level": 0, "seuils": {}, "echantillons": {}, "historique": []}


def _pave(tmp_path, nom="objet.glb"):
    s, f = _sphere(1.0, (0, 0, 0), 12, 24)
    s = s * np.array([0.5, 1.5, 0.25])            # largeur 1, hauteur 3, profondeur 0,5
    return _ecrire(tmp_path / nom, [[(s, f)]])


@pytest.mark.parametrize("cote,axe,valeur", [({"hauteur": 0.15}, 1, 0.15), ({"largeur": 0.20}, 0, 0.20),
                                              ({"profondeur": 2.0}, 2, 2.0), ({"plus_grande": 0.12}, 1, 0.12)])
def test_la_cote_demandee_est_obtenue_sur_son_axe(tmp_path, cote, axe, valeur):
    fichier = _pave(tmp_path)
    positions = glb_lecture.accesseur(*glb_lecture.lire(fichier), 0).copy()
    rapport = echelle_reelle.appliquer(fichier, cote)
    assert rapport["modifie"] is True and rapport["apres_m"] == pytest.approx(valeur, rel=1e-4)
    assert echelle_reelle.etendue(fichier)[axe] == pytest.approx(valeur, rel=1e-4)
    # proportions conservées, géométrie du fichier intacte : seule la scène porte l'échelle
    apres = echelle_reelle.etendue(fichier)
    assert apres[1] / apres[0] == pytest.approx(3.0, rel=1e-3)
    assert np.array_equal(glb_lecture.accesseur(*glb_lecture.lire(fichier), 0), positions)


def test_rejouer_ne_cumule_pas_les_noeuds_d_echelle(tmp_path):
    fichier = _pave(tmp_path)
    echelle_reelle.appliquer(fichier, {"hauteur": 0.15})
    rapport = echelle_reelle.appliquer(fichier, {"hauteur": 0.15})
    assert rapport["modifie"] is False and "déjà" in rapport["motif"]
    echelle_reelle.appliquer(fichier, {"hauteur": 0.30})
    gltf, _ = glb_lecture.lire(fichier)
    assert [n.get("name") for n in gltf["nodes"]].count(echelle_reelle.NOEUD) == 1
    assert echelle_reelle.etendue(fichier)[1] == pytest.approx(0.30, rel=1e-4)


def test_le_juge_tient_l_echelle_apres_la_mise_a_la_cote(tmp_path):
    fichier = _pave(tmp_path)
    avant = verdict.juger(fichier, ["echelle_reelle"], contexte={"cote_m": {"hauteur": 0.15}}, etat_seuils=VIDE)
    assert avant["verdict"] == "refuse"
    echelle_reelle.appliquer(fichier, {"hauteur": 0.15})
    apres = verdict.juger(fichier, ["echelle_reelle"], contexte={"cote_m": {"hauteur": 0.15}}, etat_seuils=VIDE)
    assert apres["verdict"] == "accepte", verdict.resume(apres)


def test_ce_qui_ne_se_met_pas_a_l_echelle_est_dit(tmp_path):
    fichier = _pave(tmp_path)
    octets = fichier.read_bytes()
    assert "une seule cote" in echelle_reelle.appliquer(fichier, {})["motif"]
    assert "positive" in echelle_reelle.appliquer(fichier, {"hauteur": 0})["motif"]
    assert echelle_reelle.appliquer(tmp_path / "absent.glb", {"hauteur": 1})["modifie"] is False
    assert fichier.read_bytes() == octets
    sortie = tmp_path / "copie.glb"
    rapport = echelle_reelle.appliquer(fichier, {"hauteur": 0.15}, sortie)
    assert rapport["sortie"] == str(sortie) and fichier.read_bytes() == octets      # l'entrée n'est pas touchée
