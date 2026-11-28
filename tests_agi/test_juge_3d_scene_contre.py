"""Contradicteur de juge_3d/scene.py : valeurs exactes calculables à la main, invariances, entrées dégénérées.

Chaque test affirme le comportement CORRECT. Un test rouge est un défaut reproductible de `scene.py` (ou, pour les
tests marqués « fichier réel », de sa mesure sur un fichier du dépôt). Aucun module n'est modifié.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import scene  # noqa: E402
from monde import animation_gltf  # noqa: E402


# --------------------------------------------------------------------------- constructions (indépendantes du test de l'auteur)

def pave(dx, dy, dz, centre=(0.0, 0.0, 0.0), n=1):
    """Pavé fermé, normales vers l'extérieur ; chaque face est une grille n × n de carrés (2 triangles chacun)."""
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
    return np.concatenate(sommets) * demi + np.asarray(centre, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def fusion(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def soupe(sommets, faces):
    """Soupe de triangles : aucun sommet partagé, chaque triangle porte ses trois sommets."""
    return sommets[faces].reshape(-1, 3), np.arange(3 * len(faces)).reshape(-1, 3)


def glb(chemin, maillages, noeuds, racines, patch=None):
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
    if patch:
        patch(gltf, binaire)
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def noeuds(chemin, parties, groupes=None, **extra):
    """Une partie (nom, sommets, faces) par nœud ; `groupes` : {parent sans maillage: [noms]}."""
    groupes = groupes or {}
    liste = [{"name": nom, "mesh": i} for i, (nom, _, _) in enumerate(parties)]
    indice = {nom: i for i, (nom, _, _) in enumerate(parties)}
    groupees = {n for membres in groupes.values() for n in membres}
    racines = [indice[nom] for nom, _, _ in parties if nom not in groupees]
    for nom, membres in groupes.items():
        liste.append({"name": nom, "children": [indice[m] for m in membres]})
        racines.append(len(liste) - 1)
    return glb(chemin, [(s, f) for _, s, f in parties], liste, racines, **extra)


def fusionne(chemin, parties):
    return glb(chemin, [fusion(*[(s, f) for _, s, f in parties])], [{"name": "tout", "mesh": 0}], [0])


def tourne_y(sommets, angle):
    c, s = np.cos(angle), np.sin(angle)
    return sommets @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]).T


def appui(r, i):
    return next(a for a in r["appui"]["objets"] if a["objet"] == i)


def objet_nomme(r, nom):
    return next(o for o in r["objets"] if o["nom"] == nom)


def table_et_cube(levee=0.0, n=1):
    parties = [("plateau", *pave(1.2, 0.15, 0.8, (0.0, 0.675, 0.0), n))]
    for k, (x, z) in enumerate([(-0.5, -0.3), (0.5, -0.3), (-0.5, 0.3), (0.5, 0.3)]):
        parties.append(("pied%d" % k, *pave(0.08, 0.6, 0.08, (x, 0.3, z), n)))
    parties.append(("cube", *pave(0.2, 0.2, 0.2, (0.1, 0.85 + levee, -0.05), n)))
    return parties


# --------------------------------------------------------------------------- valeurs exactes, à la main

def test_un_cube_seul_valeurs_exactes(tmp_path):
    r = scene.mesurer(noeuds(tmp_path / "c.glb", [("cube", *pave(0.4, 0.4, 0.4, (1.0, 2.0, 3.0)))]))
    o = r["objets"][0]
    assert o["volume"] == pytest.approx(0.064, rel=1e-6)
    assert o["centre_de_masse"] == pytest.approx([1.0, 2.0, 3.0], abs=1e-6)
    assert o["dimensions"] == pytest.approx([0.4, 0.4, 0.4], abs=1e-6)
    assert o["part_aire"] == pytest.approx(1.0)
    assert r["sol"]["hauteur"] == pytest.approx(1.8, abs=1e-6)
    assert r["occupation"]["part_occupee"] == pytest.approx(1.0, rel=0.02)


def test_deux_cubes_qui_se_chevauchent_part_interpenetree_exacte(tmp_path):
    """A = [0,2]^3, B = [1,3] x [0.5,2.5] x [0.5,2.5] : 5,25 de surface de chacun dans l'autre, sur 24."""
    parties = [("a", *pave(2, 2, 2, (1, 1, 1))), ("b", *pave(2, 2, 2, (2, 1.5, 1.5)))]
    r = scene.mesurer(noeuds(tmp_path / "s.glb", parties))
    p = r["interpenetration"]["paires"][0]
    assert p["relation"] == "interpénétration"
    assert p["part_de_0_dans_1"] == pytest.approx(5.25 / 24, rel=0.05)
    assert p["part_de_1_dans_0"] == pytest.approx(5.25 / 24, rel=0.05)


