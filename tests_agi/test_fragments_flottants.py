"""Retirer les fragments flottants d'un GLB : seuls leurs triangles partent, le reste du fichier ne bouge pas."""
from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import fragments_flottants  # noqa: E402
from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402


def _sphere(rayon, centre, paralleles=10, meridiens=16):
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    sommets = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * meridiens + j, i * meridiens + (j + 1) % meridiens
            faces += [(a, b, b + meridiens), (a, b + meridiens, a + meridiens)]
    return sommets * rayon + np.asarray(centre, dtype=np.float64), np.asarray(faces)


def _ecrire(chemin, maillages, indexe=True, texture=True):
    """GLB fait à la main : une liste de maillages, chacun une liste de primitives (sommets, faces)."""
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(maillages)))}],
            "nodes": [{"mesh": i, "name": "noeud%d" % i} for i in range(len(maillages))], "meshes": [],
            "accessors": [], "bufferViews": [], "buffers": [{}]}
    binaire = bytearray()

    def vue(donnees: bytes, cible=None) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        v = {"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)}
        if cible:
            v["target"] = cible
        binaire.extend(donnees)
        gltf["bufferViews"].append(v)
        return len(gltf["bufferViews"]) - 1

    if texture:
        tampon = io.BytesIO()
        Image.fromarray((np.random.default_rng(0).random((16, 16, 3)) * 255).astype(np.uint8)).save(tampon, "PNG")
        gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0}]
        gltf["materials"] = [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}]
    for primitives in maillages:
        liste = []
        for sommets, faces in primitives:
            if not indexe:
                sommets, faces = sommets[faces.reshape(-1)], np.arange(faces.size).reshape(-1, 3)
            p = np.ascontiguousarray(sommets, dtype=np.float32)
            gltf["accessors"].append({"bufferView": vue(p.tobytes(), 34962), "componentType": 5126, "count": len(p),
                                      "type": "VEC3", "min": p.min(axis=0).tolist(), "max": p.max(axis=0).tolist()})
            prim = {"attributes": {"POSITION": len(gltf["accessors"]) - 1}, "mode": 4}
            uv = np.ascontiguousarray(np.random.default_rng(1).random((len(p), 2)), dtype=np.float32)
            gltf["accessors"].append({"bufferView": vue(uv.tobytes(), 34962), "componentType": 5126, "count": len(p),
                                      "type": "VEC2"})
            prim["attributes"]["TEXCOORD_0"] = len(gltf["accessors"]) - 1
            if indexe:
                f = np.ascontiguousarray(faces.reshape(-1), dtype=np.uint32)
                gltf["accessors"].append({"bufferView": vue(f.tobytes(), 34963), "componentType": 5125,
                                          "count": int(f.size), "type": "SCALAR"})
                prim["indices"] = len(gltf["accessors"]) - 1
            if texture:
                prim["material"] = 0
            liste.append(prim)
        gltf["meshes"].append({"primitives": liste})
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def _fusion(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


CORPS = _sphere(1.0, (0, 0, 0), 24, 48)
ECLAT = _sphere(0.04, (0.0, 1.5, 0.0))
POSE = _sphere(0.2, (0.0, 1.19, 0.0))         # pénètre légèrement le corps : une pièce posée, pas un débris


def _texture_et_sommets(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    v = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
    image = bytes(binaire[v["byteOffset"]:v["byteOffset"] + v["byteLength"]])
    positions = [glb_lecture.accesseur(gltf, binaire, p["attributes"]["POSITION"]).copy()
                 for m in gltf["meshes"] for p in m["primitives"]]
    uv = [glb_lecture.accesseur(gltf, binaire, p["attributes"]["TEXCOORD_0"]).copy()
          for m in gltf["meshes"] for p in m["primitives"]]
    return image, positions, uv


@pytest.mark.parametrize("indexe", [True, False])
def test_l_eclat_part_la_piece_posee_reste_et_rien_d_autre_ne_change(tmp_path, indexe):
    source = _ecrire(tmp_path / "sujet.glb", [[_fusion(CORPS, POSE, ECLAT)]], indexe=indexe)
    avant = solidite.mesurer(source)["morceaux"]
    assert avant["flottants"] == 1 and avant["nombre"] == 3
    image, positions, uv = _texture_et_sommets(source)
    faces_avant = len(lecture.lire(source).faces)
    rapport = fragments_flottants.retirer(source, tmp_path / "repare.glb")
    assert rapport["modifie"] is True and rapport["fragments_flottants_apres"] == 0
    assert rapport["faces_retirees"] == len(ECLAT[1])
    apres = solidite.mesurer(tmp_path / "repare.glb")["morceaux"]
    assert apres["flottants"] == 0 and apres["nombre"] == 2
    assert len(lecture.lire(tmp_path / "repare.glb").faces) == faces_avant - len(ECLAT[1])
    image2, positions2, uv2 = _texture_et_sommets(tmp_path / "repare.glb")
    assert image2 == image                                     # la texture, octet pour octet
    assert all(np.array_equal(a, b) for a, b in zip(positions, positions2))
    assert all(np.array_equal(a, b) for a, b in zip(uv, uv2))
    # l'entrée n'a pas été touchée
    assert solidite.mesurer(source)["morceaux"]["flottants"] == 1


def test_sans_sortie_le_fichier_est_remplace_et_reste_lisible(tmp_path):
    source = _ecrire(tmp_path / "sujet.glb", [[_fusion(CORPS, ECLAT)]])
    rapport = fragments_flottants.retirer(source)
    assert rapport["modifie"] is True and rapport["sortie"] == str(source)
    assert solidite.mesurer(source)["morceaux"]["flottants"] == 0
    assert [f.name for f in tmp_path.iterdir()] == ["sujet.glb"]      # aucun fichier provisoire laissé


def test_un_fichier_sans_fragment_n_est_pas_reecrit(tmp_path):
    source = _ecrire(tmp_path / "sain.glb", [[_fusion(CORPS, POSE)]])
    octets = source.read_bytes()
    rapport = fragments_flottants.retirer(source)
    assert rapport["modifie"] is False and rapport["motif"] == "aucun fragment flottant"
    assert source.read_bytes() == octets


def test_une_piece_entiere_detachee_n_est_pas_un_debris(tmp_path):
    gros = _sphere(0.5, (0.0, 2.2, 0.0), 16, 32)               # un cinquième de la surface, loin du corps
    source = _ecrire(tmp_path / "deux.glb", [[_fusion(CORPS, gros)]])
    octets = source.read_bytes()
    rapport = fragments_flottants.retirer(source)
    assert rapport["modifie"] is False and "pas des débris" in rapport["motif"]
    assert rapport["part_aire_flottante"] > fragments_flottants.PART_MAXIMALE_DE_DEBRIS
    assert source.read_bytes() == octets


def test_un_eclat_seul_dans_sa_primitive_ou_son_maillage_disparait_avec_eux(tmp_path):
    source = _ecrire(tmp_path / "primitives.glb", [[CORPS, ECLAT]])
    assert fragments_flottants.retirer(source)["modifie"] is True
    gltf, _ = glb_lecture.lire(source)
    assert len(gltf["meshes"]) == 1 and len(gltf["meshes"][0]["primitives"]) == 1
    source = _ecrire(tmp_path / "maillages.glb", [[ECLAT], [CORPS]])
    assert fragments_flottants.retirer(source)["modifie"] is True
    gltf, _ = glb_lecture.lire(source)
    assert len(gltf["meshes"]) == 1
    assert [n.get("mesh") for n in gltf["nodes"]] == [None, 0]   # le nœud de l'éclat n'affiche plus rien
    assert solidite.mesurer(source)["morceaux"]["nombre"] == 1


def test_une_inclusion_enfermee_n_est_jamais_retiree(tmp_path):
    dedans = _sphere(0.1, (0.2, 0.1, -0.3))
    source = _ecrire(tmp_path / "ambre.glb", [[_fusion(CORPS, dedans)]])
    octets = source.read_bytes()
    rapport = fragments_flottants.retirer(source)
    assert rapport["modifie"] is False and rapport["fragments_flottants"] == 0 and rapport["inclusions"] == 1
    assert source.read_bytes() == octets


def test_un_fichier_absent_ou_d_un_autre_format_est_dit(tmp_path):
    assert fragments_flottants.retirer(tmp_path / "absent.glb")["modifie"] is False
    (tmp_path / "x.stl").write_bytes(b"solid x\nendsolid x\n")
    assert "GLB" in fragments_flottants.retirer(tmp_path / "x.stl")["motif"]
