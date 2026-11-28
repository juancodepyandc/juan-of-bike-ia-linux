"""Cohérence d'une scène : objets, sol, appui, interpénétration, équilibre — sur des scènes à réponse connue.

Aucune forme ne représente un sujet : des pavés et des sphères construits ici, assemblés en scènes dont la réponse
se calcule à la main (une table et un cube posé, soulevé, enfoncé ; deux cubes accolés ; une planche en
porte-à-faux ; une sphère dans une autre). Les mêmes mesures doivent tenir quel que soit le découpage en
triangles, l'unité, la rotation autour de la verticale, et que les objets soient rangés en plusieurs nœuds ou
fusionnés dans un seul maillage.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import scene  # noqa: E402
from monde import animation_gltf  # noqa: E402


# --------------------------------------------------------------------------- formes élémentaires

def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0), n=1):
    """Pavé fermé, normales vers l'extérieur ; chaque face découpée en n × n carrés (sommets dédoublés aux arêtes)."""
    sommets, faces = [], []
    demi = np.array([dx, dy, dz]) / 2.0
    for axe in range(3):
        for signe in (-1.0, 1.0):
            u, v = (axe + 1) % 3, (axe + 2) % 3
            if signe < 0:
                u, v = v, u
            s = np.linspace(-1.0, 1.0, n + 1)
            a, b = np.meshgrid(s, s, indexing="ij")
            p = np.zeros((n + 1, n + 1, 3))
            p[..., axe] = signe
            p[..., u], p[..., v] = a, b
            base = sum(len(x) for x in sommets)
            sommets.append(p.reshape(-1, 3))
            for i in range(n):
                for j in range(n):
                    q = base + i * (n + 1) + j
                    faces += [(q, q + n + 1, q + n + 2), (q, q + n + 2, q + 1)]
    sommets = np.concatenate(sommets) * demi + np.asarray(centre, dtype=np.float64)
    return sommets, np.asarray(faces, dtype=np.int64)


def _sphere(rayon, centre, paralleles=24, meridiens=48):
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    sommets = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * meridiens + j, i * meridiens + (j + 1) % meridiens
            faces += [(a, b, b + meridiens), (a, b + meridiens, a + meridiens)]
    return sommets * rayon + np.asarray(centre, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def _nappe(dx, dz, y, n=1):
    s = np.linspace(-0.5, 0.5, n + 1)
    a, b = np.meshgrid(s * dx, s * dz, indexing="ij")
    sommets = np.stack([a, np.full_like(a, y), b], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(n):
        for j in range(n):
            q = i * (n + 1) + j
            faces += [(q, q + 1, q + n + 2), (q, q + n + 2, q + n + 1)]
    return sommets, np.asarray(faces, dtype=np.int64)


def _fusion(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _glb(chemin, maillages, noeuds, racines):
    """GLB fait à la main. `maillages` : [(sommets, faces)] ; `noeuds` : dicts glTF (name, mesh, children, TRS)."""
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(racines)}], "nodes": noeuds,
            "meshes": [], "accessors": [], "bufferViews": [], "buffers": [{}]}
    binaire = bytearray()

    def vue(donnees: bytes, cible: int) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees), "target": cible})
        binaire.extend(donnees)
        return len(gltf["bufferViews"]) - 1

    for sommets, faces in maillages:
        p = np.ascontiguousarray(sommets, dtype=np.float32)
        gltf["accessors"].append({"bufferView": vue(p.tobytes(), 34962), "componentType": 5126, "count": len(p),
                                  "type": "VEC3", "min": p.min(axis=0).tolist(), "max": p.max(axis=0).tolist()})
        f = np.ascontiguousarray(np.asarray(faces).reshape(-1), dtype=np.uint32)
        gltf["accessors"].append({"bufferView": vue(f.tobytes(), 34963), "componentType": 5125, "count": int(f.size),
                                  "type": "SCALAR"})
        gltf["meshes"].append({"primitives": [{"attributes": {"POSITION": len(gltf["accessors"]) - 2},
                                               "indices": len(gltf["accessors"]) - 1, "mode": 4}]})
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def _en_noeuds(chemin, parties, groupes=None):
    """Une partie par nœud. `groupes` : {nom du parent sans maillage: [noms des parties]}."""
    groupes = groupes or {}
    noeuds = [{"name": nom, "mesh": i} for i, (nom, _, _) in enumerate(parties)]
    indice = {nom: i for i, (nom, _, _) in enumerate(parties)}
    groupees = {n for membres in groupes.values() for n in membres}
    racines = [indice[nom] for nom, _, _ in parties if nom not in groupees]
    for nom, membres in groupes.items():
        noeuds.append({"name": nom, "children": [indice[m] for m in membres]})
        racines.append(len(noeuds) - 1)
    return _glb(chemin, [(s, f) for _, s, f in parties], noeuds, racines)


