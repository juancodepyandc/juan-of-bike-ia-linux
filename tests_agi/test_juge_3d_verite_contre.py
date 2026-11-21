"""Contre-épreuve de l'instrument `juge_3d.verite` : valeurs calculées à la main, invariances, entrées dégénérées.

Chaque test dont le nom commence par `test_defaut_` porte la preuve reproductible d'un défaut relevé ; il ÉCHOUE
tant que le défaut existe. Les autres vérifient des propriétés qui tiennent (ils doivent passer).
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_juge_3d_verite as base  # noqa: E402  (fabrique de GLB et de formes de l'auteur)
from juge_3d import verite  # noqa: E402

PTS = 20_000


@pytest.fixture(scope="module")
def dossier(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("verite_contre")


def _cube_a_bosse(hauteur: float = 0.5, cote: float = 0.5):
    """Cube unité (fermé, orienté) portant une pyramide décentrée sur sa face +Z : seul signe distinctif."""
    pv, pf = base._pave(1.0)
    gardes = [i for i, t in enumerate(pf) if not set(t) <= {4, 5, 6, 7}]
    b = cote / 2
    carre = np.array([[-b + 0.1, -b + 0.05, 0.5], [b + 0.1, -b + 0.05, 0.5],
                      [b + 0.1, b + 0.05, 0.5], [-b + 0.1, b + 0.05, 0.5]])
    a = len(pv)
    sommets = np.vstack([pv, carre, [[0.1, 0.05, 0.5 + hauteur]]])
    haut = [(4, 5, a + 1), (4, a + 1, a), (5, 6, a + 2), (5, a + 2, a + 1), (6, 7, a + 3), (6, a + 3, a + 2),
            (7, 4, a), (7, a, a + 3)]
    pyramide = [(a, a + 1, a + 4), (a + 1, a + 2, a + 4), (a + 2, a + 3, a + 4), (a + 3, a, a + 4)]
    return sommets, np.vstack([pf[gardes], haut, pyramide])


# ------------------------------------------------------------------------------------ valeurs à la main

def test_un_cube_prive_d_une_face_a_une_completude_calculable(dossier):
    """Cube unité sans sa face +Z. Justesse nulle. Complétude : la face absente (1/6 de l'aire) est à
    min(0,5−|x|, 0,5−|y|) du bord des parois, d'espérance 0,5/3 ; moyenne = (1/6)(1/6)/√3 = 0,016038."""
    pv, pf = base._pave(1.0)
    ouvert = np.array([t for t in pf if not set(t) <= {4, 5, 6, 7}])
    r = verite.mesurer(base._glb(dossier / "ouvert.glb", pv, ouvert), base._glb(dossier / "plein.glb", pv, pf),
                       points=PTS)
    assert r["justesse"]["maximum"] < 1e-6
    assert r["completude"]["moyenne"] == pytest.approx(1 / 36 / np.sqrt(3), rel=0.03)
    assert r["completude"]["maximum"] == pytest.approx(0.5 / np.sqrt(3), rel=0.02)   # centre de la face absente
    assert r["f_score"]["0.01"]["precision"] == 1.0
    assert r["f_score"]["0.01"]["rappel"] == pytest.approx(5 / 6, abs=0.03)


def test_recouvrement_de_deux_cubes_emboites_vaut_un_huitieme():
    pv, pf = base._pave(1.0)
    gv, gf = base._pave(2.0)
    r = verite.recouvrement_volumique(pv[pf], gv[gf])
    assert r["intersection_sur_union"] == pytest.approx(1 / 8, rel=0.04)
    assert r["volume_b"] == pytest.approx(8.0, rel=0.04) and r["volume_a"] == pytest.approx(1.0, rel=0.04)


# ----------------------------------------------------------------------------------------- invariances

def test_un_noeud_en_miroir_ou_a_l_echelle_equivaut_a_la_geometrie_precuite(dossier):
    v, f = base._tordue()
    vraie = base._glb(dossier / "t.glb", v, f)
    node = base._ecrire_glb(dossier / "t_node.glb", [dict(positions=v, faces=f)],
                            noeud={"scale": [-1000.0, 1000.0, 1000.0], "translation": [5.0, 6.0, 7.0]})
    cuit = base._glb(dossier / "t_cuit.glb", 1000.0 * v * np.array([-1, 1, 1]) + [5.0, 6.0, 7.0], f[:, ::-1])
    a = verite.mesurer(node, cuit, points=PTS)
    assert a["chamfer"] < 1e-6 and a["alignement"]["angle_deg"] < 1e-2   # float32 des positions
    assert a["volumes"]["mesurable"] and a["volumes"]["rapport_des_volumes"] == pytest.approx(1.0, abs=1e-6)
    b = verite.mesurer(node, vraie, points=PTS)             # le miroir vrai : signalé, pas corrigé
    assert b["alignement"]["miroir"]["s_ajuste_mieux"] is True


def test_un_raffinage_partiel_ne_change_pas_la_mesure(dossier):
    import trimesh

    vraie = base._glb(dossier / "p.glb", *base._patate())
    v, f = base._patate(base.LIVRE)
    r0 = verite.mesurer(base._glb(dossier / "l0.glb", v, f), vraie, points=PTS)
    centres = v[f].mean(1)
    fin, faces_fines = trimesh.remesh.subdivide(v, f, face_index=np.flatnonzero(centres[:, 0] > 0))
    r1 = verite.mesurer(base._glb(dossier / "l1.glb", fin, faces_fines), vraie, points=PTS)
    for cle in ("moyenne", "mediane", "centile_90"):
        assert r1["justesse"][cle] == pytest.approx(r0["justesse"][cle], rel=0.05)
    assert r1["chamfer"] == pytest.approx(r0["chamfer"], rel=0.05)


def test_la_mesure_est_deterministe(dossier):
    vraie = base._glb(dossier / "p.glb", *base._patate())
    livre = base._glb(dossier / "l0.glb", *base._patate(base.LIVRE))
    a, b = verite.mesurer(livre, vraie, points=PTS), verite.mesurer(livre, vraie, points=PTS)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


# --------------------------------------------------------------------------------------- dégénérés

@pytest.mark.parametrize("nom,contenu", [("texte.txt", b"bonjour"), ("donnees.bin", b"abc"), ("sans_extension", b"x" * 84),
                                         ("faux.stl", bytes(range(256)) * 20), ("vide.obj", b""),
                                         ("sans_face.ply", b"ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\n"
                                          b"property float y\nproperty float z\nend_header\n0 0 0\n1 0 0\n0 1 0\n")])
def test_defaut_un_fichier_illisible_ne_leve_jamais(dossier, nom, contenu):
    chemin = dossier / nom
    chemin.write_bytes(contenu)
    vraie = base._glb(dossier / "p.glb", *base._patate())
    for a, b in ((chemin, vraie), (vraie, chemin)):
        r = verite.mesurer(a, b, points=PTS)           # NotImplementedError pour .txt, .bin et sans extension
        assert r["mesurable"] is False and r["motif"]
        json.dumps(r)


def test_defaut_une_seule_face_n_est_pas_un_succes(dossier):
    """Une seule face (a fortiori plane) ne définit ni orientation ni volume : « mesurable » ne doit pas être
    vrai avec un F-score de 1 (énoncé : une seule face → mesurable false)."""
    tri = base._glb(dossier / "tri.glb", np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]]), np.array([[0, 1, 2]]))
    r = verite.mesurer(tri, tri, points=PTS)
    assert r["mesurable"] is False, "mesurable=True, F-score %s" % r.get("f_score", {}).get("0.01")


