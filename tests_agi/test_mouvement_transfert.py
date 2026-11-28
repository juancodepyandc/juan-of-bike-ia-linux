"""Transfert d'un mouvement BVH vers un squelette quelconque : la loi et son instrument, à réponse connue.

Banc du 21/11/2026 (escrimeuse « qui salue puis se met en garde ») : une image de pose en T en tête du clip, une
torsion constante de 150° sur les bras, le clip 1,5 fois trop rapide. Ces tests construisent eux-mêmes leurs
squelettes (une source en T, une cible en A aux roulis quelconques) et leurs fichiers, et vérifient :
  - la décomposition balancement/torsion et l'arc minimal ;
  - la loi retenue : la direction suit la source, la torsion transférée est nulle quand la source n'en porte pas
    et égale à la sienne quand elle en porte une ; la loi écartée (torsion rapportée au repos de chacun) s'écarte
    du repère de la source de l'holonomie attendue (66° pour un bras devant le corps, repos à 66° sous l'horizontale) ;
  - l'instrument de fidélité : zéro sur un transfert exact, la torsion parasite, l'image en trop et la cadence
    lues quand elles existent, un motif quand il ne peut pas conclure ;
  - de bout en bout par Blender en arrière-plan (sauté si Blender est introuvable) : le clip livré ne contient pas
    l'image de mise en pose et les os suivent la source.
"""
from __future__ import annotations

import math
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

import glb_io  # noqa: E402
import transfert_mouvement as tm  # noqa: E402

DEG = math.pi / 180.0
REPOS_A = 66.0 * DEG          # pose de liaison de la cible : bras à 66° sous l'horizontale (celle du banc)


def _aleatoire_rotation(rng: np.random.Generator) -> np.ndarray:
    q = rng.normal(size=4)
    q /= np.linalg.norm(q)
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


# --------------------------------------------------------------------------- mathématiques

def test_arc_minimal_sans_torsion_et_exact():
    rng = np.random.default_rng(1)
    for _ in range(200):
        a, b = tm._unitaire(rng.normal(size=3)), tm._unitaire(rng.normal(size=3))
        r = tm.arc_minimal(a, b)
        assert np.allclose(r @ a, b, atol=1e-12)
        assert np.allclose(r.T @ r, np.eye(3), atol=1e-12) and np.linalg.det(r) > 0
        assert abs(tm.torsion(r, a)) < 1e-9
        assert abs(tm.angle_de_rotation(r) - math.acos(np.clip(a @ b, -1, 1))) < 1e-9
    a = np.array([1.0, 0.0, 0.0])
    r = tm.arc_minimal(a, -a)
    assert np.allclose(r @ a, -a) and tm.directions_opposees(a, -a)


def test_decomposition_balancement_torsion():
    rng = np.random.default_rng(2)
    for _ in range(200):
        r = _aleatoire_rotation(rng)
        axe = tm._unitaire(rng.normal(size=3))
        bal, tau = tm.decomposer_balancement_torsion(r, axe)
        assert np.allclose(bal @ tm.rotation_axe_angle(axe, tau), r, atol=1e-10)
        assert np.allclose(bal @ axe, r @ axe, atol=1e-10)
        assert abs(tm.torsion(bal, axe)) < 1e-9
    axe = np.array([0.0, 1.0, 0.0])
    assert abs(tm.torsion(tm.rotation_axe_angle(axe, 150 * DEG), axe) - 150 * DEG) < 1e-12
    assert abs(tm.torsion(tm.rotation_axe_angle(axe, -170 * DEG), axe) + 170 * DEG) < 1e-12


def test_wahba_retrouve_une_rotation():
    rng = np.random.default_rng(3)
    r = _aleatoire_rotation(rng)
    a = rng.normal(size=(3, 3))
    assert np.allclose(tm.rotation_de_wahba(a, a @ r.T), r, atol=1e-10)
    # Deux directions colinéaires : rien ne contraint la torsion, l'arc minimal est rendu.
    d = np.array([[0.0, 1.0, 0.0], [0.0, 2.0, 0.0]])
    e = np.array([[1.0, 0.0, 0.0], [3.0, 0.0, 0.0]])
    assert np.allclose(tm.rotation_de_wahba(d, e), tm.arc_minimal(d[0], e[0]))


def _bras(rng: np.random.Generator):
    """Un os de bras : source en T (le long de +X, repère monde identité), cible en A au roulis quelconque."""
    d_src = np.array([1.0, 0.0, 0.0])
    d_cib = np.array([math.cos(REPOS_A), -math.sin(REPOS_A), 0.0])
    w_lia = tm.rotation_axe_angle(d_cib, rng.uniform(-math.pi, math.pi)) @ _aleatoire_rotation(rng)
    s, regles = tm.correspondance([-1], [[d_cib]], [[d_src]])
    return d_src, d_cib, w_lia, s, regles


def test_correspondance_par_arc_minimal_sans_torsion_ajoutee():
    rng = np.random.default_rng(4)
    d_src, d_cib, w_lia, s, regles = _bras(rng)
    assert regles == ["arc_minimal"]
    assert np.allclose(s[0] @ d_cib, d_src, atol=1e-12)
    # Aucune torsion ajoutée à la liaison : la pose de correspondance n'est qu'un balancement.
    assert abs(tm.torsion(s[0], d_cib)) < 1e-9
    assert abs(tm.angle_de_rotation(s[0]) - REPOS_A) < 1e-9


@pytest.mark.parametrize("tau_source_deg", [0.0, 40.0, -150.0])
def test_torsion_transferee_egale_a_celle_de_la_source(tau_source_deg):
    rng = np.random.default_rng(5)
    d_src, d_cib, w_lia, s, _ = _bras(rng)
    tau = tau_source_deg * DEG
    # Mouvement de la source : un balancement quelconque, plus la torsion voulue autour de l'os au repos.
    cibles = tm._unitaire(rng.normal(size=(64, 3)))
    w_src = tm.arc_minimal(np.broadcast_to(d_src, cibles.shape), cibles) @ tm.rotation_axe_angle(d_src, tau)
    w = tm.transferer_rotations(w_src[:, None], np.eye(3)[None], s, w_lia[None])[:, 0]
    # La direction de l'os cible est celle de la source, à chaque instant.
    d_t = np.einsum("tab,b->ta", w @ w_lia.T, d_cib)
    assert np.allclose(d_t, cibles, atol=1e-10)
    # Torsion depuis la pose de correspondance = torsion de la source depuis son repos.
    delta = w @ (s[0] @ w_lia).T
    assert np.allclose(tm.torsion(delta, s[0] @ d_cib), tau, atol=1e-9)
    assert np.allclose(tm.torsion(w_src, d_src), tau, atol=1e-9)
    # Dans le plan frontal (le plan des deux poses de repos), la torsion depuis la LIAISON est aussi celle de la
    # source : nulle quand elle n'en porte pas — l'inverse exact de la torsion constante de 150° du banc.
    frontal = np.array([[math.cos(a), math.sin(a), 0.0] for a in np.linspace(-1.4, 1.4, 15)])
    w_f = tm.arc_minimal(np.broadcast_to(d_src, frontal.shape), frontal) @ tm.rotation_axe_angle(d_src, tau)
    w_c = tm.transferer_rotations(w_f[:, None], np.eye(3)[None], s, w_lia[None])[:, 0]
    assert np.allclose(tm.torsion(w_c @ w_lia.T, d_cib), tau, atol=1e-9)


