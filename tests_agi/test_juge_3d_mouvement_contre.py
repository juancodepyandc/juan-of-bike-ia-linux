"""Contradicteur de juge_3d.mouvement : cas dont la réponse se calcule à la main, invariances, entrées dégénérées.

Chaque test échoue tant que le défaut qu'il porte n'est pas corrigé ; les tests qui passent établissent que la
propriété tient. Les GLB sont écrits avec les mêmes outils que test_juge_3d_mouvement.py (importés par chemin).
"""
from __future__ import annotations

import importlib.util
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import mouvement  # noqa: E402

_spec = importlib.util.spec_from_file_location("_outils_mouvement", Path(__file__).with_name("test_juge_3d_mouvement.py"))
_outils = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_outils)
_Glb, _pave, _tube, _disque = _outils._Glb, _outils._pave, _outils._tube, _outils._disque
_quaternion, _rotation, _taille = _outils._quaternion, _outils._rotation, _outils._taille
_subdiviser, _bras, _pave_anime = _outils._subdiviser, _outils._bras, _outils._pave_anime


def _mesurer(chemin, **options):
    rapport = mouvement.mesurer(chemin, **options)
    json.dumps(rapport, ensure_ascii=False, allow_nan=False)
    return rapport


def _clip(rapport, rang=0):
    clip = rapport["animations"][rang]
    assert clip["mesurable"], clip.get("motif")
    return clip


# --------------------------------------------------------------------------- pièces qui se touchent au repos

def _deux_paves_contigus(chemin: Path, anime_b=True) -> Path:
    """Deux cubes unité côte à côte (face commune en x = 1) portés par deux nœuds rigides ; B s'éloigne de 3."""
    g = _Glb()
    a_s, a_f = _pave(1.0, 1.0, 1.0, (0.5, 0.5, 0.0))
    b_s, b_f = _pave(1.0, 1.0, 1.0, (1.5, 0.5, 0.0))
    ma, mb = g.maillage(a_s, a_f), g.maillage(b_s, b_f)
    r = g.noeud(name="racine")
    g.noeud(parent=r, name="A", mesh=ma)
    b = g.noeud(parent=r, name="B", mesh=mb)
    g.animation([(b, "translation", [0.0, 1.0], [[0, 0, 0], [0, 3.0, 0]], "LINEAR")])
    return g.ecrire(chemin, [r])


def test_deux_pieces_rigides_qui_se_touchent_chacune_garde_son_mouvement(tmp_path):
    """B monte de 3 (A reste) : B est rigide, aucune arête ne s'étire, le déplacement de B vaut 3 partout."""
    clip = _clip(_mesurer(_deux_paves_contigus(tmp_path / "contigus.glb")))
    assert clip["deformation"]["etirement_max"]["valeur"] < 1e-6, clip["deformation"]["etirement_max"]
    # La moitié de l'aire (B) se déplace de 3 : amplitude médiane des points = soit 0 (A) soit 3 (B), jamais entre.
    taille = _taille(np.concatenate([_pave(1, 1, 1, (0.5, 0.5, 0))[0], _pave(1, 1, 1, (1.5, 0.5, 0))[0]]))
    assert clip["amplitude"]["p95"] == pytest.approx(3.0 / taille, rel=1e-3), clip["amplitude"]


# --------------------------------------------------------------------------- apparition par l'échelle

def test_objet_qui_apparait_par_l_echelle_n_est_pas_fige(tmp_path):
    """B est à l'échelle 0 au repos et grandit jusqu'à 1 pendant que A reste immobile : le clip montre B apparaître."""
    g = _Glb()
    a_s, a_f = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    ma = g.maillage(a_s, a_f)
    mb = g.maillage(*_pave(1.0, 1.0, 1.0, (0.0, 0.0, 0.0)))
    a = g.noeud(name="A", mesh=ma)
    b = g.noeud(name="B", mesh=mb, translation=[4.0, 0.5, 0.0], scale=[0.0, 0.0, 0.0])
    g.animation([(b, "scale", [0.0, 1.0], [[0, 0, 0], [1, 1, 1]], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "apparition.glb", [a, b])))
    assert clip["fige"] is False, (clip["fige"], clip["amplitude"])


# --------------------------------------------------------------------------- roue qui roule portée par un seul nœud

