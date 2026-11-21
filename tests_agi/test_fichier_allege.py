"""Alléger un GLB : seules les textures et images que rien n'utilise partent, et rien de ce qui s'affiche ne change.

Les fichiers sont construits ici, avec des images dont les octets sont connus : on sait d'avance lesquelles
doivent partir, combien d'octets cela fait, et quels octets chaque matériau doit encore désigner.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import fichier_allege  # noqa: E402
from monde import glb_lecture  # noqa: E402


def _image(graine: int, taille: int = 4096) -> bytes:
    """Un vrai PNG de bruit, d'environ `taille` octets, reconnaissable à sa graine (l'allègement ne décode jamais
    une image : il compare des octets ; l'instrument du juge, lui, la lit)."""
    import io

    from PIL import Image

    cote = max(2, int((taille / 3.0) ** 0.5))
    pixels = np.random.default_rng(graine).integers(0, 256, (cote, cote, 3), dtype=np.uint8)
    tampon = io.BytesIO()
    Image.fromarray(pixels).save(tampon, format="PNG")
    return tampon.getvalue()


def _glb(chemin: Path, images: list[bytes], textures: list[dict], materiaux: list[dict], *,
         extensions: list[str] | None = None, racine: dict | None = None) -> Path:
    """Un triangle texturé, les images données dans l'ordre, et les textures / matériaux fournis tels quels."""
    binaire = bytearray()
    vues: list[dict] = []

    def vue(octets: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)})
        binaire.extend(octets)
        return len(vues) - 1

    positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32)
    uv = np.array([[0, 0], [1, 0], [0, 1]], dtype=np.float32)
    indices = np.array([0, 1, 2], dtype=np.uint16)
    accesseurs = [
        {"bufferView": vue(positions.tobytes()), "componentType": 5126, "count": 3, "type": "VEC3",
         "min": [0, 0, 0], "max": [1, 1, 0]},
        {"bufferView": vue(uv.tobytes()), "componentType": 5126, "count": 3, "type": "VEC2"},
        {"bufferView": vue(indices.tobytes()), "componentType": 5123, "count": 3, "type": "SCALAR"}]
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2,
                                        "material": 0}]}],
            "accessors": accesseurs, "materials": materiaux, "textures": textures,
            "images": [{"bufferView": vue(octets), "mimeType": "image/png", "name": "image_%d" % i}
                       for i, octets in enumerate(images)]}
    if extensions:
        gltf["extensionsUsed"] = extensions
    gltf.update(racine or {})
    while len(binaire) % 4:
        binaire.append(0)
    gltf["bufferViews"] = vues
    gltf["buffers"] = [{"byteLength": len(binaire)}]
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))
    return chemin


def _octets_image(gltf: dict, binaire: bytes, index_texture: int) -> bytes:
    image = gltf["images"][gltf["textures"][index_texture]["source"]]
    vue = gltf["bufferViews"][image["bufferView"]]
    return bytes(binaire[vue.get("byteOffset", 0): vue.get("byteOffset", 0) + vue["byteLength"]])


def _accesseur(chemin: Path, index: int) -> np.ndarray:
    gltf, binaire = glb_lecture.lire(chemin)
    return glb_lecture.accesseur(gltf, binaire, index)