def test_loi_ecartee_holonomie_du_repos():
    """Torsion rapportée au repos de chacun : bras amené devant le corps, l'écart au repère de la source est
    l'aire du triangle sphérique (repos source, repos cible, direction visée) = 66°."""
    rng = np.random.default_rng(6)
    d_src, d_cib, w_lia, s, _ = _bras(rng)
    devant = np.array([[0.0, 0.0, 1.0]])
    w_src = tm.arc_minimal(d_src[None], devant)
    w_a = tm.transferer_rotations(w_src[:, None], np.eye(3)[None], s, w_lia[None])
    w_b = tm.transferer_balancement_torsion(w_src[:, None], np.eye(3)[None], d_src[None], d_cib[None], w_lia[None])
    # Les deux lois donnent la même direction...
    assert np.allclose(w_a[0, 0] @ w_lia.T @ d_cib, w_b[0, 0] @ w_lia.T @ d_cib, atol=1e-10)
    # ... mais seule la loi retenue garde le repère de la source (ici : identité depuis la correspondance).
    assert tm.angle_de_rotation((w_a[0, 0] @ (s[0] @ w_lia).T)).item() == pytest.approx(
        tm.angle_de_rotation(w_src[0]).item(), abs=1e-9)
    assert math.degrees(tm.angle_de_rotation(w_a[0, 0].T @ w_b[0, 0])) == pytest.approx(66.0, abs=1e-6)


def test_correspondance_multi_enfants_et_heritage():
    rng = np.random.default_rng(7)
    r = _aleatoire_rotation(rng)
    enfants_src = [np.array([0.0, 1.0, 0.0]), np.array([0.1, -0.05, 0.0]), np.array([-0.1, -0.05, 0.0])]
    enfants_cib = [r.T @ v for v in enfants_src]
    s, regles = tm.correspondance([-1, 0], [enfants_cib, []], [enfants_src, []])
    assert regles == ["wahba", "herite_du_parent"]
    assert np.allclose(s[0], r, atol=1e-10) and np.allclose(s[1], r)


def test_nom_du_clip():
    assert tm.nom_du_clip("  salue puis   se met en garde ", "/tmp/x_armswing.bvh") == "salue puis se met en garde"
    assert tm.nom_du_clip("", "/data/sample0_repeat0_len196_ik.bvh") == "sample0_repeat0_len196_ik"


@pytest.mark.parametrize("ordre", ["XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"])
def test_canaux_euler_aller_retour(ordre):
    """euler_depuis_matrice inverse matrice_des_canaux dans les six ordres de canaux, blocage de cardan compris."""
    rng = np.random.default_rng(7)
    angles = rng.uniform(-170.0, 170.0, size=(200, 3))
    angles[:20, 1] = 90.0                     # blocage de cardan : l'angle du milieu à ±90°
    angles[20:40, 1] = -90.0
    r = tm.matrice_des_canaux(angles, ordre)
    retour = tm.matrice_des_canaux(tm.euler_depuis_matrice(r, ordre), ordre)
    assert np.abs(retour - r).max() < 1e-9


def test_conversions_d_axes_d_import():
    """axes_d_import et rotation_d_import sont inverses pour les 24 conventions d'axes ; la conversion par défaut de
    l'import BVH de Blender est (−Z, Y) ; redresser la verticale d'une source +Y laisse l'import par défaut, celle
    d'une source +Z rend (Y, Z) ; un lacet seul (la cible regarde ailleurs) ne change pas l'import."""
    for g in tm.rotations_du_cube():
        assert np.allclose(tm.rotation_d_import(*tm.axes_d_import(g)), g)
    c0 = tm.rotation_d_import("-Z", "Y")
    assert tm.axes_d_import(c0) == ("-Z", "Y")
    assert tm.axes_d_import(tm.redresser_la_verticale(c0, (0.0, 0.0, 1.0), c0)) == ("-Z", "Y")
    assert tm.axes_d_import(tm.redresser_la_verticale(np.eye(3), (0.0, 0.0, 1.0), c0)) == ("Y", "Z")
    demi_tour = tm.rotation_axe_angle(np.array([0.0, 0.0, 1.0]), math.pi)
    assert tm.axes_d_import(tm.redresser_la_verticale(demi_tour @ c0, (0.0, 0.0, 1.0), c0)) == ("-Z", "Y")


def test_alignement_des_mondes_retrouve_chaque_convention():
    """Source en T, cible en A (66°) aux proportions ×1,12 : quelle que soit la rotation du cube appliquée au monde de
    la source, l'alignement la retrouve exactement ; l'écart de pose (bras) reste dans le résidu, sous 45°."""
    rng = np.random.default_rng(13)
    noms, parents, pos, _ = _squelette_cible(rng)
    rep = np.zeros((len(SOURCE), 3))
    for j, (_, p, off) in enumerate(SOURCE):
        rep[j] = (rep[p] if p >= 0 else 0.0) + np.asarray(off)
    paires = [(j, j) for j in range(len(SOURCE))]
    for g in tm.rotations_du_cube():
        seg_s, seg_c = tm.segments_apparies(paires, rep @ g.T, parents, pos, parents)
        al = tm.alignement_des_mondes(seg_s, seg_c)
        assert al["estime"] and not al["ambigu"], al
        assert np.allclose(al["G"], g.T), (al["G"], g.T)
    assert not tm.alignement_des_mondes(np.zeros((1, 3)), np.zeros((1, 3)))["estime"]


