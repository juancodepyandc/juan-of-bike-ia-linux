"""Contradicteur de juge_3d.fichier : chaque test tente de prendre l'instrument en défaut.

Les tests qui échouent ici sont les défauts trouvés (preuves reproductibles). Les tests qui passent sont des
invariances vérifiées (l'instrument tient). Aucun fichier de sujet : cubes et nuages construits octet par octet.
"""
from __future__ import annotations

import copy
import json
import math
import struct
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import fichier  # noqa: E402
from test_juge_3d_fichier import Glb, _cube, _modele, _modele_skinne, _png, _stl_binaire, _stl_texte  # noqa: E402


def _erreurs(r):
    return [(e["famille"], e["emplacement"]) for e in r["validite"]["erreurs"]]


def _glb_depuis_json(gltf: dict, binaire: bytes = b"") -> bytes:
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    binaire += b"\0" * ((4 - len(binaire) % 4) % 4)
    corps = struct.pack("<I4s", len(texte), b"JSON") + texte
    if binaire:
        corps += struct.pack("<I4s", len(binaire), b"BIN\x00") + binaire
    return struct.pack("<4sII", b"glTF", 2, 12 + len(corps)) + corps


def _glb_depuis_json_texte(texte: str, binaire: bytes) -> bytes:
    t = texte.encode()
    t += b" " * ((4 - len(t) % 4) % 4)
    corps = struct.pack("<I4s", len(t), b"JSON") + t + struct.pack("<I4s", len(binaire), b"BIN\x00") + binaire
    return struct.pack("<4sII", b"glTF", 2, 12 + len(corps)) + corps


# ======================================================================= 1. compression : valeurs fausses

def _fichier_draco(tmp_path):
    """Un GLB tel que l'écrit Draco : accesseurs SANS bufferView (comptes, types, min/max), géométrie dans
    l'extension KHR_draco_mesh_compression (octets opaques)."""
    g = Glb()
    s, _, _, f = _cube()
    octets_draco = g.vue(b"DRACO" + bytes(100))
    g.gltf["accessors"] = [
        {"componentType": 5126, "count": len(s), "type": "VEC3",
         "min": [float(v) for v in s.min(0)], "max": [float(v) for v in s.max(0)]},
        {"componentType": 5123, "count": f.size, "type": "SCALAR"},
    ]
    g.gltf.update({
        "extensionsUsed": ["KHR_draco_mesh_compression"], "extensionsRequired": ["KHR_draco_mesh_compression"],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "extensions": {
            "KHR_draco_mesh_compression": {"bufferView": octets_draco, "attributes": {"POSITION": 0}}}}]}],
        "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    return fichier.mesurer(g.ecrire(tmp_path / "draco.glb"))


def test_draco_pas_d_erreur_de_bornes_fantome(tmp_path):
    """Un fichier Draco valide ne doit pas recevoir d'erreur min_max : la géométrie n'est pas lue."""
    r = _fichier_draco(tmp_path)
    assert not [e for e in _erreurs(r) if e[0] == "min_max"], _erreurs(r)


def test_draco_ne_rend_pas_une_geometrie_nulle_comme_une_mesure(tmp_path):
    """Les accesseurs Draco n'ont pas de vue : l'instrument les lit comme un tableau de zéros."""
    r = _fichier_draco(tmp_path)
    rep = r["repere"]
    assert rep.get("mesurable") is False or rep["diagonale"] > 0, rep
    deg = r["poids_mort"]["triangles"]
    assert deg["triangles_degeneres"] == 0 or deg["triangles_comptes"] == 0, deg


def test_decodeur_exige_seulement_si_requis(tmp_path):
    """WebP et Draco en extensionsUsed SEULEMENT (non requis) ont un repli : aucun décodeur n'est exigé."""
    g, _ = _modele()
    g.gltf["extensionsUsed"] = ["EXT_texture_webp"]
    r = fichier.mesurer(g.ecrire(tmp_path / "webp_facultatif.glb"))
    assert r["conteneur"]["decodeur_texture_exige"] is False


