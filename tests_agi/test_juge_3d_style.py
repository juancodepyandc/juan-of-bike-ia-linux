"""Construction de style mesurée : facettes, ombrage, blocs, couleur et matière, sur des formes à réponse connue.

Aucune forme ne représente un sujet : cube, icosaèdre, sphères, escalier de cubes, construits ici dans des GLB
écrits à la main. Les mesures de facettes ne doivent dépendre ni du découpage en triangles, ni de l'unité, ni
de la rotation ; l'alignement sur les axes, lui, change avec la rotation, et c'est attendu.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import style  # noqa: E402
from monde import animation_gltf  # noqa: E402


# --------------------------------------------------------------------------------------------- formes


def _pave(dx=1.0, dy=1.0, dz=1.0, centre=(0.0, 0.0, 0.0), decoupe=1):
    """Pavé fermé, normales vers l'extérieur ; `decoupe` découpe chaque face en decoupe² carrés."""
    sommets, faces = [], []
    t = np.linspace(-0.5, 0.5, decoupe + 1)
    for axe in range(3):
        b, c = (axe + 1) % 3, (axe + 2) % 3
        for signe in (1.0, -1.0):
            depart = len(sommets)
            for i in range(decoupe + 1):
                for j in range(decoupe + 1):
                    p = np.zeros(3)
                    p[axe], p[b], p[c] = 0.5 * signe, t[i], t[j]
                    sommets.append(p)
            for i in range(decoupe):
                for j in range(decoupe):
                    a, bb = depart + i * (decoupe + 1) + j, depart + (i + 1) * (decoupe + 1) + j
                    q = [a, bb, bb + 1, a + 1]
                    if signe < 0:
                        q = q[::-1]
                    faces += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    sommets = np.asarray(sommets) * np.array([dx, dy, dz]) + np.asarray(centre)
    return sommets, np.asarray(faces)


def _icosaedre():
    p = (1 + np.sqrt(5)) / 2
    s = np.array([[-1, p, 0], [1, p, 0], [-1, -p, 0], [1, -p, 0], [0, -1, p], [0, 1, p], [0, -1, -p], [0, 1, -p],
                  [p, 0, -1], [p, 0, 1], [-p, 0, -1], [-p, 0, 1]], dtype=np.float64)
    f = np.array([[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2],
                  [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5],
                  [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]])
    return s / np.linalg.norm(s[0]), f


def _sphere(paralleles=24, meridiens=48, rayon=1.0):
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    sommets = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * meridiens + j, i * meridiens + (j + 1) % meridiens
            faces += [(a, b, b + meridiens), (a, b + meridiens, a + meridiens)]
    return sommets * rayon, np.asarray(faces)


def _escalier(pas=0.25, marches=4):
    """Union de cubes de côté `pas` en escalier : surface fermée faite des seules faces visibles."""
    plein = np.zeros((marches + 2, marches + 2, 3), dtype=bool)
    for i in range(marches):
        plein[1 + i, 1:2 + i, 1] = True
    sommets, faces = [], []
    carre = np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        for signe in (1, -1):
            for cellule in np.argwhere(plein & ~np.roll(plein, -signe, axis=a)):
                coins = np.repeat(cellule[None, :], 4, axis=0).astype(np.float64)
                coins[:, a] += 1.0 if signe > 0 else 0.0
                ordre = carre if signe > 0 else carre[::-1]
                coins[:, b] += ordre[:, 0]
                coins[:, c] += ordre[:, 1]
                d = len(sommets)
                sommets.extend(coins * pas)
                faces += [(d, d + 1, d + 2), (d, d + 2, d + 3)]
    return np.asarray(sommets), np.asarray(faces)


def _rotation(graine=3):
    q, _ = np.linalg.qr(np.random.default_rng(graine).normal(size=(3, 3)))
    return q * np.sign(np.linalg.det(q))


def _soupe(sommets, faces):
    """Sommets dédoublés par face et normales de face : l'écriture d'un modèle à ombrage par facette."""
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    longueur = np.linalg.norm(n, axis=1)
    t, n = t[longueur > 1e-12], n[longueur > 1e-12] / longueur[longueur > 1e-12, None]   # pôles dégénérés ôtés
    faces = t
    return t.reshape(-1, 3), np.arange(len(t) * 3).reshape(-1, 3), np.repeat(n, 3, axis=0)


# --------------------------------------------------------------------------------------------- écriture