def test_roue_qui_roule_sur_un_seul_noeud_tourne_sur_son_moyeu(tmp_path):
    rayon, tours = 1.0, 1.0
    sommets, faces = _disque(rayon, 0.2, 48)
    g = _Glb()
    n = g.noeud(name="roue", mesh=g.maillage(sommets, faces), translation=[0.0, rayon, 0.0])
    angles = np.linspace(0, 360 * tours, 5)
    # le centre avance de 2πR par tour ; rotation autour de -z (roulement vers +x)
    g.animation([(n, "translation", np.linspace(0, 1, 5), [[2 * np.pi * rayon * a / 360, rayon, 0] for a in angles], "LINEAR"),
                 (n, "rotation", np.linspace(0, 1, 5), [_quaternion([0, 0, -1], a) for a in angles], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "roule.glb", [n])), 0)
    rot = clip["pieces_rigides"]["par_piece"][0]["rotation"]
    # Une roue tourne autour de son moyeu : l'excentricité de l'axe relatif au centre de la pièce est nulle pour
    # la rotation propre ; ici la mesure doit retrouver le moyeu et non le point de contact.
    assert rot["excentricite"] < 0.05, rot
    assert clip["sol"]["glissement"]["monde"]["glissement_moyen"] < 0.01


# --------------------------------------------------------------------------- entrées dégénérées

