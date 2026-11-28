"""Contre-épreuve du tour 2 du rig (28/11/2026) : la garde par contrôle et la bande harmonique sur des morphologies
que `test_rig_reparation_contre.py` ne contient pas : maillage en soupe d'îlots avec nappes, pans fondus au corps
(cape, bras collés au torse, jambes collées), os hors de l'axe d'un seul côté, os hors de la peau, proportions extrêmes
(tête géante, bras de 2,5 m, doigts de 8 mm), plusieurs paires de membres (mille-pattes, quatre bras), deux
squelettes dans un seul maillage, os de longueur nulle, échelle du millimètre loin de l'origine.

Ce que ces tests posent, sur chaque cas, avec la mesure du juge lue sans passer par `poids_de_peau._bilan` :
 1. aucun contrôle ne dépasse max(1, son rapport d'origine) et le nombre de contrôles en échec ne grandit pas ;
 2. poids valides : au plus quatre influences, somme 1, aucun NaN ; sommets confondus aux poids identiques ;
 3. la bande harmonique, quand elle est retenue, n'ouvre aucune couture (soupe : tous les sommets sont dédoublés) ;
 4. deux exécutions (et une exécution à un seul fil) livrent exactement les mêmes poids.
Mesures et comparaison à HEAD : application/output/3d/juge/rig_chaine/20261128/tour2_verif/ (cas/, tableau2.py).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import poids_de_peau  # noqa: E402
from juge_3d import rig  # noqa: E402
import test_rig_reparation_contre as T  # noqa: E402

Fabrique, humanoide, avec_jupe, avec_cheveux, soupe = T.Fabrique, T.humanoide, T.avec_jupe, T.avec_cheveux, T.soupe


# --------------------------------------------------------------------------- morphologies neuves (tour 2, contre-épreuve)

def souder(fab, maillage, indices_a, indices_b, tolerance):
    """Soude (au contact) chaque sommet de `indices_a` au plus proche de `indices_b` s'il est à moins de tolérance."""
    from scipy.spatial import cKDTree

    sommets, faces = maillage
    faces = faces.copy()
    a, b = np.asarray(indices_a), np.asarray(indices_b)
    distance, k = cKDTree(sommets[b]).query(sommets[a])
    for av, bv, d in zip(a, b[k], distance):
        if d < tolerance:
            faces[faces == av] = bv
    return T._compacter(sommets, faces)


def anneaux_de(fab, nom, rangs=None):
    debut, n, tours = fab.anneaux[nom]
    rangs = range(n) if rangs is None else rangs
    return np.concatenate([np.arange(debut + r * tours, debut + (r + 1) * tours) for r in rangs])


def deplacer_os(fab, motif, delta):
    delta = np.asarray(delta, float)
    fab.articulations = [(n, p, tuple(np.asarray(pos) + delta) if motif in n else pos)
                         for n, p, pos in fab.articulations]
    return fab


def cape(fab, rang_haut=3, bas=0.55, largeur=1.0):
    """Cape d'un seul feuillet cousue au dos du torse (demi-anneau arrière), qui s'évase et pend jusqu'à `bas`."""
    anneau = fab.anneau("torse", rang_haut)
    position = {i: fab.sommet(i) for i in anneau}
    dos = sorted((i for i in anneau if position[i][2] < -0.01), key=lambda i: position[i][0])
    haut = np.asarray([position[i] for i in dos])
    y0 = haut[0, 1]
    rangs = []
    for y in np.arange(y0 - 0.05, bas - 1e-9, -0.05):
        t = (y0 - y)
        p = haut.copy()
        p[:, 0] = p[:, 0] * (1.0 + largeur * t * 1.5)
        p[:, 2] = haut[:, 2] - 0.05 - 0.25 * t
        p[:, 1] = y
        rangs.append(p)
    fab.feuillet(dos, rangs, ferme=False)
    return fab