def test_les_parts_d_aire_des_objets_somment_a_un(tmp_path):
    r = scene.mesurer(noeuds(tmp_path / "s.glb", table_et_cube(), {"table": ["plateau", "pied0", "pied1", "pied2", "pied3"]}))
    total = sum(o["part_aire"] for o in r["objets"]) + r["objets_mineurs"]["part_aire"]
    assert total == pytest.approx(1.0, abs=1e-4)


# --------------------------------------------------------------------------- invariances

def signature(r):
    cube = next(o for o in r["objets"] if abs(o["hauteur"] - r["_ech"] * 0.2) < 1e-3 * r["_ech"])
    a = appui(r, cube["indice"])
    return {"objets": r["decoupe"]["objets"], "ecart_relatif": a["ecart_relatif"], "part_portee": a["part_portee"]}


def mesurer_table(chemin, parties, ech=1.0, groupes=True):
    g = {"table": ["plateau", "pied0", "pied1", "pied2", "pied3"]} if groupes else None
    r = scene.mesurer(noeuds(chemin, [(n, s * ech, f) for n, s, f in parties], g))
    r["_ech"] = ech
    return r


@pytest.mark.parametrize("echelle", [1000.0, 1e-3])
def test_unite_multipliee_ou_divisee_par_mille(tmp_path, echelle):
    """Toute grandeur dimensionnée suit l'unité : le volume d'un cube de 0,2 m, rendu en mètres cubes, ne devient
    pas 0 parce que le fichier est exprimé en millimètres."""
    ref = mesurer_table(tmp_path / "ref.glb", table_et_cube(levee=0.05))
    r = mesurer_table(tmp_path / "u.glb", table_et_cube(levee=0.05), ech=echelle)
    assert signature(r) == pytest.approx(signature(ref), rel=0.05) or signature(r)["objets"] == 2
    cube_ref = objet_nomme(ref, "cube")
    cube = objet_nomme(r, "cube")
    assert cube["volume"] == pytest.approx(cube_ref["volume"] * echelle ** 3, rel=0.02), cube["volume"]
    assert cube["dimensions"] == pytest.approx([0.2 * echelle] * 3, rel=0.02)
    a, a0 = appui(r, cube["indice"]), appui(ref, cube_ref["indice"])
    assert a["ecart"] == pytest.approx(a0["ecart"] * echelle, rel=0.05)
    assert r["occupation"]["volume_boite_scene"] == pytest.approx(ref["occupation"]["volume_boite_scene"] * echelle ** 3,
                                                                   rel=0.02)


def test_translation_et_rotation_verticale_rigides(tmp_path):
    ref = mesurer_table(tmp_path / "ref.glb", table_et_cube(levee=0.05))
    deplacees = [(n, tourne_y(s, np.radians(57.0)) + np.array([40.0, 3.0, -25.0]), f) for n, s, f in table_et_cube(levee=0.05)]
    r = mesurer_table(tmp_path / "t.glb", deplacees)
    assert signature(r) == pytest.approx(signature(ref), rel=0.05, abs=0.01)
    assert r["sol"]["hauteur"] == pytest.approx(3.0, abs=1e-5)


def test_une_soupe_de_triangles_se_mesure_comme_le_maillage_indexe(tmp_path):
    ref = scene.mesurer(fusionne(tmp_path / "i.glb", table_et_cube(levee=0.05)))
    s = scene.mesurer(fusionne(tmp_path / "s.glb", [(n, *soupe(*sf)) for n, *sf in table_et_cube(levee=0.05)]))
    assert s["decoupe"]["objets"] == ref["decoupe"]["objets"] == 2
    c0, c1 = objet_nomme(ref, None) if False else None, None
    h0 = sorted(o["hauteur"] for o in ref["objets"])
    h1 = sorted(o["hauteur"] for o in s["objets"])
    assert h1 == pytest.approx(h0, abs=1e-5)


