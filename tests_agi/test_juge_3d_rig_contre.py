"""Contre-épreuve de juge_3d.rig : valeurs calculables à la main, invariances, entrées dégénérées, et les défauts
que l'auteur du module n'a pas prévus.

Les tests de la première moitié (valeurs exactes, invariances, dégénérés) doivent passer. Ceux de la seconde
moitié (« DEFAUT ») échouent aujourd'hui : chacun reproduit un défaut mesuré, et ne passera que lorsque le module
cessera de donner, pour cette entrée, une valeur fausse ou qui ressemble à un succès.

Aucun sujet : tubes et triangles élémentaires écrits dans de vrais GLB, avec les fabriques de test_juge_3d_rig.
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import rig  # noqa: E402
from test_juge_3d_rig import (BRAS, TRANSITION, _bras, _bras_lisse, _deux_os, _droite, _ecrire_glb,  # noqa: E402
                              _tube)


# --------------------------------------------------------------------------------------------- fabrication

def _coude(r):
    return next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "coude")


def _modifier(source: Path, destination: Path, fonction) -> Path:
    """Réécrit le JSON d'un GLB (le tampon binaire est conservé tel quel)."""
    brut = bytearray(source.read_bytes())
    longueur = struct.unpack_from("<I", brut, 12)[0]
    gltf = json.loads(brut[20:20 + longueur])
    reste = bytes(brut[20 + longueur:])
    resultat = fonction(gltf, reste)
    if resultat is not None:
        reste = resultat
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte + reste
    destination.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    return destination


def _renumeroter(source: Path, destination: Path, permutation: dict[int, int]) -> Path:
    """Même squelette, mêmes poids, mêmes positions : seuls les numéros des nœuds changent."""
    def f(gltf, _):
        nouveaux = [None] * len(gltf["nodes"])
        for ancien, nouveau in permutation.items():
            nouveaux[nouveau] = gltf["nodes"][ancien]
        for noeud in nouveaux:
            if "children" in noeud:
                noeud["children"] = [permutation[c] for c in noeud["children"]]
        gltf["nodes"] = nouveaux
        gltf["scenes"][0]["nodes"] = [permutation[n] for n in gltf["scenes"][0]["nodes"]]
        gltf["skins"][0]["joints"] = [permutation[n] for n in gltf["skins"][0]["joints"]]
    return _modifier(source, destination, f)


def _scinder_en_deux_primitives(source: Path, destination: Path) -> Path:
    """Les faces du maillage réparties sur deux primitives qui partagent les mêmes sommets."""
    def f(gltf, reste):
        taille = struct.unpack_from("<I", reste, 0)[0]
        binaire = bytearray(reste[8:8 + taille])
        primitive = gltf["meshes"][0]["primitives"][0]
        acc = gltf["accessors"][primitive["indices"]]
        vue = gltf["bufferViews"][acc["bufferView"]]
        faces = np.frombuffer(bytes(binaire[vue["byteOffset"]:vue["byteOffset"] + acc["count"] * 4]),
                              np.uint32).reshape(-1, 3)
        milieu = len(faces) // 2
        nouvelles = []
        for morceau in (faces[:milieu], faces[milieu:]):
            while len(binaire) % 4:
                binaire.append(0)
            gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": morceau.nbytes})
            binaire.extend(np.ascontiguousarray(morceau).tobytes())
            gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5125,
                                      "count": int(morceau.size), "type": "SCALAR"})
            nouvelles.append(len(gltf["accessors"]) - 1)
        deuxieme = dict(primitive, indices=nouvelles[1])
        primitive["indices"] = nouvelles[0]
        gltf["meshes"][0]["primitives"].append(deuxieme)
        gltf["buffers"][0]["byteLength"] = len(binaire)
        while len(binaire) % 4:
            binaire.append(0)
        return struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire)
    return _modifier(source, destination, f)


# --------------------------------------------------------------------------------------------- valeurs à la main