def _fusionne(chemin, parties):
    return _glb(chemin, [_fusion(*[(s, f) for _, s, f in parties])], [{"name": "tout", "mesh": 0}], [0])


# --------------------------------------------------------------------------- scènes à réponse connue

A = 0.2                                         # côté du cube
HAUT_PLATEAU = 0.75
AIRE_TABLE = 2 * (1.2 * 0.8) + 2 * (1.2 * 0.15) + 2 * (0.8 * 0.15) + 4 * (4 * 0.08 * 0.6 + 2 * 0.08 * 0.08)


def _table_et_cube(levee=0.0, n=1, echelle=1.0, angle=0.0):
    """Plateau 1,2 × 0,15 × 0,8 sur quatre pieds de 0,6 qui le touchent, et un cube de 0,2 au-dessus du plateau
    (levee > 0 : soulevé ; < 0 : enfoncé)."""
    parties = [("plateau", *_pave(1.2, 0.15, 0.8, (0.0, HAUT_PLATEAU - 0.075, 0.0), n))]
    for k, (x, z) in enumerate([(-0.5, -0.3), (0.5, -0.3), (-0.5, 0.3), (0.5, 0.3)]):
        parties.append(("pied%d" % k, *_pave(0.08, 0.6, 0.08, (x, 0.3, z), n)))
    parties.append(("cube", *_pave(A, A, A, (0.1, HAUT_PLATEAU + A / 2 + levee, -0.05), n)))
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return [(nom, (sommets @ rotation.T) * echelle, faces) for nom, sommets, faces in parties]


def _table_en_noeuds(chemin, parties):
    return _en_noeuds(chemin, parties, {"table": [nom for nom, _, _ in parties if nom != "cube"]})


def _cube_et_table(r):
    """Indices (cube, table) : le cube est l'objet d'une seule pièce de 0,2 de haut."""
    cube = next(o["indice"] for o in r["objets"] if abs(o["hauteur"] - A * r["_echelle"]) < 1e-3 * r["_echelle"])
    table = next(o["indice"] for o in r["objets"] if o["indice"] != cube)
    return cube, table


def _mesurer(chemin, echelle=1.0):
    r = scene.mesurer(chemin)
    r["_echelle"] = echelle
    return r


def _appui(r, i):
    return next(a for a in r["appui"]["objets"] if a["objet"] == i)