def test_noeud_en_miroir_et_mis_a_l_echelle_comme_les_sommets(tmp_path):
    cube = pave(0.3, 0.3, 0.3, (0.0, 0.15, 0.0))
    cas = {"miroir": [{"name": "a", "mesh": 0, "scale": [-1, 1, 1]}, {"name": "b", "mesh": 0, "translation": [1, 0, 0]}],
           "x2": [{"name": "a", "mesh": 0, "scale": [2, 2, 2]}, {"name": "b", "mesh": 0, "scale": [2, 2, 2], "translation": [2, 0, 0]}],
           "parent_miroir": [{"name": "p", "children": [1, 2], "scale": [1, -1, 1], "translation": [0, 0.3, 0]},
                             {"name": "a", "mesh": 0}, {"name": "b", "mesh": 0, "translation": [1, 0, 0]}]}
    for nom, liste in cas.items():
        racines = [0, 1] if nom != "parent_miroir" else [0]
        r = scene.mesurer(glb(tmp_path / (nom + ".glb"), [cube], liste, racines))
        assert r["decoupe"]["objets"] == 2, nom
        for o in r["objets"]:
            assert o["volume"] == pytest.approx((0.3 * (2 if nom == "x2" else 1)) ** 3, rel=1e-3), (nom, o["volume"])
            assert o["ferme"] is True, nom
        for i in (0, 1):
            assert appui(r, i)["repose_sur"] == "sol" and abs(appui(r, i)["ecart_relatif"]) < 1e-3, nom


# --------------------------------------------------------------------------- relations qui doivent se voir

def test_deux_exemplaires_confondus_se_traversent_entierement(tmp_path):
    """Deux nœuds qui dessinent le même cube au même endroit : l'un est entièrement dans l'autre."""
    cube = pave(0.4, 0.4, 0.4, (0, 0.2, 0))
    r = scene.mesurer(glb(tmp_path / "d.glb", [cube], [{"name": "a", "mesh": 0}, {"name": "b", "mesh": 0}], [0, 1]))
    p = r["interpenetration"]["paires"][0]
    assert p["relation"] != "contact", p
    assert p["relation"] == "interpénétration" or "inclus" in p["relation"], p


def test_un_trou_de_quelques_triangles_ne_change_pas_le_nombre_d_objets(tmp_path):
    """Un cube posé sur une table : fermé, ou percé de 2 puis 3 carrés de sa grille 6 × 6 (1,4 % de sa surface
    manque : un maillage généré en perd couramment autant). L'objet reste un objet ; le compte ne bascule pas à un
    seuil de 1 % d'intérieur visible."""
    comptes = {}
    for k in (0, 2, 3, 4):
        s, f = pave(0.2, 0.2, 0.2, (0.1, 0.85, -0.05), 6)
        if k:
            debut = 3 * 72 + 2 * (2 * 6 + 1)            # face +y (axe 1, signe +), cellule (2, 1) puis ses voisines
            garde = np.ones(len(f), dtype=bool)
            garde[debut:debut + 2 * k] = False
            f = f[garde]
        parties = [p if p[0] != "cube" else ("cube", s, f) for p in table_et_cube()]
        comptes[k] = scene.mesurer(fusionne(tmp_path / ("t%d.glb" % k), parties))["decoupe"]["objets"]
    assert set(comptes.values()) == {2}, comptes


def test_des_maillages_retournes_ne_font_pas_inclure_un_objet_enfonce_a_moitie(tmp_path):
    """Normales inversées (défaut courant d'un maillage généré) : l'intérieur visible approche 100 % et l'erreur de
    parité qu'il borne devient 1 : tout objet est alors « inclus ». Un cube enfoncé à moitié est interpénétré."""
    parties = [(n, s, f[:, ::-1]) for n, s, f in table_et_cube(levee=-0.1)]
    r = scene.mesurer(noeuds(tmp_path / "r.glb", parties, {"table": ["plateau", "pied0", "pied1", "pied2", "pied3"]}))
    relations = [p["relation"] for p in r["interpenetration"]["paires"]]
    assert relations == ["interpénétration"], relations


def test_une_nappe_et_une_chaise_sous_un_meme_parent_restent_trois_objets(tmp_path):
    parties = [("sol", *pave(10, 0.02, 10, (0, -0.01, 0))), ("tapis", *pave(2, 0.01, 2, (0, 0.005, 0))),
               ("chaise", *pave(0.5, 0.9, 0.5, (0, 0.46, 0)))]
    r = scene.mesurer(noeuds(tmp_path / "s.glb", parties, {"piece": ["sol", "tapis", "chaise"]}))
    assert r["decoupe"]["objets"] == 3, (r["decoupe"]["regroupements"], [(o["nom"], o["solidite"]["forme"]) for o in r["objets"]])