def test_etirement_exact_d_une_marche_d_escalier_au_coude(tmp_path):
    """Anneau à x = 1 lié au coude, anneau à x = 0,95 lié à l'épaule : arête de 0,05. Un sommet à y = −0,2 du coude,
    tourné de 60° autour de z, passe de (1 ; −0,2) à (1 + 0,2·sin 60° ; −0,2·cos 60°) : l'arête devient
    √(0,2232² + 0,1²) = 0,24458, soit un étirement de 0,24458/0,05 − 1 = 3,8917."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: (x >= 1.0).astype(float))
    r = rig.mesurer(_ecrire_glb(tmp_path / "marche.glb", s, f, j, w, BRAS))
    assert _coude(r)["etirement"]["max"] == pytest.approx(3.8917, abs=5e-3)
    assert _coude(r)["etirement"]["pire_epreuve"]["angle_deg"] == 60.0


def test_fissure_exacte_de_deux_sommets_confondus_aux_poids_opposes(tmp_path):
    """A = A' = (1 ; 0,2 ; 0) : A suit le coude, A' reste à l'épaule. À 60° autour de x ou de z, A s'écarte de
    0,2·2·sin 30° = 0,2 ; la diagonale du maillage soudé vaut √(1 + 0,04 + 0,09)."""
    A, B, C, D, E = (1, .2, 0), (.5, 0, 0), (.5, .2, .3), (1.5, 0, 0), (1.5, .2, .3)
    sommets = np.array([A, B, C, A, D, E], float)
    faces = [(0, 1, 2), (3, 4, 5)]
    j = np.array([[1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]])
    w = np.array([[1.0, 0, 0, 0]] * 6)
    r = rig.mesurer(_ecrire_glb(tmp_path / "fissure.glb", sommets, faces, j, w, BRAS))
    assert r["structure"]["sommets_soudes"] == 5
    assert r["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] == pytest.approx(0.2 / np.sqrt(1.13), abs=2e-3)
    assert r["structure"]["liaison"]["fissure_au_repos_relative"] == 0.0


def test_un_bras_a_transition_lisse_ne_retourne_aucun_triangle_a_30_degres(tmp_path):
    r = rig.mesurer(_bras_lisse(tmp_path))
    assert r["epreuve_de_pose"]["agregat"]["part_triangles_retournes"]["valeur"] == 0.0
    assert r["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] == 0.0


# --------------------------------------------------------------------------------------------- invariances

def _cles(r):
    c, a = _coude(r), r["epreuve_de_pose"]["agregat"]
    return {"p99": c["etirement"]["p99"], "max": c["etirement"]["max"], "vol": c["variation_volume"]["min"],
            "ret": a["part_triangles_retournes"]["valeur"], "fissure": a["fissure_relative"]["valeur"],
            "parasite": a["part_aire_parasite"]["valeur"], "saut": r["continuite"]["saut"]["max"],
            "rigide": r["rigidite"]["part_aire_liee_a_un_seul_os"], "faces": r["structure"]["faces"]}


def _egaux(a, b, rel=1e-2):
    for cle in a:
        assert a[cle] == pytest.approx(b[cle], rel=rel, abs=1e-6), cle


def test_l_unite_multipliee_par_mille_ne_change_rien(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    base = rig.mesurer(_ecrire_glb(tmp_path / "m.glb", s, f, j, w, BRAS))
    km = [(n, p, tuple(1000 * np.asarray(x))) for n, p, x in BRAS]
    grand = rig.mesurer(_ecrire_glb(tmp_path / "km.glb", 1000 * s, f, j, w, km))
    _egaux(_cles(base), _cles(grand), 1e-4)
    assert grand["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"] < 1e-6


@pytest.mark.parametrize("racine", [
    {"scale": [-1.0, 1.0, 1.0]},
    {"scale": [1.0, 1.0, -1.0]},
    {"scale": [-0.01, 0.01, 0.01], "rotation": [0.0, 0.3, 0.0, np.sqrt(1 - 0.09)], "translation": [1.0, 2.0, 3.0]},
])
def test_un_noeud_racine_en_miroir_ou_a_l_echelle_ne_change_rien(tmp_path, racine):
    base = rig.mesurer(_bras_lisse(tmp_path))
    deplace = rig.mesurer(_bras_lisse(tmp_path, "racine.glb", racine=racine))
    assert deplace["mesurable"] is True
    _egaux(_cles(base), _cles(deplace), 1e-2)
    assert deplace["pose_des_noeuds"]["deplacement_residuel_relatif"]["max"] < 1e-5


def test_le_decoupage_en_deux_primitives_ne_change_rien(tmp_path):
    entier = _bras_lisse(tmp_path)
    scinde = _scinder_en_deux_primitives(entier, tmp_path / "deux.glb")
    a, b = rig.mesurer(entier), rig.mesurer(scinde)
    assert b["structure"]["primitives"]["skinnees"] == 2
    assert b["structure"]["sommets_soudes"] == a["structure"]["sommets_soudes"]
    _egaux(_cles(a), _cles(b), 1e-6)


def test_la_sortie_est_serialisable_et_deterministe(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    chemin = _ecrire_glb(tmp_path / "d.glb", s, f, j, w, BRAS)
    un, deux = json.dumps(rig.mesurer(chemin)), json.dumps(rig.mesurer(str(chemin)))
    assert un == deux and "NaN" not in un and "Infinity" not in un


def test_une_symetrie_exacte_est_trouvee_sans_aucun_nom(tmp_path):
    gauche, gf, _ = _tube(_droite((0.25, 0.9, 0), (0.25, 0.0, 0), 31), 0.1)
    droite, df, _ = _tube(_droite((-0.25, 0.9, 0), (-0.25, 0.0, 0), 31), 0.1)
    S = np.concatenate([gauche, droite])
    F = np.concatenate([gf, df + len(gauche)])
    os_ = [("os_%d" % k, p, x) for k, (p, x) in enumerate([(-1, (0, 1.0, 0)), (0, (0.25, 0.9, 0)),
                                                          (0, (-0.25, 0.9, 0))])]
    j = np.where((S[:, 0] > 0)[:, None], [1, 0, 0, 0], [2, 0, 0, 0])
    r = rig.mesurer(_ecrire_glb(tmp_path / "sym.glb", S, F, j, np.tile([1.0, 0, 0, 0], (len(S), 1)), os_))
    assert r["symetrie"]["bilateral"] is True and r["symetrie"]["paires"] == 1
    assert r["symetrie"]["part_des_poids_lateraux_de_l_autre_cote"] == 0.0
    assert r["symetrie"]["par_les_noms"]["mesurable"] is False        # « os_1 » ne dit pas son côté


# --------------------------------------------------------------------------------------------- dégénérés

def _jamais_un_succes(r):
    assert r["mesurable"] is False and r.get("motif")
    assert "structure" not in r and "epreuve_de_pose" not in r


def test_les_entrees_degenerees_ne_sont_jamais_un_succes(tmp_path):
    import trimesh

    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    _jamais_un_succes(rig.mesurer(tmp_path / "absent.glb"))
    _jamais_un_succes(rig.mesurer(tmp_path))                                           # un dossier
    _jamais_un_succes(rig.mesurer(_ecrire_glb(tmp_path / "vide.glb", s, np.zeros((0, 3), np.uint32), j, w, BRAS)))
    _jamais_un_succes(rig.mesurer(_ecrire_glb(tmp_path / "nuls.glb", s, f, j, np.zeros_like(w), BRAS)))
    nan = s.copy()
    nan[5] = np.nan
    _jamais_un_succes(rig.mesurer(_ecrire_glb(tmp_path / "nan.glb", nan, f, j, w, BRAS)))
    (tmp_path / "statique.glb").write_bytes(trimesh.Trimesh(s, f, process=False).export(file_type="glb"))
    _jamais_un_succes(rig.mesurer(tmp_path / "statique.glb"))                           # ni peau, ni UV, ni texture
    (tmp_path / "zero.glb").write_bytes(b"")
    _jamais_un_succes(rig.mesurer(tmp_path / "zero.glb"))
    entier = _bras_lisse(tmp_path)
    (tmp_path / "tronque.glb").write_bytes(entier.read_bytes()[:200])
    _jamais_un_succes(rig.mesurer(tmp_path / "tronque.glb"))
    (tmp_path / "x.gltf").write_text("{}")
    _jamais_un_succes(rig.mesurer(tmp_path / "x.gltf"))
    _jamais_un_succes(rig.mesurer(_modifier(entier, tmp_path / "sans_joints.glb",
                                            lambda g, _: g["skins"][0].__setitem__("joints", []))))
    _jamais_un_succes(rig.mesurer(_modifier(entier, tmp_path / "draco.glb",
                                            lambda g, _: g.__setitem__("extensionsRequired",
                                                                       ["KHR_draco_mesh_compression"]))))


# --------------------------------------------------------------------------------------------- DEFAUTS

def test_DEFAUT_le_p99_d_etirement_depend_de_la_finesse_du_maillage(tmp_path):
    """Les centiles sont pondérés par L² : raffiner le long du bras ne change pas la déformation du coude mais
    change le centile de 47 % (0,314 → 0,168), parce que l'arête circonférentielle, longue et peu étirée, pèse
    plus que l'arête axiale, courte et étirée."""
    p99 = []
    for longueur in (41, 401):
        s, f = _tube(_droite((0.0, 0, 0), (2.0, 0, 0), longueur), 0.2, 24)[:2]
        j, w = _deux_os(s, TRANSITION)
        p99.append(_coude(rig.mesurer(_ecrire_glb(tmp_path / ("l%d.glb" % longueur), s, f, j, w, BRAS)))
                   ["etirement"]["p99"])
    assert p99[1] == pytest.approx(p99[0], rel=0.05), p99