def _paire(r, i, j):
    return next(p for p in r["interpenetration"]["paires"] if sorted(p["objets"]) == sorted([i, j]))


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_un_cube_pose_sur_une_table(tmp_path, rangement):
    parties = _table_et_cube()
    chemin = (_table_en_noeuds if rangement == "noeuds" else _fusionne)(tmp_path / "s.glb", parties)
    r = _mesurer(chemin)
    assert r["mesurable"] is True
    assert r["decoupe"]["objets"] == 2, r["decoupe"]
    cube, table = _cube_et_table(r)
    assert next(o for o in r["objets"] if o["indice"] == table)["pieces"] == 5
    if rangement == "noeuds":
        assert next(o for o in r["objets"] if o["indice"] == table)["nom"] == "table"
    else:
        assert any(m["loi"] == "portée ensemble" for m in r["decoupe"]["regroupements"])
    a = _appui(r, cube)
    assert a["repose_sur"] == table and a["sur_le_sol"] is False
    assert abs(a["ecart_relatif"]) < 1e-6
    assert a["part_portee"] == pytest.approx(1.0, abs=0.02)
    assert _appui(r, table)["repose_sur"] == "sol" and abs(_appui(r, table)["ecart"]) < 1e-6
    p = _paire(r, cube, table)
    assert p["contact"] is True and p["relation"] == "contact"
    assert p["part_de_%d_dans_%d" % (cube, table)] == 0 and p["part_de_%d_dans_%d" % (table, cube)] == 0
    assert r["appui"]["sans_appui"] == []
    eq = {e["objet"]: e for e in r["equilibre"]}
    assert eq[cube]["dedans"] is True and eq[table]["dedans"] is True
    assert r["sol"]["existe_comme_objet"] is False and r["sol"]["hauteur"] == pytest.approx(0.0, abs=1e-6)
    json.dumps(r)


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_un_cube_souleve_flotte_d_un_ecart_exact(tmp_path, rangement):
    chemin = (_table_en_noeuds if rangement == "noeuds" else _fusionne)(tmp_path / "s.glb", _table_et_cube(levee=0.05))
    r = _mesurer(chemin)
    assert r["decoupe"]["objets"] == 2
    cube, table = _cube_et_table(r)
    a = _appui(r, cube)
    assert a["repose_sur"] is None and a["part_portee"] == 0
    assert a["au_dessus_de"] == table
    assert a["ecart"] == pytest.approx(0.05, abs=1e-6)
    assert a["ecart_relatif"] == pytest.approx(0.25, abs=1e-5)
    assert r["appui"]["sans_appui"] == [cube]
    voisin = next(v for v in r["occupation"]["voisins"] if v["objet"] == cube)
    assert voisin["voisin"] == table and voisin["contact"] is False
    assert voisin["distance"] == pytest.approx(0.05, abs=1e-4)
    assert next(e for e in r["equilibre"] if e["objet"] == cube)["mesurable"] is False


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_un_cube_enfonce_a_moitie_dans_le_plateau(tmp_path, rangement):
    chemin = (_table_en_noeuds if rangement == "noeuds" else _fusionne)(tmp_path / "s.glb", _table_et_cube(levee=-A / 2))
    r = _mesurer(chemin)
    assert r["decoupe"]["objets"] == 2
    cube, table = _cube_et_table(r)
    a = _appui(r, cube)
    assert a["repose_sur"] == table
    assert a["ecart_relatif"] == pytest.approx(-0.5, abs=1e-5)
    p = _paire(r, cube, table)
    assert p["relation"] == "interpénétration"
    # Le fond et la moitié des quatre flancs : 3 faces sur 6.
    assert p["part_de_%d_dans_%d" % (cube, table)] == pytest.approx(0.5, abs=0.01)
    # Le carré du plateau sous le cube, sur toute la surface de la table.
    assert p["part_de_%d_dans_%d" % (table, cube)] == pytest.approx(A * A / AIRE_TABLE, rel=0.08)


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_deux_cubes_accoles_se_touchent_sans_se_traverser(tmp_path, rangement):
    if rangement == "noeuds":
        parties = [("a", *_pave(0.3, 0.3, 0.3, (0.0, 0.15, 0.0))), ("b", *_pave(0.3, 0.3, 0.3, (0.3, 0.15, 0.0)))]
        chemin = _en_noeuds(tmp_path / "s.glb", parties)
    else:
        # Fusionnés, deux cubes de même taille accolés partageraient leurs coins : celui-ci est plus petit.
        parties = [("a", *_pave(0.3, 0.3, 0.3, (0.0, 0.15, 0.0))), ("b", *_pave(0.24, 0.24, 0.24, (0.27, 0.12, 0.02)))]
        chemin = _fusionne(tmp_path / "s.glb", parties)
    r = _mesurer(chemin)
    assert r["decoupe"]["objets"] == 2
    p = _paire(r, 0, 1)
    assert p["contact"] is True and p["relation"] == "contact"
    assert p["part_de_0_dans_1"] == 0 and p["part_de_1_dans_0"] == 0
    for i in (0, 1):
        assert _appui(r, i)["repose_sur"] == "sol" and _appui(r, i)["part_portee"] == pytest.approx(1.0, abs=0.02)
    voisin = next(v for v in r["occupation"]["voisins"] if v["objet"] == 0)
    assert voisin["voisin"] == 1 and voisin["contact"] is True and voisin["distance"] < 1e-6


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_une_planche_en_porte_a_faux_sort_de_son_appui(tmp_path, rangement):
    parties = [("bloc", *_pave(0.2, 0.4, 0.2, (0.0, 0.2, 0.0))), ("planche", *_pave(1.0, 0.05, 0.2, (0.45, 0.425, 0.0)))]
    chemin = (_en_noeuds if rangement == "noeuds" else _fusionne)(tmp_path / "s.glb", parties)
    r = _mesurer(chemin)
    assert r["decoupe"]["objets"] == 2
    planche = next(o["indice"] for o in r["objets"] if o["hauteur"] == pytest.approx(0.05))
    bloc = 1 - planche
    a = _appui(r, planche)
    assert a["repose_sur"] == bloc and abs(a["ecart"]) < 1e-6
    assert a["part_portee"] == pytest.approx(0.15, abs=0.02)        # 0,15 m de planche sur le bloc, sur 1 m
    eq = next(e for e in r["equilibre"] if e["objet"] == planche)
    assert eq["mesurable"] is True and eq["dedans"] is False
    assert eq["marge"] == pytest.approx(-0.35, abs=0.01)             # centre à x = 0,45, appui jusqu'à x = 0,1
    assert eq["diametre_appui"] == pytest.approx(0.25, abs=0.02)     # rectangle 0,15 × 0,2
    assert next(e for e in r["equilibre"] if e["objet"] == bloc)["dedans"] is True


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_une_sphere_dans_une_autre_est_incluse_pas_interpenetree(tmp_path, rangement):
    parties = [("dehors", *_sphere(1.0, (0.0, 1.0, 0.0))), ("dedans", *_sphere(0.3, (0.1, 1.0, 0.05), 12, 24))]
    chemin = (_en_noeuds if rangement == "noeuds" else _fusionne)(tmp_path / "s.glb", parties)
    r = _mesurer(chemin)
    assert r["decoupe"]["objets"] == 2
    grand = next(o["indice"] for o in r["objets"] if o["hauteur"] > 1.5)
    petit = 1 - grand
    p = _paire(r, grand, petit)
    assert p["relation"] == "%d inclus dans %d" % (petit, grand)
    assert p["part_de_%d_dans_%d" % (petit, grand)] == 1.0 and p["part_de_%d_dans_%d" % (grand, petit)] == 0
    assert _appui(r, petit)["inclus_dans"] == grand
    assert not any(q["relation"] == "interpénétration" for q in r["interpenetration"]["paires"])