def test_meopt_tampon_de_repli_sans_uri_est_valide(tmp_path):
    """gltfpack : le tampon de repli porte extensions.EXT_meshopt_compression.fallback et n'a pas d'URI."""
    g, ids = _modele()
    g.gltf["buffers"].append({"byteLength": 64, "extensions": {"EXT_meshopt_compression": {"fallback": True}}})
    g.gltf["extensionsUsed"] = ["EXT_meshopt_compression"]
    r = fichier.mesurer(g.ecrire(tmp_path / "meshopt.glb"))
    assert ("reference_inexistante", "/buffers/1") not in _erreurs(r), _erreurs(r)


# ======================================================================= 2. spécification : contrôles annoncés

def test_attribut_de_sommet_non_aligne_sur_4_octets(tmp_path):
    """COLOR_0 UNSIGNED_BYTE normalisé VEC3 serré (3 octets / élément) viole l'alignement des attributs de sommet
    (spec glTF 2.0 § 3.6.2.4) ; la famille « alignement » annonce ce contrôle."""
    g, ids = _modele()
    n = len(g.gltf["accessors"][ids["position"]].get("min")) and g.gltf["accessors"][ids["position"]]["count"]
    couleurs = np.full((n, 3), 200, np.uint8)
    c = g.accesseur(couleurs, "VEC3", 5121, normalized=True)
    g.gltf["meshes"][0]["primitives"][0]["attributes"]["COLOR_0"] = c
    r = fichier.mesurer(g.ecrire(tmp_path / "couleur3.glb"))
    assert any(f == "alignement" for f, _ in _erreurs(r)), _erreurs(r)


def test_temps_d_animation_negatif(tmp_path):
    """time[0] >= 0 (spec glTF 2.0 : animation.sampler.input)."""
    g, ids = _modele_skinne(temps=(-1.0, 0.0, 1.0))
    r = fichier.mesurer(g.ecrire(tmp_path / "temps_negatif.glb"))
    assert any(f == "animation_temps" for f, _ in _erreurs(r)), _erreurs(r)


# ======================================================================= 3. robustesse : exceptions et mémoire

def _sous_processus(code: str, limite_octets: int = 3 * 2 ** 30, delai: float = 120.0):
    # Le plafond d'espace d'adressage est la garde de ces mesures : Windows n'a pas de `resource`, macOS refuse
    # RLIMIT_AS. Sans lui, un fichier piégé pourrait saturer la machine au lieu d'être un rapport de test.
    if sys.platform == "darwin":
        pytest.skip("macOS n'applique pas RLIMIT_AS : plafond mémoire impossible à poser")
    pytest.importorskip("resource", reason="pas de setrlimit sur ce système : plafond mémoire impossible à poser")
    prefixe = textwrap.dedent("""
        import resource, sys, json
        resource.setrlimit(resource.RLIMIT_AS, (%d, %d))
        sys.path.insert(0, %r)
        from juge_3d import fichier
    """) % (limite_octets, limite_octets, str(SERVICES))
    return subprocess.run([sys.executable, "-I", "-c", prefixe + textwrap.dedent(code)], capture_output=True,
                          text=True, timeout=delai)


def test_json_profondement_imbrique_ne_leve_pas(tmp_path):
    profond = "[" * 200000 + "]" * 200000
    texte = ('{"asset":{"version":"2.0"},"extras":%s}' % profond).encode()
    chemin = tmp_path / "profond.gltf"
    chemin.write_bytes(texte)
    p = _sous_processus("r = fichier.mesurer(%r)\nprint(json.dumps({'m': r['mesurable']}))" % str(chemin))
    assert p.returncode == 0 and '"m": false' in p.stdout, (p.returncode, p.stderr[-400:])