def test_DEFAUT_une_marche_d_escalier_disparait_des_centiles_quand_le_maillage_s_affine(tmp_path):
    """Une marche de poids est un déchirement quelle que soit la finesse : étirement p99 de 2,44 à 41 anneaux, 0,0
    à 121 et 401 ; saut de poids p99 de 1,0 à 0,0. Seul le maximum la voit encore."""
    p99, saut = [], []
    for longueur in (41, 401):
        s, f = _tube(_droite((0.0, 0, 0), (2.0, 0, 0), longueur), 0.2, 24)[:2]
        j, w = _deux_os(s, lambda x: (x >= 1.0).astype(float))
        r = rig.mesurer(_ecrire_glb(tmp_path / ("m%d.glb" % longueur), s, f, j, w, BRAS))
        p99.append(_coude(r)["etirement"]["p99"])
        saut.append(r["continuite"]["saut"]["p99"])
    assert p99[1] > 0.5 * p99[0] and saut[1] > 0.5 * saut[0], (p99, saut)


def test_DEFAUT_la_part_dominee_par_un_os_plus_loin_depend_du_maillage_sur_un_rig_propre(tmp_path):
    """Un bras propre à transition lisse : 6,8 % à 41 anneaux, 5,7 % à 81 (−17 %), et 0,54 sur le personnage réel."""
    valeurs = []
    for longueur in (41, 81):
        r = rig.mesurer(_bras_lisse(tmp_path, "g%d.glb" % longueur, long=longueur))
        valeurs.append(r["captation_au_repos"]["geodesique"]["part_aire_dominee_par_un_os_plus_loin_qu_un_autre"])
    assert valeurs[1] == pytest.approx(valeurs[0], rel=0.05), valeurs