def test_une_tablette_plus_etroite_que_ce_qu_elle_porte_le_porte(tmp_path):
    """Une tablette murale de 0,4 × 0,3 porte un pot surmonté d'un feuillage de 0,8 × 0,8, avec une tige qui pend
    jusqu'à 0,65 : la tablette tient tout entière dans la boîte de la plante, au-dessus de son point le plus bas. Une
    tablette fermée ne porte la plante que là où elle est sous elle sans rien enfermer : être dans sa boîte ne
    l'écarte pas."""
    mur = ("mur", *_pave(0.1, 2.0, 2.0, (-0.15, 1.0, 0.0)))
    tablette = ("tablette", *_pave(0.4, 0.05, 0.3, (0.1, 1.025, 0.0)))
    plante = ("plante", *_fusion(_pave(0.2, 0.2, 0.2, (0.1, 1.15, 0.0)), _pave(0.8, 0.25, 0.8, (0.3, 1.375, 0.0)),
                                 _pave(0.02, 0.6, 0.02, (0.6, 0.95, 0.0))))
    r = _mesurer(_en_noeuds(tmp_path / "s.glb", [mur, tablette, plante]))
    p = next(o["indice"] for o in r["objets"] if o["nom"] == "plante")
    t = next(o["indice"] for o in r["objets"] if o["nom"] == "tablette")
    a = _appui(r, p)
    assert a["repose_sur"] == t and abs(a["ecart"]) < 1e-6, a
    assert p not in r["appui"]["sans_appui"]


def test_deux_noeuds_qui_instancient_le_meme_maillage_sont_deux_objets(tmp_path):
    cube = _pave(0.3, 0.3, 0.3, (0.0, 0.15, 0.0))
    noeuds = [{"name": "gauche", "mesh": 0, "translation": [-1.0, 0.0, 0.0]},
              {"name": "droite", "mesh": 0, "translation": [1.0, 0.0, 0.0]}]
    r = _mesurer(_glb(tmp_path / "s.glb", [cube], noeuds, [0, 1]))
    assert r["decoupe"]["instances"] == 2 and r["decoupe"]["objets"] == 2
    assert sorted(o["nom"] for o in r["objets"]) == ["droite", "gauche"]
    for i in (0, 1):
        assert _appui(r, i)["repose_sur"] == "sol" and abs(_appui(r, i)["ecart"]) < 1e-6
    v = r["occupation"]["voisins"][0]
    assert v["distance"] == pytest.approx(1.7, abs=1e-3) and v["contact"] is False
    assert r["occupation"]["part_occupee"] == pytest.approx(2 * 0.3 ** 3 / (2.3 * 0.3 * 0.3), rel=0.03)