def test_un_objet_pose_sur_une_etagere_est_porte_meme_si_une_partie_pend_plus_bas(tmp_path):
    """Un pot posé sur une étagère murale, avec une tige qui pend hors de l'étagère jusqu'à 0,6 : l'étagère (bas à
    1,0) est écartée de la recherche d'appui parce qu'elle est « tout entière au-dessus du point le plus bas » de la
    plante. Le pot est pourtant posé dessus."""
    mur = ("mur", *pave(0.1, 2.0, 3.0, (-0.05, 1.0, 0)))
    etagere = ("etagere", *pave(0.5, 0.05, 1.0, (0.25, 1.025, 0)))
    plante = ("plante", *fusion(pave(0.2, 0.2, 0.2, (0.3, 1.15, 0.0)), pave(0.02, 0.5, 0.02, (0.6, 0.85, 0.0))))
    r = scene.mesurer(noeuds(tmp_path / "e.glb", [mur, etagere, plante]))
    p = objet_nomme(r, "plante")["indice"]
    e = objet_nomme(r, "etagere")["indice"]
    assert appui(r, p)["repose_sur"] == e, appui(r, p)


def test_les_exemplaires_d_une_extension_d_instanciation_sont_comptes(tmp_path):
    cube = pave(0.3, 0.3, 0.3, (0, 0.15, 0))

    def instancier(gltf, binaire):
        t = np.array([[0, 0, 0], [2, 0, 0], [4, 0, 0]], dtype=np.float32)
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": t.nbytes})
        binaire.extend(t.tobytes())
        gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5126, "count": 3,
                                  "type": "VEC3"})
        gltf["nodes"][0]["extensions"] = {"EXT_mesh_gpu_instancing": {"attributes": {"TRANSLATION": len(gltf["accessors"]) - 1}}}
        gltf["extensionsUsed"] = ["EXT_mesh_gpu_instancing"]

    r = scene.mesurer(glb(tmp_path / "i.glb", [cube], [{"name": "arbres", "mesh": 0}], [0], patch=instancier))
    dit = " ".join(r["limites"]).lower()
    assert r["decoupe"]["objets"] == 3 or r["mesurable"] is False or "instanc" in dit, (r["decoupe"]["objets"], r["limites"])


def test_un_noeud_a_peau_est_place_par_ses_articulations_pas_par_son_propre_repere(tmp_path):
    """glTF 2.0 : la transformation d'un nœud qui porte un maillage à peau est ignorée."""
    cube = pave(0.3, 0.3, 0.3, (0, 0.15, 0))

    def peau(gltf, binaire):
        gltf["skins"] = [{"joints": [1]}]

    r = scene.mesurer(glb(tmp_path / "p.glb", [cube], [{"name": "m", "mesh": 0, "skin": 0, "translation": [10, 0, 0]},
                                                       {"name": "os"}], [0, 1], patch=peau))
    assert r["objets"][0]["boite"]["min"][0] == pytest.approx(-0.15, abs=1e-3), r["objets"][0]["boite"]


def test_une_instance_ecrasee_a_zero_est_dite(tmp_path):
    cube = pave(0.3, 0.3, 0.3, (0, 0.15, 0))
    noeuds_ = [{"name": "a", "mesh": 0}, {"name": "b", "mesh": 0, "scale": [0, 0, 0], "translation": [2, 0, 0]}]
    r = scene.mesurer(glb(tmp_path / "z.glb", [cube], noeuds_, [0, 1]))
    assert r["decoupe"]["objets"] == 2 or any("dégénér" in l or "écras" in l or "nulle" in l for l in r["limites"]), r["limites"]


def test_un_fichier_a_une_seule_face_n_est_pas_une_scene_mesuree(tmp_path):
    tri = (np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1.0]]), np.array([[0, 1, 2]]))
    r = scene.mesurer(noeuds(tmp_path / "t.glb", [("tri", *tri)]))
    assert r["mesurable"] is False and r.get("motif"), r.get("appui")


def test_beaucoup_de_pieces_la_scene_ne_dit_pas_sans_appui_vide_quand_des_objets_ne_sont_pas_examines(tmp_path):
    """150 objets, dont un en l'air : `sans_appui` vide ressemble à un succès alors que 89 objets ne sont pas lus."""
    rng = np.random.default_rng(1)
    parties = [("sol", *pave(12, 0.02, 12, (0, -0.01, 0)))]
    for k in range(150):
        x, z = rng.uniform(-5, 5, 2)
        h = rng.uniform(0.1, 1.0)
        w = rng.uniform(0.1, 0.6)
        parties.append(("obj%03d" % k, *pave(w, h, w, (x, h / 2, z))))
    parties.append(("vole", *pave(0.3, 0.3, 0.3, (5.5, 1.0, 5.5))))
    r = scene.mesurer(noeuds(tmp_path / "s.glb", parties))
    examines = {o["nom"] for o in r["objets"]}
    assert "vole" in examines or "vole" in " ".join(map(str, r["appui"]["sans_appui"])) or r["appui"].get("non_examines"), \
        "l'objet en l'air n'est ni examiné ni listé : sans_appui=%s" % r["appui"]["sans_appui"]