def test_appariement_prolongement_et_hierarchie():
    """Un prolongement de nom sans numéro est le même os (LeftToe ↔ LeftToeBase) ; avec un numéro, c'est un autre
    maillon (Spine ↔ Spine1, LeftHand ↔ LeftHandIndex1) ; avec les hiérarchies, un prolongement dont l'ancêtre
    apparié diffère est refusé."""
    assert tm.apparier(["Hips", "LeftToe"], ["mixamorig:Hips", "mixamorig:LeftToeBase"]) == [(0, 0), (1, 1)]
    assert tm.apparier(["Hips", "Spine"], ["mixamorig:Hips", "mixamorig:Spine1"]) == [(0, 0)]
    # LeftToe sous LeftFoot dans la source ; LeftToeBase sous la tête dans la cible : pas le même endroit.
    src, p_src = ["Hips", "LeftFoot", "LeftToe"], [-1, 0, 1]
    cib, p_cib = ["Hips", "LeftFoot", "Head", "LeftToeBase"], [-1, 0, 0, 2]
    assert (2, 3) in tm.apparier(src, cib)
    assert (2, 3) not in tm.apparier(src, cib, parents_source=p_src, parents_cible=p_cib)
    # Même endroit des deux chaînes : le prolongement sans numéro n'est gardé que confirmé par la longueur du segment
    # qui y mène, à l'échelle des segments appariés par nom exact (réparation du 28/11/2026 : sans positions, la
    # hiérarchie seule ne distingue pas LeftToe/LeftToeBase de LeftHand/LeftHandIndex, et il est refusé).
    src2, p_src2 = ["Hips", "Spine", "LeftUpLeg", "LeftFoot", "LeftToe"], [-1, 0, 0, 2, 3]
    cib2, p_cib2 = ["Hips", "Spine", "LeftUpLeg", "LeftFoot", "Head", "LeftToeBase"], [-1, 0, 0, 2, 1, 3]
    pos_s2 = np.array([[0, 1, 0], [0, 1.1, 0], [0.1, 0.95, 0], [0.1, 0.13, 0], [0.1, 0.05, 0.12]], dtype=float)
    pos_c2 = 1.2 * np.array([[0, 1, 0], [0, 1.1, 0], [0.1, 0.95, 0], [0.1, 0.13, 0], [0, 1.6, 0], [0.1, 0.05, 0.12]])
    assert (4, 5) not in tm.apparier(src2, cib2, parents_source=p_src2, parents_cible=p_cib2)
    assert (4, 5) in tm.apparier(src2, cib2, parents_source=p_src2, parents_cible=p_cib2, positions_source=pos_s2,
                                 positions_cible=pos_c2)
    loin = pos_c2.copy()
    loin[5] = pos_c2[3] + 1.4 * (pos_c2[5] - pos_c2[3])        # un os plus loin d'un segment entier : un autre os
    assert (4, 5) not in tm.apparier(src2, cib2, parents_source=p_src2, parents_cible=p_cib2, positions_source=pos_s2,
                                     positions_cible=loin)


def test_instrument_redresse_une_source_dont_la_verticale_est_z(tmp_path):
    """Le même salut écrit dans un monde +Z vertical : un transfert qui redresse la verticale est mesuré exact, et
    l'instrument dit la convention ; un transfert qui ne la redresse pas (personnage couché) est vu par
    l'orientation de la racine (90°)."""
    rng = np.random.default_rng(17)
    noms, parents, pos, rot = _squelette_cible(rng)
    y_haut = tmp_path / "y_haut.bvh"
    _ecrire_bvh(y_haut)
    z_haut = tmp_path / "z_haut.bvh"
    g = tm.rotation_axe_angle(np.array([1.0, 0.0, 0.0]), math.pi / 2)     # +Y du fichier → +Z
    _ecrire_bvh_dans_un_monde(z_haut, g)
    w, racine, _ = _transfert_de_reference(y_haut, noms, parents, pos, rot)     # le transfert redressé
    juste = tmp_path / "juste.glb"
    _ecrire_glb(juste, noms, parents, pos, rot, PAS * np.arange(IMAGES), w, racine)
    r = tm.mesurer_fidelite(z_haut, juste)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["max"] < 0.05
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 0.05
    assert r["par_le_temps"]["racine"]["deplacement_sur_taille"]["max"] < 1e-3
    assert any("verticale de la source selon Z" in l for l in r["limites"]), r["limites"]
    w_couche, _, _ = _transfert_de_reference(z_haut, noms, parents, pos, rot)    # sans redresser
    couche = tmp_path / "couche.glb"
    _ecrire_glb(couche, noms, parents, pos, rot, PAS * np.arange(IMAGES), w_couche, np.tile(pos[0], (IMAGES, 1)))
    r = tm.mesurer_fidelite(z_haut, couche)
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] == pytest.approx(90.0, abs=0.1)


# --------------------------------------------------------------------------- fichiers construits par le test

# Squelette source (BVH, mètres, +Y haut, de face vers +Z, gauche du personnage = +X) en pose en T.
SOURCE = [
    ("Hips", -1, (0.0, 0.0, 0.0)),
    ("LeftUpLeg", 0, (0.1, -0.05, 0.0)), ("LeftLeg", 1, (0.0, -0.42, 0.0)), ("LeftFoot", 2, (0.0, -0.4, 0.0)),
    ("LeftToe", 3, (0.0, -0.05, 0.12)),
    ("RightUpLeg", 0, (-0.1, -0.05, 0.0)), ("RightLeg", 5, (0.0, -0.42, 0.0)), ("RightFoot", 6, (0.0, -0.4, 0.0)),
    ("RightToe", 7, (0.0, -0.05, 0.12)),
    ("Spine", 0, (0.0, 0.1, 0.0)), ("Spine1", 9, (0.0, 0.12, 0.0)), ("Spine2", 10, (0.0, 0.12, 0.0)),
    ("Neck", 11, (0.0, 0.15, 0.0)), ("Head", 12, (0.0, 0.1, 0.0)),
    ("LeftShoulder", 11, (0.05, 0.1, 0.0)), ("LeftArm", 14, (0.12, 0.0, 0.0)),
    ("LeftForeArm", 15, (0.26, 0.0, 0.0)), ("LeftHand", 16, (0.24, 0.0, 0.0)),
    ("RightShoulder", 11, (-0.05, 0.1, 0.0)), ("RightArm", 18, (-0.12, 0.0, 0.0)),
    ("RightForeArm", 19, (-0.26, 0.0, 0.0)), ("RightHand", 20, (-0.24, 0.0, 0.0)),
]
CIBLE_NOM = {"LeftToe": "mixamorig:LeftToeBase", "RightToe": "mixamorig:RightToeBase"}
IMAGES = 40
PAS = 0.05                     # 20 images/s : la cadence des BVH du générateur texte→mouvement


def _angles_source(k: int) -> dict[str, tuple[float, float, float]]:
    """Angles (Z, Y, X) en degrés : un salut (bras levé, avant-bras plié et tordu), le buste qui s'incline au-delà
    des 12° que l'ancien serrage de colonne tolérait, le bassin qui tourne et avance."""
    u = k / (IMAGES - 1)
    s = math.sin(math.pi * u)
    return {"Hips": (0.0, 30.0 * u, 0.0), "Spine1": (0.0, 0.0, 35.0 * s), "Neck": (0.0, 10.0 * s, -10.0 * s),
            "LeftArm": (70.0 * s, -40.0 * s, 0.0), "LeftForeArm": (0.0, -60.0 * s, 45.0 * s),
            "RightArm": (-50.0 * s, 30.0 * s, 0.0), "RightForeArm": (0.0, 20.0 * s, -30.0 * s),
            "LeftUpLeg": (0.0, 0.0, -30.0 * s), "LeftLeg": (0.0, 0.0, 40.0 * s), "RightUpLeg": (0.0, 0.0, 10.0 * s)}