def test_un_objet_seul_est_une_scene_d_un_objet(tmp_path):
    r = _mesurer(_en_noeuds(tmp_path / "s.glb", [("cube", *_pave(0.4, 0.4, 0.4, (2.0, 5.0, -1.0)))]))
    assert r["decoupe"]["objets"] == 1 and r["objets"][0]["nom"] == "cube"
    assert r["sol"]["hauteur"] == pytest.approx(4.8, abs=1e-6)
    a = _appui(r, 0)
    assert a["repose_sur"] == "sol" and abs(a["ecart"]) < 1e-6 and a["part_portee"] == pytest.approx(1.0, abs=0.02)
    eq = r["equilibre"][0]
    assert eq["dedans"] is True and eq["marge_relative"] == pytest.approx(0.5 / np.sqrt(2), abs=0.02)
    assert r["objets"][0]["solidite"]["forme"] == "volume" and r["objets"][0]["ferme"] is True
    assert r["occupation"]["part_occupee"] == pytest.approx(1.0, rel=0.03)


def test_un_drap_de_fond_est_le_sol_et_chaque_objet_est_mesure_seul(tmp_path):
    """Le cas d'une scène posée sur un drap : la scène entière n'est pas une coque, le drap est le sol."""
    parties = [("drap", *_nappe(3.0, 3.0, 0.0, n=8)), ("cube", *_pave(A, A, A, (0.3, A / 2 - 0.05, 0.2))),
               ("boule", *_sphere(0.25, (-0.6, 0.25, -0.4)))]
    r = _mesurer(_en_noeuds(tmp_path / "s.glb", parties))
    assert r["decoupe"]["objets"] == 3
    drap = next(o["indice"] for o in r["objets"] if o["nom"] == "drap")
    cube = next(o["indice"] for o in r["objets"] if o["nom"] == "cube")
    boule = next(o["indice"] for o in r["objets"] if o["nom"] == "boule")
    assert r["sol"]["existe_comme_objet"] is True and r["sol"]["objet"] == drap
    assert r["sol"]["methode"] == "objet plat en bas" and r["sol"]["hauteur"] == pytest.approx(0.0, abs=1e-6)
    assert _appui(r, drap)["est_le_sol"] is True
    assert _appui(r, boule)["repose_sur"] == drap and _appui(r, boule)["sur_le_sol"] is True
    assert abs(_appui(r, boule)["ecart"]) < 1e-3
    a = _appui(r, cube)
    assert a["repose_sur"] == drap and a["ecart_relatif"] == pytest.approx(-0.25, abs=1e-5)
    sous = {s["objet"]: s["part_sous_le_sol"] for s in r["interpenetration"]["sol"]}
    assert sous[cube] == pytest.approx(2.0 / 6.0, abs=0.01)          # le fond et un quart des quatre flancs
    assert sous[boule] == 0
    formes = {o["nom"]: o["solidite"]["forme"] for o in r["objets"]}
    assert formes["cube"] == "volume" and formes["boule"] == "volume"


def test_la_forme_d_un_petit_objet_d_une_grande_scene_est_celle_de_l_objet_seul(tmp_path):
    """`solidite` cadre ses rayons sur les sommets qu'il reçoit : un objet de 4 cm dans une scène de 20 m doit être
    mesuré dans son propre cadre, pas dans celui de la scène où il ne couvrirait qu'un ou deux pixels."""
    from juge_3d import solidite

    boite_ouverte = _pave(0.04, 0.04, 0.04, (3.0, 0.02, 2.0), n=2)
    boite_ouverte = (boite_ouverte[0], boite_ouverte[1][np.flatnonzero(
        ~np.all(np.isclose(boite_ouverte[0][boite_ouverte[1]][:, :, 1], 0.04), axis=1))])
    parties = [("drap", *_nappe(20.0, 20.0, 0.0, n=4)), ("grand", *_pave(2.0, 2.0, 2.0, (-5.0, 1.0, -5.0))),
               ("boite", *boite_ouverte), ("bille", *_sphere(0.02, (4.0, 0.02, 2.0)))]
    r = _mesurer(_en_noeuds(tmp_path / "s.glb", parties))
    for nom in ("boite", "bille"):
        fiche = next(o for o in r["objets"] if o["nom"] == nom)["solidite"]
        _, s, f = next(p for p in parties if p[0] == nom)
        seul = solidite.mesurer(_en_noeuds(tmp_path / ("%s.glb" % nom), [(nom, s, f)]))
        assert fiche["forme"] == seul["forme"], nom
        assert fiche["interieur_visible"] == pytest.approx(seul["interieur_visible"]["part"], abs=1e-9), nom