def test_materiau_imbrique_a_900_niveaux_ne_leve_pas(tmp_path):
    g, _ = _modele()
    g.gltf["materials"][0]["extensions"] = {"X": "@@"}
    while len(g.binaire) % 4:
        g.binaire.append(0)
    gltf = copy.deepcopy(g.gltf)
    gltf["buffers"][0]["byteLength"] = len(g.binaire)
    texte = json.dumps(gltf).replace('"@@"', '{"a":' * 900 + "{}" + "}" * 900)
    chemin = tmp_path / "mat_profond.glb"
    chemin.write_bytes(_glb_depuis_json_texte(texte, bytes(g.binaire)))
    p = _sous_processus("r = fichier.mesurer(%r)\nprint(json.dumps({'m': r['mesurable']}))" % str(chemin))
    assert p.returncode == 0, p.stderr[-300:]


def test_accesseur_sans_vue_d_un_milliard_d_elements_ne_sature_pas_la_memoire(tmp_path):
    g, ids = _modele()
    g.gltf["accessors"].append({"componentType": 5126, "count": 1_000_000_000, "type": "VEC3"})
    g.gltf["meshes"][0]["primitives"].append({"attributes": {"POSITION": len(g.gltf["accessors"]) - 1}})
    chemin = g.ecrire(tmp_path / "enorme.glb")
    p = _sous_processus("r = fichier.mesurer(%r)\nprint(json.dumps({'m': r['mesurable']}))" % str(chemin))
    assert p.returncode == 0, p.stderr[-400:]


def test_uri_hors_du_dossier_n_est_pas_lue(tmp_path):
    dossier = tmp_path / "livraison"
    dossier.mkdir()
    (tmp_path / "secret.bin").write_bytes(b"x" * 64)
    g, _ = _modele()
    gltf = copy.deepcopy(g.gltf)
    gltf["buffers"] = [{"byteLength": len(g.binaire), "uri": "../secret.bin"}]
    (dossier / "m.gltf").write_text(json.dumps(gltf))
    r = fichier.mesurer(dossier / "m.gltf")
    lus = [e for e in r["conteneur"]["fichiers_externes"] if e.get("octets")]
    assert not lus, lus


def test_effet_de_bord_global_de_pil(tmp_path):
    """La protection anti-bombe de décompression de PIL est coupée pour tout le processus (fichier.py l. 945)."""
    g, _ = _modele()
    chemin = g.ecrire(tmp_path / "m.glb")
    p = _sous_processus("""
        from PIL import Image
        avant = Image.MAX_IMAGE_PIXELS
        fichier.mesurer(%r)
        print(avant, Image.MAX_IMAGE_PIXELS)
    """ % str(chemin))
    avant, apres = p.stdout.split()
    assert avant == apres, (avant, apres)


def test_fichier_externe_illisible_ne_leve_pas(tmp_path):
    import os
    if os.name == "nt":
        pytest.skip("Windows ignore chmod(0) : le fichier reste lisible")
    if os.geteuid() == 0:
        pytest.skip("root lit tout")
    g, _ = _modele()
    gltf = copy.deepcopy(g.gltf)
    gltf["buffers"] = [{"byteLength": len(g.binaire), "uri": "ferme.bin"}]
    (tmp_path / "ferme.bin").write_bytes(bytes(g.binaire))
    (tmp_path / "ferme.bin").chmod(0)
    (tmp_path / "m.gltf").write_text(json.dumps(gltf))
    try:
        r = fichier.mesurer(tmp_path / "m.gltf")
    finally:
        (tmp_path / "ferme.bin").chmod(0o600)
    assert "mesurable" in r


# ======================================================================= 4. entrées dégénérées

def test_stl_binaire_sans_triangle_n_est_pas_un_succes(tmp_path):
    (tmp_path / "vide.stl").write_bytes(b"\0" * 80 + struct.pack("<I", 0))
    r = fichier.mesurer(tmp_path / "vide.stl")
    assert r["mesurable"] is False, r["contenu"]


def test_stl_texte_sans_facette_n_est_pas_un_succes(tmp_path):
    (tmp_path / "vide.stl").write_bytes(b"solid rien\nendsolid rien\n")
    r = fichier.mesurer(tmp_path / "vide.stl")
    assert r["mesurable"] is False, r["contenu"]