def _ecrire_bvh(chemin: Path) -> None:
    enfants: dict[int, list[int]] = {}
    for i, (_, p, _) in enumerate(SOURCE):
        enfants.setdefault(p, []).append(i)
    lignes = ["HIERARCHY"]

    def ecrire(i: int, niveau: int) -> None:
        nom, p, off = SOURCE[i]
        tab = "\t" * niveau
        lignes.append("%s%s %s" % (tab, "ROOT" if p < 0 else "JOINT", nom))
        lignes.append(tab + "{")
        lignes.append("%s\tOFFSET %.6f %.6f %.6f" % ((tab,) + off))
        lignes.append(tab + ("\tCHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if p < 0
                             else "\tCHANNELS 3 Zrotation Yrotation Xrotation"))
        for c in enfants.get(i, []):
            ecrire(c, niveau + 1)
        if not enfants.get(i):
            lignes.extend([tab + "\tEnd Site", tab + "\t{", tab + "\t\tOFFSET %.6f %.6f %.6f" % tuple(
                0.5 * np.asarray(off)), tab + "\t}"])
        lignes.append(tab + "}")

    ecrire(0, 0)
    lignes += ["MOTION", "Frames: %d" % IMAGES, "Frame Time: %.6f" % PAS]
    for k in range(IMAGES):
        a = _angles_source(k)
        u = k / (IMAGES - 1)
        vals = [0.0, 0.93 + 0.02 * math.sin(2 * math.pi * u), 0.3 * u]
        for nom, _, _ in SOURCE:
            vals += list(a.get(nom, (0.0, 0.0, 0.0)))
            if nom == "Hips":
                vals[3:6] = list(a["Hips"])
        lignes.append(" ".join("%.6f" % v for v in vals))
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _ecrire_bvh_dans_un_monde(chemin: Path, g: np.ndarray) -> None:
    """Le BVH de _ecrire_bvh écrit dans un autre monde (rotation `g` du monde entier, une autre convention d'axes) :
    décalages g·o, position de la racine g·p, rotation locale de chaque articulation g·L·gᵀ, réécrite dans les
    mêmes canaux (Zrotation Yrotation Xrotation) par euler_depuis_matrice."""
    enfants: dict[int, list[int]] = {}
    for i, (_, p, _) in enumerate(SOURCE):
        enfants.setdefault(p, []).append(i)
    lignes = ["HIERARCHY"]

    def ecrire(i: int, niveau: int) -> None:
        nom, p, off = SOURCE[i]
        tab = "\t" * niveau
        o = g @ np.asarray(off, dtype=np.float64)
        lignes.append("%s%s %s" % (tab, "ROOT" if p < 0 else "JOINT", nom))
        lignes.append(tab + "{")
        lignes.append("%s\tOFFSET %.6f %.6f %.6f" % ((tab,) + tuple(o)))
        lignes.append(tab + ("\tCHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if p < 0
                             else "\tCHANNELS 3 Zrotation Yrotation Xrotation"))
        for c in enfants.get(i, []):
            ecrire(c, niveau + 1)
        if not enfants.get(i):
            lignes.extend([tab + "\tEnd Site", tab + "\t{", tab + "\t\tOFFSET %.6f %.6f %.6f" % tuple(0.5 * o),
                           tab + "\t}"])
        lignes.append(tab + "}")

    ecrire(0, 0)
    lignes += ["MOTION", "Frames: %d" % IMAGES, "Frame Time: %.6f" % PAS]
    for k in range(IMAGES):
        a = _angles_source(k)
        u = k / (IMAGES - 1)
        vals = list(g @ np.array([0.0, 0.93 + 0.02 * math.sin(2 * math.pi * u), 0.3 * u]))
        for nom, _, _ in SOURCE:
            locale = tm.matrice_des_canaux(np.array(a.get(nom, (0.0, 0.0, 0.0))), "ZYX")
            vals += list(tm.euler_depuis_matrice(g @ locale @ g.T, "ZYX"))
        lignes.append(" ".join("%.6f" % v for v in vals))
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _squelette_cible(rng: np.random.Generator):
    """Cible : proportions différentes, bras en A à 66° sous l'horizontale, roulis (repères) quelconques."""
    noms, parents, pos, rot = [], [], [], []
    for nom, p, off in SOURCE:
        o = np.asarray(off, dtype=np.float64) * 1.12
        if "Arm" in nom or "Hand" in nom:
            # Le long du bras : même longueur, direction de la pose en A (même côté que la source).
            cote = math.copysign(1.0, o[0]) if abs(o[0]) > 0 else 1.0
            o = np.linalg.norm(o) * np.array([cote * math.cos(REPOS_A), -math.sin(REPOS_A), 0.0])
        noms.append(CIBLE_NOM.get(nom, "mixamorig:" + nom))
        parents.append(p)
        pos.append((pos[p] if p >= 0 else np.array([0.0, 1.0, 0.0])) + o)
        rot.append(_aleatoire_rotation(rng))
    return noms, parents, np.array(pos), np.array(rot)


