"""Physique secondaire (`physique_secondaire.py`) — réponses connues, puis un pan cousu à deux bras.

1. Pendule simple : la période mesurée de la simulation XPBD contre la théorie 2π·√(L/g)·(1 + θ₀²/16).
2. Chaîne posée à l'horizontale qui retombe sous la gravité : elle pend sous son attache sans s'étirer.
3. Collision : une chaîne qui tombe sur une capsule ne la traverse pas (et la traverse sans elle).
4. Pan cousu aux deux bras (le défaut du banc du 21/11/2026) : porté par l'ancêtre commun des bras, il ne suit
   plus rigidement un membre éloigné, il bouge sous un porteur immobile (retard déclaré non mesurable), sans
   tremblement, et le fichier n'est remplacé que si la mesure le dit.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import physique_secondaire as ps  # noqa: E402
from juge_3d import secondaire  # noqa: E402
from test_juge_3d_secondaire import cape_sur_deux_bras  # noqa: E402

CADENCE = 30.0
H = 1.0 / (CADENCE * ps.SOUS_PAS)
# Matière idéale du pendule : flexion et traînée négligeables (c → 0, masse surfacique très grande).
SANS_FLEXION_NI_AIR = {"longueur_de_flexion": 1e-4, "masse_surfacique": 1e3, "allongement_admissible": 0.0}


def _chaine(positions, matiere, aire=0.01):
    s = ps.Systeme()
    positions = np.asarray(positions, float)
    s.ajouter_chaine(positions, np.r_[0.0, np.full(len(positions) - 1, aire)], 0, matiere)
    s.figer()
    return s


def _fixe(duree):
    """Porteur immobile : (T_sous, 1, 4, 4)."""
    return np.tile(np.eye(4), (int(round(duree / H)) + 1, 1, 1, 1))


def _passages(x, cadence=CADENCE):
    """Instants des passages montants par zéro (interpolation linéaire)."""
    i = np.flatnonzero((x[:-1] < 0) & (x[1:] >= 0))
    return (i + x[i] / (x[i] - x[i + 1])) / cadence


def test_le_pendule_simple_bat_a_la_periode_theorique():
    longueur, theta0 = 0.5, 0.15
    s = _chaine([(0, 0, 0), (longueur * math.sin(theta0), -longueur * math.cos(theta0), 0)], SANS_FLEXION_NI_AIR)
    x = ps.simuler(s, _fixe(8.0), None, H, 0)
    passages = _passages(x[:, 1, 0])
    mesuree = float(np.mean(np.diff(passages)))
    theorie = 2 * math.pi * math.sqrt(longueur / ps.GRAVITE) * (1 + theta0 ** 2 / 16)
    assert len(passages) >= 4
    assert abs(mesuree / theorie - 1) < 0.01
    # La longueur du fil est tenue (inextensibilité) et l'amplitude ne s'effondre pas (pas d'amortissement
    # numérique massif).
    assert np.abs(np.linalg.norm(x[:, 1] - x[:, 0], axis=1) / longueur - 1).max() < 1e-3
    fin = x[-int(2 * CADENCE):, 1, 0]
    assert fin.max() > 0.8 * longueur * math.sin(theta0)


def test_une_chaine_horizontale_retombe_et_pend_sous_son_attache():
    longueur, segments = 0.6, 6
    tissu = ps.parametres_matiere("tissu", {"largeur": 0.3})
    s = _chaine([(longueur * k / segments, 0, 0) for k in range(segments + 1)], tissu)
    x = ps.simuler(s, _fixe(6.0), None, H, 0)
    bout = x[-int(CADENCE):, -1]
    # En moyenne sur la dernière seconde, le bout pend sous l'attache à presque toute la longueur.
    assert bout[:, 1].mean() < -0.9 * longueur
    assert abs(bout[:, 0].mean()) < 0.15 * longueur
    # Aucun segment ne s'étire au-delà de l'allongement admissible du tissu.
    l = np.linalg.norm(np.diff(x, axis=1), axis=-1)
    assert np.abs(l / (longueur / segments) - 1).max() < tissu["allongement_admissible"]
    assert np.isfinite(x).all()


def test_une_chaine_qui_tombe_sur_une_capsule_ne_la_traverse_pas():
    longueur, segments, rayon = 0.6, 6, 0.08
    tissu = ps.parametres_matiere("tissu", {"largeur": 0.3})
    s = _chaine([(longueur * k / segments, 0, 0) for k in range(segments + 1)], tissu)
    k = _fixe(3.0)
    # Capsule horizontale (axe z) sous le milieu de la chaîne : son dessus à 4 cm sous la chaîne.
    a = np.tile([[0.3, -0.12, -0.5]], (len(k), 1, 1))
    b = np.tile([[0.3, -0.12, 0.5]], (len(k), 1, 1))
    caps = {"a": a, "b": b, "rayon": np.full((len(s.repos), 1), rayon)}
    avec = ps.simuler(s, k, caps, H, 0)
    sans = ps.simuler(s, k, None, H, 0)

    def distance(x):
        return np.linalg.norm((x - np.array([0.3, -0.12, 0.0]))[..., :2], axis=-1)

    assert distance(avec[:, 1:]).min() > rayon - 1e-6
    assert distance(sans[:, 1:]).min() < 0.5 * rayon


def test_l_arc_le_plus_court_porte_une_direction_sur_une_autre_sans_torsion():
    rng = np.random.default_rng(3)
    a, b = rng.normal(size=(20, 3)), rng.normal(size=(20, 3))
    r = ps.arc_le_plus_court(a, b)
    a_n, b_n = a / np.linalg.norm(a, axis=1, keepdims=True), b / np.linalg.norm(b, axis=1, keepdims=True)
    assert np.allclose(np.einsum("nij,nj->ni", r, a_n), b_n, atol=1e-9)
    assert np.allclose(np.linalg.det(r), 1.0)
    # L'axe a × b est fixe : aucune rotation propre autour d'un autre axe.
    axe = np.cross(a_n, b_n)
    assert np.allclose(np.einsum("nij,nj->ni", r, axe), axe, atol=1e-9)
    # Directions opposées : un demi-tour.
    r2 = ps.arc_le_plus_court(np.array([[1.0, 0, 0]]), np.array([[-1.0, 0, 0]]))
    assert np.allclose(r2[0] @ [1, 0, 0], [-1, 0, 0])


def test_un_pan_cousu_a_deux_bras_est_rendu_a_leur_ancetre_commun_et_prend_du_retard(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "cape.glb")
    sortie = tmp_path / "cape_secondaire.glb"
    rapport = ps.animer(source, sortie, voie="chaines")
    assert rapport["modifie"] is True, rapport.get("motif")
    partie = rapport["parties"][0]
    # Les deux bras sont des membres éloignés : la partie est portée par leur ancêtre commun (la poitrine).
    assert partie["chaines"]["porteur_commun"] == "os_2"
    assert partie["chaines"]["porteurs"] == ["os_2"]
    assert partie["matiere"]["matiere"] == "tissu" and partie["matiere"]["lue"] is False
    avant, apres = rapport["avant"], rapport["apres"]
    assert avant["rigide_membre_eloigne"] > 0.0
    assert apres["rigide_membre_eloigne"] < avant["rigide_membre_eloigne"]
    # La poitrine qui porte désormais la cape est immobile dans ce clip (seuls les bras battent) : le retard sur le
    # porteur n'est pas mesurable et l'instrument le dit au lieu de rendre 0. Le mouvement secondaire se voit
    # ailleurs : la partie s'écarte de son suivi rigide et bouge encore (poussée par les bras) sous un porteur fixe.
    clip = rapport["mesure_apres"]["parties"][0]["clips"][0]
    assert clip["retard"]["retard_s"] is None and "immobile" in clip["retard"]["motif"]
    assert clip["retard"]["ecart_au_suivi_rigide_relatif"] > 0.01
    assert clip["energie"]["vitesse_max"] > 0.0
    assert apres["inversions_excedent"] <= avant["inversions_excedent"] + 0.05
    # Le fichier écrit est relu par l'instrument : mêmes parties, poids qui ne mêlent plus deux membres.
    mesure = secondaire.mesurer(sortie)
    assert mesure["nombre_de_parties"] == 1
    assert mesure["parties"][0]["part_membres_eloignes"] < secondaire.MELANGE_SUSPECT
    assert mesure["parties"][0]["sommets"] == partie["sommets"]
    # La source n'est pas touchée quand une sortie est donnée.
    assert secondaire.secondaires(secondaire.lire_peau(source)).sum() == 0
    # Une seconde passe ne rajoute rien.
    deuxieme = ps.animer(sortie, tmp_path / "encore.glb")
    assert deuxieme["modifie"] is False and "déjà des os" in deuxieme["motif"]


def test_un_corps_sans_partie_libre_est_laisse_tel_quel_et_le_dit(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "sans.glb", avec_cape=False)
    octets = source.read_bytes()
    rapport = ps.animer(source)
    assert rapport["modifie"] is False
    assert rapport["motif"].startswith("aucune partie libre")
    assert source.read_bytes() == octets


def test_une_livraison_statique_recoit_un_drape_au_repos(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "statique.glb", battement=0.0)
    sortie = tmp_path / "statique_drape.glb"
    rapport = ps.animer(source, sortie)
    assert rapport["simulation"]["statique"] is True
    assert rapport["modifie"] is True, rapport.get("motif")
    peau = secondaire.lire_peau(sortie)
    assert secondaire.secondaires(peau).sum() == rapport["ecriture"]["os_ajoutes"]
    assert not peau["animations"]


def test_un_fichier_qui_n_est_pas_un_glb_est_refuse_avec_son_motif(tmp_path):
    chemin = tmp_path / "rien.obj"
    chemin.write_text("v 0 0 0\n")
    rapport = ps.animer(chemin)
    assert rapport["modifie"] is False and "GLB" in rapport["motif"]