# --------------------------------------------------------------------------- vérification de la réparation (28/11/2026)
# Contre-exemples construits après la réparation : le budget de pièces examinées (64) ne doit pas changer ce que la
# scène dit des objets qu'il n'examine pas. Budget abaissé à 2 pour garder le test court : la loi est la même.

def _sol_un_grand_et_un_petit(petit):
    return [("sol", *pave(20, 0.02, 20, (0, -0.01, 0))), ("grand", *pave(2, 2, 2, (6, 1, 6))), ("petit", *petit)]


def test_au_dela_du_budget_une_piece_posee_sur_le_sol_n_est_pas_absorbee_par_le_sol(tmp_path, monkeypatch):
    """100 cubes posés sur un sol, dans un seul maillage : le décompte tombe à 64 objets et le sol en absorbe 36 (mesure :
    scene_preuves/verif_budget_20261128.txt ; ici un seul cube : cube
    sur le sol, au-delà du budget, rattaché « sans examen » à la plus proche des grandes pièces, le sol compris). Un sol
    est la pièce sous les autres : il ne les contient pas."""
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 2)
    r = scene.mesurer(fusionne(tmp_path / "s.glb", _sol_un_grand_et_un_petit(pave(0.3, 0.3, 0.3, (-3, 0.15, -2)))))
    sol = next(o for o in r["objets"] if o["est_le_sol"])
    assert sol["pieces"] == 1, [(o["nom"], o["pieces"]) for o in r["objets"]]
    assert r["decoupe"]["objets"] == 3, r["decoupe"]


def test_au_dela_du_budget_une_piece_en_l_air_n_est_pas_rattachee_a_ce_qu_elle_ne_touche_pas(tmp_path, monkeypatch):
    """La distance de rattachement est un multiple du pas d'échantillonnage de la grande pièce : sous un sol de 20 m
    (pas de 22 cm), un cube à 30 cm au-dessus est « rattaché » alors qu'il ne touche rien. Avec le budget par défaut
    ce même cube est examiné et dit en l'air (écart relatif 1)."""
    en_l_air = pave(0.3, 0.3, 0.3, (-3, 0.45, -2))
    chemin = fusionne(tmp_path / "s.glb", _sol_un_grand_et_un_petit(en_l_air))
    examine = scene.mesurer(chemin)
    assert examine["appui"]["sans_appui"], "le cube en l'air doit être vu en l'air quand il est examiné"
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 2)
    r = scene.mesurer(chemin)
    assert r["decoupe"]["rattachees_sans_examen"] == 0, r["decoupe"]
    assert r["decoupe"]["objets"] == examine["decoupe"]["objets"] == 3, r["decoupe"]


def test_un_objet_dans_une_coque_fermee_modelee_en_creux_n_est_pas_dit_enfonce_sans_reserve(tmp_path):
    """Une pièce de 6 × 3 × 6 faite d'une seule surface fermée aux normales rentrantes, une chaise sur son plancher :
    la mesure ne lit pas l'orientation (voulu : un maillage généré est souvent retourné), donc la chaise sort enfoncée de
    3,3 hauteurs, à 99,9 % dans un volume de 108 m³, sans qu'aucune limite ne le dise. Le cas que la géométrie ne
    tranche pas doit être écrit dans « limites » (contrat du module) ou ne pas être rendu comme une interpénétration."""
    s, f = pave(6, 3, 6, (0, 1.5, 0))
    r = scene.mesurer(noeuds(tmp_path / "p.glb", [("piece", s, f[:, ::-1]), ("chaise", *pave(0.5, 0.9, 0.5, (0, 0.45, 0)))]))
    relations = [p["relation"] for p in r["interpenetration"]["paires"]]
    dit = " ".join(r["limites"]).lower()
    assert relations != ["interpénétration"] or any(mot in dit for mot in ("creux", "cavité", "rentrant", "orientation")), \
        (relations, r["limites"])


# --------------------------------------------------------------------------- seconde vérification (28/11/2026)
# Contre-exemples de la réparation du budget : aux bornes du budget, par arête et par coin, en l'air à des écarts variés
# de supports de tailles variées, coque creuse avec plusieurs objets dedans et un dehors. Preuves de la même séance :
# scene_preuves/verif2_*_20261128.txt (budget réel de 64 pièces, 500 pièces, lanterne).