def _matrice(r: np.ndarray, t: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, t
    return m


def _ecrire_glb(chemin: Path, noms, parents, pos_lia, rot_lia, instants=None, rot_monde=None, pos_racine=None,
                pose_des_noeuds=None, nom_clip="clip") -> None:
    """GLB minimal : une articulation par nœud, une peau, un petit cube lié à chaque articulation, un clip."""
    blob = bytearray()
    vues, accs = [], []

    def ajouter(tableau: np.ndarray, type_: str, composante: int, cible: int | None = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        donnees = np.ascontiguousarray(tableau).tobytes()
        vues.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(donnees),
                     **({"target": cible} if cible else {})})
        blob.extend(donnees)
        acc = {"bufferView": len(vues) - 1, "componentType": composante, "count": int(len(tableau)), "type": type_}
        if type_ in ("VEC3", "SCALAR") and composante == 5126:
            a = np.asarray(tableau, dtype=np.float64).reshape(len(tableau), -1)
            acc["min"], acc["max"] = a.min(0).tolist(), a.max(0).tolist()
        accs.append(acc)
        return len(accs) - 1

    j_n = len(noms)
    monde_lia = [_matrice(rot_lia[j], pos_lia[j]) for j in range(j_n)]
    pose = monde_lia if pose_des_noeuds is None else pose_des_noeuds
    noeuds = []
    for j in range(j_n):
        p = parents[j]
        loc = pose[j] if p < 0 else np.linalg.inv(pose[p]) @ pose[j]
        t, q, s = tm._trs_depuis_matrice(loc)
        noeuds.append({"name": noms[j], "translation": t, "rotation": q, "scale": s,
                       "children": [c for c in range(j_n) if parents[c] == j]})
    # Maillage : un cube de 2 cm à chaque articulation, entièrement lié à elle.
    coins = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=np.float64) * 0.01
    faces_cube = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                           [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    positions = np.concatenate([coins + pos_lia[j] for j in range(j_n)]).astype(np.float32)
    faces = np.concatenate([faces_cube + 8 * j for j in range(j_n)]).astype(np.uint32).reshape(-1)
    joints = np.zeros((len(positions), 4), dtype=np.uint16)
    joints[:, 0] = np.repeat(np.arange(j_n), 8)
    poids = np.zeros((len(positions), 4), dtype=np.float32)
    poids[:, 0] = 1.0
    a_pos = ajouter(positions, "VEC3", 5126, 34962)
    a_j = ajouter(joints, "VEC4", 5123, 34962)
    a_w = ajouter(poids, "VEC4", 5126, 34962)
    a_i = ajouter(faces, "SCALAR", 5125, 34963)
    ibm = np.stack([np.linalg.inv(m).T for m in monde_lia]).astype(np.float32)
    a_ibm = ajouter(ibm.reshape(j_n, 16), "MAT4", 5126)
    noeuds.append({"name": "corps", "mesh": 0, "skin": 0})
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, j_n]}], "nodes": noeuds,
            "meshes": [{"primitives": [{"attributes": {"POSITION": a_pos, "JOINTS_0": a_j, "WEIGHTS_0": a_w},
                                        "indices": a_i, "material": 0}]}],
            "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1.0]}}],
            "skins": [{"joints": list(range(j_n)), "inverseBindMatrices": a_ibm, "skeleton": 0}]}
    if instants is not None:
        a_t = ajouter(np.asarray(instants, dtype=np.float32), "SCALAR", 5126)
        canaux, ech = [], []
        for j in range(j_n):
            p = parents[j]
            q = np.empty((len(instants), 4), dtype=np.float32)
            for k in range(len(instants)):
                r = rot_monde[k, j] if p < 0 else rot_monde[k, p].T @ rot_monde[k, j]
                w, x, y, z = tm.quaternion(r)
                q[k] = (x, y, z, w)
            ech.append({"input": a_t, "output": ajouter(q, "VEC4", 5126), "interpolation": "LINEAR"})
            canaux.append({"sampler": len(ech) - 1, "target": {"node": j, "path": "rotation"}})
        ech.append({"input": a_t, "output": ajouter(np.asarray(pos_racine, dtype=np.float32), "VEC3", 5126),
                    "interpolation": "LINEAR"})
        canaux.append({"sampler": len(ech) - 1, "target": {"node": 0, "path": "translation"}})
        gltf["animations"] = [{"name": nom_clip, "channels": canaux, "samplers": ech}]
    gltf["bufferViews"], gltf["accessors"] = vues, accs
    gltf["buffers"] = [{"byteLength": len(blob)}]
    glb_io.save(str(chemin), gltf, bytes(blob))


def _transfert_de_reference(bvh: Path, noms, parents, pos_lia, rot_lia):
    """Le transfert exact selon la loi retenue, calculé ici pour fabriquer un fichier « livré » parfait."""
    src = tm.lire_bvh(bvh)
    fk = tm.cinematique_bvh(src)
    dirs_c = [[pos_lia[c] - pos_lia[j] for c in range(len(parents)) if parents[c] == j] for j in range(len(parents))]
    rep = fk["positions_repos"]
    dirs_s = [[rep[c] - rep[j] for c in range(len(parents)) if parents[c] == j] for j in range(len(parents))]
    s, _ = tm.correspondance(parents, dirs_c, dirs_s)
    w = tm.transferer_rotations(fk["rotations"], fk["rotations_repos"], s, rot_lia)
    h_s = np.ptp(rep[:, 1])
    h_c = np.ptp(pos_lia[:, 1])
    racine = pos_lia[0] + (fk["positions"][:, 0] - fk["positions"][:1, 0]) * h_c / h_s
    return w, racine, s


@pytest.fixture()
def fichiers(tmp_path: Path):
    rng = np.random.default_rng(11)
    bvh = tmp_path / "salut_source.bvh"
    _ecrire_bvh(bvh)
    noms, parents, pos_lia, rot_lia = _squelette_cible(rng)
    w, racine, s = _transfert_de_reference(bvh, noms, parents, pos_lia, rot_lia)
    return {"dir": tmp_path, "bvh": bvh, "noms": noms, "parents": parents, "pos": pos_lia, "rot": rot_lia,
            "w": w, "racine": racine, "s": s, "t": PAS * np.arange(IMAGES)}


def test_instrument_zero_sur_un_transfert_exact(fichiers):
    f = fichiers
    glb = f["dir"] / "exact.glb"
    _ecrire_glb(glb, f["noms"], f["parents"], f["pos"], f["rot"], f["t"], f["w"], f["racine"], nom_clip="salut")
    r = tm.mesurer_fidelite(f["bvh"], glb, comparer_lois=True)
    assert r["mesurable"], r["motif"]
    assert len(r["appariement"]["paires"]) == len(SOURCE)
    g = r["par_le_temps"]["global"]
    # float32 dans le fichier : quelques millièmes de degré.
    assert g["direction_deg"]["max"] < 0.05 and g["rotation_deg"]["max"] < 0.05
    assert g["ecart_de_torsion_deg"]["max"] < 0.05
    assert r["par_le_temps"]["racine"]["deplacement_sur_taille"]["max"] < 1e-3
    assert r["temps"]["images_en_trop"] == 0 and r["temps"]["rapport_des_durees"] == pytest.approx(1.0, abs=1e-6)
    assert r["temps"]["nom_du_clip"] == "salut"
    # La torsion de l'avant-bras de la source (45° au milieu) est transmise, et la liaison n'en ajoute pas au repos.
    avant_bras = r["par_le_temps"]["par_os"]["mixamorig:LeftForeArm"]
    assert avant_bras["torsion_source_deg"]["max"] > 30.0
    assert avant_bras["ecart_de_torsion_deg"]["max"] < 0.05
    assert abs(r["par_le_temps"]["par_os"]["mixamorig:LeftArm"]["torsion_liaison_deg"]["image_0"]) < 0.05
    # La loi écartée s'écarte du repère de la source dès que le bras quitte le plan des deux repos.
    assert r["loi_ecartee_balancement_torsion"]["ecart_au_repere_source_deg"]["max"] > 10.0