def test_les_images_sans_texture_et_les_textures_sans_reference_partent(tmp_path):
    couleur, relief, masque, orpheline = _image(1), _image(2), _image(3, 9000), _image(4, 20000)
    # Quatre images ; la texture 2 (un masque) n'est désignée par aucun matériau ; l'image 3 par aucune texture.
    chemin = _glb(tmp_path / "a.glb", [couleur, relief, masque, orpheline],
                  [{"source": 0}, {"source": 1}, {"source": 2, "name": "masque_inutile"}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "normalTexture": {"index": 1, "scale": 0.5}}])
    avant = chemin.stat().st_size
    r = fichier_allege.alleger(chemin)
    assert r["modifie"] is True and r["sortie"] == str(chemin)
    assert [t["nom"] for t in r["textures_retirees"]] == ["masque_inutile"]
    assert sorted(i["indice"] for i in r["images_retirees"]) == [2, 3]
    assert r["octets_d_images_retires"] == len(masque) + len(orpheline)
    assert r["octets"]["avant"] == avant and avant - r["octets"]["apres"] >= len(masque) + len(orpheline)
    gltf, binaire = glb_lecture.lire(chemin)
    assert len(gltf["images"]) == 2 and len(gltf["textures"]) == 2
    m = gltf["materials"][0]
    assert _octets_image(gltf, binaire, m["pbrMetallicRoughness"]["baseColorTexture"]["index"]) == couleur
    assert _octets_image(gltf, binaire, m["normalTexture"]["index"]) == relief
    assert m["normalTexture"]["scale"] == 0.5                                    # le réglage de la référence reste
    assert np.array_equal(_accesseur(chemin, 0), [[0, 0, 0], [1, 0, 0], [0, 1, 0]])
    assert np.array_equal(_accesseur(chemin, 2).reshape(-1), [0, 1, 2])
    assert not list(tmp_path.glob("*.provisoire.glb"))


def test_les_copies_exactes_d_une_image_n_en_font_qu_une(tmp_path):
    couleur, relief = _image(1), _image(2)
    # Comme la lanterne du 21/11 : les images affichées (indices 2 et 3) sont des copies des images 0 et 1,
    # que plus aucun matériau ne désigne. Une troisième texture désigne encore la copie de la couleur.
    chemin = _glb(tmp_path / "copies.glb", [couleur, relief, couleur, relief],
                  [{"source": 0}, {"source": 1}, {"source": 2}, {"source": 3}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 2}}, "normalTexture": {"index": 3},
                    "emissiveTexture": {"index": 0}}])
    r = fichier_allege.alleger(chemin)
    assert r["modifie"] is True
    assert sorted((c["indice"], c["copie_de"]) for c in r["copies_d_images"]) == [(2, 0), (3, 1)]
    assert r["octets_d_images_retires"] == len(couleur) + len(relief)
    gltf, binaire = glb_lecture.lire(chemin)
    assert len(gltf["images"]) == 2
    m = gltf["materials"][0]
    assert _octets_image(gltf, binaire, m["pbrMetallicRoughness"]["baseColorTexture"]["index"]) == couleur
    assert _octets_image(gltf, binaire, m["emissiveTexture"]["index"]) == couleur
    assert _octets_image(gltf, binaire, m["normalTexture"]["index"]) == relief


def test_une_texture_designee_dans_une_extension_ou_des_extras_est_gardee(tmp_path):
    couleur, transmission, ecoulement, morte = _image(1), _image(2), _image(3), _image(4)
    materiau = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "extensions": {"KHR_materials_transmission": {"transmissionFactor": 1.0,
                                                              "transmissionTexture": {"index": 1}}},
                "extras": {"aurora": {"masqueTexture": {"index": 2}}}}
    chemin = _glb(tmp_path / "ext.glb", [couleur, transmission, ecoulement, morte],
                  [{"source": 0}, {"source": 1}, {"source": 2}, {"source": 3}], [materiau],
                  extensions=["KHR_materials_transmission"])
    r = fichier_allege.alleger(chemin)
    assert [t["indice"] for t in r["textures_retirees"]] == [3] and [i["indice"] for i in r["images_retirees"]] == [3]
    gltf, binaire = glb_lecture.lire(chemin)
    m = gltf["materials"][0]
    assert _octets_image(gltf, binaire, m["extensions"]["KHR_materials_transmission"]["transmissionTexture"]["index"]) == transmission
    assert _octets_image(gltf, binaire, m["extras"]["aurora"]["masqueTexture"]["index"]) == ecoulement


