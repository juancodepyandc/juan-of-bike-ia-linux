"""Rig mesuré en le posant — sur des membres de géométrie élémentaire dont la réponse est connue.

Aucune forme ne représente un sujet : des tubes et des pavés, construits ici, portent chacun une propriété du
rig (transition de poids lisse, marche d'escalier, captation par distance euclidienne, couture aux poids
divergents, liaison fausse, pièce rigide). Les GLB sont écrits octet par octet (JSON + tampon), sans moteur.
Les mêmes mesures doivent tenir quel que soit le découpage, l'unité, la transformation du nœud racine et
l'ordre des articulations dans la peau.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import rig  # noqa: E402


# --------------------------------------------------------------------------- écriture d'un GLB skinné

def _ecrire_glb(chemin: Path, sommets, faces, joints, poids, articulations, *, ibm_decalage=None,
                racine=None, ordre=None, cibles=None, attache=None, pose=None) -> Path:
    """GLB skinné minimal.

    `articulations` : liste de (nom, parent, position monde au repos) ; `joints`/`poids` : N×4 indices dans
    cette liste. `ordre` permute la liste des articulations de la peau (les nœuds restent les mêmes).
    `ibm_decalage` : {articulation: translation} ajoutée à une matrice de liaison inverse pour la fausser.
    `racine` : dictionnaire TRS du nœud racine qui porte le maillage et le squelette.
    `attache` : (sommets, faces, articulation) d'une pièce non skinnée rangée sous une articulation, sommets
    exprimés dans le repère de l'articulation.
    `pose` : {articulation: quaternion (x, y, z, w)} rangé dans le nœud, hors de la pose de liaison.
    """
    sommets = np.asarray(sommets, np.float32)
    faces = np.asarray(faces, np.uint32)
    nj = len(articulations)
    ordre = list(range(nj)) if ordre is None else list(ordre)
    rang_dans_peau = {a: k for k, a in enumerate(ordre)}
    joints = np.vectorize(lambda a: rang_dans_peau[int(a)])(np.asarray(joints)).astype(np.uint16)
    poids = np.asarray(poids, np.float32)

    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(tableau: np.ndarray, type_acc: str, composante: int, **extra) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": tableau.nbytes})
        binaire.extend(tableau.tobytes())
        accesseurs.append({"bufferView": len(vues) - 1, "componentType": composante, "count": len(tableau),
                           "type": type_acc, **extra})
        return len(accesseurs) - 1

    attributs = {
        "POSITION": ajouter(sommets, "VEC3", 5126, min=sommets.min(0).tolist(), max=sommets.max(0).tolist()),
        "JOINTS_0": ajouter(joints, "VEC4", 5123),
        "WEIGHTS_0": ajouter(poids, "VEC4", 5126),
    }
    indices = ajouter(faces.reshape(-1), "SCALAR", 5125)
    ibm = []
    for a in ordre:
        m = np.eye(4)
        m[:3, 3] = -np.asarray(articulations[a][2], dtype=np.float64)
        if ibm_decalage and a in ibm_decalage:
            m[:3, 3] += np.asarray(ibm_decalage[a])
        ibm.append(m.T.reshape(-1))
    acc_ibm = ajouter(np.asarray(ibm, np.float32), "MAT4", 5126)
    primitive = {"attributes": attributs, "indices": indices}
    maillage = {"primitives": [primitive]}
    if cibles:
        zero = np.zeros_like(sommets)
        primitive["targets"] = [{"POSITION": ajouter(zero, "VEC3", 5126)} for _ in cibles]
        maillage["extras"] = {"targetNames": list(cibles)}

    # Nœud 0 : racine ; 1 : maillage ; 2.. : articulations, translations relatives au parent.
    noeuds = [{"name": "racine", "children": [1]}, {"name": "maillage", "mesh": 0, "skin": 0}]
    noeuds[0].update(racine or {})
    for k, (nom, parent, position) in enumerate(articulations):
        local = np.asarray(position, float) - (np.asarray(articulations[parent][2], float) if parent >= 0 else 0)
        noeuds.append({"name": nom, "translation": local.tolist()})
        if pose and k in pose:
            noeuds[-1]["rotation"] = list(pose[k])
    for k, (_, parent, _) in enumerate(articulations):
        (noeuds[0] if parent < 0 else noeuds[2 + parent]).setdefault("children", []).append(2 + k)
    maillages = [maillage]
    if attache is not None:
        s_a, f_a, articulation = attache
        s_a = np.asarray(s_a, np.float32)
        maillages.append({"primitives": [{"attributes": {"POSITION": ajouter(s_a, "VEC3", 5126, min=s_a.min(0).tolist(),
                                                                            max=s_a.max(0).tolist())},
                                          "indices": ajouter(np.asarray(f_a, np.uint32).reshape(-1), "SCALAR", 5125)}]})
        noeuds.append({"name": "piece", "mesh": 1})
        noeuds[2 + articulation].setdefault("children", []).append(len(noeuds) - 1)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": noeuds,
            "meshes": maillages, "skins": [{"joints": [2 + a for a in ordre], "inverseBindMatrices": acc_ibm}],
            "buffers": [{"byteLength": len(binaire)}], "bufferViews": vues, "accessors": accesseurs}
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"][0]["byteLength"] = len(binaire)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte + struct.pack("<II", len(binaire), 0x004E4942) + binaire
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    return chemin


# --------------------------------------------------------------------------- formes

def _tube(chemin_points, rayon, tours=24):
    """Tube fermé (bouchons en éventail) qui suit une polyligne. Rend (sommets, faces, abscisse curviligne)."""
    p = np.asarray(chemin_points, float)
    tangente = np.gradient(p, axis=0)
    tangente /= np.linalg.norm(tangente, axis=1, keepdims=True)
    normale_ref = np.array([0.0, 0.0, 1.0])
    anneaux, abscisse = [], np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    for c, t in zip(p, tangente):
        u = normale_ref - (normale_ref @ t) * t
        u /= np.linalg.norm(u)
        v = np.cross(t, u)
        anneaux.append(c + rayon * (np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v))
    sommets = np.concatenate(anneaux + [p[:1], p[-1:]])
    s = np.concatenate([np.repeat(abscisse, tours), abscisse[:1], abscisse[-1:]])
    n = len(p)
    faces = []
    for i in range(n - 1):
        for j in range(tours):
            a, b = i * tours + j, i * tours + (j + 1) % tours
            faces += [(a, b, b + tours), (a, b + tours, a + tours)]
    debut, fin = n * tours, n * tours + 1
    for j in range(tours):
        faces.append((debut, (j + 1) % tours, j))
        faces.append((fin, (n - 1) * tours + j, (n - 1) * tours + (j + 1) % tours))
    return sommets, np.asarray(faces), s


def _droite(debut, fin, pas):
    return np.linspace(debut, fin, pas)


def _lisse(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _deux_os(sommets, transition):
    """Poids épaule/coude d'un bras le long de x : `transition(x)` donne la part du coude."""
    w1 = transition(sommets[:, 0])
    joints = np.tile([0, 1, 0, 0], (len(sommets), 1))
    poids = np.column_stack([1 - w1, w1, np.zeros(len(sommets)), np.zeros(len(sommets))])
    return joints, poids