def test_stl_binaire_dont_l_en_tete_commence_par_solid_et_octets_en_trop(tmp_path):
    s, _, _, f = _cube()
    octets = bytearray(_stl_binaire(s[f]))
    octets[:5] = b"solid"
    (tmp_path / "t.stl").write_bytes(bytes(octets) + b"\0\0")
    r = fichier.mesurer(tmp_path / "t.stl")
    # Un lecteur tolérant lit 12 triangles ; au pire, le motif doit dire la vraie cause (octets en trop).
    assert r["mesurable"] is True or "octets" in r["motif"] or "binaire" in r["motif"], r["motif"]


def test_une_seule_face_stl(tmp_path):
    (tmp_path / "f.stl").write_bytes(_stl_binaire(np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]]], float)))
    r = fichier.mesurer(tmp_path / "f.stl")
    assert r["mesurable"] is True
    assert r["contenu"]["triangles_dessines"] == 1 and r["contenu"]["aire_dessinee"] == pytest.approx(0.5)
    assert r["repere"]["etendue"] == [1.0, 1.0, 0.0]
    assert r["repere"]["ecart_au_sol_sur_hauteur"] == 0.0 or r["repere"]["ecart_au_sol_sur_hauteur"] is None


def test_stl_texte_valeurs_non_finies(tmp_path):
    (tmp_path / "n.stl").write_bytes(b"solid x\nfacet normal 0 0 0\nouter loop\nvertex nan 0 0\nvertex 1 0 0\n"
                                     b"vertex 0 1 0\nendloop\nendfacet\nendsolid x\n")
    r = fichier.mesurer(tmp_path / "n.stl")
    assert r["mesurable"] is False or r["validite"]["erreurs_par_famille"]["non_fini"] >= 1


def test_toutes_positions_non_finies_pas_de_succes(tmp_path):
    g = Glb()
    pos = g.accesseur(np.full((3, 3), np.nan), "VEC3", 5126)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": pos}}]}], "nodes": [{"mesh": 0}],
                   "scenes": [{"nodes": [0]}], "scene": 0})
    r = fichier.mesurer(g.ecrire(tmp_path / "nan.glb"))
    assert r["repere"]["mesurable"] is False
    assert r["poids_mort"]["triangles"]["part_triangles_degeneres"] in (None, 0.0)


def test_gltf_sans_buffer_ni_geometrie(tmp_path):
    chemin = tmp_path / "v.glb"
    chemin.write_bytes(_glb_depuis_json({"asset": {"version": "2.0"}, "scenes": [{}], "scene": 0}))
    r = fichier.mesurer(chemin)
    assert r["mesurable"] is True and r["repere"]["mesurable"] is False
    assert r["contenu"]["triangles_dessines"] == 0


# ======================================================================= 5. définitions et comptes

def test_sommets_dessines_ne_compte_que_les_sommets_indexes(tmp_path):
    """Triangle indexé sur 3 sommets d'un tampon de 4 : le 4e n'est jamais dessiné (jamais traité)."""
    g = Glb()
    pos = g.accesseur([[0, 0, 0], [1, 0, 0], [0, 1, 0], [5, 5, 5]], "VEC3", 5126, bornes=True)
    idx = g.accesseur([0, 1, 2], "SCALAR", 5123)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": pos}, "indices": idx}]}],
                   "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    r = fichier.mesurer(g.ecrire(tmp_path / "orphelin.glb"))
    assert r["validite"]["nombre_erreurs"] == 0
    assert r["contenu"]["sommets_dessines"] == 3
    # L'étendue, elle, ignore bien le sommet orphelin.
    assert r["repere"]["etendue"] == [1.0, 1.0, 0.0]


# ======================================================================= 6. invariances (doivent tenir)

def _cube_avec_noeud(**noeud):
    g, _ = _modele()
    g.gltf["nodes"][0].update(noeud)
    return g


def _mesure(g, tmp_path, nom="m.glb"):
    return fichier.mesurer(g.ecrire(tmp_path / nom))