def _glb(chemin, primitives, image=None, materiaux=None):
    """GLB fait à la main. primitive : dict(sommets, faces, normales=None, uv=None, couleurs=None, materiau=None)."""
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}], "accessors": [], "bufferViews": [], "buffers": [{}],
            "materials": list(materiaux or [])}
    binaire = bytearray()

    def vue(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(gltf["bufferViews"]) - 1

    def acc(valeurs, type_, code=5126):
        a = np.ascontiguousarray(valeurs, dtype=np.uint32 if code == 5125 else np.float32)
        gltf["accessors"].append({"bufferView": vue(a.tobytes()), "componentType": code, "count": len(a),
                                  "type": type_})
        return len(gltf["accessors"]) - 1

    if image is not None:
        tampon = io.BytesIO()
        Image.fromarray(image).save(tampon, "PNG")
        gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0}]
    for p in primitives:
        attributs = {"POSITION": acc(p["sommets"], "VEC3")}
        if p.get("normales") is not None:
            attributs["NORMAL"] = acc(p["normales"], "VEC3")
        if p.get("uv") is not None:
            attributs["TEXCOORD_0"] = acc(p["uv"], "VEC2")
        if p.get("couleurs") is not None:
            attributs["COLOR_0"] = acc(p["couleurs"], "VEC3")
        prim = {"attributes": attributs, "indices": acc(np.asarray(p["faces"]).reshape(-1), "SCALAR", 5125)}
        if p.get("materiau") is not None:
            prim["material"] = p["materiau"]
        gltf["meshes"][0]["primitives"].append(prim)
    if not gltf["materials"]:
        del gltf["materials"]
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def _mesure(tmp_path, sommets, faces, nom="forme.glb", **attributs):
    return style.mesurer(_glb(tmp_path / nom, [dict(sommets=sommets, faces=faces, **attributs)]))


# --------------------------------------------------------------------------------------------- facettes


def test_un_cube_a_six_facettes_a_angle_droit_alignees_sur_une_grille_exacte(tmp_path):
    r = _mesure(tmp_path, *_pave())
    assert r["mesurable"] is True
    f = r["facettes"]
    assert f["nombre"] == 6
    assert f["angles"]["angle_median_deg"] == pytest.approx(90.0, abs=1e-3)
    assert f["angles"]["part_aretes_vives"] == pytest.approx(1.0)
    assert f["part_aire_grandes"] == pytest.approx(1.0)
    b = r["blocs"]
    assert b["part_aire_alignee_axes"] == pytest.approx(1.0)
    assert b["grille"]["pas_commun"] == pytest.approx(1.0, rel=1e-6)
    assert b["grille"]["residu_rms"] < 1e-5 and b["grille"]["part_aire_sur_grille"] == pytest.approx(1.0)
    assert b["grille"]["cellules_plus_grande_dimension"] == pytest.approx(1.0)
    assert r["ombrage"]["normales"] == "absentes" and r["ombrage"]["ombrage"] == "par face"


def test_une_sphere_lisse_tres_fine_n_a_aucune_grande_facette(tmp_path):
    s, f = _sphere(96, 192)
    r = _mesure(tmp_path, s, f, normales=s)
    assert r["facettes"]["part_aire_grandes"] == 0.0
    assert r["facettes"]["taille_mediane_ponderee_aire"] < style.GRANDE_FACETTE / 2
    assert r["facettes"]["angles"]["part_aretes_vives"] == 0.0
    assert r["facettes"]["angles"]["angle_p90_deg"] < 5.0
    # Si fin que l'ombrage lissé et l'ombrage par face se voient pareils : la mesure le dit au lieu de trancher.
    assert r["ombrage"]["ombrage"] == "indiscernable"
    assert r["blocs"]["part_aire_alignee_axes"] < 0.05
    assert r["blocs"]["grille"]["residu_rms"] > 0.2                   # aucune grille : positions quelconques


def test_un_icosaedre_a_vingt_facettes_ombrees_par_face(tmp_path):
    s, f, n = _soupe(*_icosaedre())
    r = _mesure(tmp_path, s, f, normales=n)
    assert r["facettes"]["nombre"] == 20
    assert r["facettes"]["angles"]["angle_median_deg"] == pytest.approx(41.81, abs=0.05)
    assert r["ombrage"]["ombrage"] == "par face"
    assert r["ombrage"]["part_aire_de_face"] == pytest.approx(1.0)
    assert r["aretes_libres"] == 0                                    # la soupe est soudée avant d'être mesurée