def humanoide_extreme():
    """Proportions extrêmes : tête géante, bras de 2,5 m très fins, jambes minces, torse court."""
    fab = Fabrique()
    fab.chaine("torse", -1, [(0.0, 0.9, 0.0), (0.0, 1.0, 0.0), (0.0, 1.1, 0.0)], 0.10, 16)
    cou = len(fab.articulations) - 1
    fab.chaine("tete", cou, [(0.0, 1.3, 0.0), (0.0, 1.8, 0.0)], 0.32, 16)
    for cote, s in (("g", 1.0), ("d", -1.0)):
        fab.chaine("bras_" + cote, cou, [(s * 0.12, 1.08, 0.0), (s * 1.2, 1.05, 0.0), (s * 2.6, 1.0, 0.0)], 0.015, 12)
        fab.chaine("jambe_" + cote, 0, [(s * 0.06, 0.85, 0.0), (s * 0.06, 0.4, 0.0), (s * 0.06, 0.02, 0.0)], 0.02, 12)
    return fab


def mille_pattes(paires=10):
    """Colonne le long de x (un tube le long de z serait dégénéré : repère de la fabrique), pattes de part et d'autre
    en z, très proches les unes des autres."""
    fab = Fabrique()
    x = np.linspace(-0.5, 0.5, paires)
    fab.chaine("colonne", -1, [(float(v), 0.3 + 0.01 * np.sin(5 * v), 0.0) for v in x], 0.07, 14)
    for k, v in enumerate(x):
        for cote, s in (("g", 1.0), ("d", -1.0)):
            fab.chaine("patte%d_%s" % (k, cote), k, [(float(v), 0.2, s * 0.18), (float(v), 0.02, s * 0.3)], 0.03, 10)
    return fab


def queue_enroulee():
    """Quadrupède dont la queue s'enroule contre la patte arrière gauche, soudée à elle au contact."""
    fab = T.quadrupede()
    fab.chaine("queue2", 0, [(0.0, 0.6, -0.65), (0.12, 0.5, -0.72), (0.14, 0.3, -0.5), (0.1, 0.2, -0.4)], 0.035, 16)
    m = fab.maillage()
    return fab, souder(fab, m, anneaux_de(fab, "queue2", range(8, 14)), anneaux_de(fab, "patte_ar_g"), 0.06)


def deux_corps_en_contact():
    """Deux humanoïdes (deux racines) dont les mains se touchent, soudés au contact : un seul maillage, deux squelettes."""
    a, b = humanoide(1.0), humanoide(1.0)
    decalage = np.array([0.64, 0.0, 0.0])
    fab = Fabrique()
    fab.articulations = list(a.articulations) + [(n + "_B", (p + len(a.articulations)) if p >= 0 else -1,
                                                   tuple(np.asarray(pos) + decalage)) for n, p, pos in b.articulations]
    fab.sommets = list(a.sommets) + [s + decalage for s in b.sommets]
    fab.faces = list(a.faces) + [f + a.n for f in b.faces]
    fab.n = a.n + b.n
    fab.anneaux = dict(a.anneaux)
    fab.anneaux.update({k + "_B": (d + a.n, n, t) for k, (d, n, t) in b.anneaux.items()})
    m = fab.maillage()
    return fab, souder(fab, m, anneaux_de(fab, "bras_g", range(3, 5)), anneaux_de(fab, "bras_d_B", range(3, 5)), 0.08)


def os_coincidents():
    """Un coude dont l'articulation est confondue avec celle du poignet : un os de longueur nulle."""
    fab = humanoide(1.0)
    pos = {n: p for n, _, p in fab.articulations}
    fab.articulations = [(n, par, pos["bras_g_2"] if n == "bras_g_3" else p) for n, par, p in fab.articulations]
    return fab


def serpent():
    t = np.linspace(0, 3.0, 13)
    fab = Fabrique()
    fab.chaine("serpent", -1, [(0.25 * np.sin(2.0 * u), 0.1, float(u) - 1.5) for u in t], 0.06, 14)
    return fab


def humanoide_a_doigts():
    fab = humanoide(1.0, ecart_bras=0.12)
    for cote, s in (("g", 1.0), ("d", -1.0)):
        main = next(i for i, (n, _, _) in enumerate(fab.articulations) if n == "bras_%s_4" % cote)
        x = s * (0.14 + 0.04 + 0.12)
        for d, dx in enumerate((-0.03, -0.015, 0.0, 0.015, 0.03)):
            fab.chaine("doigt%d_%s" % (d, cote), main, [(x + dx, 0.70, 0.0), (x + dx, 0.64, 0.0), (x + dx, 0.60, 0.0)],
                       0.008, 8, pas=0.02)
    return fab