def _glb_brut(gltf: dict, binaire: bytes = b"") -> bytes:
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    binaire = bytes(binaire) + b"\0" * ((4 - len(binaire) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte
    if binaire:
        corps += struct.pack("<II", len(binaire), 0x004E4942) + binaire
    return struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps


def _ne_rend_ni_exception_ni_succes(chemin):
    rapport = mouvement.mesurer(chemin)
    json.dumps(rapport, allow_nan=False)
    assert rapport["mesurable"] is False, rapport.get("synthese")
    assert rapport["motif"]


def test_noeud_qui_designe_un_maillage_inexistant(tmp_path):
    g = _Glb()
    n = g.noeud(name="x", mesh=7)
    g.animation([(n, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    _ne_rend_ni_exception_ni_succes(g.ecrire(tmp_path / "maillage_absent.glb", [n]))


def test_maillage_sans_primitives(tmp_path):
    g = _Glb()
    g.maillages.append({"name": "vide"})
    n = g.noeud(name="x", mesh=0)
    g.animation([(n, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    _ne_rend_ni_exception_ni_succes(g.ecrire(tmp_path / "sans_primitives.glb", [n]))


def test_noeuds_qui_ne_sont_pas_des_objets(tmp_path):
    chemin = tmp_path / "noeuds.glb"
    chemin.write_bytes(_glb_brut({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [3],
                                  "animations": [{"channels": [], "samplers": []}]}))
    _ne_rend_ni_exception_ni_succes(chemin)


def test_animation_qui_n_est_pas_un_objet(tmp_path):
    chemin = tmp_path / "anim.glb"
    chemin.write_bytes(_glb_brut({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [{}],
                                  "animations": [None]}))
    _ne_rend_ni_exception_ni_succes(chemin)


def test_scene_inexistante(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0)
    g = _Glb()
    n = g.noeud(mesh=g.maillage(sommets, faces))
    g.animation([(n, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    chemin = g.ecrire(tmp_path / "scene.glb", [n])
    brut = chemin.read_bytes().replace(b'"scene": 0', b'"scene": 5')
    chemin.write_bytes(brut)
    _ne_rend_ni_exception_ni_succes(chemin)


def test_positions_non_finies_avec_animation_hors_maillage_n_est_pas_un_succes(tmp_path):
    """Géométrie illisible : le fichier ne doit pas être déclaré mesurable (figé) sur la seule structure."""
    sommets, faces = _pave(1.0, 1.0, 1.0)
    sommets[0, 0] = np.nan
    g = _Glb()
    objet = g.noeud(name="objet", mesh=g.maillage(sommets, faces))
    vide = g.noeud(name="vide")
    g.animation([(vide, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "nan_vide.glb", [objet, vide]))
    assert rapport["geometrie"]["mesurable"] is False
    assert rapport["mesurable"] is False, (rapport["mesurable"], rapport["synthese"])


@pytest.mark.parametrize("reste", [0.995, 0.9, 0.5, 0.2])
def test_fichier_tronque_dans_le_tampon(tmp_path, reste):
    chemin, _ = _bras(tmp_path / "entier.glb", cles=5)
    brut = chemin.read_bytes()
    coupe = tmp_path / "coupe.glb"
    coupe.write_bytes(brut[: int(len(brut) * reste)])
    rapport = mouvement.mesurer(coupe)
    assert rapport["mesurable"] is False, "tronqué à %.1f %% : rendu mesurable" % (100 * reste)


def test_une_seule_face(tmp_path):
    g = _Glb()
    n = g.noeud(name="tri", mesh=g.maillage([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]))
    g.animation([(n, "rotation", [0.0, 1.0], [_quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], 90)], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "tri.glb", [n]))
    clip = rapport["animations"][0]
    assert clip["mesurable"] is True and clip["fige"] is False
    # (0,0,0) est le pivot ; l'extrémité (1,0,0) décrit un quart de cercle de corde sqrt(2) ; diamètre sqrt(2)
    assert clip["amplitude"]["max"] == pytest.approx(1.0, rel=1e-5)


def test_cadence_non_numerique():
    for mauvais in ("30", None, [30], float("nan"), -1.0, 0.0, float("inf")):
        try:
            rapport = mouvement.mesurer("/nonexistent.glb", cadence=mauvais)
        except Exception as e:  # noqa: BLE001
            pytest.fail("cadence %r : exception %s" % (mauvais, type(e).__name__))
        assert rapport["mesurable"] is False


# --------------------------------------------------------------------------- pièces rigides : aire de la pièce

def test_part_aire_d_une_piece_unique_vaut_un(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    chemin = _pave_anime(tmp_path / "un_pave.glb", lambda n: [
        (n, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")],
        sommets_faces=(sommets, faces))
    piece = _clip(_mesurer(chemin))["pieces_rigides"]["par_piece"][0]
    assert piece["part_aire"] == pytest.approx(1.0, rel=1e-6), piece["part_aire"]


def test_nappe_ouverte_dont_les_sommets_depassent_les_faces(tmp_path):
    """Éventail de 12 triangles (13 sommets) porté par un nœud rigide : mesurable, pas d'IndexError interne."""
    n = 12
    phi = np.linspace(0, 2 * np.pi, n, endpoint=False)
    sommets = np.vstack([[0, 0, 0], np.column_stack([np.cos(phi), np.zeros(n), np.sin(phi)])])
    faces = [(0, 1 + i, 1 + (i + 1) % n) for i in range(n)]
    g = _Glb()
    nd = g.noeud(name="eventail", mesh=g.maillage(sommets, faces))
    g.animation([(nd, "rotation", [0.0, 1.0], [_quaternion([1, 0, 0], 0), _quaternion([1, 0, 0], 60)], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "eventail.glb", [nd]))
    assert rapport["animations"][0]["mesurable"] is True, rapport["animations"][0].get("motif")


def test_quad_rigide_deux_triangles(tmp_path):
    g = _Glb()
    nd = g.noeud(name="quad", mesh=g.maillage([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2], [0, 2, 3]]))
    g.animation([(nd, "translation", [0.0, 1.0], [[0, 0, 0], [0, 0, 1]], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "quad.glb", [nd]))
    assert rapport["animations"][0]["mesurable"] is True, rapport["animations"][0].get("motif")


# --------------------------------------------------------------------------- invariances

def _cles(clip):
    return {"amp_p50": clip["amplitude"]["mediane"], "amp_p95": clip["amplitude"]["p95"],
            "amp_max": clip["amplitude"]["max"], "boucle_max": clip["fermeture_de_boucle"]["ecart_max"],
            "net": clip["trajectoire"]["deplacement_net"], "chemin": clip["trajectoire"]["chemin_parcouru"],
            "vitesse_p50": clip["continuite"]["vitesse"]["p50"], "etir99": clip["deformation"]["etirement_p99"]["valeur"]}


def _proches(a, b, rel, absolu=1e-6):
    for k in a:
        assert a[k] is not None and b[k] is not None, k
        assert abs(a[k] - b[k]) <= max(absolu, rel * max(abs(a[k]), abs(b[k]))), (k, a[k], b[k])


def _bras_lisse(chemin, **kw):
    return _bras(chemin, poids="lisse", cles=5, angle_fin=80.0, **kw)[0]


def test_invariance_miroir_du_noeud_racine(tmp_path):
    a = _clip(_mesurer(_bras_lisse(tmp_path / "a.glb")))
    b = _clip(_mesurer(_bras_lisse(tmp_path / "b.glb", racine={"scale": [-1.0, 1.0, 1.0]})))
    _proches(_cles(a), _cles(b), 1e-4)
    assert b["deformation"]["part_triangles_retournes"]["valeur"] == a["deformation"]["part_triangles_retournes"]["valeur"]


def test_invariance_rotation_et_translation_rigides_du_noeud_racine(tmp_path):
    a = _clip(_mesurer(_bras_lisse(tmp_path / "a.glb")))
    q = _quaternion([0, 1, 0], 37.0).tolist()
    b = _clip(_mesurer(_bras_lisse(tmp_path / "b.glb", racine={"rotation": q, "translation": [5.0, 3.0, -2.0]})))
    _proches(_cles(a), _cles(b), 1e-4)
    for cle in ("part_de_la_surface_qui_bouge",):
        assert a["amplitude"][cle] == pytest.approx(b["amplitude"][cle], rel=1e-4)


def test_invariance_decalage_temporel_des_cles(tmp_path):
    sommets, faces = _pave(1.0, 0.6, 0.4, (0.0, 0.3, 0.0))
    face = lambda t0: _pave_anime(tmp_path / ("d%g.glb" % t0), lambda n: [
        (n, "rotation", [t0, t0 + 0.5, t0 + 1.0], [_quaternion([0, 1, 0], a) for a in (0, 30, 60)], "LINEAR")],
        sommets_faces=(sommets, faces))
    a, b = _clip(_mesurer(face(0.0))), _clip(_mesurer(face(7.0)))
    _proches(_cles(a), _cles(b), 1e-6)


@pytest.mark.parametrize("cadence", [30.0, 120.0, 25.0])
def test_invariance_cadence_sur_un_mouvement_lisse(tmp_path, cadence):
    chemin = _bras_lisse(tmp_path / "bras.glb")
    ref = _clip(_mesurer(chemin, cadence=30.0))
    clip = _clip(_mesurer(chemin, cadence=cadence))
    _proches(_cles(ref), _cles(clip), 0.05)


def test_invariance_nombre_de_points_cinematiques(tmp_path, monkeypatch):
    sommets, faces = _tube(21, 24)
    s, f = _subdiviser(sommets, faces, 3)           # ~ 64 000 faces : plus de faces que de points
    t = np.clip((s[:, 0] - 0.6) / 0.8, 0.0, 1.0)
    w = t * t * (3 - 2 * t)
    g = _Glb()
    m = g.maillage(s, f, np.tile([0, 1, 0, 0], (len(s), 1)), np.column_stack([1 - w, w, np.zeros(len(s)), np.zeros(len(s))]))
    r = g.noeud(name="racine")
    g.noeud(parent=r, mesh=m, skin=0)
    e = g.noeud(parent=r, name="epaule")
    c = g.noeud(parent=e, name="coude", translation=[1.0, 0, 0])
    ibm = np.array([np.eye(4), np.eye(4)])
    ibm[1][:3, 3] = [-1.0, 0, 0]
    g.peau([e, c], ibm)
    g.animation([(c, "rotation", [0.0, 1.0], [_quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], 80)], "LINEAR")])
    chemin = g.ecrire(tmp_path / "dense.glb", [r])
    a = _clip(_mesurer(chemin))
    monkeypatch.setattr(mouvement, "POINTS_CINEMATIQUES", 4 * mouvement.POINTS_CINEMATIQUES)
    b = _clip(_mesurer(chemin))
    _proches(_cles(a), _cles(b), 0.05)


def test_ponderation_par_l_aire_et_non_par_les_sommets(tmp_path):
    """Un grand cube immobile (12 faces) et un petit cube mobile finement découpé : la médiane est celle de l'aire."""
    def scene(fois):
        g = _Glb()
        a = g.noeud(name="A", mesh=g.maillage(*_pave(10.0, 10.0, 10.0, (0.0, 5.0, 0.0))))
        s, f = _subdiviser(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0)), fois)
        b = g.noeud(name="B", mesh=g.maillage(s, f), translation=[20.0, 0, 0])
        g.animation([(b, "translation", [0.0, 1.0], [[20, 0, 0], [20, 5, 0]], "LINEAR")])
        return _mesurer(g.ecrire(tmp_path / ("p%d.glb" % fois), [a, b]))
    a, b = _clip(scene(0)), _clip(scene(5))
    assert a["amplitude"]["mediane"] == b["amplitude"]["mediane"] == 0.0
    assert a["amplitude"]["part_de_la_surface_qui_bouge"] == pytest.approx(b["amplitude"]["part_de_la_surface_qui_bouge"], rel=1e-3)
    assert a["amplitude"]["part_de_la_surface_qui_bouge"] == pytest.approx(6.0 / 606.0, rel=1e-3)


# --------------------------------------------------------------------------- interpolation

def test_cubicspline_avec_tangentes_non_nulles_hermite_exact():
    entree = np.array([0.0, 2.0])
    # (tangente entrante, valeur, tangente sortante) par clé
    valeurs = np.array([[[0.0], [0.0], [2.0]], [[-1.0], [1.0], [0.0]]])
    sortie = mouvement.echantillonner(entree, valeurs, "CUBICSPLINE", np.array([0.0, 1.0, 2.0, 3.0]))
    assert sortie[:, 0] == pytest.approx([0.0, 1.25, 1.0, 1.0], abs=1e-12)


def test_cubicspline_rotation_normalisee_apres_hermite():
    q0, q1 = _quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], 90)
    v = np.array([[np.zeros(4), q0, np.zeros(4)], [np.zeros(4), q1, np.zeros(4)]])
    s = mouvement.echantillonner(np.array([0.0, 1.0]), v, "CUBICSPLINE", np.array([0.5]), rotation=True)[0]
    assert np.linalg.norm(s) == pytest.approx(1.0, abs=1e-12)
    assert np.degrees(2 * np.arctan2(s[2], s[3])) == pytest.approx(45.0, abs=1e-9)


def test_step_et_cles_en_double_instant():
    e = np.array([0.0, 1.0, 1.0, 2.0])
    v = np.array([[0.0], [1.0], [5.0], [6.0]])
    lin = mouvement.echantillonner(e, v, "LINEAR", np.array([0.5, 1.0, 1.5]))[:, 0]
    assert lin[0] == pytest.approx(0.5) and lin[2] == pytest.approx(5.5)
    assert lin[1] in (1.0, 5.0)


# --------------------------------------------------------------------------- peau : conventions glTF

def test_transformation_du_noeud_qui_porte_une_peau_est_ignoree(tmp_path):
    """glTF 2.0 : la transformation du nœud d'un maillage skinné est ignorée (celle des articulations seule compte)."""
    a = _clip(_mesurer(_bras_lisse(tmp_path / "a.glb")))
    chemin, _ = _bras(tmp_path / "b.glb", poids="lisse", cles=5, angle_fin=80.0)
    brut = chemin.read_bytes()
    gltf_len = struct.unpack_from("<I", brut, 12)[0]
    gltf = json.loads(brut[20:20 + gltf_len])
    for noeud in gltf["nodes"]:
        if "skin" in noeud:
            noeud["translation"] = [100.0, 0.0, 0.0]
            noeud["scale"] = [3.0, 3.0, 3.0]
    reste = brut[20 + gltf_len:]
    chemin.write_bytes(_glb_brut(gltf, reste[8:]))
    b = _clip(_mesurer(chemin))
    _proches(_cles(a), _cles(b), 1e-4)


def _bras_quantifie(chemin, type_joints, type_poids, normalise_poids):
    """Même bras à poids lisses, JOINTS_0 / WEIGHTS_0 écrits en entiers (normalisés pour les poids)."""
    sommets, faces = _tube(21, 24)
    t = np.clip((sommets[:, 0] - 0.6) / 0.8, 0.0, 1.0)
    w = t * t * (3 - 2 * t)
    g = _Glb()
    m = g.maillage(sommets, faces)
    dtype_j = {5121: np.uint8, 5123: np.uint16}[type_joints]
    dtype_w = {5121: np.uint8, 5123: np.uint16}[type_poids]
    echelle = float(np.iinfo(dtype_w).max)

    def ajouter(tableau, composante, normalise):
        while len(g.binaire) % 4:
            g.binaire.append(0)
        g.vues.append({"buffer": 0, "byteOffset": len(g.binaire), "byteLength": tableau.nbytes})
        g.binaire.extend(tableau.tobytes())
        g.accesseurs.append({"bufferView": len(g.vues) - 1, "componentType": composante, "count": len(tableau),
                             "type": "VEC4", **({"normalized": True} if normalise else {})})
        return len(g.accesseurs) - 1

    j = np.tile(np.array([0, 1, 0, 0], dtype_j), (len(sommets), 1))
    p = np.rint(np.column_stack([1 - w, w, np.zeros(len(w)), np.zeros(len(w))]) * echelle).astype(dtype_w)
    prim = g.maillages[m]["primitives"][0]
    prim["attributes"]["JOINTS_0"] = ajouter(j, type_joints, False)
    prim["attributes"]["WEIGHTS_0"] = ajouter(p, type_poids, normalise_poids)
    r = g.noeud(name="racine")
    g.noeud(parent=r, mesh=m, skin=0)
    e = g.noeud(parent=r, name="epaule")
    c = g.noeud(parent=e, name="coude", translation=[1.0, 0, 0])
    ibm = np.array([np.eye(4), np.eye(4)])
    ibm[1][:3, 3] = [-1.0, 0, 0]
    g.peau([e, c], ibm)
    g.animation([(c, "rotation", [0.0, 1.0], [_quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], 80)], "LINEAR")])
    return g.ecrire(chemin, [r])


@pytest.mark.parametrize("type_joints,type_poids", [(5121, 5121), (5123, 5123), (5121, 5123)])
def test_poids_et_articulations_en_entiers_normalises(tmp_path, type_joints, type_poids):
    a = _clip(_mesurer(_bras(tmp_path / "ref.glb", poids="lisse", cles=2, angle_fin=80.0)[0]))
    b = _clip(_mesurer(_bras_quantifie(tmp_path / "q.glb", type_joints, type_poids, True)))
    assert b["amplitude"]["max"] == pytest.approx(a["amplitude"]["max"], rel=0.02)
    assert b["amplitude"]["mediane"] == pytest.approx(a["amplitude"]["mediane"], rel=0.05, abs=1e-4)


# --------------------------------------------------------------------------- contact entre pièces

def test_bloc_qui_glisse_sur_un_autre_sans_le_pénétrer(tmp_path):
    """A repose sur B (faces coplanaires) et glisse le long de x : contact, pas interpénétration."""
    g = _Glb()
    b = g.noeud(name="B", mesh=g.maillage(*_pave(4.0, 1.0, 4.0, (0.0, 0.5, 0.0))))
    a = g.noeud(name="A", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (0.0, 1.5, 0.0))))
    g.animation([(a, "translation", [0.0, 1.0], [[-1.0, 0, 0], [1.0, 0, 0]], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "glisse.glb", [b, a])))
    ip = clip["pieces_rigides"]["interpenetration"]
    assert ip["mesurable"] is True
    assert ip["accroissement_max"] == 0.0 and ip["paires_en_interpenetration"] == 0, ip


def test_bloc_pose_sur_un_autre_tourne_sur_place(tmp_path):
    g = _Glb()
    b = g.noeud(name="B", mesh=g.maillage(*_pave(4.0, 1.0, 4.0, (0.0, 0.5, 0.0))))
    a = g.noeud(name="A", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))), translation=[0, 1.0, 0])
    g.animation([(a, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "tourne.glb", [b, a])))
    ip = clip["pieces_rigides"]["interpenetration"]
    assert ip["accroissement_max"] == 0.0 and ip["paires_en_interpenetration"] == 0, ip


# --------------------------------------------------------------------------- raffinement du maillage

@pytest.mark.parametrize("n_points,tours", [(41, 48), (81, 96)])
def test_deformation_invariante_au_raffinement(tmp_path, n_points, tours):
    ref = _clip(_mesurer(_bras(tmp_path / "ref.glb", poids="lisse", cles=3, angle_fin=70.0, n_points=21, tours=24)[0]))
    fin = _clip(_mesurer(_bras(tmp_path / "fin.glb", poids="lisse", cles=3, angle_fin=70.0, n_points=n_points,
                               tours=tours)[0]))
    d0, d1 = ref["deformation"], fin["deformation"]
    for cle in ("etirement_p99",):
        assert d1[cle]["valeur"] == pytest.approx(d0[cle]["valeur"], rel=0.05), (cle, d0[cle], d1[cle])
    assert d1["volume"]["variation_min"]["valeur"] == pytest.approx(d0["volume"]["variation_min"]["valeur"], rel=0.05, abs=2e-3)
    for cle in ("mediane", "p95", "max", "part_de_la_surface_qui_bouge"):
        assert fin["amplitude"][cle] == pytest.approx(ref["amplitude"][cle], rel=0.05), cle
    for cle in ("ecart_p50", "ecart_p95", "ecart_max"):
        assert fin["fermeture_de_boucle"][cle] == pytest.approx(ref["fermeture_de_boucle"][cle], rel=0.05), cle


def test_glissement_sur_place_d_un_cube_invariant_au_raffinement(tmp_path):
    def scene(fois):
        sommets, faces = _subdiviser(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0)), fois)
        return _clip(_mesurer(_pave_anime(tmp_path / ("g%d.glb" % fois), lambda n: [
            (n, "translation", [0.0, 1.0], [[0, 0, 0], [0.7, 0, 0]], "LINEAR")], sommets_faces=(sommets, faces))))
    a, b = scene(0), scene(3)
    for cadre in ("monde", "sans_deplacement_d_ensemble"):
        for cle in ("glissement_moyen", "glissement_p50", "glissement_p95"):
            assert a["sol"]["glissement"][cadre][cle] == pytest.approx(b["sol"]["glissement"][cadre][cle], rel=0.05, abs=1e-6), (cadre, cle)