def _sol_et_cubes_espaces(n, pas=1.0, taille=0.3):
    parties = [("sol", *pave(60, 0.02, 60, (0, -0.01, 0)))]
    cote = int(np.ceil(np.sqrt(max(n, 1))))
    for k in range(n):
        i, j = divmod(k, cote)
        parties.append(("c%d" % k, *pave(taille, taille, taille, (i * pas - 5, taille / 2, j * pas - 5))))
    return parties


@pytest.mark.parametrize("total", [3, 4, 5, 6, 12])
def test_aux_bornes_du_budget_le_nombre_d_objets_est_le_nombre_de_pieces(tmp_path, monkeypatch, total):
    """Juste sous, sur et au-dessus du budget (4 ici, la loi est la même qu'à 64) : des cubes espacés sur un sol restent
    autant d'objets, le sol compris, et le cube posé sur un autre (en contact, un seul support) aussi."""
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 4)
    r = scene.mesurer(fusionne(tmp_path / "s.glb", _sol_et_cubes_espaces(total - 1)))
    assert r["decoupe"]["objets"] == total and r["decoupe"]["nombre_d_objets_majore"] is False, r["decoupe"]
    empile = _sol_et_cubes_espaces(total - 2) + [("dessus", *pave(0.2, 0.2, 0.2, (-5, 0.4, -5)))]
    r = scene.mesurer(fusionne(tmp_path / "e.glb", empile))
    assert r["decoupe"]["objets"] == total and r["decoupe"]["nombre_d_objets_majore"] is False, r["decoupe"]


@pytest.mark.parametrize("contact", ["arete", "face"])
def test_des_cubes_poses_sur_le_sol_qui_se_touchent_restent_des_objets_au_dela_du_budget(tmp_path, monkeypatch, contact):
    """Chacun repose seul sur le sol : le contact par une arête verticale ou une face (à 0,2 mm, sous la tolérance, sans
    sommets confondus) ne les réunit pas, au budget par défaut comme au-delà du budget."""
    pas = 0.3002
    decalages = {"arete": [(k, k) for k in range(5)], "face": [(k, 0) for k in range(5)]}[contact]
    parties = [("sol", *pave(20, 0.02, 20, (0, -0.01, 0)))] + [
        ("c%d" % k, *pave(0.3, 0.3, 0.3, (i * pas, 0.15, j * pas))) for k, (i, j) in enumerate(decalages)]
    chemin = fusionne(tmp_path / "s.glb", parties)
    complet = scene.mesurer(chemin)["decoupe"]["objets"]
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 2)
    r = scene.mesurer(chemin)
    assert complet == r["decoupe"]["objets"] == 6, (complet, r["decoupe"])
    assert r["decoupe"]["nombre_d_objets_majore"] is False, r["decoupe"]


@pytest.mark.parametrize("support", [1.0, 20.0, 200.0])
@pytest.mark.parametrize("facteur", [0.0, 0.4, 3.0, 20.0])
def test_un_cube_pres_d_un_support_de_toute_taille_donne_le_meme_decompte_au_dela_du_budget(tmp_path, monkeypatch,
                                                                                          support, facteur):
    """Un cube de 0,3 à des écarts variés (0 à 20 tolérances) au-dessus d'un support de 1 à 200 : le décompte au budget
    abaissé est celui du budget par défaut, et le cube n'est jamais réuni à un support qu'il ne touche pas."""
    tolerance = scene.CONTACT_RELATIF * float(np.linalg.norm([0.3, 0.3, 0.3]))
    haut = 0.1 * support
    parties = [("sol", *pave(2 * support, 0.02, 2 * support, (0, -0.01, 0))),
               ("socle", *pave(support, haut, support, (0, haut / 2, 0))),
               ("autre", *pave(support, haut, support, (1.6 * support, haut / 2, 0))),
               ("cube", *pave(0.3, 0.3, 0.3, (0.0, haut + 0.15 + facteur * tolerance, 0.0)))]
    chemin = fusionne(tmp_path / "s.glb", parties)
    complet = scene.mesurer(chemin)["decoupe"]
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 3)
    r = scene.mesurer(chemin)["decoupe"]
    assert complet["objets"] == r["objets"] == 4, (complet, r)
    assert r["rattachees_sans_examen"] == 0, r