def test_la_source_d_une_extension_de_texture_garde_son_image(tmp_path):
    repli, compressee, morte = _image(1), _image(2), _image(3)
    textures = [{"source": 0, "extensions": {"KHR_texture_basisu": {"source": 1}}}]
    chemin = _glb(tmp_path / "basisu.glb", [repli, compressee, morte], textures,
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}], extensions=["KHR_texture_basisu"])
    r = fichier_allege.alleger(chemin)
    assert [i["indice"] for i in r["images_retirees"]] == [2]
    gltf, _ = glb_lecture.lire(chemin)
    assert gltf["textures"][0]["source"] == 0 and gltf["textures"][0]["extensions"]["KHR_texture_basisu"]["source"] == 1


def test_un_fichier_sans_poids_mort_n_est_pas_recrit(tmp_path):
    chemin = _glb(tmp_path / "propre.glb", [_image(1)], [{"source": 0}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}])
    octets = chemin.read_bytes()
    r = fichier_allege.alleger(chemin)
    assert r["modifie"] is False and "rien à retirer" in r["motif"]
    assert chemin.read_bytes() == octets


def test_la_sortie_separee_laisse_l_entree_intacte(tmp_path):
    chemin = _glb(tmp_path / "entree.glb", [_image(1), _image(2)], [{"source": 0}, {"source": 1}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}])
    octets = chemin.read_bytes()
    r = fichier_allege.alleger(chemin, tmp_path / "sortie.glb")
    assert r["modifie"] is True and (tmp_path / "sortie.glb").is_file()
    assert chemin.read_bytes() == octets
    assert (tmp_path / "sortie.glb").stat().st_size < len(octets)


def test_un_fichier_tout_a_fait_sans_texture_utile_reste_valide(tmp_path):
    # Aucune texture n'est désignée : toutes partent, et les listes vides (interdites en glTF) disparaissent.
    chemin = _glb(tmp_path / "nu.glb", [_image(1)], [{"source": 0}], [{"pbrMetallicRoughness": {"metallicFactor": 0.0}}])
    r = fichier_allege.alleger(chemin)
    assert r["modifie"] is True
    gltf, _ = glb_lecture.lire(chemin)
    assert "images" not in gltf and "textures" not in gltf
    assert np.array_equal(_accesseur(chemin, 1), [[0, 0], [1, 0], [0, 1]])


def test_les_refus_sont_motives_sans_exception(tmp_path):
    assert "GLB existant" in fichier_allege.alleger(tmp_path / "absent.glb")["motif"]
    casse = tmp_path / "casse.glb"
    casse.write_bytes(b"pas un glb")
    assert "non lu" in fichier_allege.alleger(casse)["motif"]
    meshopt = _glb(tmp_path / "meshopt.glb", [_image(1), _image(2)], [{"source": 0}, {"source": 1}],
                   [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
                   extensions=["EXT_meshopt_compression"])
    octets = meshopt.read_bytes()
    r = fichier_allege.alleger(meshopt)
    assert r["modifie"] is False and "EXT_meshopt_compression" in r["motif"]
    assert meshopt.read_bytes() == octets


def test_l_instrument_du_juge_ne_trouve_plus_de_poids_mort(tmp_path):
    from juge_3d import fichier

    couleur, relief = _image(1), _image(2)
    chemin = _glb(tmp_path / "juge.glb", [couleur, relief, couleur, _image(5, 30000)],
                  [{"source": 0}, {"source": 1}, {"source": 2}, {"source": 3}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 2}}, "normalTexture": {"index": 1}}])
    avant = fichier.mesurer(chemin)["poids_mort"]
    assert avant["inutilises"]["images"] == 2 and avant["images_en_double"]["copies_en_trop"] == 1
    assert avant["octets_de_tampon_morts"] > 0
    assert fichier_allege.alleger(chemin)["modifie"] is True
    apres = fichier.mesurer(chemin)
    assert apres["validite"]["nombre_erreurs"] == 0
    assert apres["poids_mort"]["inutilises"]["images"] == 0 and apres["poids_mort"]["inutilises"]["textures"] == 0
    assert apres["poids_mort"]["images_en_double"]["copies_en_trop"] == 0
    assert apres["poids_mort"]["octets_de_tampon_morts"] == 0