def test_instrument_lit_la_torsion_parasite_l_image_en_trop_et_la_cadence(fichiers):
    f = fichiers
    w = f["w"].copy()
    # 1) Torsion parasite constante de 150° autour de chaque os du bras gauche (ce que le banc a mesuré).
    for nom in ("mixamorig:LeftArm", "mixamorig:LeftForeArm"):
        j = f["noms"].index(nom)
        c = [k for k in range(len(f["parents"])) if f["parents"][k] == j][0]
        axe_local = f["rot"][j].T @ tm._unitaire(f["pos"][c] - f["pos"][j])
        w[:, j] = w[:, j] @ tm.rotation_axe_angle(axe_local, 150 * DEG)
    glb = f["dir"] / "tordu.glb"
    _ecrire_glb(glb, f["noms"], f["parents"], f["pos"], f["rot"], f["t"], w, f["racine"])
    r = tm.mesurer_fidelite(f["bvh"], glb)
    bras = r["par_le_temps"]["par_os"]["mixamorig:LeftArm"]
    assert bras["ecart_de_torsion_deg"]["p50"] == pytest.approx(150.0, abs=0.1)
    assert bras["rotation_deg"]["p50"] == pytest.approx(150.0, abs=0.1)
    assert abs(bras["torsion_liaison_deg"]["image_0"]) == pytest.approx(150.0, abs=0.1)
    # Une torsion autour de l'os ne change pas sa direction : seul l'écart de repère la voit.
    assert max(v["max"] for v in bras["direction_deg"].values()) < 0.05

    # 2) Une image de mise en pose en tête du clip, et le clip joué à 30 images/s au lieu de 20.
    pose_t = np.concatenate([(f["s"] @ f["rot"])[None], f["w"]])
    racine = np.concatenate([f["racine"][:1], f["racine"]])
    t30 = np.arange(IMAGES + 1) / 30.0
    glb2 = f["dir"] / "image_en_trop.glb"
    _ecrire_glb(glb2, f["noms"], f["parents"], f["pos"], f["rot"], t30, pose_t, racine)
    r2 = tm.mesurer_fidelite(f["bvh"], glb2)
    assert r2["temps"]["images_en_trop"] == 1
    assert r2["temps"]["rapport_des_durees"] == pytest.approx(IMAGES / 30.0 / ((IMAGES - 1) * PAS), abs=1e-4)
    assert r2["par_le_temps"]["global"]["direction_deg"]["p95"] > 5.0


def test_instrument_dit_pourquoi_il_ne_conclut_pas(fichiers, tmp_path):
    f = fichiers
    sans_clip = tmp_path / "sans_clip.glb"
    _ecrire_glb(sans_clip, f["noms"], f["parents"], f["pos"], f["rot"])
    r = tm.mesurer_fidelite(f["bvh"], sans_clip)
    assert not r["mesurable"] and "clip vide" in r["motif"]
    autres = tmp_path / "autres_noms.glb"
    _ecrire_glb(autres, ["os_%d" % j for j in range(len(f["noms"]))], f["parents"], f["pos"], f["rot"], f["t"],
                f["w"], f["racine"])
    r = tm.mesurer_fidelite(f["bvh"], autres)
    assert not r["mesurable"] and "non appariés" in r["motif"]
    # Un appariement donné lève l'ambiguïté des noms.
    app = {nom: "os_%d" % j for j, (nom, _, _) in enumerate(SOURCE)}
    r = tm.mesurer_fidelite(f["bvh"], autres, appariement=app)
    assert r["mesurable"] and r["par_le_temps"]["global"]["rotation_deg"]["max"] < 0.05


def test_ecart_d_une_retouche_du_bvh(fichiers, tmp_path):
    """Une retouche appliquée au BVH (ici : l'angle Z du bras gauche multiplié par 1,6, comme l'amplification de
    marche archivée) se mesure contre la source : 0° partout ailleurs, 0,6 × l'angle sur le bras gauche."""
    f = fichiers
    lignes = f["bvh"].read_text(encoding="utf-8").splitlines()
    debut = lignes.index("MOTION") + 3
    col = 6 + 3 * ([n for n, _, _ in SOURCE].index("LeftArm") - 1)    # Zrotation du bras gauche
    retouche = lignes[:debut]
    for ligne in lignes[debut:]:
        v = ligne.split()
        v[col] = "%.6f" % (1.6 * float(v[col]))
        retouche.append(" ".join(v))
    chemin = tmp_path / "retouche.bvh"
    chemin.write_text("\n".join(retouche) + "\n", encoding="utf-8")
    assert tm.comparer_bvh(f["bvh"], f["bvh"])["global_deg"]["max"] == 0.0
    r = tm.comparer_bvh(f["bvh"], chemin)
    assert r["mesurable"]
    # Le bras gauche et ses descendants (avant-bras, main) bougent ensemble dans le repère de la racine.
    assert set(r["par_os"]) == {"LeftArm", "LeftForeArm", "LeftHand"}
    z_max = max(abs(_angles_source(k)["LeftArm"][0]) for k in range(IMAGES))
    assert r["par_os"]["LeftArm"]["max"] == pytest.approx(0.6 * z_max, abs=0.01)
    court = tmp_path / "court.bvh"
    court.write_text("\n".join(lignes[:-1]) + "\n", encoding="utf-8")
    r = tm.comparer_bvh(f["bvh"], court)
    assert not r["mesurable"] and "différents" in r["motif"]


def test_pose_des_noeuds_rangee_en_liaison(fichiers, tmp_path):
    f = fichiers
    pose_t = [_matrice(f["s"][j] @ f["rot"][j], f["pos"][j]) for j in range(len(f["noms"]))]
    glb = tmp_path / "noeuds_en_T.glb"
    _ecrire_glb(glb, f["noms"], f["parents"], f["pos"], f["rot"], f["t"], f["w"], f["racine"], pose_des_noeuds=pose_t)
    sortie = tmp_path / "sans_animation.glb"
    rep = tm.preparer_sans_animation(glb, sortie)
    assert rep["animations_retirees"] == 1 and rep["noeuds_en_liaison"] == len(f["noms"])
    from monde import glb_lecture
    gltf, _ = glb_lecture.lire(sortie)
    mm = glb_lecture.matrices_monde(gltf)
    for j in range(len(f["noms"])):
        assert np.allclose(mm[j][:3, :3], f["rot"][j], atol=1e-5)
        assert np.allclose(mm[j][:3, 3], f["pos"][j], atol=1e-5)
    assert "animations" not in gltf


# --------------------------------------------------------------------------- de bout en bout par Blender

def _blender() -> str | None:
    try:
        import rigify_autorig
        return rigify_autorig.find_blender()
    except Exception:  # noqa: BLE001 - un environnement sans Blender saute le test
        return None


@pytest.mark.skipif(_blender() is None, reason="Blender introuvable")
def test_bout_en_bout_par_blender(fichiers):
    """La voie native (rigify_autorig._retarget_bvh_on_mia → mia_mocap_retarget.py → mocap_bake_bpy) sur un
    squelette en A aux repères quelconques et un BVH en T construits ici."""
    import rigify_autorig

    f = fichiers
    entree = f["dir"] / "cible_riggee.glb"
    _ecrire_glb(entree, f["noms"], f["parents"], f["pos"], f["rot"])
    sortie = f["dir"] / "cible_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(f["bvh"]), str(sortie),
                                                      nom_du_clip="salue puis se met en garde")
    assert ok, journal
    r = tm.mesurer_fidelite(f["bvh"], sortie)
    assert r["mesurable"], r["motif"]
    t = r["temps"]
    # Pas d'image de mise en pose, la cadence et le nom de la source.
    assert t["images_en_trop"] == 0, t
    assert t["rapport_des_durees"] == pytest.approx(1.0, abs=0.01), t
    assert t["nom_du_clip"] == "salue puis se met en garde"
    g = r["par_le_temps"]["global"]
    # Les os suivent la source : directions et repères complets au degré près (échantillonnage et float32).
    assert g["direction_deg"]["p95"] < 1.0 and g["direction_deg"]["max"] < 2.0, g
    assert g["rotation_deg"]["p95"] < 1.0, g
    assert r["par_le_temps"]["image_0"]["rotation_deg_max"] < 1.0
    # Le buste s'incline de 35° : aucun serrage de colonne ne l'a tronqué.
    assert r["par_le_temps"]["par_os"]["mixamorig:Spine1"]["rotation_deg"]["max"] < 1.0
    # La pose des nœuds du fichier livré est la liaison.
    from monde import glb_lecture
    gltf, binaire = glb_lecture.lire(sortie)
    mm = glb_lecture.matrices_monde(gltf)
    peau = gltf["skins"][0]
    ibm = glb_lecture.accesseur(gltf, binaire, peau["inverseBindMatrices"]).reshape(-1, 4, 4)
    ecart = max(float(np.abs(mm[j] @ m.T - np.eye(4)).max()) for j, m in zip(peau["joints"], ibm))
    assert ecart < 1e-4