def test_une_coque_creuse_a_plusieurs_objets_dedans_et_un_dehors_ne_porte_la_reserve_que_pour_ceux_du_dedans(tmp_path):
    s, f = pave(6, 3, 6, (0.0, 1.5, 0.0))
    dedans = [("lit", *pave(1.0, 0.5, 2.0, (-1.5, 0.25, 0.0))), ("table", *pave(1.0, 0.7, 1.0, (1.5, 0.35, 1.5))),
              ("chaise", *pave(0.5, 0.9, 0.5, (1.0, 0.45, -1.5)))]
    dehors = ("arbre", *pave(0.5, 3.0, 0.5, (8.0, 1.5, 0.0)))
    cheval = ("seuil", *pave(1.0, 0.5, 1.0, (3.0, 0.25, 0.0)))
    r = scene.mesurer(noeuds(tmp_path / "p.glb", [("piece", s, f[:, ::-1])] + dedans + [dehors, cheval]))
    noms = [o["nom"] for o in r["objets"]]
    avec_reserve = {noms[p["objets"][0]] if noms[p["objets"][0]] != "piece" else noms[p["objets"][1]]
                    for p in r["interpenetration"]["paires"] if p.get("reserve")}
    assert avec_reserve == {"lit", "table", "chaise", "seuil"}, avec_reserve
    assert sum("tournées vers l'intérieur" in limite for limite in r["limites"]) == 1, r["limites"]


@pytest.mark.xfail(strict=True, reason="défaut prouvé (verif2_sonde_sol_hors_budget_20261128.txt) : le sol est cherché parmi "
                   "les pièces examinées ; hors budget il n'est pas reconnu et une pièce examinée qu'il touche l'absorbe "
                   "(loi « surface sans volume propre »). Le budget par défaut ne l'atteint qu'avec 64 pièces d'aire "
                   "supérieure à celle du sol ; abaissé à 2, deux murs plus grands que le sol suffisent")
def test_un_sol_hors_du_budget_n_est_pas_absorbe_par_une_piece_qu_il_touche(tmp_path, monkeypatch):
    parties = [("sol", *pave(4, 0.02, 4, (0, -0.01, 0))), ("m1", *pave(6, 4, 0.4, (0, 2, 1.4))),
               ("m2", *pave(6, 4, 0.4, (0, 2, -1.4))), ("cube", *pave(0.3, 0.3, 0.3, (0, 0.15, 0)))]
    chemin = fusionne(tmp_path / "s.glb", parties)
    assert scene.mesurer(chemin)["decoupe"]["objets"] == 4
    monkeypatch.setattr(scene, "PIECES_ANALYSEES", 2)
    r = scene.mesurer(chemin)
    assert r["decoupe"]["objets"] == 4 and any(o["est_le_sol"] for o in r["objets"]), r["decoupe"]


# --------------------------------------------------------------------------- entrées dégénérées

def _un_rapport_non_mesurable(r):
    assert isinstance(r, dict) and r["mesurable"] is False and r.get("motif"), r
    json.dumps(r)


def test_formats_non_glb_corrompus_rendent_un_motif(tmp_path):
    cas = {
        "vide.stl": b"", "court.stl": b"solid x\nendsolid", "bruit.stl": bytes(range(256)) * 3,
        "tronque.stl": b"\0" * 80 + struct.pack("<I", 1000) + b"\0" * 50,
        "vide.obj": b"", "sans_faces.obj": b"v 0 0 0\nv 1 0 0\nv 0 0 1\n", "faces_hors_bornes.obj": b"v 0 0 0\nf 1 2 3\n",
        "texte.obj": b"pas un obj\n", "vide.ply": b"", "entete.ply": b"ply\nformat ascii 1.0\nend_header\n",
        "tronque.ply": b"ply\nformat binary_little_endian 1.0\nelement vertex 100\nproperty float x\nproperty float y\n"
                       b"property float z\nend_header\n" + b"\0" * 40,
        "nan.obj": b"v nan 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n",
    }
    for nom, octets in cas.items():
        chemin = tmp_path / nom
        chemin.write_bytes(octets)
        r = scene.mesurer(chemin)
        _un_rapport_non_mesurable(r) if not r.get("mesurable") else pytest.fail("%s : rapport mesurable %s" % (nom, r["decoupe"]))


