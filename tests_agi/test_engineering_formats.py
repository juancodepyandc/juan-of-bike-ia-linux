"""Échange de modèles 3D : écriture, relecture et aller-retour sans écart dans chaque format."""
from __future__ import annotations

import json
import struct

import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("OCP")
pytest.importorskip("pxr")

from application import engineering_formats as fmt  # noqa: E402


def _objets():
    return [fmt.objet("boite", trimesh.creation.box((40, 30, 20)), (0.8, 0.2, 0.2), "PETG"),
            fmt.objet("arbre", trimesh.creation.cylinder(5, 60, sections=64).apply_translation((50, 0, 0)), (0.6, 0.6, 0.65), "acier")]


def test_aller_retour_sans_ecart_dans_chaque_format(tmp_path):
    r = fmt.aller_retour(_objets(), tmp_path)
    assert set(r["formats"]) == set(fmt.FORMATS_ECRITURE)
    for f, v in r["formats"].items():
        attendu = 1 if f in ("stl", "ply") else 2           # STL et PLY n'ont pas de notion de pièce
        assert v["pieces_relues"] == attendu, f
        assert v["ecart_volume_pct"] < 1e-3, f
        assert v["ecart_boite_mm"] < 1e-3, f


def test_step_rend_des_faces_planes_exactes_noms_et_couleurs(tmp_path):
    bilan = fmt.ecrire_step(_objets(), tmp_path / "a.step")
    assert bilan["boite"] == {"faces": 6, "planes": 6, "cylindres": 0}     # 12 triangles fusionnés en 6 faces planes
    assert bilan["arbre"]["faces"] < 64 * 4                                   # les triangles coplanaires sont fusionnés
    relu = {o["nom"]: o for o in fmt.importer(tmp_path / "a.step")}
    assert set(relu) == {"boite", "arbre"}
    assert np.allclose(relu["boite"]["couleur"], (0.8, 0.2, 0.2), atol=0.01)
    assert relu["boite"]["maillage"].is_watertight
    assert abs(relu["boite"]["maillage"].volume - 40 * 30 * 20) < 1e-6


def test_gltf_en_metres_y_vers_le_haut(tmp_path):
    fmt.exporter(_objets()[:1], tmp_path, ("glb",))
    raw = (tmp_path / "assemblage.glb").read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]])
    acc = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    # boîte de 40 × 30 × 20 mm (x, y, z Aurora) → 0,04 × 0,02 × 0,03 m (x, y haut, z)
    assert np.allclose(np.array(acc["max"]) - np.array(acc["min"]), [0.04, 0.02, 0.03], atol=1e-6)


def test_usd_unite_et_axe(tmp_path):
    from pxr import Usd, UsdGeom
    fmt.exporter(_objets(), tmp_path, ("usda",))
    st = Usd.Stage.Open(str(tmp_path / "assemblage.usda"))
    assert UsdGeom.GetStageMetersPerUnit(st) == pytest.approx(0.001)
    assert UsdGeom.GetStageUpAxis(st) == UsdGeom.Tokens.z


def test_trois_mf_garde_une_piece_par_objet(tmp_path):
    fmt.exporter(_objets(), tmp_path, ("3mf",))
    relu = fmt.importer(tmp_path / "assemblage.3mf")
    assert sorted(round(abs(o["maillage"].volume)) for o in relu) == sorted(round(abs(o["maillage"].volume)) for o in _objets())