@pytest.mark.skipif(_blender() is None, reason="Blender introuvable")
def test_bout_en_bout_source_dont_la_verticale_est_z(fichiers):
    """Voie native, source écrite dans un monde +Z vertical : la convention d'axes est mesurée et donnée à l'import,
    le personnage est livré debout et le mouvement suit la source ; la translation de la racine est gardée (aucun
    os ne s'étire, mesuré), et le rapport du transfert le dit."""
    import json

    import rigify_autorig

    f = fichiers
    z_haut = f["dir"] / "salut_z_haut.bvh"
    _ecrire_bvh_dans_un_monde(z_haut, tm.rotation_axe_angle(np.array([1.0, 0.0, 0.0]), math.pi / 2))
    entree = f["dir"] / "cible_riggee.glb"
    _ecrire_glb(entree, f["noms"], f["parents"], f["pos"], f["rot"])
    sortie = f["dir"] / "cible_animee_z.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(z_haut), str(sortie), nom_du_clip="salut")
    assert ok, journal
    r = tm.mesurer_fidelite(z_haut, sortie)
    assert r["mesurable"], r["motif"]
    g = r["par_le_temps"]["global"]
    assert g["direction_deg"]["p95"] < 1.0 and g["rotation_deg"]["p95"] < 1.0, g
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 1.0
    assert any("verticale de la source selon Z" in l for l in r["limites"]), r["limites"]
    # Debout : à mi-clip, le bassin → la tête a la direction qu'il a dans le même salut écrit +Y vertical (le buste
    # s'y incline de 35° : il n'est pas vertical, il est comme la source).
    c = tm.lire_squelette_glb(sortie)
    milieu = len(c["monde"]) // 2
    v = (c["monde"][milieu, c["noms"].index("mixamorig:Head"), :3, 3]
         - c["monde"][milieu, c["noms"].index("mixamorig:Hips"), :3, 3])
    fk = tm.cinematique_bvh(tm.lire_bvh(f["bvh"]))
    noms_source = [n for n, _, _ in SOURCE]
    attendu = fk["positions"][milieu, noms_source.index("Head")] - fk["positions"][milieu, noms_source.index("Hips")]
    assert math.degrees(math.acos(float(np.clip(tm._unitaire(v) @ tm._unitaire(attendu), -1, 1)))) < 1.0, (v, attendu)
    assert v[1] > 0.8 * np.linalg.norm(v), v
    rapport = json.loads(sortie.with_suffix(".transfert.json").read_text(encoding="utf-8"))
    etapes = rapport["steps"]
    assert (etapes["convention_d_axes"]["axis_forward"], etapes["convention_d_axes"]["axis_up"]) == ("Y", "Z")
    assert etapes["racine"]["translation"] == "gardée"
    assert etapes["racine"]["etirement_avec_translation"]["mesurable"]
    assert not etapes["racine"]["etirement_avec_translation"]["etire"], etapes["racine"]


# --------------------------------------------------------------------------- 2e réparation (28/11/2026) : côtés, motifs, temps

def _echanger_gauche_droite(noms: list[str]) -> list[str]:
    """Les mêmes os, gauche et droite échangées dans les NOMS seulement (la géométrie ne bouge pas) : le fichier livré
    par un transfert aux membres échangés, vu par un instrument qui apparie par les noms."""
    return [n.replace("Left", "\0").replace("Right", "Left").replace("\0", "Right") for n in noms]


def test_lateralite_voit_des_membres_echanges_et_la_geometrie_les_remet(fichiers):
    """Jumeaux reconnus par la hiérarchie (jambes sous le bassin, épaules sous la poitrine) : un appariement exact est
    rangé du même côté (cos = 1) ; le même aux bras échangés est vu inversé, et corriger_la_lateralite le remet par la
    seule géométrie (sans lire un nom)."""
    f = fichiers
    src = tm.lire_bvh(f["bvh"])
    repos = tm.cinematique_bvh(src)["positions_repos"]
    paires = tm.apparier(src["noms"], f["noms"], parents_source=src["parents"], parents_cible=f["parents"],
                         positions_source=repos, positions_cible=f["pos"])
    assert len(paires) == len(SOURCE)
    juste = tm.lateralite(repos, src["parents"], f["pos"], f["parents"], paires, (0.0, 1.0, 0.0))
    assert juste["mesurable"] and not juste["inversee"]
    assert len(juste["couples"]) == 2 and all(c["cos_median"] > 0.99 for c in juste["couples"]), juste
    noms = [n for n, _, _ in SOURCE]
    gauche = [noms.index(n) for n in ("LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand")]
    droite = [noms.index(n) for n in ("RightShoulder", "RightArm", "RightForeArm", "RightHand")]
    croisees = list(paires)
    for g_, d_ in zip(gauche, droite):
        croisees[g_], croisees[d_] = (d_, paires[g_][1]), (g_, paires[d_][1])
    faux = tm.lateralite(repos, src["parents"], f["pos"], f["parents"], croisees, (0.0, 1.0, 0.0))
    assert faux["inversee"] and min(c["cos_median"] for c in faux["couples"]) < -0.99, faux
    remises, rapport = tm.corriger_la_lateralite(repos, src["parents"], f["pos"], f["parents"], croisees,
                                                 (0.0, 1.0, 0.0))
    assert sorted(remises) == sorted(paires) and len(rapport["echanges"]) == 1 and not rapport["inversee"], rapport


def test_instrument_dit_une_lateralite_inversee(fichiers):
    """Le transfert exact, livré avec gauche et droite échangées (noms échangés : chaque nom gauche porte l'os et le
    mouvement de droite) : l'instrument le dit dans ses limites et dans « lateralite », sur tout le clip."""
    f = fichiers
    glb = f["dir"] / "echange.glb"
    _ecrire_glb(glb, _echanger_gauche_droite(f["noms"]), f["parents"], f["pos"], f["rot"], f["t"], f["w"],
                f["racine"])
    r = tm.mesurer_fidelite(f["bvh"], glb)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["lateralite"]["inversee"], r["par_le_temps"]["lateralite"]
    assert any("latéralité inversée" in l for l in r["limites"]), r["limites"]
    exact = f["dir"] / "exact_cote.glb"
    _ecrire_glb(exact, f["noms"], f["parents"], f["pos"], f["rot"], f["t"], f["w"], f["racine"])
    r2 = tm.mesurer_fidelite(f["bvh"], exact)
    assert not r2["par_le_temps"]["lateralite"]["inversee"] and r2["par_le_temps"]["lateralite"]["mesurable"]
    assert not any("latéralité" in l for l in r2["limites"]), r2["limites"]