@pytest.mark.parametrize("rangement", ["noeuds", "fusion"])
def test_une_piece_que_rien_ne_porte_et_qui_touche_un_mur_y_est_accrochee(tmp_path, rangement):
    parties = [("mur", *_pave(0.1, 1.0, 1.0, (0.0, 0.5, 0.0))), ("etagere", *_pave(0.3, 0.04, 0.4, (0.2, 0.6, 0.05)))]
    if rangement == "noeuds":
        r = _mesurer(_en_noeuds(tmp_path / "s.glb", parties))
        # Deux nœuds du premier niveau : le fichier les sépare, la mesure dit que l'étagère ne repose sur rien.
        assert r["decoupe"]["objets"] == 2
        etagere = next(o["indice"] for o in r["objets"] if o["nom"] == "etagere")
        assert r["appui"]["sans_appui"] == [etagere]
        assert _paire(r, 0, 1)["relation"] == "contact"
    else:
        r = _mesurer(_fusionne(tmp_path / "s.glb", parties))
        assert r["decoupe"]["objets"] == 1
        assert [m["loi"] for m in r["decoupe"]["regroupements"]] == ["accrochée"]
        assert _appui(r, 0)["repose_sur"] == "sol"


def test_une_surface_sans_volume_qui_touche_un_objet_en_est_un_detail(tmp_path):
    etiquette_dessus = _nappe(0.2, 0.2, 0.4)
    etiquette_dessus = (etiquette_dessus[0] + [0.05, 0.0, 0.0], etiquette_dessus[1])
    flanc = (np.array([[0.2, 0.1, -0.1], [0.2, 0.3, -0.1], [0.2, 0.3, 0.1], [0.2, 0.1, 0.1]]),
             np.array([[0, 1, 2], [0, 2, 3]]))
    parties = [("cube", *_pave(0.4, 0.4, 0.4, (0.0, 0.2, 0.0))), ("dessus", *etiquette_dessus), ("flanc", *flanc)]
    r = _mesurer(_fusionne(tmp_path / "s.glb", parties))
    assert r["decoupe"]["objets"] == 1 and r["objets"][0]["pieces"] == 3
    assert all(m["loi"].startswith("surface sans volume propre") or m["loi"] == "accrochée"
               for m in r["decoupe"]["regroupements"])
    # Rangées dans des nœuds du premier niveau, les mêmes pièces restent trois objets : un nœud n'est pas fusionné.
    r = _mesurer(_en_noeuds(tmp_path / "n.glb", parties))
    assert r["decoupe"]["objets"] == 3


def test_au_dela_du_budget_les_petites_pieces_qui_touchent_sont_rattachees_et_dites(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 2)
    r = _mesurer(_fusionne(tmp_path / "s.glb", _table_et_cube()))
    assert r["decoupe"]["pieces_analysees"] == 2 and r["decoupe"]["rattachees_sans_examen"] == 4
    assert r["decoupe"]["objets"] == 2
    assert any("au-delà des 2 plus grandes" in limite for limite in r["limites"])


def _tabouret(x, z):
    """Assise de 0,4 × 0,04 × 0,4 sur trois pieds de 0,45 qui la touchent par-dessous."""
    parties = [("assise", *_pave(0.4, 0.04, 0.4, (x, 0.47, z)))]
    for a in (0.0, 2.1, 4.2):
        parties.append(("pied", *_pave(0.04, 0.45, 0.04, (x + 0.15 * np.cos(a), 0.225, z + 0.15 * np.sin(a)))))
    return parties


@pytest.mark.parametrize("budget", [64, 4, 1])
def test_le_nombre_d_objets_ne_depend_pas_du_budget_de_pieces_examinees(tmp_path, monkeypatch, budget):
    """Au-delà du budget, une petite pièce passe par les mêmes lois que les grandes : un cube posé sur une table reste
    un objet, les pieds rejoignent la table qu'ils portent ensemble, les pièces d'un tabouret dont aucune n'est examinée
    font un objet, et le sol ne réunit rien de ce qui est posé sur lui."""
    parties = ([("sol", *_pave(20, 0.02, 20, (0.0, -0.01, 0.0)))] + _table_et_cube() + _tabouret(-3.0, -2.0)
               + [("pose", *_pave(0.3, 0.3, 0.3, (4.0, 0.15, 3.0))), ("vole", *_pave(0.3, 0.3, 0.3, (-4.0, 0.45, 3.0)))])
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", budget)
    r = _mesurer(_fusionne(tmp_path / "s.glb", parties))
    d = r["decoupe"]
    # sol, table, cube, tabouret, cube posé sur le sol, cube en l'air
    assert d["objets"] == 6 and d["nombre_d_objets_majore"] is False, d
    sol = next(o for o in r["objets"] if o["est_le_sol"])
    assert sol["pieces"] == 1, [(o["nom"], o["pieces"]) for o in r["objets"]]
    assert all(m["loi"] == "portée ensemble" for m in d["regroupements"]), d["regroupements"]