def test_DEFAUT_l_ecart_de_liaison_est_mesure_aux_coins_de_la_boite_et_non_sur_les_sommets_pilotes(tmp_path):
    """Poignet à l'extrémité d'un bras de 10, qui ne pilote que les 2 % du bout ; sa matrice de liaison inverse est
    tournée de 2° autour de son centre. Le déplacement réel de ses sommets vaut 0,00078 de la diagonale ; l'écart
    rapporté vaut 0,0349 (×45), parce qu'il est lu au coin de la boîte englobante, à 10 du poignet."""
    s, f, _ = _tube(_droite((0, 0, 0), (10, 0, 0), 101), 0.2, 16)
    j, w = _deux_os(s, lambda x: np.clip((x - 9.8) / 0.2, 0, 1))
    os2 = [("epaule", -1, (0, 0, 0)), ("poignet", 0, (10, 0, 0))]
    chemin = _ecrire_glb(tmp_path / "l.glb", s, f, j, w, os2)

    def fausser(gltf, reste):
        taille = struct.unpack_from("<I", reste, 0)[0]
        binaire = bytearray(reste[8:8 + taille])
        acc = gltf["accessors"][gltf["skins"][0]["inverseBindMatrices"]]
        debut = gltf["bufferViews"][acc["bufferView"]]["byteOffset"]
        ibm = np.frombuffer(bytes(binaire[debut:debut + 128]), np.float32).reshape(2, 4, 4).copy()
        th = np.radians(2.0)
        rot, t1, t2 = np.eye(4), np.eye(4), np.eye(4)
        rot[:2, :2] = [[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]]
        t1[:3, 3], t2[:3, 3] = (10, 0, 0), (-10, 0, 0)
        ibm[1] = (ibm[1].T @ (t1 @ rot @ t2)).T
        binaire[debut:debut + 128] = ibm.astype(np.float32).tobytes()
        return struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire)

    r = rig.mesurer(_modifier(chemin, tmp_path / "l2.glb", fausser))
    diagonale = np.linalg.norm(np.ptp(s, axis=0))
    centre = np.array([10.0, 0, 0])
    rot3 = np.array([[np.cos(np.radians(2)), -np.sin(np.radians(2)), 0], [np.sin(np.radians(2)), np.cos(np.radians(2)), 0],
                     [0, 0, 1]])
    reel = (np.linalg.norm((s - centre) @ (rot3 - np.eye(3)).T, axis=1) * w[:, 1]).max() / diagonale
    mesure = r["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"]
    assert mesure <= 5 * reel, (mesure, reel)