@pytest.mark.skipif(_blender() is None, reason="Blender introuvable")
def test_bout_en_bout_cible_aux_noms_sans_rapport_et_roulis_quelconques(fichiers):
    """Une cible dont aucun os ne porte un nom du BVH (« os_00 »…), aux roulis quelconques : l'appariement est celui que
    l'outil de transfert reconnaît par la structure (direction des os fixée par le squelette, pas par la queue devinée à
    l'import : avant la réparation, « Top of spine os_04 has 0 children »), ses côtés vérifiés par la géométrie au
    repos puis sur le clip. Le mouvement livré suit la source (mesuré avec l'appariement donné à l'instrument), côtés
    compris."""
    import json

    import rigify_autorig

    f = fichiers
    noms = ["os_%02d" % k for k in range(len(f["noms"]))]
    entree = f["dir"] / "cible_anonyme.glb"
    _ecrire_glb(entree, noms, f["parents"], f["pos"], f["rot"])
    sortie = f["dir"] / "cible_anonyme_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(f["bvh"]), str(sortie), nom_du_clip="salut")
    assert ok, journal.strip().splitlines()[-1]
    appariement = {n: noms[k] for k, (n, _, _) in enumerate(SOURCE)}
    r = tm.mesurer_fidelite(f["bvh"], sortie, appariement=appariement)
    assert r["mesurable"], r["motif"]
    assert not r["par_le_temps"]["lateralite"]["inversee"], r["par_le_temps"]["lateralite"]
    assert r["par_le_temps"]["global"]["direction_os_a_un_enfant_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 1.0, r["par_le_temps"]["racine"]
    etapes = json.loads(sortie.with_suffix(".transfert.json").read_text(encoding="utf-8"))["steps"]
    assert etapes["transfert"]["appariement"]["source"] == "module externe"
    assert etapes["lateralite_apres_transfert"]["mesurable"] and not etapes["lateralite_apres_transfert"]["inversee"]


@pytest.mark.skipif(_blender() is None, reason="Blender introuvable")
def test_bout_en_bout_le_refus_porte_le_message_du_module_externe(fichiers, tmp_path):
    """Un BVH dont le bassin n'a qu'un enfant (ni jambes ni colonne reconnaissables) : l'outil de transfert s'arrête.
    Le refus porte SON message (et non « loi jamais appliquée »), en dernière ligne du journal rendu entier."""
    import rigify_autorig

    f = fichiers
    bvh = tmp_path / "sans_jambes.bvh"
    lignes = ["HIERARCHY", "ROOT Hips", "{", "\tOFFSET 0 0 0",
              "\tCHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation",
              "\tJOINT Spine", "\t{", "\t\tOFFSET 0 0.1 0", "\t\tCHANNELS 3 Zrotation Yrotation Xrotation",
              "\t\tEnd Site", "\t\t{", "\t\t\tOFFSET 0 0.1 0", "\t\t}", "\t}", "}",
              "MOTION", "Frames: %d" % IMAGES, "Frame Time: %.6f" % PAS]
    lignes += ["0 0.93 %.6f 0 %.6f 0 0 0 %.6f" % (0.3 * k / IMAGES, 10.0 * k / IMAGES, 5.0 * k / IMAGES)
               for k in range(IMAGES)]
    bvh.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    entree = f["dir"] / "cible_riggee.glb"
    _ecrire_glb(entree, f["noms"], f["parents"], f["pos"], f["rot"])
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(tmp_path / "x.glb"),
                                                      nom_du_clip="essai")
    assert not ok
    motif = journal.strip().splitlines()[-1]
    assert motif.startswith("MOTIF:") and "retarget_bvh" in motif, motif
    assert "jamais appliquée" not in motif and "aucun message" not in motif, motif
    assert len(journal) > 400


@pytest.mark.skipif(_blender() is None, reason="Blender introuvable")
def test_bout_en_bout_voie_hy_motion_temps_du_mouvement(fichiers, tmp_path):
    """Voie HY-Motion (matrices SO(3) à côté du BVH, `<bvh>.smplx_data.npz` construit ici : le squelette du BVH du test
    aux indices SMPL-X, phalanges près de la main, rotations nulles, bassin qui avance) : le clip a la cadence du BVH
    (20 images/s ici, plus 30 en dur) et autant d'images que le mouvement (plus de clé de première pose en double à
    l'image 0)."""
    import rigify_autorig

    f = fichiers
    smpl = ["Hips", "LeftUpLeg", "RightUpLeg", "Spine", "LeftLeg", "RightLeg", "Spine1", "LeftFoot", "RightFoot",
            "Spine2", "LeftToe", "RightToe", "Neck", "LeftShoulder", "RightShoulder", "Head", "LeftArm", "RightArm",
            "LeftForeArm", "RightForeArm", "LeftHand", "RightHand"]
    repos = tm.cinematique_bvh(tm.lire_bvh(f["bvh"]))["positions_repos"]
    noms = [n for n, _, _ in SOURCE]
    j = np.zeros((52, 3))
    for i, n in enumerate(smpl):
        j[i] = repos[noms.index(n)]
    for i in range(22, 52):                              # phalanges : 2 cm au-delà de la main de leur côté
        main = j[20] if i < 37 else j[21]
        j[i] = main + np.array([0.02 * np.sign(main[0]), 0.0, 0.0]) * (1 + (i - 22) % 3)
    rot = np.tile(np.eye(3), (IMAGES, 52, 1, 1))
    monde = np.tile(j, (IMAGES, 1, 1)) + np.linspace(0.0, 0.3, IMAGES)[:, None, None] * np.array([0.0, 0.0, 1.0])
    bvh = tmp_path / "hy.bvh"
    shutil.copy(f["bvh"], bvh)
    np.savez(str(bvh) + ".smplx_data.npz", global_rot_mats=rot, joints_world=monde, j_template=j)
    entree = tmp_path / "cible_riggee.glb"
    _ecrire_glb(entree, f["noms"], f["parents"], f["pos"], f["rot"])
    sortie = tmp_path / "hy_anime.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(sortie), nom_du_clip="salut")
    assert ok, journal[-3000:]
    assert "smplx_so3_52bones" in journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    t = r["temps"]
    assert t["images_cible"] == IMAGES and t["images_en_trop"] == 0, t
    assert t["rapport_des_durees"] == pytest.approx(1.0, abs=1e-3), t
    assert abs(t["debut_du_clip_s"]) < 1e-6, t