# --------------------------------------------------------------------------- glissement « sans déplacement d'ensemble »

def test_pied_plante_pendant_que_le_corps_oscille_ne_glisse_pas(tmp_path):
    """Un pied (cube) immobile au sol, un corps (cube) qui oscille en x au-dessus : aucun appui ne glisse.

    Le cadre « sans déplacement d'ensemble » retire le mouvement du centre de la surface entière, qui n'est pas
    celui du pied : il rend alors un glissement non nul pour un appui parfaitement immobile.
    """
    g = _Glb()
    pied = g.noeud(name="pied", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))))
    corps = g.noeud(name="corps", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (0.0, 3.0, 0.0))))
    g.animation([(corps, "translation", [0.0, 0.5, 1.0], [[0, 0, 0], [2.0, 0, 0], [0, 0, 0]], "LINEAR")])
    sol = _clip(_mesurer(g.ecrire(tmp_path / "pied.glb", [pied, corps])))["sol"]["glissement"]
    assert sol["monde"]["glissement_max"] < 1e-9
    assert sol["sans_deplacement_d_ensemble"]["glissement_max"] < 1e-9, sol["sans_deplacement_d_ensemble"]


# --------------------------------------------------------------------------- accesseur qui dépasse le tampon

def _gltf_et_tampon(chemin: Path):
    brut = chemin.read_bytes()
    n = struct.unpack_from("<I", brut, 12)[0]
    gltf = json.loads(brut[20:20 + n])
    return gltf, brut[20 + n + 8:]