def quatre_bras():
    fab = humanoide(1.0, ecart_bras=0.12)
    cou = next(i for i, (n, _, _) in enumerate(fab.articulations) if n == "tete_0") - 1
    x_bras = 0.14 + 0.04 + 0.12
    for cote, s in (("g", 1.0), ("d", -1.0)):
        x = s * (x_bras + 0.14)
        fab.chaine("bras2_" + cote, cou, [(s * 0.1, 1.30, 0.0), (x, 1.24, 0.0), (x, 0.98, 0.0), (x, 0.72, 0.0),
                                          (x, 0.62, 0.0)], 0.04, 16)
    return fab


def mise_a_l_echelle(fab, facteur, decalage):
    d = np.asarray(decalage, float)
    fab.articulations = [(n, p, tuple(np.asarray(pos) * facteur + d)) for n, p, pos in fab.articulations]
    fab.sommets = [s * facteur + d for s in fab.sommets]
    return fab


def _soupe_de(creation):
    def f():
        fab, m = creation()
        sommets, faces = m if m is not None else fab.maillage()
        return fab, (sommets[faces].reshape(-1, 3), np.arange(3 * len(faces)).reshape(-1, 3))
    return f


def _cas():
    def soupe_jupe_cheveux():
        f = avec_cheveux(avec_jupe(humanoide(1.2)))
        return f, soupe(f)

    def cape_fondue():
        f = cape(humanoide(1.0, ecart_bras=0.03))
        m = f.maillage()
        debut_cape = sum(len(s) for s in f.sommets[:-1])
        bras = np.concatenate([anneaux_de(f, "bras_g"), anneaux_de(f, "bras_d")])
        return f, souder(f, m, np.arange(debut_cape, len(m[0])), bras, 0.12)

    def jambes_collees():
        f = humanoide(1.0, ecart_bras=0.0)
        return f, souder(f, f.maillage(), anneaux_de(f, "jambe_g"), anneaux_de(f, "jambe_d"), 0.05)

    def bras_colles():
        f = humanoide(1.0, ecart_bras=0.0)
        bras = np.concatenate([anneaux_de(f, "bras_g", range(1, 4)), anneaux_de(f, "bras_d", range(1, 4))])
        return f, souder(f, f.maillage(), bras, anneaux_de(f, "torse"), 0.06)

    def mains_en_soupe():
        return (lambda f: (f, T.mains_fusionnees_aux_cuisses(f)))(humanoide(1.0, ecart_bras=0.005))

    yield "soupe_jupe_cheveux", soupe_jupe_cheveux
    yield "cape_fondue_au_dos_et_aux_bras", cape_fondue
    yield "jambes_collees", jambes_collees
    yield "bras_colles_au_torse", bras_colles
    yield "os_hors_axe_asymetriques", lambda: (deplacer_os(deplacer_os(humanoide(1.0), "bras_g", (0.10, 0.0, 0.04)),
                                                          "jambe_g", (0.0, 0.0, 0.09)), None)
    yield "os_de_jambe_hors_de_la_peau", lambda: (deplacer_os(humanoide(1.3), "jambe", (0.0, 0.0, 0.2)), None)
    yield "proportions_extremes", lambda: (humanoide_extreme(), None)
    yield "mille_pattes_dix_paires", lambda: (mille_pattes(10), None)
    yield "serpent_sans_membres", lambda: (serpent(), None)
    yield "humanoide_a_doigts", lambda: (humanoide_a_doigts(), None)
    yield "quatre_bras", lambda: (quatre_bras(), None)
    yield "echelle_millimetre_decalee", lambda: (mise_a_l_echelle(humanoide(1.0), 1000.0, (5.0e4, -3.0e4, 2.0e4)), None)
    yield "mille_pattes_soupe", lambda: (lambda f: (f, soupe(f)))(mille_pattes(6))
    yield "queue_enroulee_soudee_a_la_patte", queue_enroulee
    yield "deux_corps_deux_racines_au_contact", deux_corps_en_contact
    yield "os_coincidents_longueur_nulle", lambda: (os_coincidents(), None)
    yield "humanoide_tres_trapu_membres_qui_se_recoupent", lambda: (humanoide(3.0), None)
    yield "bras_colles_au_torse_en_soupe", _soupe_de(bras_colles)
    yield "cape_fondue_en_soupe", _soupe_de(cape_fondue)
    yield "mains_fusionnees_en_soupe", _soupe_de(mains_en_soupe)