TRANSITION = lambda x: _lisse((x - 0.6) / 0.8)   # coude : transition sur 0,8 du bras
BRAS = [("epaule", -1, (0.0, 0.0, 0.0)), ("coude", 0, (1.0, 0.0, 0.0))]


def _bras(long=41, tours=24):
    return _tube(_droite((0.0, 0, 0), (2.0, 0, 0), long), 0.2, tours)[:2]


def _bras_lisse(tmp_path, nom="bras.glb", long=41, tours=24, **options):
    s, f = _bras(long, tours)
    j, w = _deux_os(s, TRANSITION)
    return _ecrire_glb(tmp_path / nom, s, f, j, w, BRAS, **options)


# --------------------------------------------------------------------------- cas connus

def test_un_bras_a_transition_lisse_se_plie_sans_dechirure(tmp_path):
    r = rig.mesurer(_bras_lisse(tmp_path))
    assert r["mesurable"] is True
    s = r["structure"]
    assert s["articulations"] == 2 and s["racines"] == ["epaule"] and s["plus_longue_chaine"] == 2
    assert s["liaison"]["ecart_au_repere_du_maillage_relatif"] < 1e-6
    assert s["part_sommets_ponderes"] == 1.0 and s["ecart_somme_poids_max"] < 1e-6
    e = r["epreuve_de_pose"]
    assert e["articulations_eprouvees"] == 2 and e["epreuves_par_articulation"] == 12
    coude = next(a for a in e["par_articulation"] if a["articulation"] == "coude")
    assert coude["etirement"]["p99"] < 0.5
    assert coude["fissure_relative"] == 0.0
    assert coude["part_triangles_retournes"] == 0.0
    assert coude["deplacement_parasite"]["part_aire"] == 0.0
    # Un pli à 60° en mélange linéaire pince le coude, une torsion l'étrangle : le volume baisse, mesuré.
    assert coude["variation_volume"]["min"] < 0
    c = r["captation_au_repos"]
    assert c["os_en_plusieurs_morceaux"] == 0
    assert c["geodesique"]["part_aire_dominee_par_un_os_non_contigu_au_plus_proche"] == 0.0
    assert r["continuite"]["saut"]["max"] < 0.2
    assert r["symetrie"]["bilateral"] is False                       # une chaîne droite n'a pas de miroir