def test_DEFAUT_la_captation_entre_cuisses_freres_est_dite_contigue(tmp_path):
    """Deux jambes dont les poids sont échangés (la gauche suit la cuisse droite et inversement) : « non contigu »
    traite les os frères (même parent) comme contigus, et la pièce emportée entière n'est pas du déplacement
    parasite. Il reste une mesure qui voit 1,0, mais l'auteur la déclare élevée même sur un rig correct (0,54)."""
    gauche, gf, _ = _tube(_droite((0.25, 0.9, 0), (0.25, 0.0, 0), 31), 0.1)
    droite, df, _ = _tube(_droite((-0.25, 0.9, 0), (-0.25, 0.0, 0), 31), 0.1)
    S = np.concatenate([gauche, droite])
    F = np.concatenate([gf, df + len(gauche)])
    os_ = [("bassin", -1, (0, 1.0, 0)), ("cuisse_L", 0, (0.25, 0.9, 0)), ("cuisse_R", 0, (-0.25, 0.9, 0))]
    j = np.where((S[:, 0] > 0)[:, None], [2, 0, 0, 0], [1, 0, 0, 0])
    r = rig.mesurer(_ecrire_glb(tmp_path / "croise.glb", S, F, j, np.tile([1.0, 0, 0, 0], (len(S), 1)), os_))
    assert r["captation_au_repos"]["geodesique"]["part_aire_dominee_par_un_os_non_contigu_au_plus_proche"] > 0.5


def test_DEFAUT_un_voisin_capte_en_entier_ne_donne_aucun_deplacement_parasite(tmp_path):
    """Le second cylindre tient tout entier dans la zone du coude : poids 1 sur le coude pour chaque sommet. Le
    déplacement parasite (aire et déplacement maximal) vaut 0 ; seule la rubrique « pièce séparée emportée
    entière » (celle d'un œil ou d'un casque) le porte, indiscernable d'une pièce légitime."""
    bs, bf = _bras()
    vs, vf, _ = _tube(_droite((1.4, 0.55, 0), (2.0, 0.55, 0), 21), 0.2)
    S = np.concatenate([bs, vs])
    F = np.concatenate([bf, vf + len(bs)])
    j, w = _deux_os(S, TRANSITION)
    assert set(np.unique(w[len(bs):, 1])) == {1.0}
    r = rig.mesurer(_ecrire_glb(tmp_path / "entier.glb", S, F, j, w, BRAS))
    a = r["epreuve_de_pose"]["agregat"]
    assert a["part_aire_parasite"]["valeur"] > 0.1 or a["deplacement_parasite_max"]["valeur"] > 0.1


