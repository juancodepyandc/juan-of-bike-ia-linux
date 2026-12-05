"""Substituts des extensions natives de Direct3D-V3 (`direct3d_substituts`), contre leurs définitions — sans carte.

1. Attention : égale à une attention écrite à la main, séquence par séquence (formes empaquetées de flash-attn).
2. Voxelisation : (a) le balayage réduit (marge 1) rend exactement la grille du balayage d'origine (marge
   threshold + 1 = 9) ; (b) contre un test indépendant : un voxel est marqué ssi la distance du triangle au centre
   du cube le permet (bornes inscrite/circonscrite) ; (c) une surface fermée marque une coque sans trou.
3. Bouche-trou : un cube ouvert d'une face (deux trous possibles) est refermé, orientation cohérente.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

import direct3d_substituts as ds  # noqa: E402


def _attention(q, k, v):
    import torch

    poids = torch.softmax(torch.einsum("qhd,khd->hqk", q, k) / q.shape[-1] ** 0.5, dim=-1)
    return torch.einsum("hqk,khd->qhd", poids, v)


def test_attention_varlen_empaquetee_egale_l_attention_par_sequence():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(0)
    h, c = 4, 16
    lq, lk = [5, 7, 5, 3], [3, 9, 3, 4]                 # deux séquences de même couple de longueurs
    cq = torch.tensor([0] + np.cumsum(lq).tolist(), dtype=torch.int32)
    ck = torch.tensor([0] + np.cumsum(lk).tolist(), dtype=torch.int32)
    q = torch.randn(sum(lq), h, c, generator=g)
    kv = torch.randn(sum(lk), 2, h, c, generator=g)
    o = ds.flash_attn_varlen_kvpacked_func(q, kv, cq, ck, max(lq), max(lk))
    for i in range(len(lq)):
        a, b, x, y = cq[i], cq[i + 1], ck[i], ck[i + 1]
        assert torch.allclose(o[a:b], _attention(q[a:b], kv[x:y, 0], kv[x:y, 1]), atol=1e-5)
    qkv = torch.randn(sum(lq), 3, h, c, generator=g)
    o = ds.flash_attn_varlen_qkvpacked_func(qkv, cq, max(lq))
    for i in range(len(lq)):
        a, b = cq[i], cq[i + 1]
        assert torch.allclose(o[a:b], _attention(qkv[a:b, 0], qkv[a:b, 1], qkv[a:b, 2]), atol=1e-5)
    lot = torch.randn(3, 6, 3, h, c, generator=g)
    o = ds.flash_attn_qkvpacked_func(lot)
    for i in range(3):
        assert torch.allclose(o[i], _attention(lot[i, :, 0], lot[i, :, 1], lot[i, :, 2]), atol=1e-5)


def _soupe(n, graine):
    rng = np.random.default_rng(graine)
    centres = rng.uniform(-0.4, 0.4, size=(n, 1, 3))
    tri = (centres + rng.normal(scale=0.03, size=(n, 3, 3))).astype(np.float32)
    return tri.reshape(-1, 3), np.arange(3 * n).reshape(-1, 3)


@pytest.mark.parametrize("graine", [0, 1, 2])
def test_le_balayage_reduit_rend_la_grille_du_balayage_d_origine(graine):
    s, f = _soupe(300, graine)
    dim = 64
    assert np.array_equal(ds.voxeliser(s, f, dim, marge=1), ds.voxeliser(s, f, dim, marge=9))


def _grands_triangles(n, graine):
    rng = np.random.default_rng(graine)
    tri = rng.uniform(-0.48, 0.48, size=(n, 3, 3)).astype(np.float32)
    tri[0, 2] = tri[0, 0] + (tri[0, 1] - tri[0, 0]) * 0.5                  # un triangle dégénéré (aire nulle)
    return tri.reshape(-1, 3), np.arange(3 * n).reshape(-1, 3)


@pytest.mark.parametrize("graine", [0, 1])
def test_la_bande_du_plan_rend_la_grille_de_la_boite_entiere(graine):
    """Grands triangles quelconques (ceux d'un trou refermé) : parcourir seulement la bande que le plan traverse
    rend exactement la grille du parcours de toute la boîte."""
    s, f = _grands_triangles(12, graine)
    for dim in (33, 64):
        assert np.array_equal(ds.voxeliser(s, f, dim), ds.voxeliser(s, f, dim, boite=True))
    s, f = _soupe(300, graine)
    assert np.array_equal(ds.voxeliser(s, f, 64), ds.voxeliser(s, f, 64, boite=True))


def _distance_point_triangle(p, a, b, c):
    import trimesh

    return float(np.linalg.norm(trimesh.triangles.closest_point(np.array([[a, b, c]]), p[None])[0] - p))


def test_la_voxelisation_respecte_les_bornes_geometriques():
    s, f = _soupe(40, 3)
    dim = 48
    g = ds.voxeliser(s, f, dim).reshape(dim, dim, dim)
    h = 0.5 / (dim - 1)
    rng = np.random.default_rng(4)
    indices = rng.integers(0, dim, size=(4000, 3))
    for i, j, k in indices:
        centre = np.array([i, j, k]) / (dim - 1) - 0.5 + h
        d = min(_distance_point_triangle(centre, *s[t]) for t in f)
        if d < h * 0.999:                 # la sphère inscrite touche un triangle : le cube le coupe
            assert g[i, j, k]
        if d > h * np.sqrt(3) * 1.001:    # hors de la sphère circonscrite : le cube ne le coupe pas
            assert not g[i, j, k]


def test_une_sphere_fermee_marque_une_coque_etanche():
    import trimesh
    from scipy import ndimage

    m = trimesh.creation.icosphere(subdivisions=4, radius=0.3)
    dim = 64
    g = ds.voxeliser(m.vertices, m.faces, dim).reshape(dim, dim, dim)
    exterieur, n = ndimage.label(~g)
    assert n == 2                                    # l'extérieur et l'intérieur, séparés par la coque


def test_le_bouche_trou_referme_un_cube_ouvert():
    torch = pytest.importorskip("torch")
    import trimesh

    m = trimesh.creation.box(extents=(1, 1, 1))
    faces = torch.tensor(m.faces[2:], dtype=torch.int64)          # une face carrée retirée (deux triangles)
    sommets = torch.tensor(m.vertices, dtype=torch.float32)
    sys.modules.setdefault("cudavoxelize", type(sys)("cudavoxelize"))
    ds.installer(modules_a_importer=())
    import importlib.util

    chemin = Path.home() / ".local/share/auroraia/external/Direct3D-V3/direct3d/utils/fill_holes.py"
    if not chemin.is_file():
        pytest.skip("code Direct3D-V3 absent")
    spec = importlib.util.spec_from_file_location("d3d_fill_holes", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ferme = module.fill_holes_torch(sommets, faces).numpy()
    r = trimesh.Trimesh(m.vertices, ferme, process=False)
    assert r.is_watertight and r.is_winding_consistent
    assert abs(abs(r.volume) - 1.0) < 1e-6


def test_les_reperes_releves_placent_la_surface_dans_les_pieces_occupees():
    """La transformation relevée par le moteur (u = (x − centre) × facteur) est celle de la grille : chaque sommet
    transformé tombe dans une pièce occupée, et l'inverse rend les sommets d'origine."""
    torch = pytest.importorskip("torch")
    import trimesh

    racine = Path.home() / ".local/share/auroraia/external/Direct3D-V3"
    if not (racine / "direct3d").is_dir():
        pytest.skip("code Direct3D-V3 absent")
    sys.path.insert(0, str(racine))
    ds.installer(modules_a_importer=())
    import direct3d.utils.voxelization as vox
    import direct3d_moteur as dm

    m = trimesh.creation.box(extents=(0.8, 0.3, 0.5)).subdivide().subdivide()
    m.apply_translation((1.0, -2.0, 0.25))
    v = torch.tensor(m.vertices, dtype=torch.float32)
    f = torch.tensor(m.faces, dtype=torch.int32)
    d_patches, d_vox = vox.mesh_patches, vox.voxelize
    try:
        reperes = dm.suivre_les_reperes(vox)
        for max_tokens in (10 ** 9, 60):                       # sans réduction, puis échelle réduite par les jetons
            reperes.clear()
            coords = vox.mesh_patches(v, f, 128, 8, max_tokens)
            centre, facteur = reperes[0]
            u = (m.vertices - centre) * facteur
            pieces = np.floor((u + 0.5) * 127).astype(int) // 8
            occupees = {tuple(c) for c in coords[:, 1:].tolist()}
            assert all(tuple(p) in occupees for p in pieces)
            assert np.allclose(u / facteur + centre, m.vertices, atol=1e-12)
            if max_tokens == 60:
                assert len(coords) <= 60 and np.ptp(u, axis=0).max() < 0.95 * 0.99
    finally:
        vox.mesh_patches, vox.voxelize = d_patches, d_vox


def test_le_mlp_par_blocs_rend_la_sortie_d_un_seul_passage():
    torch = pytest.importorskip("torch")
    import direct3d_moteur as dm

    class MLP(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.fc1, self.fc2, self.gelu = torch.nn.Linear(16, 64), torch.nn.Linear(64, 16), torch.nn.GELU()

        def forward(self, x):
            return self.fc2(self.gelu(self.fc1(x)))

    torch.manual_seed(1)
    m, x = MLP(), torch.randn(1000, 16)
    attendu = m(x)
    dm.mlp_par_blocs(MLP, 128)
    assert torch.allclose(m(x), attendu, atol=1e-6) and m(x[:100]).shape == (100, 16)


def test_l_attention_par_petits_paquets_rend_la_meme_sortie(monkeypatch):
    monkeypatch.setattr(ds, "JETONS_PAR_PAQUET", 8)          # force plusieurs paquets par couple de longueurs
    test_attention_varlen_empaquetee_egale_l_attention_par_sequence()


def test_la_boucle_aux_sauts_sur_le_processeur_rend_la_sortie_du_dit_creux_d_origine():
    torch = pytest.importorskip("torch")
    racine = Path.home() / ".local/share/auroraia/external/Direct3D-V3"
    if not (racine / "direct3d").is_dir():
        pytest.skip("code Direct3D-V3 absent")
    sys.path.insert(0, str(racine))
    ds.installer()
    import direct3d.models.sparse_dit as sd
    import direct3d_moteur as dm

    torch.manual_seed(0)
    dit = sd.SparseDiT(in_channels=1, hidden_size=64, context_dim=32, depth=5, num_heads=4, patch_size=2,
                       decoder_hidden_size=8, num_decoder_blocks=1, window_size=4, shift_window=2, time_factor=1000,
                       qk_norm=True, qkv_bias=False).eval()
    pieces = torch.unique(torch.randint(0, 8, (60, 3)), dim=0)
    index = torch.cat([torch.zeros(len(pieces), 1, dtype=torch.int64), pieces], dim=1).int()
    x = torch.randn(len(index), 8)
    t, cond = torch.rand(1), torch.randn(1, 6, 32)
    d_forward = sd.SparseDiT.forward
    try:
        with torch.no_grad():
            attendu = dit(x, index, [slice(0, len(index))], t, cond)
            dm.sauts_sur_le_processeur(sd.SparseDiT)
            obtenu = dit(x, index, [slice(0, len(index))], t, cond)
    finally:
        sd.SparseDiT.forward = d_forward
    assert torch.allclose(obtenu, attendu, atol=1e-6)


@pytest.mark.parametrize("groupe", [1, 2, 3])
def test_l_attention_tete_par_tete_rend_la_sortie_d_origine(groupe):
    torch = pytest.importorskip("torch")
    racine = Path.home() / ".local/share/auroraia/external/Direct3D-V3"
    if not (racine / "direct3d").is_dir():
        pytest.skip("code Direct3D-V3 absent")
    sys.path.insert(0, str(racine))
    ds.installer()
    import direct3d.models.sparse_atten as sa
    import direct3d_moteur as dm

    torch.manual_seed(3)
    module = sa.Attention(192, 8, qkv_bias=True, qk_norm=True, norm_layer=sa.RMSNorm
                          if hasattr(sa, "RMSNorm") else torch.nn.LayerNorm).eval()
    pieces = torch.unique(torch.randint(0, 12, (150, 3)), dim=0)
    index = torch.cat([torch.zeros(len(pieces), 1, dtype=torch.int64), pieces], dim=1).int()
    x = torch.randn(len(index), 192)
    cache = (sa.calc_window_partition(index, 4, 0), sa.calc_window_partition(index, 4, 2))
    d_forward = sa.Attention.forward
    try:
        with torch.no_grad():
            attendu = module(x, index, 4, cache)
            dm.attention_par_tetes(sa.Attention, groupe)
            obtenu = module(x, index, 4, cache)
    finally:
        sa.Attention.forward = d_forward
    assert torch.allclose(obtenu, attendu, atol=1e-5)


def test_fermeture_et_volume_rejoint_trimesh():
    import trimesh

    import direct3d_moteur as dm

    m = trimesh.creation.icosphere(subdivisions=3, radius=0.5)
    e = dm.fermeture_et_volume(m.vertices, m.faces, bloc=100)
    assert e["volume_ferme"] and abs(e["volume"] - m.volume) < 1e-9
    e = dm.fermeture_et_volume(m.vertices, m.faces[:, ::-1])
    assert e["volume_ferme"] and abs(e["volume"] + m.volume) < 1e-9
    assert not dm.fermeture_et_volume(m.vertices, m.faces[1:])["volume_ferme"]
    f = m.faces.copy()
    f[0] = f[0, ::-1]                                              # une face retournée : orientation incohérente
    assert not dm.fermeture_et_volume(m.vertices, f)["volume_ferme"]