def test_un_cube_pose_sur_le_sol_que_deux_autres_traversent_n_est_pas_porte_ensemble_par_eux(tmp_path):
    """« Portée ensemble » : en équilibre sur la réunion de ses supports et sur aucun seul. Le sol est un de ses supports :
    un cube qui tient sur le sol reste un objet, même quand deux autres cubes posés sur le sol le traversent par ses
    flancs (ils le « portent » là où son point le plus bas est dans leur matière)."""
    parties = [("sol", *_pave(10, 0.02, 10, (0.0, -0.01, 0.0))), ("a", *_pave(0.4, 0.4, 0.4, (0.0, 0.2, 0.0))),
               ("b", *_pave(0.3, 0.3, 0.3, (0.3, 0.15, 0.0))), ("c", *_pave(0.3, 0.3, 0.3, (-0.3, 0.15, 0.0)))]
    r = _mesurer(_fusionne(tmp_path / "s.glb", parties))
    assert r["decoupe"]["objets"] == 4 and r["decoupe"]["regroupements"] == [], r["decoupe"]


def test_un_budget_de_contacts_atteint_rend_le_nombre_d_objets_majore_et_le_dit(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 1)
    monkeypatch.setattr(scene, "PIECES_AU_CONTACT", 1)
    r = _mesurer(_fusionne(tmp_path / "s.glb", _table_et_cube()))
    d = r["decoupe"]
    assert d["nombre_d_objets_majore"] is True and d["objets"] > 2, d
    assert any("nombre d'objets majoré" in limite for limite in r["limites"]), r["limites"]


def test_une_coque_fermee_tournee_vers_l_interieur_qui_contient_un_objet_est_une_reserve_ecrite(tmp_path):
    """Une pièce d'habitation modelée en creux (surface fermée, faces vers l'intérieur) et une chaise dedans : la mesure
    reste celle d'un plein, et la réserve est écrite ; la même coque aux faces vers l'extérieur n'en porte aucune, ni
    une coque dont l'orientation ne se lit pas (une face retournée)."""
    sommets, faces = _pave(6, 3, 6, (0.0, 1.5, 0.0))
    chaise = _pave(0.5, 0.9, 0.5, (0.0, 0.45, 0.0))
    melangee = faces.copy()
    melangee[0] = melangee[0, ::-1]
    for f, attendu in ((faces[:, ::-1], True), (faces, False), (melangee, False)):
        r = _mesurer(_en_noeuds(tmp_path / "p.glb", [("piece", sommets, f), ("chaise", *chaise)]))
        reserve = [p.get("reserve") for p in r["interpenetration"]["paires"]]
        assert bool(reserve[0]) is attendu, reserve
        assert any("tournées vers l'intérieur" in limite for limite in r["limites"]) is attendu, r["limites"]


def test_un_maillage_deja_lu_se_mesure_comme_un_fichier():
    from juge_3d import maillage as lecture

    sommets, faces = _fusion(_pave(0.3, 0.3, 0.3, (0.0, 0.15, 0.0)), _pave(0.2, 0.2, 0.2, (1.0, 0.5, 0.0)))
    r = scene.mesurer(lecture.Maillage(sommets, faces, np.zeros(len(faces), np.int64)))
    assert r["mesurable"] is True and r["fichier"] is None and r["decoupe"]["objets"] == 2
    flottant = next(o["indice"] for o in r["objets"] if o["hauteur"] == pytest.approx(0.2))
    assert r["appui"]["sans_appui"] == [flottant]
    assert _appui(r, flottant)["ecart_relatif"] == pytest.approx(0.4 / 0.2, abs=1e-5)


# --------------------------------------------------------------------------- invariances

def _signature(r):
    cube, table = _cube_et_table(r)
    a = _appui(r, cube)
    p = _paire(r, cube, table)
    eq = {e["objet"]: e for e in r["equilibre"]}
    return {"objets": r["decoupe"]["objets"], "repose_sur_la_table": a["repose_sur"] == table,
            "ecart_relatif": a["ecart_relatif"], "part_portee": a["part_portee"],
            "cube_dans_table": p["part_de_%d_dans_%d" % (cube, table)],
            "table_dans_cube": p["part_de_%d_dans_%d" % (table, cube)],
            "marge_relative_table": eq[table]["marge_relative"],
            "rapport_de_taille": next(o for o in r["echelles"]["objets"] if o["objet"] == cube)["rapport_taille_a_la_reference"]}


