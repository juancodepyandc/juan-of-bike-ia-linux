"""Le transfert des textures d'un modèle vers son fichier animé ne recopie pas une image que la cible porte déjà.

Mesuré le 21/11/2026 : chaque transfert ajoutait au tampon de la cible une copie des images de la source ; un
personnage animé de 156 Mo en portait neuf copies (75 Mo).
"""
from __future__ import annotations

import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pbr_cartography  # noqa: E402
from monde import glb_lecture  # noqa: E402
from test_fichier_allege import _glb, _image, _octets_image  # noqa: E402


def _materiau(couleur: int, matiere: int, relief: int) -> dict:
    return {"pbrMetallicRoughness": {"baseColorTexture": {"index": couleur},
                                     "metallicRoughnessTexture": {"index": matiere}},
            "normalTexture": {"index": relief}}


def _images_du_materiau(chemin: Path) -> dict[str, bytes]:
    gltf, binaire = glb_lecture.lire(chemin)
    m = gltf["materials"][0]
    return {"couleur": _octets_image(gltf, binaire, m["pbrMetallicRoughness"]["baseColorTexture"]["index"]),
            "matiere": _octets_image(gltf, binaire, m["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"]),
            "relief": _octets_image(gltf, binaire, m["normalTexture"]["index"]),
            "occlusion": _octets_image(gltf, binaire, m["occlusionTexture"]["index"])}


def test_une_cible_qui_porte_deja_les_images_n_en_recoit_aucune_copie(tmp_path):
    couleur, matiere, relief = _image(1, 20000), _image(2, 20000), _image(3, 20000)
    textures = [{"source": 0}, {"source": 1}, {"source": 2}]
    source = _glb(tmp_path / "source.glb", [couleur, matiere, relief], textures, [_materiau(0, 1, 2)])
    cible = _glb(tmp_path / "cible.glb", [couleur, matiere, relief], [dict(t) for t in textures], [_materiau(0, 1, 2)])
    taille = cible.stat().st_size
    for _ in range(3):                                  # le pipeline appelle le transfert plusieurs fois
        assert pbr_cartography.transfer_pbr_from_source_glb(source, cible) is True
    gltf, _ = glb_lecture.lire(cible)
    assert len(gltf["images"]) == 3 and len(gltf["textures"]) == 3
    assert cible.stat().st_size <= taille + 512          # le JSON change un peu, aucun octet d'image n'est ajouté
    assert _images_du_materiau(cible) == {"couleur": couleur, "matiere": matiere, "relief": relief,
                                          "occlusion": matiere}


def test_une_image_nouvelle_est_ajoutee_une_seule_fois(tmp_path):
    couleur, matiere, relief, autre = _image(1, 20000), _image(2, 20000), _image(3, 20000), _image(9, 20000)
    source = _glb(tmp_path / "source.glb", [autre, matiere, relief], [{"source": 0}, {"source": 1}, {"source": 2}],
                  [_materiau(0, 1, 2)])
    cible = _glb(tmp_path / "cible.glb", [couleur, matiere, relief], [{"source": 0}, {"source": 1}, {"source": 2}],
                 [_materiau(0, 1, 2)])
    assert pbr_cartography.transfer_pbr_from_source_glb(source, cible) is True
    assert pbr_cartography.transfer_pbr_from_source_glb(source, cible) is True
    gltf, _ = glb_lecture.lire(cible)
    assert len(gltf["images"]) == 4                      # l'ancienne couleur reste (retirée à la livraison), la nouvelle une fois
    assert _images_du_materiau(cible)["couleur"] == autre and _images_du_materiau(cible)["relief"] == relief