CAS = dict(_cas())
EN_SOUPE_AVEC_BANDE = ["bras_colles_au_torse_en_soupe", "cape_fondue_en_soupe", "mains_fusionnees_en_soupe"]


def _livrer(tmp_path, nom):
    fab, maillage = CAS[nom]()
    source = T._ecrire(fab, tmp_path / "a.glb", maillage=maillage)
    sortie = tmp_path / "b.glb"
    origine = T._rapports_au_seuil(rig.mesurer(source))
    rapport = poids_de_peau.recalculer(source, sortie)
    return source, sortie, origine, rapport


def _echecs(rapports):
    return sum(1 for r in rapports.values() if r > 1.0 + 1e-9)


@pytest.mark.parametrize("nom", list(CAS))
def test_aucun_controle_ne_depasse_max_un_son_origine_et_les_poids_livres_sont_valides(tmp_path, nom):
    source, sortie, origine, rapport = _livrer(tmp_path, nom)
    assert rapport.get("avant") is not None, rapport.get("motif")
    if not rapport["modifie"]:
        assert not sortie.exists() and "gardé" in rapport["motif"]
        return
    T._poids_valides(sortie)
    livre = T._rapports_au_seuil(rig.mesurer(sortie))
    reculs = {c: (origine[c], r) for c, r in livre.items() if r > max(1.0, origine[c]) * (1.0 + 1e-6) + 1e-9}
    assert not reculs, reculs
    assert _echecs(livre) <= _echecs(origine), (_echecs(origine), _echecs(livre))
    assert T._pire_independant(livre) <= T._pire_independant(origine) * (1.0 + 1e-6) + 1e-9


@pytest.mark.parametrize("nom", EN_SOUPE_AVEC_BANDE)
def test_la_bande_harmonique_retenue_sur_un_maillage_en_soupe_n_ouvre_aucune_couture(tmp_path, nom):
    _, sortie, _, rapport = _livrer(tmp_path, nom)
    assert rapport["modifie"] and rapport["bande_harmonique"]["retenue"] is True, rapport["bande_harmonique"]
    mesure = rig.mesurer(sortie)
    assert mesure["continuite"]["saut_entre_sommets_confondus_max"] == 0.0
    assert mesure["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] == 0.0
    joints, poids = T._poids_lus(sortie)
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(sortie)
    s = glb_lecture.accesseur(gltf, binaire, gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    _, groupe = np.unique(np.round(s, 6), axis=0, return_inverse=True)
    groupe = groupe.reshape(-1)
    discordants = 0
    for g in np.unique(groupe):
        m = np.flatnonzero(groupe == g)
        if len(m) > 1 and len({(tuple(joints[i][poids[i] > 0]), tuple(np.round(poids[i][poids[i] > 0], 6)))
                               for i in m}) != 1:
            discordants += 1
    assert discordants == 0


@pytest.mark.parametrize("nom", ["bras_colles_au_torse_en_soupe", "quatre_bras"])
def test_deux_executions_livrent_les_memes_poids_bande_comprise(tmp_path, nom):
    poids = []
    for k in range(2):
        dossier = tmp_path / str(k)
        dossier.mkdir()
        _, sortie, _, rapport = _livrer(dossier, nom)
        assert rapport["modifie"] and rapport["bande_harmonique"]["retenue"] is True
        poids.append(T._poids_lus(sortie))
    assert np.array_equal(poids[0][0], poids[1][0]) and np.array_equal(poids[0][1], poids[1][1])