def test_invariance_unite_mille(tmp_path):
    a = _mesure(_modele(1.0, bas=(0.0, 0.3, 0.0))[0], tmp_path, "a.glb")
    b = _mesure(_modele(1000.0, bas=(0.0, 300.0, 0.0))[0], tmp_path, "b.glb")
    for cle in ("ecart_au_sol_sur_hauteur", "decalage_origine_sur_emprise"):
        assert a["repere"][cle] == pytest.approx(b["repere"][cle], rel=1e-6)
    assert a["contenu"]["attributs"]["detail"] == b["contenu"]["attributs"]["detail"]
    assert a["poids_mort"]["sommets"] == b["poids_mort"]["sommets"]
    assert b["contenu"]["aire_dessinee"] == pytest.approx(6e6, rel=1e-6)


def test_invariance_echelle_de_noeud_non_uniforme_et_miroir(tmp_path):
    r = _mesure(_cube_avec_noeud(scale=[1.0, 1000.0, 1.0]), tmp_path, "s.glb")
    assert r["contenu"]["aire_dessinee"] == pytest.approx(2 * 1 * 1 + 4 * 1 * 1000, rel=1e-9)
    assert r["repere"]["etendue"] == [1.0, 1000.0, 1.0]
    m = _mesure(_cube_avec_noeud(scale=[-1.0, 1.0, 1.0]), tmp_path, "mir.glb")
    assert m["contenu"]["aire_dessinee"] == pytest.approx(6.0)
    assert m["contenu"]["triangles_dessines"] == 12 and m["repere"]["plus_bas"] == pytest.approx(0.0)


def test_invariance_rotation_rigide_nuage_dense(tmp_path):
    """Plus de 64 sommets : la voie de l'enveloppe convexe doit donner l'étendue exacte du nuage tourné."""
    rng = np.random.default_rng(3)
    p = rng.normal(size=(500, 3))
    g = Glb()
    pos = g.accesseur(p, "VEC3", 5126, bornes=True)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": pos}, "mode": 0}]}],
                   "nodes": [{"mesh": 0, "rotation": [0.0, math.sin(0.3), 0.0, math.cos(0.3)],
                              "translation": [1.0, 2.0, 3.0]}], "scenes": [{"nodes": [0]}], "scene": 0})
    r = _mesure(g, tmp_path)
    c, s = math.cos(0.6), math.sin(0.6)
    rot = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    q = (p.astype(np.float32).astype(np.float64) @ rot.T) + [1, 2, 3]
    assert r["repere"]["minimum"] == pytest.approx(list(q.min(0)), abs=1e-6)
    assert r["repere"]["maximum"] == pytest.approx(list(q.max(0)), abs=1e-6)


def test_invariance_decoupage_des_tampons_et_vues(tmp_path):
    """Même cube : une vue par accesseur (auteur) ou tout dans une vue entrelacée avec pas."""
    a = _mesure(_modele()[0], tmp_path, "a.glb")
    g = Glb()
    s, n, uv, f = _cube()
    entrelace = np.concatenate([s, n], axis=1).astype("<f4")          # pas 24
    vue = g.vue(entrelace.tobytes(), byteStride=24)
    g.gltf["accessors"] += [
        {"bufferView": vue, "byteOffset": 0, "componentType": 5126, "count": 24, "type": "VEC3",
         "min": list(map(float, s.min(0))), "max": list(map(float, s.max(0)))},
        {"bufferView": vue, "byteOffset": 12, "componentType": 5126, "count": 24, "type": "VEC3"}]
    idx = g.accesseur(f.reshape(-1), "SCALAR", 5123)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": idx}]}],
                   "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    b = _mesure(g, tmp_path, "b.glb")
    assert b["validite"]["nombre_erreurs"] == 0, b["validite"]["erreurs"]
    assert b["contenu"]["aire_dessinee"] == pytest.approx(a["contenu"]["aire_dessinee"])
    assert b["repere"]["etendue"] == a["repere"]["etendue"]