def test_DEFAUT_un_bruit_sous_le_pas_de_quantification_cree_de_fausses_captations(tmp_path):
    """Plateau 0,5/0,5 de x = 0,8 à 1,2 ; un bruit de 1e-4 sur les poids (40 fois sous le pas d'un poids 8 bits)
    fait passer le nombre d'os en plusieurs morceaux de 0 à 2 (9 et 6 morceaux)."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.where(x < 0.8, 0.0, np.where(x > 1.2, 1.0, 0.5)))
    propre = rig.mesurer(_ecrire_glb(tmp_path / "plateau.glb", s, f, j, w, BRAS))
    bruit = np.random.default_rng(0).uniform(-1e-4, 1e-4, len(s))
    w2 = w.copy()
    w2[:, 0] += bruit
    w2[:, 1] -= bruit
    bruite = rig.mesurer(_ecrire_glb(tmp_path / "plateau_bruit.glb", s, f, j, w2, BRAS))
    assert propre["captation_au_repos"]["os_en_plusieurs_morceaux"] == 0
    assert bruite["captation_au_repos"]["os_en_plusieurs_morceaux"] == 0


def test_DEFAUT_la_soudure_par_grille_laisse_39_pour_cent_des_sommets_non_soudes_a_1e7(tmp_path):
    """Soupe de triangles dont chaque sommet est décalé de 1e-7·diagonale (l'ordre de l'arrondi float32) : 986
    sommets attendus, 1375 mesurés ; les coutures s'ouvrent et un os est vu en 1 puis 2 morceaux."""
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    soupe, faces = s[f].reshape(-1, 3), np.arange(f.size).reshape(-1, 3)
    diagonale = np.linalg.norm(np.ptp(s, axis=0))
    bruit = np.random.default_rng(1).uniform(-1e-7, 1e-7, soupe.shape) * diagonale
    r = rig.mesurer(_ecrire_glb(tmp_path / "jitter.glb", soupe + bruit, faces, j[f].reshape(-1, 4),
                                w[f].reshape(-1, 4), BRAS))
    assert r["structure"]["sommets_soudes"] == len(s)
    assert r["captation_au_repos"]["os_en_plusieurs_morceaux"] == 0


def test_DEFAUT_la_captation_geodesique_depend_de_la_numerotation_des_noeuds(tmp_path):
    """Même squelette, mêmes poids (plateau 0,5/0,5 exact), mêmes positions : seuls les numéros de nœud de l'épaule et
    du coude sont échangés. L'égalité est départagée par le numéro, la part « plus loin » passe de 0,159 à 0,045 et
    l'os qui domine 60 % de la surface change."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.where(x < 0.8, 0.0, np.where(x > 1.2, 1.0, 0.5)))
    a = _ecrire_glb(tmp_path / "a.glb", s, f, j, w, BRAS)
    b = _renumeroter(a, tmp_path / "b.glb", {0: 0, 1: 1, 2: 3, 3: 2})
    ra, rb = rig.mesurer(a), rig.mesurer(b)
    cle = lambda r: r["captation_au_repos"]["geodesique"]["part_aire_dominee_par_un_os_plus_loin_qu_un_autre"]
    dominant = lambda r: max(r["captation_au_repos"]["par_os"], key=lambda x: x["part_aire_dominee"])["os"]
    assert dominant(ra) == dominant(rb)
    assert cle(ra) == pytest.approx(cle(rb), rel=0.05)


def test_DEFAUT_une_rotation_rigide_de_tout_le_corps_a_des_poids_flottants_est_dite_deformante(tmp_path):
    """Trois os à 1/3 (float32) : la somme des poids du sous-arbre de la racine vaut 1,00000003, supérieure à la
    tolérance 1e-9 : la racine est éprouvée comme si elle déformait, et une « pire épreuve » est désignée pour un
    mouvement qui n'étire rien. Sur le personnage réel : 90 % des sommets dépassent 1e-9, la rotation rigide des
    hanches rend un étirement maximal de 0,0011, et le plafond de 800 000 arêtes est atteint pour cette seule cause."""
    s, f = _bras()
    n = len(s)
    os3 = [("racine", -1, (0, 0, 0)), ("a", 0, (1, 0, 0)), ("b", 0, (2, 0, 0))]
    r = rig.mesurer(_ecrire_glb(tmp_path / "tiers.glb", s, f, np.tile([0, 1, 2, 0], (n, 1)),
                                np.tile([1 / 3, 1 / 3, 1 / 3, 0.0], (n, 1)), os3))
    racine = next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "racine")
    assert racine["etirement"]["pire_epreuve"] is None


def test_DEFAUT_un_triangle_seul_est_un_succes_a_zero_partout(tmp_path):
    """Une face : mesurable vrai, aucun étirement, aucune fissure, aucun saut, rigidité 1, limites vides. C'est
    la forme d'un rig parfait ; la variation de volume, elle, vaut −4,08 pour une surface ouverte."""
    s, _ = _bras()
    j, w = _deux_os(s, TRANSITION)
    r = rig.mesurer(_ecrire_glb(tmp_path / "un.glb", s[:3], [[0, 1, 2]], j[:3], w[:3], BRAS))
    assert not (r["mesurable"] and not r["limites"]), r["limites"]