def _compare(s1, s2, relatif=0.05, absolu=0.01):
    assert s1["objets"] == s2["objets"] and s1["repose_sur_la_table"] == s2["repose_sur_la_table"]
    for cle in ("ecart_relatif", "part_portee", "cube_dans_table", "table_dans_cube", "marge_relative_table",
                "rapport_de_taille"):
        assert s2[cle] == pytest.approx(s1[cle], rel=relatif, abs=absolu), cle


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    chemin = _table_en_noeuds(tmp_path_factory.mktemp("ref") / "s.glb", _table_et_cube(levee=-A / 2))
    return _signature(_mesurer(chemin))


def test_la_mesure_ne_depend_pas_du_decoupage(tmp_path, reference):
    _compare(reference, _signature(_mesurer(_table_en_noeuds(tmp_path / "s.glb", _table_et_cube(levee=-A / 2, n=6)))))


def test_la_mesure_ne_depend_pas_de_l_unite(tmp_path, reference):
    r = _mesurer(_table_en_noeuds(tmp_path / "s.glb", _table_et_cube(levee=-A / 2, echelle=100.0)), echelle=100.0)
    _compare(reference, _signature(r))
    cube, _ = _cube_et_table(r)
    assert next(o for o in r["objets"] if o["indice"] == cube)["hauteur"] == pytest.approx(20.0, rel=1e-6)


def test_la_mesure_ne_depend_pas_d_une_rotation_autour_de_la_verticale(tmp_path, reference):
    r = _mesurer(_table_en_noeuds(tmp_path / "s.glb", _table_et_cube(levee=-A / 2, angle=np.radians(31.0))))
    _compare(reference, _signature(r))
    table = _cube_et_table(r)[1]
    emprise = next(o for o in r["objets"] if o["indice"] == table)["emprise"]
    assert emprise == pytest.approx([1.2, 0.8], abs=1e-3)


def test_les_memes_objets_en_noeuds_ou_fusionnes_se_mesurent_pareil(tmp_path, reference):
    _compare(reference, _signature(_mesurer(_fusionne(tmp_path / "s.glb", _table_et_cube(levee=-A / 2)))))


def test_une_table_en_pieces_sans_parent_reste_une_table(tmp_path):
    """Les pièces au premier niveau du fichier ne sont pas regroupées : chaque nœud est un objet."""
    r = _mesurer(_en_noeuds(tmp_path / "s.glb", _table_et_cube()))
    assert r["decoupe"]["objets"] == 6
    plateau = next(o["indice"] for o in r["objets"] if o["nom"] == "plateau")
    assert _appui(r, plateau)["part_portee"] < 0.1
    assert {s["par"] for s in _appui(r, plateau)["supports"]} == {
        o["indice"] for o in r["objets"] if o["nom"].startswith("pied")}


# --------------------------------------------------------------------------- fichiers qui ne se mesurent pas

def test_un_fichier_absent_vide_ou_corrompu_n_est_jamais_un_succes(tmp_path):
    absent = scene.mesurer(tmp_path / "absent.glb")
    assert absent["mesurable"] is False and "introuvable" in absent["motif"]
    (tmp_path / "vide.glb").write_bytes(b"")
    assert scene.mesurer(tmp_path / "vide.glb")["mesurable"] is False
    (tmp_path / "bruit.glb").write_bytes(b"glTF" + bytes(range(200)))
    assert scene.mesurer(tmp_path / "bruit.glb")["mesurable"] is False
    bon = _en_noeuds(tmp_path / "bon.glb", [("cube", *_pave(1, 1, 1))]).read_bytes()
    (tmp_path / "tronque.glb").write_bytes(bon[: len(bon) // 2])
    assert scene.mesurer(tmp_path / "tronque.glb")["mesurable"] is False
    (tmp_path / "x.txt").write_text("rien")
    assert scene.mesurer(tmp_path / "x.txt")["mesurable"] is False


def test_des_positions_non_finies_ne_se_mesurent_pas(tmp_path):
    sommets, faces = _pave(1, 1, 1)
    sommets[3, 1] = np.nan
    r = scene.mesurer(_en_noeuds(tmp_path / "nan.glb", [("cube", sommets, faces)]))
    assert r["mesurable"] is False and "non finies" in r["motif"]


def test_un_cycle_de_noeuds_ne_fait_pas_boucler(tmp_path):
    cube = _pave(1, 1, 1)
    noeuds = [{"name": "a", "mesh": 0, "children": [1]}, {"name": "b", "children": [0]}]
    r = scene.mesurer(_glb(tmp_path / "cycle.glb", [cube], noeuds, [0]))
    assert r["mesurable"] is False and "deux fois" in r["motif"]