def test_invariance_soupe_de_triangles(tmp_path):
    """Même cube sans indices (36 sommets) : aire, étendue, triangles identiques ; sommets identiques inutiles = 24."""
    s, n, uv, f = _cube()
    g = Glb()
    pos = g.accesseur(s[f.reshape(-1)], "VEC3", 5126, bornes=True)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": pos}}]}], "nodes": [{"mesh": 0}],
                   "scenes": [{"nodes": [0]}], "scene": 0})
    r = _mesure(g, tmp_path)
    assert r["contenu"]["triangles_dessines"] == 12 and r["contenu"]["aire_dessinee"] == pytest.approx(6.0)
    assert r["poids_mort"]["sommets"]["sommets_identiques_inutiles"] == 28


def test_animation_cadence_doublee_meme_duree(tmp_path):
    a = _mesure(_modele_skinne(temps=(0.0, 0.5, 1.0))[0], tmp_path, "a.glb")
    b = _mesure(_modele_skinne(temps=(0.0, 0.25, 0.5, 0.75, 1.0))[0], tmp_path, "b.glb")
    assert b["validite"]["nombre_erreurs"] == 0, b["validite"]["erreurs"]
    assert a["contenu"]["animations"]["detail"][0]["duree_s"] == b["contenu"]["animations"]["detail"][0]["duree_s"]


def test_accesseur_clairsemee_applique(tmp_path):
    g = Glb()
    base = g.accesseur(np.zeros((4, 3)), "VEC3", 5126)
    ind = g.vue(np.array([2], "<u2").tobytes())
    val = g.vue(np.array([[0, 7, 0]], "<f4").tobytes())
    g.gltf["accessors"][base]["sparse"] = {"count": 1, "indices": {"bufferView": ind, "componentType": 5123},
                                           "values": {"bufferView": val}}
    g.gltf["accessors"][base]["min"] = [0.0, 0.0, 0.0]
    g.gltf["accessors"][base]["max"] = [0.0, 7.0, 0.0]
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": base}, "mode": 0}]}],
                   "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    r = _mesure(g, tmp_path)
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    assert r["repere"]["etendue"] == [0.0, 7.0, 0.0]


def test_poids_de_morphing_par_defaut(tmp_path):
    g, ids = _modele()
    delta = np.zeros((24, 3))
    delta[:, 1] = 1.0
    d = g.accesseur(delta, "VEC3", 5126, bornes=True)
    g.gltf["meshes"][0]["primitives"][0]["targets"] = [{"POSITION": d}]
    g.gltf["meshes"][0]["weights"] = [0.5]
    r = _mesure(g, tmp_path)
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    assert r["repere"]["plus_bas"] == pytest.approx(0.5)


# ======================================================================= 7. performance

def test_beaucoup_de_maillages_distincts_temps_lineaire(tmp_path):
    """6000 maillages d'étendues aléatoires (assemblage CAD, tuiles) : le regroupement des niveaux de détail compare
    chaque maillage à chaque groupe (quadratique) ; 60 s mesurées pour 6000, ~165 s extrapolées pour 10 000."""
    rng = np.random.default_rng(1)
    g = Glb()
    s, n, uv, f = _cube()
    ii = g.accesseur(f.reshape(-1), "SCALAR", 5123)
    nombre = 6000
    meshes, noeuds = [], []
    for k in range(nombre):
        a = g.accesseur(s * rng.uniform(0.1, 10, 3), "VEC3", 5126, bornes=True)
        meshes.append({"primitives": [{"attributes": {"POSITION": a}, "indices": ii}]})
        noeuds.append({"mesh": k})
    g.gltf.update({"meshes": meshes, "nodes": noeuds, "scenes": [{"nodes": list(range(nombre))}], "scene": 0})
    chemin = g.ecrire(tmp_path / "beaucoup.glb")
    t0 = time.perf_counter()
    r = fichier.mesurer(chemin)
    duree = time.perf_counter() - t0
    assert r["mesurable"] is True
    assert duree < 15.0, "%.1f s pour %d maillages (72 000 triangles)" % (duree, nombre)