def test_defaut_des_coordonnees_finies_mais_absurdes_ne_levent_pas(dossier):
    v, f = base._pave(1.0)
    absurde = base._ecrire_glb(dossier / "absurde.glb", [dict(positions=v, faces=f)],
                               noeud={"translation": [1e39, 0.0, 0.0]})
    r = verite.mesurer(absurde, base._glb(dossier / "cube.glb", v, f), points=2000)   # ValueError de cKDTree
    assert r["mesurable"] is False


def _gltf_modifie(source: Path, destination: Path, transformation) -> Path:
    brut = source.read_bytes()
    n = struct.unpack("<I", brut[12:16])[0]
    gltf = json.loads(brut[20:20 + n])
    transformation(gltf)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    reste = brut[20 + n:]
    destination.write_bytes(struct.pack("<III", 0x46546C67, 2, 20 + len(texte) + len(reste))
                            + struct.pack("<II", len(texte), 0x4E4F534A) + texte + reste)
    return destination


def test_defaut_une_hierarchie_de_noeuds_cyclique_ne_bloque_pas(dossier):
    v, f = base._pave(1.0)
    cube = base._glb(dossier / "cube.glb", v, f)
    cyclique = _gltf_modifie(cube, dossier / "cyclique.glb",
                             lambda g: g.update(nodes=[{"mesh": 0, "children": [0]}]))
    code = ("import sys; sys.path.insert(0, %r); from juge_3d import verite; "
            "r = verite.mesurer(%r, %r, points=2000); print(r['mesurable'])" % (str(SERVICES), str(cyclique), str(cube)))
    try:
        sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=45,
                                env=dict(os.environ, OMP_NUM_THREADS="4"))
    except subprocess.TimeoutExpired:
        pytest.fail("la lecture d'un GLB dont un nœud est son propre enfant ne rend jamais la main (45 s)")
    assert sortie.stdout.strip() == "False", sortie.stderr[-300:]