def test_glb_aux_donnees_attendues_absentes(tmp_path):
    cube = pave(1, 1, 1)

    def sans_position(gltf, binaire):
        gltf["meshes"][0]["primitives"][0]["attributes"] = {"NORMAL": 0}

    def sans_scene(gltf, binaire):
        del gltf["scenes"]

    def maillage_inexistant(gltf, binaire):
        gltf["nodes"][0]["mesh"] = 5

    def indices_hors_bornes(gltf, binaire):
        gltf["accessors"][1]["count"] = 3
        gltf["bufferViews"][1]["byteLength"] = 12
        i = np.array([0, 1, 10 ** 6], dtype=np.uint32).tobytes()
        binaire[gltf["bufferViews"][1]["byteOffset"]:gltf["bufferViews"][1]["byteOffset"] + 12] = i

    def tampon_vide(gltf, binaire):
        del binaire[:]

    def accesseur_enorme(gltf, binaire):
        gltf["accessors"][0]["count"] = 10 ** 9

    def scene_vers_rien(gltf, binaire):
        gltf["scene"] = 3

    def positions_infinies(gltf, binaire):
        o = gltf["bufferViews"][0]["byteOffset"]
        binaire[o + 4:o + 8] = struct.pack("<f", float("inf"))

    for nom, patch in {"sans_position": sans_position, "sans_scene": sans_scene, "maillage_inexistant": maillage_inexistant,
                       "indices_hors_bornes": indices_hors_bornes, "tampon_vide": tampon_vide,
                       "accesseur_enorme": accesseur_enorme, "scene_vers_rien": scene_vers_rien,
                       "positions_infinies": positions_infinies}.items():
        r = scene.mesurer(glb(tmp_path / (nom + ".glb"), [cube], [{"name": "c", "mesh": 0}], [0], patch=patch))
        assert r["mesurable"] is False and r.get("motif"), (nom, r.get("motif"))


def test_des_triangles_d_aire_nulle_seulement_ne_font_pas_une_scene(tmp_path):
    s = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0.0]])
    r = scene.mesurer(noeuds(tmp_path / "z.glb", [("fil", s, np.array([[0, 1, 2]]))]))
    assert r["mesurable"] is False and r["motif"]


def test_des_coordonnees_gigantesques_ne_levent_pas(tmp_path):
    s, f = pave(1, 1, 1, (1e30, 1e30, 1e30))
    r = scene.mesurer(noeuds(tmp_path / "g.glb", [("c", s, f), ("d", *pave(1, 1, 1))]))
    assert isinstance(r, dict) and "mesurable" in r
    json.dumps(r)


def test_sortie_toujours_serialisable_en_json(tmp_path):
    r = scene.mesurer(noeuds(tmp_path / "s.glb", table_et_cube(levee=-0.1), {"table": ["plateau", "pied0", "pied1", "pied2", "pied3"]}))
    json.dumps(r, allow_nan=False)


# --------------------------------------------------------------------------- fichiers réels du dépôt

BOOMBOX = RACINE / "Inputs" / "banc_3d" / "references_ouvertes" / "BoomBox" / "BoomBox.glb"
MOSQUITO = RACINE / "Inputs" / "banc_3d" / "references_ouvertes" / "MosquitoInAmber" / "MosquitoInAmber.glb"
TOYCAR = RACINE / "Inputs" / "banc_3d" / "references_ouvertes" / "ToyCar" / "ToyCar.glb"


@pytest.mark.skipif(not BOOMBOX.exists(), reason="fichier réel absent")
def test_fichier_reel_un_objet_seul_est_un_objet():
    """BoomBox.glb : un nœud, un maillage, un objet. Le travail en rend deux, dont un « ne tient pas » (marge -52)."""
    r = scene.mesurer(BOOMBOX)
    assert r["decoupe"]["objets"] == 1, [(o["nom"], o["pieces"], o["boite"]) for o in r["objets"]]


@pytest.mark.skipif(not MOSQUITO.exists(), reason="fichier réel absent")
def test_fichier_reel_trois_noeuds_porteurs_de_maillage_sont_trois_objets():
    """MosquitoInAmber.glb : « 5_amber_lr », « 6_eclats », « 2_mosquito_lr ». Les éclats et le moustique sont réunis."""
    r = scene.mesurer(MOSQUITO)
    assert r["decoupe"]["objets"] == 3, [(o["nom"], o["pieces"], o["noeuds"]) for o in r["objets"]]


@pytest.mark.skipif(not TOYCAR.exists(), reason="fichier réel absent")
def test_fichier_reel_une_petite_unite_ne_quantifie_pas_les_mesures():
    """ToyCar.glb (38 mm de large) : le volume du verre et l'écart de la voiture ne sont pas arrondis à 1e-6 absolu."""
    r = scene.mesurer(TOYCAR)
    verre = objet_nomme(r, "Glass")
    assert verre["volume"] not in (0.0, None), verre["volume"]
    voiture = objet_nomme(r, "ToyCar")
    a = appui(r, voiture["indice"])
    assert abs(a["ecart"]) != 1e-06 and abs(a["ecart"]) > 1e-9, a["ecart"]
