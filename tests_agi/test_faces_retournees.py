"""faces_retournees : une plaque de coque mince retournée prend la couleur de l'autre feuillet."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path

import numpy as np

import faces_retournees as fr

_spec = importlib.util.spec_from_file_location("_fab_texture", Path(__file__).with_name("test_juge_3d_texture.py"))
_fab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fab)

COTE = 128
ROUGE, VERT, BLEU, GRIS, MOTIF = (200, 30, 30), (30, 180, 60), (30, 40, 200), (120, 120, 120), (230, 200, 90)


def _image() -> np.ndarray:
    """Atlas : u par quarts sur la moitié haute (feuillet extérieur A, B ; intérieur A, B), écran en bas."""
    img = np.zeros((COTE, COTE, 4), np.uint8)
    img[..., 3] = 255
    q = COTE // 4
    img[:COTE // 2, 0:q, :3] = MOTIF        # extérieur A, bien orienté : la couleur de dehors
    img[:COTE // 2, q:2 * q, :3] = ROUGE    # extérieur B, retourné : la couleur du dedans
    img[:COTE // 2, 2 * q:3 * q, :3] = BLEU  # intérieur A, bien orienté (vers le dedans)
    img[:COTE // 2, 3 * q:, :3] = VERT      # intérieur B, retourné : il porte la couleur de dehors
    img[COTE // 2:, :, :3] = GRIS
    return img


def _scene(chemin: Path) -> Path:
    e = 0.004  # épaisseur de la coque
    prims = []
    # Feuillet extérieur (z = e) : A tourné vers +Z (dehors), B tourné vers -Z (retourné).
    prims.append(_fab._primitive(*_fab._plan(0.5, 1.0, u=(0.0, 0.25), v=(0.0, 0.5), n=8, origine=(0, 0, e))))
    prims.append(_fab._primitive(*_fab._plan(0.5, 1.0, u=(0.25, 0.5), v=(0.0, 0.5), n=8, origine=(0.5, 0, e),
                                             dos=True)))
    # Feuillet intérieur (z = 0) : A vers -Z (dedans), B vers +Z.
    prims.append(_fab._primitive(*_fab._plan(0.5, 1.0, u=(0.5, 0.75), v=(0.0, 0.5), n=8, origine=(0, 0, 0),
                                             dos=True)))
    prims.append(_fab._primitive(*_fab._plan(0.5, 1.0, u=(0.75, 1.0), v=(0.0, 0.5), n=8, origine=(0.5, 0, 0))))
    # Écran derrière la coque, plus grand qu'elle : le dedans n'est pas visible de l'extérieur.
    prims.append(_fab._primitive(*_fab._plan(1.6, 1.6, u=(0.0, 1.0), v=(0.5, 1.0), n=8,
                                             origine=(-0.3, -0.3, -0.3), dos=True)))
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0}}
    return _fab._glb(chemin, prims, materiaux=[mat], images=[_image()])


def _atlas(chemin: Path) -> np.ndarray:
    from monde import glb_lecture
    from PIL import Image

    gltf, binaire = glb_lecture.lire(chemin)
    v = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
    d = v.get("byteOffset", 0)
    return np.asarray(Image.open(io.BytesIO(bytes(binaire[d:d + v["byteLength"]]))).convert("RGB"))


def test_la_plaque_retournee_prend_la_couleur_de_dehors(tmp_path):
    entree = _scene(tmp_path / "e.glb")
    r = fr.reparer(entree, tmp_path / "s.glb", resolution=512)
    assert r.get("ecrit"), r
    avant, apres = _atlas(entree), _atlas(tmp_path / "s.glb")
    q, m = COTE // 4, COTE // 32
    zone = (slice(m, COTE // 2 - m), slice(q + m, 2 * q - m))  # intérieur de l'extérieur B
    ecart = np.abs(apres[zone].astype(int) - np.array(VERT)).sum(axis=2)
    assert np.median(ecart) < 10, r
    # Le feuillet extérieur bien orienté, l'écran et le feuillet intérieur bien orienté ne changent pas.
    for zone in ((slice(m, COTE // 2 - m), slice(m, q - m)), (slice(m, COTE // 2 - m), slice(2 * q + m, 3 * q - m)),
                 (slice(COTE // 2 + m, COTE - m), slice(m, COTE - m))):
        assert np.array_equal(apres[zone], avant[zone])


def test_rien_a_reparer_sur_une_coque_bien_orientee(tmp_path):
    prims = [_fab._primitive(*_fab._plan(1.0, 1.0, u=(0.0, 0.25), v=(0.0, 0.5), n=4, origine=(0, 0, 0.004))),
             _fab._primitive(*_fab._plan(1.0, 1.0, u=(0.5, 0.75), v=(0.0, 0.5), n=4, origine=(0, 0, 0), dos=True))]
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0}}
    entree = _fab._glb(tmp_path / "e.glb", prims, materiaux=[mat], images=[_image()])
    r = fr.reparer(entree, tmp_path / "s.glb", resolution=256)
    assert not r.get("ecrit")


def test_le_juge_mesure_les_taches_sans_ecrire(tmp_path):
    from juge_3d import envers

    entree = _scene(tmp_path / "e.glb")
    m = envers.mesurer(entree, resolution=512)
    assert m["mesurable"] and m["part_aire_vue_retournee"] > 0
    assert m["ecart_couleur_delta_e"]["part_perceptible"] > 0.9
    assert not (tmp_path / "s.glb").exists()


def test_etape_du_pipeline(tmp_path, monkeypatch):
    import aurora_3d_pipeline as pipe

    entree = _scene(tmp_path / "e.glb")
    monkeypatch.setattr(pipe, "_a_une_texture_image", lambda chemin: True)
    audit: list = []
    sortie = pipe._reparer_les_faces_retournees(str(entree), run_id="r", output_dir=tmp_path / "r", audit=audit)
    assert audit[-1]["stage"] == "faces_retournees" and audit[-1]["applique"], audit
    assert Path(sortie).is_file() and sortie != str(entree)
    monkeypatch.setenv("AURORA_FACES_RETOURNEES", "0")
    assert pipe._reparer_les_faces_retournees(str(entree), run_id="r", output_dir=tmp_path / "r",
                                              audit=audit) == str(entree)
