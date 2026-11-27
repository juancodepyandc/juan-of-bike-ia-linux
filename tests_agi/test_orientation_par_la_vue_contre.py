"""Contre-preuves de l'orientation d'après la vue (`paroi_exterieure.orienter_par_la_vue`) : sans carte graphique
(dessinateur numpy), à réponse connue. Chaque test dit ce que la loi doit faire d'après sa propre définition
(docstring du module et de la fonction) ; ceux qui échouaient à leur écriture prouvaient un défaut, ceux qui
passaient bornent ce que la contre-expertise a vérifié sans trouver de faute.

Échouaient à leur écriture (27/11/2026) et passent depuis la réparation du même jour (`paroi_exterieure.py`) :
  - test_un_feuillet_vu_autant_des_deux_cotes_garde_son_orientation_native
  - test_une_face_declaree_non_occultante_ne_cache_rien_au_vote
  - test_un_ruban_de_moebius_vu_en_entier_n_est_coupe_que_pres_de_son_minimum_topologique
  - test_une_panne_du_controle_des_plis_ne_coupe_aucune_face_vue
  - test_le_rapport_ne_sous_estime_pas_les_pixels_par_l_envers_apres_la_coupe
  - test_une_facette_jamais_vue_entouree_d_aretes_de_jonction_ne_laisse_pas_un_trou_d_epingle
  - test_les_passages_du_controle_des_plis_ne_se_repetent_pas_a_vide
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import paroi_exterieure as pe  # noqa: E402
from test_orientation_par_la_vue import _ruban_pose  # noqa: E402

VUES, COTE = 48, 96
# Densité de production : une face du remaillage couvre 2 à 3 pixels de côté (docstring de `RESOLUTION`). Le ruban
# de 96 faces, de diamètre 2,6, dessiné sur 48 pixels, donne des faces de 2,4 pixels : la même densité.
COTE_DE_PRODUCTION = 48


def _sphere(rayon, centre=(0.0, 0.0, 0.0), finesse=2):
    m = trimesh.creation.icosphere(subdivisions=finesse, radius=rayon)
    return np.asarray(m.vertices) + np.asarray(centre), np.asarray(m.faces)


def _reunir(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _sortantes(sommets, faces):
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    return np.einsum("ij,ij->i", n, t.mean(axis=1)) > 0


def _feuillet(cote=8):
    g = np.linspace(-1, 1, cote + 1)
    x, y = np.meshgrid(g, g)
    s = np.column_stack([x.ravel(), y.ravel(), 0.2 * np.sin(2 * x.ravel()) * np.cos(y.ravel())])
    i = (np.arange(cote)[:, None] * (cote + 1) + np.arange(cote)[None, :])
    a, b, c, d = i, i + 1, i + cote + 1, i + cote + 2
    f = np.concatenate([np.stack([a, b, d], -1).reshape(-1, 3), np.stack([a, d, c], -1).reshape(-1, 3)])
    return s, f


def _ruban_de_moebius(tours=48, largeur=0.3):
    u = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    s = []
    for v in (-largeur, largeur):
        s.append(np.column_stack([(1 + v * np.cos(u / 2)) * np.cos(u), (1 + v * np.cos(u / 2)) * np.sin(u),
                                  v * np.sin(u / 2)]))
    s = np.concatenate(s)
    f = []
    for k in range(tours):
        a, b = k, k + tours
        c, d = (k + 1, k + 1 + tours) if k + 1 < tours else (tours, 0)
        f += [[a, c, b], [b, c, d]]
    return s, np.asarray(f)


# ----------------------------------------------------------------------------------------------- bornes vérifiées

def test_deux_objets_disjoints_sont_orientes_chacun_pour_soi():
    a, b = _sphere(1.0, (-1.6, 0, 0)), _sphere(0.7, (1.6, 0.3, 0.2))
    s, f = _reunir(a, (b[0], b[1][:, ::-1]))
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE)
    assert not r["retournees"][:len(a[1])].any() and r["retournees"][len(a[1]):].all()
    juste = _reunir(a, b)
    intact = pe.orienter_par_la_vue(*juste, directions=VUES, resolution=COTE)
    assert intact["faces"] is juste[1] and not intact["rapport"]["retourne"]


def test_une_lentille_mince_deja_juste_n_est_pas_touchee_et_inversee_elle_est_redressee():
    m = trimesh.creation.icosphere(subdivisions=2)
    s, f = np.asarray(m.vertices) * [1.0, 1.0, 0.02], np.asarray(m.faces)       # faces latérales rasantes
    assert not pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE)["rapport"]["retourne"]
    assert pe.orienter_par_la_vue(s, f[:, ::-1], directions=VUES, resolution=COTE)["rapport"]["retournees"] == len(f)


def test_un_verre_a_deux_feuillets_non_soudes_est_juge_feuillet_par_feuillet():
    def tube(rayon, hauteur, n=24, m=8):
        s, f = [], []
        for k in range(m + 1):
            for j in range(n):
                a = 2 * np.pi * j / n
                s.append([rayon * np.cos(a), rayon * np.sin(a), hauteur * k / m])
        for k in range(m):
            for j in range(n):
                jj = (j + 1) % n
                a, b, c, d = k * n + j, k * n + jj, (k + 1) * n + j, (k + 1) * n + jj
                f += [[a, b, d], [a, d, c]]
        s.append([0.0, 0.0, 0.0])
        f += [[len(s) - 1, (j + 1) % n, j] for j in range(n)]
        return np.asarray(s), np.asarray(f)

    dehors, dedans = tube(1.0, 3.0), tube(0.9, 3.0)
    s, f = _reunir(dehors, (dedans[0] + [0, 0, 0.1], dedans[1][:, ::-1]))   # la cavité regarde vers l'axe
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE)
    assert not r["rapport"]["retourne"]
    r = pe.orienter_par_la_vue(s, f[:, ::-1], directions=VUES, resolution=COTE)
    assert r["rapport"]["retournees"] == len(f)


# ------------------------------------------------------------------------------------------------------- défauts

@pytest.mark.parametrize("graine", range(12))
def test_un_feuillet_vu_autant_des_deux_cotes_garde_son_orientation_native(graine):
    """Un feuillet sans épaisseur n'a pas de dehors : la vue ne départage pas ses deux côtés. La loi retourne
    pourtant tout le feuillet dès que la somme des pixels penche d'une voix (mesuré : 0,0004 d'écart relatif
    suffit, `pour_a > 0` sans marge), si bien qu'une surface sans information est modifiée au hasard de
    l'échantillonnage des directions : sur douze inclinaisons, sept feuillets sont retournés pour des écarts de
    0,0 à 0,4 %, et pour chaque inclinaison l'un des deux sens d'entrée (f ou f inversé) est retourné. L'orientation
    native, seule information disponible, doit alors rester, quel que soit son sens."""
    from scipy.spatial.transform import Rotation

    s, f = _feuillet()
    s = s @ Rotation.random(random_state=graine).as_matrix().T
    c = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    e, r = int(c["endroit"].sum()), int(c["envers"].sum())
    assert abs(e - r) / (e + r) < 0.02                 # le feuillet est bien vu autant d'un côté que de l'autre
    for faces in (f, f[:, ::-1]):
        res = pe.orienter_par_la_vue(s, faces, directions=VUES, resolution=COTE)
        assert not res["rapport"]["retourne"], (
            "feuillet retourné sur un écart de %.4f des pixels vus" % (abs(e - r) / (e + r)))


def test_une_face_declaree_non_occultante_ne_cache_rien_au_vote():
    """`garder_le_visible` accepte `occultantes` (loi 2 du module : une face non occultante ne cache rien). Un
    verre non occultant qui contient un objet retourné : à travers le verre, l'objet se voit et doit être redressé.
    `orienter_par_la_vue` n'a pas le paramètre : le verre cache l'objet au vote, l'objet reste à l'envers."""
    verre, objet = _sphere(1.0), _sphere(0.4)
    s, f = _reunir(verre, (objet[0], objet[1][:, ::-1]))                 # l'objet est livré à l'envers
    occultantes = np.ones(len(f), dtype=bool)
    occultantes[:len(verre[1])] = False
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE, occultantes=occultantes)
    assert r["retournees"][len(verre[1]):].all() and not r["retournees"][:len(verre[1])].any()


def test_un_ruban_de_moebius_vu_en_entier_n_est_coupe_que_pres_de_son_minimum_topologique():
    """Retirer UN quadrilatère (2 faces) du ruban le rend orientable : c'est le minimum. La loi décide chaque face
    d'après sa propre vue (bruit d'échantillonnage), puis coupe chaque torsion que ce bruit crée : à la densité de
    production (faces de 2,4 pixels) elle détruit 17 faces sur 96 (13 % de l'aire), huit fois le minimum, et
    morcelle un ruban qu'une seule coupe suffisait à rendre orientable. Un ruban vu en plein jour ne doit pas
    perdre plus de trois fois le minimum."""
    s, f = _ruban_de_moebius()
    reste = np.delete(f, [94, 95], axis=0)
    v = pe._voisines_par_arete(reste)
    assert not pe._nappes(len(reste), v["f1"], v["f2"], v["meme_sens"])["non_orientable"].any()   # 2 faces suffisent
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE_DE_PRODUCTION)
    assert r["rapport"]["part_des_faces_vues"] == 1.0                    # tout le ruban se voit : rien n'est caché
    retirees = int((~r["gardees"]).sum())
    assert retirees <= 6, "%d faces retirées sur 96 pour un minimum de 2" % retirees


def test_une_panne_du_controle_des_plis_ne_coupe_aucune_face_vue():
    """Règle du projet : une étape qui ne peut pas conclure le dit et laisse la surface telle quelle. Quand le
    dessin du contrôle des plis tombe en panne, la coupe des torsions restantes retire pourtant la moins vue des
    deux faces d'un pli VU sans plus rien vérifier : mesuré sur le ruban posé, la face 14 part (384 pixels
    vus) au lieu de la face 13 que le contrôle sain retire sans rien découvrir."""
    def casse(*a, **k):
        raise RuntimeError("dessin indisponible")

    pli = 6
    s, f, decor = _ruban_pose(pli=pli)
    r = pe.orienter_par_la_vue(s, f, directions=96, resolution=192, dessiner_image=casse)
    assert "dessin indisponible" in r["rapport"]["plis_vus"]["panne"]
    assert r["rapport"]["torsions_coupees"]["pixels_des_faces_coupees"] == 0, (
        "%d pixels vus coupés sans contrôle" % r["rapport"]["torsions_coupees"]["pixels_des_faces_coupees"])


def test_le_rapport_ne_sous_estime_pas_les_pixels_par_l_envers_apres_la_coupe():
    """Le docstring promet que les pixels vus par l'envers « ne peuvent que baisser » et le journal du générateur
    imprime `pixels_par_l_envers_apres`. Ce nombre est calculé AVANT la coupe, sur les pixels qu'avaient les
    faces gardées ; la coupe découvre ce qui est derrière. Remesuré sur la surface rendue il est plus grand."""
    s, f = _ruban_de_moebius()
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE_DE_PRODUCTION)
    assert r["rapport"]["torsions_coupees"]["faces"] > 0
    reel = int(pe.cotes_vus(s, r["faces"], directions=VUES, resolution=COTE_DE_PRODUCTION)["envers"].sum())
    assert reel <= r["rapport"]["pixels_par_l_envers_apres"], (
        "rapporté %d, mesuré %d" % (r["rapport"]["pixels_par_l_envers_apres"], reel))


def test_une_facette_jamais_vue_entouree_d_aretes_de_jonction_ne_laisse_pas_un_trou_d_epingle():
    """Loi 3 du module : une facette rasante qui n'a gagné aucun pixel n'ouvre pas de trou d'épingle dans la paroi
    visible. L'anneau par ARÊTE variété (celui du décodé, `ANNEAU_DU_DECODE_ORIENTE`) la retire dès que ses
    trois arêtes portent une couche interne (trois faces) : elle touche pourtant trois faces vues. Le dessinateur
    injecté ne la fait jamais gagner (facette rasante)."""
    m = trimesh.creation.icosphere(subdivisions=2, radius=1.0)
    s, f = np.asarray(m.vertices), np.asarray(m.faces)
    rasante = 0
    a, b, c = f[rasante]
    sommet_interne = len(s)
    s = np.vstack([s, s[[a, b, c]].mean(axis=0) * 0.5])
    f = np.vstack([f, [[a, b, sommet_interne], [b, c, sommet_interne], [c, a, sommet_interne]]])

    def sans_la_rasante(*args):
        gagnantes = pe.dessiner_en_numpy(*args)
        return gagnantes[gagnantes != rasante]

    par_sommet = pe.garder_le_visible(s, f, directions=VUES, resolution=COTE, dessiner=sans_la_rasante,
                                      anneau="sommet")
    par_arete = pe.garder_le_visible(s, f, directions=VUES, resolution=COTE, dessiner=sans_la_rasante,
                                     anneau="arête")
    assert par_sommet["gardees"] is None                                  # témoin : l'anneau par sommet la garde
    assert par_arete["gardees"] is None or par_arete["gardees"][rasante], "trou d'épingle dans la paroi visible"


def test_les_passages_du_controle_des_plis_ne_se_repetent_pas_a_vide():
    """Coût. Chaque passage du contrôle des plis dessine chaque direction deux fois (256 directions en
    production, soit 512 dessins de 2048² par passage). Sur un ruban de Möbius seul, six passages se suivent sans
    rien retirer (faces 4, 2, 4, 2, 1, puis grappes 9) : tous à vide, aucune face ne peut partir sans se voir.
    Un passage à vide suivi d'un passage de faces éloignées suffit à conclure ; au-delà, c'est du temps perdu."""
    s, f = _ruban_de_moebius()
    r = pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE)
    a_vide = [p for p in r["rapport"]["plis_vus"]["par_passage"] if p[2] == 0]
    assert len(a_vide) <= 3, "%d passages à vide : %s" % (len(a_vide), r["rapport"]["plis_vus"]["par_passage"])