# ------------------------------------------------------------------------------------------ défauts

def test_defaut_des_faces_retournees_donnent_un_volume_faux_sans_avertissement(dossier):
    """Même géométrie, 5 % des faces de sens inverse : surface fermée mais non orientée. Le volume passe par la
    grille d'enroulement signé, qui s'effondre : rapport 1,083 et recouvrement 0,92 pour un objet identique."""
    v, f = base._patate()
    vraie = base._glb(dossier / "p.glb", v, f)
    g = f.copy()
    choisies = np.random.default_rng(0).random(len(f)) < 0.05
    g[choisies] = g[choisies][:, ::-1]
    r = verite.mesurer(base._glb(dossier / "p_retournee.glb", v, g), vraie, points=PTS)
    vol = r["volumes"]
    assert vol["livrable"]["fermee"] is True and vol["livrable"]["orientee"] is False
    if vol["mesurable"]:
        assert vol["rapport_des_volumes"] == pytest.approx(1.0, abs=0.01), vol
        assert vol["intersection_sur_union"] > 0.99, vol


@pytest.mark.parametrize("rang", [3, 21])
def test_defaut_une_copie_exacte_tournee_doit_etre_a_distance_nulle(dossier, rang):
    """Le critère de choix du recalage (TrICP : jusqu'à 60 % des points écartés) ne voit pas un détail localisé
    (ici une pyramide sur 8,5 % de l'aire) : deux recalages d'égale valeur, dont un faux, et le faux est
    retenu comme principal (« marge » 0). Une copie EXACTE tournée d'un angle axial rend alors F(0,5 %) = 0,9."""
    v, f = _cube_a_bosse()
    vraie = base._glb(dossier / "bosse.glb", v, f)
    r_axiale = verite._rotations_axiales()[rang]
    r = verite.mesurer(base._glb(dossier / ("bosse_%d.glb" % rang), v @ r_axiale.T, f), vraie, points=5_000)
    assert r["chamfer"] < 1e-6, ("chamfer %s, F(0,5 %%) %s, sur=%s" % (r["chamfer"], r["f_score"]["0.005"]["f"],
                                                                         r["alignement"]["sur"]))
    assert r["f_score"]["0.005"]["f"] == 1.0


def test_defaut_le_cout_de_la_recherche_exacte_n_est_pas_borne_par_la_taille_de_l_entree(dossier):
    """64 faces d'un cylindre fin (rayon 1 %) : 3,8 millions de pièces de recherche, 0,9 Go ; au rayon 0,1 % :
    17 millions de pièces, 5,4 Go et 110 s pour un fichier de quelques ko (limite : 90 s et 4 Go)."""
    import trimesh

    c = trimesh.creation.cylinder(radius=0.01, height=1.0, sections=16)
    objet, motif = verite._lire(base._glb(dossier / "fil.glb", np.asarray(c.vertices), np.asarray(c.faces)))
    assert motif is None
    assert objet.surface.pieces <= 4 * verite.PIECES_PAR_SURFACE, \
        "%d pièces pour %d faces" % (objet.surface.pieces, len(objet.triangles))


def test_defaut_le_recouvrement_volumique_depend_du_decoupage():
    """La même surface subdivisée (géométrie inchangée) devrait donner un recouvrement de 1 ; les faces minuscules
    posées par leur centre le ramènent à 0,988 (volume +0,8 %)."""
    import trimesh

    v, f = base._patate()
    fin, ff = trimesh.remesh.subdivide(*trimesh.remesh.subdivide(v, f))
    r = verite.recouvrement_volumique(fin[ff], v[f])
    assert r["intersection_sur_union"] > 0.995