def test_un_escalier_de_cubes_retrouve_le_pas_de_sa_grille(tmp_path):
    s, f = _escalier(pas=0.25, marches=4)
    r = _mesure(tmp_path, s + np.array([0.013, -0.2, 0.07]), f)
    g = r["blocs"]["grille"]
    assert r["blocs"]["part_aire_alignee_axes"] == pytest.approx(1.0)
    assert g["pas_commun"] == pytest.approx(0.25, rel=1e-5)
    assert g["residu_max"] < 1e-4
    assert g["cellules_plus_grande_dimension"] == pytest.approx(4.0)
    assert r["aretes_libres"] == 0 and r["aretes_multiples"] == 0


def test_normales_lissees_contre_normales_de_face(tmp_path):
    s, f = _sphere(12, 24)
    lisse = _mesure(tmp_path, s, f, "lisse.glb", normales=s)
    soupe, faces, normales = _soupe(s, f)
    plat = _mesure(tmp_path, soupe, faces, "plat.glb", normales=normales)
    assert lisse["ombrage"]["ombrage"] == "lissé" and lisse["ombrage"]["part_aire_de_face"] < 0.05
    assert plat["ombrage"]["ombrage"] == "par face" and plat["ombrage"]["part_aire_de_face"] > 0.95
    # La géométrie est la même : les facettes aussi.
    assert lisse["facettes"]["nombre"] == plat["facettes"]["nombre"]


# --------------------------------------------------------------------------------------------- invariances


def _cle_facettes(r):
    f = r["facettes"]
    return (f["nombre"], f["taille_mediane_ponderee_aire"], f["part_aire_grandes"], f["angles"]["angle_median_deg"],
            f["angles"]["part_aretes_vives"])


def test_decouper_les_facettes_en_plus_de_triangles_ne_change_rien(tmp_path):
    grossier = _mesure(tmp_path, *_pave(1.0, 0.6, 0.3), "grossier.glb")
    fin = _mesure(tmp_path, *_pave(1.0, 0.6, 0.3, decoupe=7), "fin.glb")
    assert grossier["faces"] == 12 and fin["faces"] == 12 * 49
    assert _cle_facettes(grossier) == pytest.approx(_cle_facettes(fin), rel=1e-4)
    assert fin["blocs"]["grille"]["pas_commun"] == pytest.approx(0.3 / 7, rel=1e-4)   # la grille, elle, suit les sommets


def test_raffiner_une_surface_courbe_change_peu_les_mesures(tmp_path):
    """Une fois les triangles plus fins que la tolérance angulaire (ici 0,9° puis 0,6° entre voisins), les
    calottes d'une surface lisse ne dépendent plus du maillage."""
    a = _mesure(tmp_path, *_sphere(192, 384), "a.glb")["facettes"]
    b = _mesure(tmp_path, *_sphere(288, 576), "b.glb")["facettes"]
    assert b["taille_mediane_ponderee_aire"] == pytest.approx(a["taille_mediane_ponderee_aire"], rel=0.05)
    assert b["part_aire_grandes"] == a["part_aire_grandes"] == 0.0


def test_l_unite_ne_change_aucune_mesure_sans_dimension(tmp_path):
    s, f, n = _soupe(*_icosaedre())
    metre = _mesure(tmp_path, s, f, "m.glb", normales=n)
    milli = _mesure(tmp_path, s * 1000.0, f, "mm.glb", normales=n)
    assert _cle_facettes(metre) == pytest.approx(_cle_facettes(milli), rel=1e-5)
    assert metre["ombrage"]["ombrage"] == milli["ombrage"]["ombrage"]
    e = _mesure(tmp_path, *_escalier(), "e.glb")["blocs"]["grille"]
    e_mm = _mesure(tmp_path, _escalier()[0] * 1000.0, _escalier()[1], "e_mm.glb")["blocs"]["grille"]
    assert e["pas_commun_sur_diagonale"] == pytest.approx(e_mm["pas_commun_sur_diagonale"], rel=1e-5)


def test_la_rotation_garde_les_facettes_et_change_l_alignement(tmp_path):
    q = _rotation()
    s, f, n = _soupe(*_icosaedre())
    droit = _mesure(tmp_path, s, f, "droit.glb", normales=n)
    tourne = _mesure(tmp_path, s @ q.T, f, "tourne.glb", normales=n @ q.T)
    assert _cle_facettes(droit) == pytest.approx(_cle_facettes(tourne), rel=1e-4)
    assert tourne["ombrage"]["ombrage"] == "par face"
    cube = _mesure(tmp_path, *_pave(), "cube.glb")
    cube_tourne = _mesure(tmp_path, _pave()[0] @ q.T, _pave()[1], "cube_tourne.glb")
    assert cube_tourne["facettes"]["nombre"] == 6
    assert cube["blocs"]["part_aire_alignee_axes"] == 1.0 and cube_tourne["blocs"]["part_aire_alignee_axes"] < 0.5
    assert cube_tourne["blocs"]["grille"]["residu_rms"] > 0.01