def test_DEFAUT_des_poids_nan_font_lever_une_exception(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    w[7, 0] = np.nan
    r = rig.mesurer(_ecrire_glb(tmp_path / "nan_poids.glb", s, f, j, w, BRAS))     # LinAlgError aujourd'hui
    assert r["mesurable"] is False


def test_DEFAUT_une_primitive_en_bande_de_triangles_est_ignoree_sans_un_mot(tmp_path):
    def ajouter(gltf, _):
        bande = json.loads(json.dumps(gltf["meshes"][0]["primitives"][0]))
        bande["mode"] = 5
        gltf["meshes"][0]["primitives"].append(bande)
    r = rig.mesurer(_modifier(_bras_lisse(tmp_path), tmp_path / "bande.glb", ajouter))
    assert r["mesurable"] is True
    assert any("mode" in x or "bande" in x or "ignor" in x for x in r["limites"]), r["limites"]


def test_DEFAUT_des_sommets_non_ponderes_sont_places_a_l_origine_sans_le_dire(tmp_path):
    """30 % des sommets sans poids : ils s'effondrent à l'origine du viewer, leurs arêtes entrent dans les
    centiles (p99 du coude 0,314 → 0,208) et un saut de poids de 0,5 est rapporté entre sommets voisins. Aucun
    mot dans « limites »."""
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    w = w.copy()
    w[s[:, 0] > 1.4] = 0
    r = rig.mesurer(_ecrire_glb(tmp_path / "non_pondere.glb", s, f, j, w, BRAS))
    assert r["structure"]["part_sommets_ponderes"] < 0.8
    assert r["limites"], "aucune limite déclarée"


def test_DEFAUT_l_os_dominant_ignore_la_somme_des_poids_d_une_articulation_citee_deux_fois(tmp_path):
    """Poids 0,4 sur l'épaule et 0,3 + 0,3 sur le coude, cité deux fois : le coude porte 0,6 (la rigidité, elle, les
    additionne) mais l'épaule est déclarée dominante."""
    s, f = _bras()
    n = len(s)
    r = rig.mesurer(_ecrire_glb(tmp_path / "doublon.glb", s, f, np.tile([0, 1, 1, 0], (n, 1)),
                                np.tile([0.4, 0.3, 0.3, 0.0], (n, 1)), BRAS))
    assert [x["os"] for x in r["captation_au_repos"]["par_os"]] == ["coude"]


def test_DEFAUT_un_graphe_de_noeuds_cyclique_fait_boucler_le_module(tmp_path):
    chemin = _modifier(_bras_lisse(tmp_path), tmp_path / "cycle.glb",
                       lambda g, _: g["nodes"][2].setdefault("children", []).append(0))
    code = ("import sys; sys.path.insert(0, %r); from juge_3d import rig; print(rig.mesurer(%r)['mesurable'])"
            % (str(SERVICES), str(chemin)))
    try:
        sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        pytest.fail("mesurer() ne rend pas la main sur un fichier dont les nœuds se bouclent (15 s)")
    assert sortie.stdout.strip() == "False"