def test_un_cylindre_voisin_capte_par_distance_euclidienne_bouge_avec_le_coude(tmp_path):
    bras_s, bras_f = _bras()
    voisin_s, voisin_f, _ = _tube(_droite((0.0, 0.55, 0), (2.0, 0.55, 0), 41), 0.2)
    sommets = np.concatenate([bras_s, voisin_s])
    faces = np.concatenate([bras_f, voisin_f + len(bras_s)])
    # Le riggeur euclidien donne au voisin les poids de l'os le plus proche : ceux du bras à même abscisse.
    j, w = _deux_os(sommets, TRANSITION)
    r = rig.mesurer(_ecrire_glb(tmp_path / "capte.glb", sommets, faces, j, w, BRAS))
    coude = next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "coude")
    parasite = coude["deplacement_parasite"]
    assert parasite["part_aire_piece_separee_en_partie"] > 0.15
    assert parasite["part_aire"] > 0.15 and parasite["deplacement_max_relatif"] > 0.1
    assert r["captation_au_repos"]["os_en_plusieurs_morceaux"] == 2
    assert r["captation_au_repos"]["part_aire_hors_morceau_principal"]["autre_piece"] > 0.2


def test_une_piece_repliee_captee_par_distance_bouge_par_un_detour(tmp_path):
    """Un tube en U : le riggeur euclidien prête à l'aller les poids des os du retour, qui le frôlent."""
    aller = _droite((0.0, 0, 0), (2.0, 0, 0), 41)
    angle = np.linspace(-np.pi / 2, np.pi / 2, 17)[1:-1]
    virage = np.column_stack([2.0 + 0.35 * np.cos(angle), 0.35 + 0.35 * np.sin(angle), np.zeros_like(angle)])
    retour = _droite((2.0, 0.7, 0), (0.0, 0.7, 0), 41)
    s, f, abscisse = _tube(np.concatenate([aller, virage, retour]), 0.15)
    os_u = [("a", -1, (0.0, 0, 0)), ("b", 0, (1.0, 0, 0)), ("c", 1, (2.0, 0, 0)), ("d", 2, (2.0, 0.7, 0)),
            ("e", 3, (1.0, 0.7, 0))]
    segments = [((0, 0, 0), (1, 0, 0)), ((1, 0, 0), (2, 0, 0)), ((2, 0, 0), (2, 0.7, 0)),
                ((2, 0.7, 0), (1, 0.7, 0)), ((1, 0.7, 0), (0, 0.7, 0))]

    def distance_segment(p, a, b):
        a, b = np.asarray(a, float), np.asarray(b, float)
        t = np.clip((p - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
        return np.linalg.norm(p - (a + t[:, None] * (b - a)), axis=1)

    d = np.column_stack([distance_segment(s, a, b) for a, b in segments])
    noyau = np.exp(-(d / 0.3) ** 2)
    garde = np.argsort(-noyau, axis=1)[:, :4]
    w = np.take_along_axis(noyau, garde, axis=1)
    w /= w.sum(axis=1, keepdims=True)
    capte = rig.mesurer(_ecrire_glb(tmp_path / "u_euclidien.glb", s, f, garde, w, os_u))
    bout = next(a for a in capte["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "e")
    assert bout["deplacement_parasite"]["part_aire_meme_piece"] > 0.01
    # Le morceau capté est loin le long de la surface : il faut faire tout le tour du U pour l'atteindre.
    assert bout["deplacement_parasite"]["distance_geodesique_max_relative"] > 0.5

    # Les mêmes os, poids donnés le long de la surface (abscisse curviligne) : rien n'est capté.
    longueur = abscisse.max()
    t = abscisse / longueur * 5.0
    w_geo = np.column_stack([np.clip(1 - np.abs(t - (k + 0.5)), 0, 1) for k in range(5)]) + 1e-12
    garde = np.argsort(-w_geo, axis=1)[:, :4]
    w_geo = np.take_along_axis(w_geo, garde, axis=1)
    w_geo /= w_geo.sum(axis=1, keepdims=True)
    propre = rig.mesurer(_ecrire_glb(tmp_path / "u_geodesique.glb", s, f, garde, w_geo, os_u))
    assert propre["epreuve_de_pose"]["agregat"]["part_aire_parasite"]["valeur"] == 0.0


def test_des_poids_en_marche_d_escalier_sont_une_discontinuite(tmp_path):
    s, f = _bras()
    lisse = rig.mesurer(_bras_lisse(tmp_path))
    j, w = _deux_os(s, lambda x: (x >= 1.0).astype(float))
    marche = rig.mesurer(_ecrire_glb(tmp_path / "marche.glb", s, f, j, w, BRAS))
    j, w = _deux_os(s, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    escalier = rig.mesurer(_ecrire_glb(tmp_path / "escalier.glb", s, f, j, w, BRAS))
    assert marche["continuite"]["saut"]["max"] == pytest.approx(1.0)
    assert escalier["continuite"]["saut"]["max"] == pytest.approx(1 / 3, abs=1e-6)
    assert lisse["continuite"]["saut"]["max"] < 0.2
    assert marche["continuite"]["gradient_relatif"]["max"] > 3 * lisse["continuite"]["gradient_relatif"]["max"]
    coude = lambda r: next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "coude")
    assert coude(marche)["etirement"]["max"] > 2 * coude(lisse)["etirement"]["max"]


def test_une_soupe_aux_poids_differents_sur_des_sommets_confondus_se_fissure(tmp_path):
    s, f = _bras()
    soupe = s[f].reshape(-1, 3)
    faces = np.arange(len(soupe)).reshape(-1, 3)
    # Chaque triangle reçoit les poids de son centre : les sommets confondus de deux triangles divergent.
    centre_x = np.repeat(s[f].mean(axis=1)[:, 0], 3)
    w1 = TRANSITION(centre_x)
    j = np.tile([0, 1, 0, 0], (len(soupe), 1))
    w = np.column_stack([1 - w1, w1, np.zeros(len(soupe)), np.zeros(len(soupe))])
    r = rig.mesurer(_ecrire_glb(tmp_path / "soupe.glb", soupe, faces, j, w, BRAS))
    assert r["structure"]["liaison"]["fissure_au_repos_relative"] < 1e-6   # au repos tout coïncide
    assert r["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] > 1e-3
    assert r["continuite"]["saut_entre_sommets_confondus_max"] > 0.05


def test_des_matrices_de_liaison_fausses_sont_mesurees(tmp_path):
    s, f = _bras()
    juste = rig.mesurer(_bras_lisse(tmp_path))
    fausse = rig.mesurer(_bras_lisse(tmp_path, "faux.glb", ibm_decalage={1: (0.0, 0.1, 0.0)}))
    diagonale = np.linalg.norm(np.ptp(s, axis=0))
    assert juste["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"] < 1e-6
    assert fausse["structure"]["liaison"]["articulation"] == "coude"
    assert fausse["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"] == pytest.approx(0.1 / diagonale, rel=0.1)
    assert fausse["structure"]["liaison"]["dispersion_relative_entre_articulations"] > 0.02


def test_un_fichier_range_dans_une_autre_pose_que_sa_liaison_s_affiche_deja_deforme(tmp_path):
    """Les nœuds portent un coude plié à 50° : le viewer affiche le bras plié, la mesure le voit."""
    droit = rig.mesurer(_bras_lisse(tmp_path))
    lie = droit["pose_des_noeuds"]
    assert lie["echelle_globale"] == pytest.approx(1.0, abs=1e-6)
    assert lie["deplacement_residuel_relatif"]["max"] < 1e-6 and lie["etirement_des_aretes"]["max"] < 1e-5
    demi = np.radians(50.0) / 2
    plie = rig.mesurer(_bras_lisse(tmp_path, "plie.glb", pose={1: (0.0, 0.0, np.sin(demi), np.cos(demi))}))
    p = plie["pose_des_noeuds"]
    assert p["deplacement_residuel_relatif"]["max"] > 0.05
    assert p["etirement_des_aretes"]["max"] > 0.05
    # Les matrices de liaison sont justes, mais le fichier n'est pas rangé dans sa pose de liaison.
    assert plie["structure"]["liaison"]["articulation"] == "coude"
    # Les épreuves partent de la pose de liaison : la pose rangée dans les nœuds ne les change pas.
    _proches({k: v for k, v in _cles(droit).items() if k not in ("liaison", "pose")},
             {k: v for k, v in _cles(plie).items() if k not in ("liaison", "pose")}, 1e-6)
    # Une similitude d'ensemble (unité, nœud racine) ne déforme rien.
    racine = {"rotation": [0.0, np.sin(0.3), 0.0, np.cos(0.3)], "scale": [0.01, 0.01, 0.01]}
    place = rig.mesurer(_bras_lisse(tmp_path, "place.glb", racine=racine))["pose_des_noeuds"]
    assert place["deplacement_residuel_relatif"]["max"] < 1e-6 and place["part_triangles_retournes"] == 0.0
    # Toutes les liaisons décalées d'autant : le maillage est déplacé d'un bloc, pas déformé.
    bloc = rig.mesurer(_bras_lisse(tmp_path, "bloc.glb", ibm_decalage={0: (0.0, 0.3, 0.0), 1: (0.0, 0.3, 0.0)}))
    assert bloc["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"] > 0.05
    assert bloc["structure"]["liaison"]["dispersion_relative_entre_articulations"] < 1e-6
    assert bloc["pose_des_noeuds"]["deplacement_residuel_relatif"]["max"] < 1e-6


def test_une_piece_rigide_d_un_seul_os(tmp_path):
    s, f, _ = _tube(_droite((0.0, 0, 0), (1.0, 0, 0), 11), 0.3)
    j = np.zeros((len(s), 4), int)
    w = np.tile([1.0, 0, 0, 0], (len(s), 1))
    cibles = ["eyeBlinkLeft", "jawOpen", "sourire_maison"]
    r = rig.mesurer(_ecrire_glb(tmp_path / "rigide.glb", s, f, j, w, [("os", -1, (0.0, 0, 0))], cibles=cibles))
    assert r["rigidite"]["part_aire_liee_a_un_seul_os"] == 1.0
    assert r["rigidite"]["pieces_rigides"] == 1
    assert r["rigidite"]["os_dont_la_partie_rigide_est_en_plusieurs_morceaux"] == 0
    agregat = r["epreuve_de_pose"]["agregat"]
    assert agregat["etirement_max"]["valeur"] == pytest.approx(0.0, abs=1e-6)  # une rotation rigide n'étire rien
    m = r["squelette"]["cibles_de_morphing"]
    assert m["nombre"] == 3 and m["arkit_presentes"] == 2 and m["arkit_attendues"] == 52


def test_une_piece_rangee_sous_une_articulation_la_suit_rigidement(tmp_path):
    """Un objet tenu, non skinné, enfant du nœud du coude : il est emporté entier, sans rien capter."""
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    bloc_s, bloc_f, _ = _tube(_droite((0.8, 0.5, 0), (1.2, 0.5, 0), 5), 0.1)
    r = rig.mesurer(_ecrire_glb(tmp_path / "tenu.glb", s, f, j, w, BRAS, attache=(bloc_s, bloc_f, 1)))
    assert r["structure"]["primitives"]["attachees_a_une_articulation"] == 1
    coude = next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "coude")
    assert coude["deplacement_parasite"]["part_aire_piece_separee_entiere"] > 0
    assert coude["deplacement_parasite"]["part_aire"] == 0.0
    assert coude["fissure_relative"] == 0.0


def test_une_piece_skinnee_emportee_entiere_est_captee_si_elle_flotte_a_distance(tmp_path):
    """Un manchon posé contre l'avant-bras, lié au coude, le suit comme un bracelet : il touche ce qui le porte.
    Le même manchon écarté de 0,15 flotte à côté de ce qui se plie : c'est un voisin capté par distance."""
    bras_s, bras_f = _bras()
    mesures = {}
    for nom, ecart in (("contre", 0.01), ("loin", 0.15)):
        y = 0.4 + ecart
        voisin_s, voisin_f, _ = _tube(_droite((1.4, y, 0), (2.0, y, 0), 21), 0.2)
        sommets = np.concatenate([bras_s, voisin_s])
        faces = np.concatenate([bras_f, voisin_f + len(bras_s)])
        j, w = _deux_os(sommets, TRANSITION)
        r = rig.mesurer(_ecrire_glb(tmp_path / (nom + ".glb"), sommets, faces, j, w, BRAS))
        mesures[nom] = next(a for a in r["epreuve_de_pose"]["par_articulation"]
                            if a["articulation"] == "coude")["deplacement_parasite"]
        epaule = next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "epaule")
        # L'épaule emporte tout le bras d'un bloc : rien ne se plie, rien n'est capté.
        assert epaule["deplacement_parasite"]["part_aire"] == 0.0
    assert mesures["contre"]["part_aire"] == 0.0 and mesures["contre"]["part_aire_piece_separee_entiere"] > 0.2
    assert mesures["loin"]["part_aire_piece_separee_entiere_a_distance"] > 0.2
    assert mesures["loin"]["part_aire"] == mesures["loin"]["part_aire_piece_separee_entiere_a_distance"]


def test_la_symetrie_est_lue_par_la_geometrie(tmp_path):
    gauche, gf, _ = _tube(_droite((0.25, 0.9, 0), (0.25, 0.0, 0), 31), 0.1)
    droite, df, _ = _tube(_droite((-0.25, 0.9, 0), (-0.25, 0.0, 0), 31), 0.1)
    sommets = np.concatenate([gauche, droite])
    faces = np.concatenate([gf, df + len(gauche)])
    os_jambes = [("bassin", -1, (0.0, 1.0, 0)), ("cuisse_L", 0, (0.25, 0.9, 0)), ("cuisse_R", 0, (-0.25, 0.9, 0)),
                 ("tibia_L", 1, (0.25, 0.45, 0)), ("tibia_R", 2, (-0.25, 0.45, 0))]

    def poids(fuite):
        cote_gauche = sommets[:, 0] > 0
        haut = sommets[:, 1] > 0.45
        propre = np.where(cote_gauche, np.where(haut, 1, 3), np.where(haut, 2, 4))
        autre = np.where(cote_gauche, np.where(haut, 2, 4), np.where(haut, 1, 3))
        j = np.column_stack([propre, autre, np.zeros_like(propre), np.zeros_like(propre)])
        w = np.column_stack([np.full(len(sommets), 1 - fuite), np.full(len(sommets), fuite),
                             np.zeros(len(sommets)), np.zeros(len(sommets))])
        return j, w

    propre = rig.mesurer(_ecrire_glb(tmp_path / "jambes.glb", sommets, faces, *poids(0.0), os_jambes))
    fuyant = rig.mesurer(_ecrire_glb(tmp_path / "fuite.glb", sommets, faces, *poids(0.3), os_jambes))
    sp, sf = propre["symetrie"], fuyant["symetrie"]
    assert sp["bilateral"] is True and sp["paires"] == 2 and sp["centrales"] == 1
    assert sp["pose_mesuree"] == "liaison" and sp["paires_par_pose"] == {"liaison": 2, "noeuds": 2}
    assert abs(sp["normale_du_plan"][0]) > 0.99
    assert sp["part_des_poids_lateraux_de_l_autre_cote"] == 0.0
    assert sf["part_des_poids_lateraux_de_l_autre_cote"] == pytest.approx(0.3, abs=0.01)
    assert sf["par_les_noms"]["mesurable"] is True
    assert sf["par_les_noms"]["part_en_accord_avec_la_geometrie"] == 1.0


def test_le_squelette_est_decrit_par_mots_entiers():
    cotes = ("Left", "Right")
    noms = ["Hips", "Spine", "Spine1", "Neck", "Head", "HeadTop_End", "Jaw", "LeftEye", "RightEye"]
    for c in cotes:
        noms += [c + "Shoulder", c + "Arm", c + "ForeArm", c + "Hand", c + "UpLeg", c + "Leg", c + "Foot",
                 c + "ToeBase"]
        noms += [c + "Hand" + doigt + str(k) for doigt in ("Thumb", "Index", "Middle", "Ring", "Pinky")
                 for k in (1, 2, 3)]
    d = rig.decrire_squelette(["mixamorig:" + n for n in noms], rig.ARKIT)
    h = d["humanoide"]
    assert h["couverture_globale"] == 1.0
    assert h["doigts_par_main"] == {"gauche": 15, "droite": 15, "sans_cote": 0}
    assert h["groupes"]["avant_bras"]["trouves"] == 2 and h["groupes"]["tibias"]["trouves"] == 2
    assert h["groupes"]["tete"]["trouves"] == 1                      # « HeadTop_End » est une extrémité
    assert d["cibles_de_morphing"]["arkit_presentes"] == 52
    anonyme = rig.decrire_squelette(["bone_%d" % i for i in range(20)], [])
    assert anonyme["humanoide"]["couverture_globale"] == 0.0 and anonyme["humanoide"]["os_non_reconnus"] == 20


def test_un_fichier_sans_peau_n_est_jamais_un_succes(tmp_path):
    import trimesh

    s, f = _bras()
    chemin = tmp_path / "statique.glb"
    chemin.write_bytes(trimesh.Trimesh(s, f, process=False).export(file_type="glb"))
    r = rig.mesurer(chemin)
    assert r["mesurable"] is False and "aucune peau" in r["motif"]
    assert rig.mesurer(tmp_path / "absent.glb")["mesurable"] is False


# --------------------------------------------------------------------------- invariances

def _cles(r):
    e = r["epreuve_de_pose"]["agregat"]
    return {"p99": e["etirement_p99"]["valeur"], "max": e["etirement_max"]["valeur"],
            "vol": e["variation_volume_min"]["valeur"], "retournes": e["part_triangles_retournes"]["valeur"],
            "fissure": e["fissure_relative"]["valeur"], "parasite": e["part_aire_parasite"]["valeur"],
            "saut": r["continuite"]["saut"]["max"], "rigide": r["rigidite"]["part_aire_liee_a_un_seul_os"],
            "liaison": r["structure"]["liaison"]["ecart_au_repere_du_maillage_relatif"],
            "pose": r["pose_des_noeuds"]["deplacement_residuel_relatif"]["p99"],
            "geo": r["captation_au_repos"]["geodesique"]["part_aire_dominee_par_un_os_plus_loin_qu_un_autre"]}


def _proches(a, b, tolerance=1e-4):
    for cle in a:
        assert a[cle] == pytest.approx(b[cle], abs=tolerance), cle


def test_la_mesure_ne_depend_pas_du_decoupage(tmp_path):
    grossier = rig.mesurer(_bras_lisse(tmp_path, "grossier.glb", long=41, tours=24))
    fin = rig.mesurer(_bras_lisse(tmp_path, "fin.glb", long=121, tours=64))
    a, b = _cles(grossier), _cles(fin)
    assert a["p99"] == pytest.approx(b["p99"], rel=0.25)
    assert a["vol"] == pytest.approx(b["vol"], rel=0.15)
    assert a["fissure"] == b["fissure"] == 0.0 and a["parasite"] == b["parasite"] == 0.0


def test_la_mesure_ne_depend_pas_de_l_unite(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    metres = rig.mesurer(_ecrire_glb(tmp_path / "m.glb", s, f, j, w, BRAS))
    centimetres = [(n, p, tuple(100 * np.asarray(x))) for n, p, x in BRAS]
    cm = rig.mesurer(_ecrire_glb(tmp_path / "cm.glb", 100 * s, f, j, w, centimetres))
    _proches(_cles(metres), _cles(cm))


def test_la_mesure_ne_depend_pas_du_noeud_racine(tmp_path):
    base = rig.mesurer(_bras_lisse(tmp_path))
    angle = np.radians(37.0)
    axe = np.array([1.0, 2.0, -0.5]) / np.linalg.norm([1.0, 2.0, -0.5])
    racine = {"rotation": (np.append(np.sin(angle / 2) * axe, np.cos(angle / 2))).tolist(),
              "translation": [3.0, -1.0, 7.0], "scale": [0.01, 0.01, 0.01]}
    deplace = rig.mesurer(_bras_lisse(tmp_path, "racine.glb", racine=racine))
    _proches(_cles(base), _cles(deplace))


def test_la_mesure_ne_depend_pas_de_l_ordre_des_articulations(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    os3 = BRAS + [("poignet", 1, (2.0, 0.0, 0.0))]
    w = np.column_stack([w[:, 0], w[:, 1] * (1 - _lisse((s[:, 0] - 1.7) / 0.3)),
                         w[:, 1] * _lisse((s[:, 0] - 1.7) / 0.3), np.zeros(len(s))])
    j = np.tile([0, 1, 2, 0], (len(s), 1))
    a = rig.mesurer(_ecrire_glb(tmp_path / "ordre_a.glb", s, f, j, w, os3))
    b = rig.mesurer(_ecrire_glb(tmp_path / "ordre_b.glb", s, f, j, w, os3, ordre=[2, 0, 1]))
    _proches(_cles(a), _cles(b), 1e-9)
    noms = lambda r: {x["articulation"]: x["etirement"]["p99"] for x in r["epreuve_de_pose"]["par_articulation"]}
    assert noms(a) == noms(b)


def test_la_mesure_ne_depend_pas_de_l_indexation(tmp_path):
    """La soupe de triangles aux poids identiques sur les sommets confondus donne les mêmes mesures."""
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    indexe = rig.mesurer(_ecrire_glb(tmp_path / "indexe.glb", s, f, j, w, BRAS))
    soupe = rig.mesurer(_ecrire_glb(tmp_path / "soupe.glb", s[f].reshape(-1, 3), np.arange(f.size).reshape(-1, 3),
                                    j[f].reshape(-1, 4), w[f].reshape(-1, 4), BRAS))
    assert soupe["structure"]["sommets_soudes"] == indexe["structure"]["sommets_soudes"]
    _proches(_cles(indexe), _cles(soupe), 1e-6)