def test_l_indexation_ne_change_rien(tmp_path):
    s, f = _pave(1.0, 0.5, 0.25, decoupe=3)
    indexe = _mesure(tmp_path, s, f, "indexe.glb")
    soupe, faces, _ = _soupe(s, f)
    melange = np.random.default_rng(5).permutation(len(faces))
    desordre = _mesure(tmp_path, soupe, faces[melange], "soupe.glb")
    assert _cle_facettes(indexe) == pytest.approx(_cle_facettes(desordre), rel=1e-6)


# --------------------------------------------------------------------------------------------- couleur, matière


def test_un_cube_aux_faces_de_couleurs_unies(tmp_path):
    s, f = _pave()
    soupe, faces, _ = _soupe(s, f)
    palette = np.array([[0.8, 0.1, 0.1], [0.1, 0.7, 0.2], [0.1, 0.2, 0.9], [0.9, 0.9, 0.1], [0.5, 0.1, 0.6],
                        [0.05, 0.6, 0.6]])
    couleurs = np.repeat(palette[np.arange(12) // 2], 3, axis=0)              # deux triangles par face du cube
    r = style.mesurer(_glb(tmp_path / "cube.glb", [dict(sommets=soupe, faces=faces, couleurs=couleurs, materiau=0)],
                            materiaux=[{"pbrMetallicRoughness": {"metallicFactor": 0.0}}]))
    c = r["couleur"]
    assert c["couleurs_de_sommets"] is True and c["texture_de_couleur"] is False
    assert c["part_aire_unie_par_facette"] == pytest.approx(1.0)
    assert c["part_aire_grandes_et_unies"] == pytest.approx(1.0)
    assert c["couleurs_distinctes"] == 6
    assert r["matiere"]["uniforme"] is True and r["matiere"]["materiaux"] == 1


def test_une_sphere_texturee_lisse_n_a_pas_de_couleur_unie_par_grande_facette(tmp_path):
    s, f = _sphere(64, 128)
    u = (np.arctan2(s[:, 2], s[:, 0]) / (2 * np.pi)) % 1.0
    v = np.arccos(np.clip(s[:, 1], -1, 1)) / np.pi
    x, y = np.meshgrid(np.linspace(0, 1, 64), np.linspace(0, 1, 64))
    image = (np.stack([x, y, 0.5 * np.ones_like(x)], axis=-1) * 255).astype(np.uint8)   # dégradé continu
    materiaux = [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0}}]
    r = style.mesurer(_glb(tmp_path / "t.glb", [dict(sommets=s, faces=f, normales=s, uv=np.column_stack([u, v]),
                                                    materiau=0)], image=image, materiaux=materiaux))
    assert r["couleur"]["texture_de_couleur"] is True and r["couleur"]["source"] == "texture"
    assert r["couleur"]["part_aire_grandes_et_unies"] == 0.0
    assert r["couleur"]["couleurs_distinctes"] > 100
    assert r["matiere"]["uniforme"] is False and r["matiere"]["cartes"] == ["couleur_de_base"]


# --------------------------------------------------------------------------------------------- échecs


def test_un_fichier_absent_vide_corrompu_ou_non_fini_n_est_jamais_un_succes(tmp_path):
    assert style.mesurer(tmp_path / "absent.glb")["mesurable"] is False
    (tmp_path / "vide.glb").write_bytes(b"")
    r = style.mesurer(tmp_path / "vide.glb")
    assert r["mesurable"] is False and "illisible" in r["motif"]
    (tmp_path / "corrompu.glb").write_bytes(b"glTF\x02\x00\x00\x00" + b"\xff" * 40)
    assert style.mesurer(tmp_path / "corrompu.glb")["mesurable"] is False
    s, f = _pave()
    s[0] = np.nan
    r = _mesure(tmp_path, s, f, "nan.glb")
    assert r["mesurable"] is False and any("finies" in x for x in r["limites"])
    r = _mesure(tmp_path, np.zeros((3, 3)), np.array([[0, 1, 2]]), "plat.glb")
    assert r["mesurable"] is False


def test_un_maillage_sans_materiau_rend_couleur_et_matiere_non_mesurables():
    from juge_3d import maillage as lecture

    s, f = _pave()
    r = style.mesurer(lecture.Maillage(s, f, np.zeros(len(f), np.int64)))
    assert r["mesurable"] is True and r["facettes"]["nombre"] == 6
    assert r["couleur"]["mesurable"] is False and r["matiere"]["mesurable"] is False