@pytest.mark.parametrize("quoi", ["position", "indices", "temps", "valeurs"])
def test_accesseur_dont_le_nombre_depasse_le_tampon(tmp_path, quoi):
    chemin = _pave_anime(tmp_path / "ok.glb", lambda n: [
        (n, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")])
    gltf, tampon = _gltf_et_tampon(chemin)
    prim = gltf["meshes"][0]["primitives"][0]
    anim = gltf["animations"][0]["samplers"][0]
    cible = {"position": prim["attributes"]["POSITION"], "indices": prim["indices"], "temps": anim["input"],
             "valeurs": anim["output"]}[quoi]
    gltf["accessors"][cible]["count"] *= 5000
    chemin.write_bytes(_glb_brut(gltf, tampon))
    rapport = mouvement.mesurer(chemin)
    json.dumps(rapport, allow_nan=False)
    assert rapport["mesurable"] is False, (quoi, rapport["synthese"])


def test_valeurs_non_finies_ailleurs_que_dans_les_cles(tmp_path):
    cas = {}
    # translation d'un nœud, poids de morphing, matrices de liaison inverses, échelle nulle d'un nœud animé
    chemin, _ = _bras(tmp_path / "ibm.glb", cles=3)
    gltf, tampon = _gltf_et_tampon(chemin)
    ibm = gltf["skins"][0]["inverseBindMatrices"]
    vue = gltf["bufferViews"][gltf["accessors"][ibm]["bufferView"]]
    t = bytearray(tampon)
    t[vue["byteOffset"]:vue["byteOffset"] + 4] = struct.pack("<f", float("nan"))
    chemin.write_bytes(_glb_brut(gltf, bytes(t)))
    cas["ibm"] = chemin
    chemin2, _ = _bras(tmp_path / "trs.glb", cles=3)
    gltf, tampon = _gltf_et_tampon(chemin2)
    gltf["nodes"][2]["translation"] = [float("nan"), 0.0, 0.0]
    chemin2.write_bytes(_glb_brut(gltf, tampon))
    cas["noeud"] = chemin2
    for nom, c in cas.items():
        rapport = mouvement.mesurer(c)
        json.dumps(rapport, allow_nan=False)
        assert rapport["mesurable"] is False, (nom, rapport["synthese"])


# --------------------------------------------------------------------------- précision du temps

def test_boucle_exacte_se_referme_a_zero_meme_quand_la_duree_n_est_pas_decimale(tmp_path):
    """Première et dernière clé égales : l'écart de fermeture est exactement nul, quelle que soit la durée."""
    fin = float(np.float32(0.7083333))          # durée telle qu'un fichier la stocke (simple précision)
    chemin = _pave_anime(tmp_path / "boucle.glb", lambda n: [
        (n, "rotation", [0.0, 0.35, fin], [_quaternion([0, 1, 0], a) for a in (0, 60, 0)], "LINEAR")])
    clip = _clip(_mesurer(chemin))
    assert clip["fermeture_de_boucle"]["ecart_max"] <= 1e-9, clip["fermeture_de_boucle"]


def test_clip_tres_court_duree_non_arrondie(tmp_path):
    """Un clip de 3 µs (clés en simple précision) garde sa vitesse : la durée n'est pas arrondie à 10⁻⁶ s."""
    chemin = _pave_anime(tmp_path / "court.glb", lambda n: [
        (n, "translation", [0.0, 3e-6], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    clip = _clip(_mesurer(chemin))
    assert clip["description"]["duree_s"] == pytest.approx(3e-6, rel=1e-6)
    assert clip["trajectoire"]["deplacement_net"] == pytest.approx(1.0 / np.sqrt(3.0), rel=1e-5)


def test_invariance_a_une_grande_translation_du_noeud_racine(tmp_path):
    """Un modèle posé à 10⁵ unités de l'origine (coordonnées géoréférencées) se déforme comme à l'origine."""
    kw = dict(poids="lisse", cles=3, angle_fin=70.0, n_points=81, tours=48)
    a = _clip(_mesurer(_bras(tmp_path / "a.glb", **kw)[0]))
    b = _clip(_mesurer(_bras(tmp_path / "b.glb", racine={"translation": [1e5, 0.0, 1e5]}, **kw)[0]))
    da, db = a["deformation"], b["deformation"]
    assert db["etirement_p99"]["valeur"] == pytest.approx(da["etirement_p99"]["valeur"], rel=0.05), (da["etirement_p99"], db["etirement_p99"])
    assert db["etirement_max"]["valeur"] == pytest.approx(da["etirement_max"]["valeur"], rel=0.05), (da["etirement_max"], db["etirement_max"])


def test_clip_de_duree_nulle_avec_discontinuite(tmp_path):
    chemin = _pave_anime(tmp_path / "instant.glb", lambda n: [
        (n, "translation", [0.0, 0.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    rapport = _mesurer(chemin)
    clip = rapport["animations"][0]
    assert clip["mesurable"] is True, clip.get("motif")
    assert clip["fermeture_de_boucle"]["mesurable"] is False and clip["continuite"]["mesurable"] is False


def test_unite_tres_petite_ne_fige_pas_le_clip(tmp_path):
    """Le même mouvement à l'échelle 10⁻⁷ (cube de 0,1 µm déplacé de sa propre taille) n'est pas un clip figé."""
    e = 1e-7
    sommets, faces = _pave(e, e, e, (0.0, e / 2, 0.0))
    chemin = _pave_anime(tmp_path / "petit.glb", lambda n: [
        (n, "translation", [0.0, 1.0], [[0, 0, 0], [e, 0, 0]], "LINEAR")], sommets_faces=(sommets, faces))
    clip = _clip(_mesurer(chemin))
    assert clip["fige"] is False, clip["description"]["pilotage"]


def test_pose_de_repos_differente_de_la_pose_de_liaison_est_signalee(tmp_path):
    """Le coude est rangé à 60° dans le fichier alors que le maillage est lié à plat : ce qu'un viewer affiche
    sans animation n'est pas le maillage tel que livré. L'étirement est mesuré depuis cette pose (premier instant
    = repos : 0) ; le rapport doit dire que le repos s'écarte de la liaison."""
    chemin, _ = _bras(tmp_path / "repos_plie.glb", poids="lisse", cles=3, angle_fin=70.0)
    brut = chemin.read_bytes()
    gltf, tampon = _gltf_et_tampon(chemin)
    coude = next(i for i, n in enumerate(gltf["nodes"]) if n.get("name") == "coude")
    gltf["nodes"][coude]["rotation"] = _quaternion([0, 0, 1], 60.0).tolist()
    chemin.write_bytes(_glb_brut(gltf, tampon))
    rapport = _mesurer(chemin)
    assert "liaison" in json.dumps(rapport, ensure_ascii=False).lower() or "bind" in json.dumps(rapport).lower()
