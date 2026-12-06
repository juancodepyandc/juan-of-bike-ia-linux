"""Rétro-conception : un maillage ou un scan bruité redevient une CAO exacte (plans, cylindres) cotée et validée."""
from __future__ import annotations

import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("OCP")
pytest.importorskip("skimage")
b3d = pytest.importorskip("build123d")

from application import engineering_formats as fmt  # noqa: E402
from application import engineering_reconstruction as rc  # noqa: E402


@pytest.fixture(scope="module")
def platine(tmp_path_factory):
    """Pièce de référence : platine 80×50×8, coins R6, 4 perçages Ø6,6, une lumière de 8, un perçage transverse Ø4."""
    with b3d.BuildPart() as bp:
        with b3d.BuildSketch():
            b3d.RectangleRounded(80, 50, 6)
            with b3d.Locations((-30, -17), (30, -17), (-30, 17), (30, 17)):
                b3d.Circle(3.3, mode=b3d.Mode.SUBTRACT)
            b3d.SlotCenterToCenter(20, 8, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=8)
        with b3d.Locations(b3d.Location((0, 0, 4), (0, 90, 0))):
            b3d.Cylinder(2, 100, mode=b3d.Mode.SUBTRACT)
    d = tmp_path_factory.mktemp("platine")
    stl = d / "platine.stl"
    b3d.export_stl(bp.part, str(stl), tolerance=0.01, angular_tolerance=0.1)
    return trimesh.load(stl), stl


def _diametres(r):
    return sorted(round(h["diametre_mm"], 1) for h in r["cotes"]["percages"])


def test_maillage_redevient_extrusion_exacte(platine, tmp_path):
    ref, stl = platine
    r = rc.retro_concevoir(stl, sortie=tmp_path)
    assert r["exacte"] and r["reconstruction"]["strategie"] == "extrusion"
    # la vraie topologie : 6 faces planes + 2 flancs de lumière, 4 congés + 4 perçages + 2 bouts de lumière + transverse
    assert r["faces"]["planes"] == 8 and r["faces"]["cylindres"] == 12
    relu = fmt.importer(r["step"])[0]["maillage"]
    e = rc.ecart(ref, relu)
    assert e["max_mm"] < 0.05 and e["volume_pct"] < 0.05
    assert _diametres(r) == [4.0, 6.6, 6.6, 6.6, 6.6, 8.0, 8.0]


def test_scan_bruite_redevient_la_meme_piece(platine, tmp_path):
    ref, _ = platine
    pts, _ = trimesh.sample.sample_surface_even(ref, 40000, seed=3)
    pts = pts + np.random.default_rng(0).normal(0, 0.02, pts.shape)        # bruit de mesure de 20 µm
    scan = tmp_path / "scan.xyz"
    np.savetxt(scan, pts)
    r = rc.retro_concevoir(scan, sortie=tmp_path)
    assert r["exacte"], r["essais"]
    relu = fmt.importer(r["step"])[0]["maillage"]
    e = rc.ecart(ref, relu)
    # la pièce d'origine, que le scan ne connaît pas, est retrouvée à mieux que 0,2 mm partout
    assert e["max_mm"] < 0.2 and e["moyen_mm"] < 0.02 and e["volume_pct"] < 0.2
    assert r["faces"]["planes"] == 8 and r["faces"]["cylindres"] == 12
    assert _diametres(r) == [4.0, 6.6, 6.6, 6.6, 6.6, 8.0, 8.0]
    assert np.allclose(sorted(r["cotes"]["encombrement_mm"]), [8, 50, 80], atol=0.3)


def test_forme_libre_reste_un_solide_a_facettes_honnete(tmp_path):
    m = trimesh.creation.icosphere(subdivisions=3, radius=20)
    m.vertices *= 1 + 0.15 * np.sin(3 * m.vertices[:, [0]] / 20)        # forme libre : ni extrusion ni primitives
    stl = tmp_path / "libre.stl"
    m.export(stl)
    r = rc.retro_concevoir(stl, sortie=tmp_path)
    assert not r["exacte"] and r["reconstruction"]["strategie"] == "facettes"
    relu = fmt.importer(r["step"])[0]["maillage"]
    assert abs(relu.volume - m.volume) / m.volume < 0.01


@pytest.fixture(scope="module")
def arbre(tmp_path_factory):
    """Pièce tournée : collerette Ø40 × 6, arbre Ø16 × 30, congé R2 au raccord, chanfrein 1 mm en bout."""
    with b3d.BuildPart() as bp:
        b3d.Cylinder(20, 6, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
        with b3d.Locations((0, 0, 6)):
            b3d.Cylinder(8, 30, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
        raccord = bp.edges().filter_by(b3d.GeomType.CIRCLE).group_by(b3d.Axis.Z)[1].sort_by(b3d.SortBy.RADIUS)[0:1]
        b3d.fillet(raccord, 2)
        b3d.chamfer(bp.edges().group_by(b3d.Axis.Z)[-1], 1)
    d = tmp_path_factory.mktemp("arbre")
    stl = d / "arbre.stl"
    b3d.export_stl(bp.part, str(stl), tolerance=0.01, angular_tolerance=0.1)
    return trimesh.load(stl), stl


@pytest.mark.parametrize("source", ["maillage", "scan"])
def test_piece_tournee_redevient_une_revolution_exacte(arbre, tmp_path, source):
    ref, stl = arbre
    entree = stl
    if source == "scan":
        pts, _ = trimesh.sample.sample_surface_even(ref, 40000, seed=3)
        entree = tmp_path / "scan.xyz"
        np.savetxt(entree, pts + np.random.default_rng(0).normal(0, 0.02, pts.shape))
    r = rc.retro_concevoir(entree, sortie=tmp_path)
    assert r["exacte"] and r["reconstruction"]["strategie"] == "revolution", r["essais"]
    # 3 plans, 2 cylindres, le tore du congé et le cône du chanfrein
    assert r["faces"]["faces"] == 7 and r["faces"]["planes"] == 3 and r["faces"]["cylindres"] == 2
    e = rc.ecart(ref, fmt.importer(r["step"])[0]["maillage"])
    assert e["max_mm"] < (0.05 if source == "maillage" else 0.2) and e["volume_pct"] < 0.3
