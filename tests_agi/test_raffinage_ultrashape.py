"""Adaptateur UltraShape (`raffinage_ultrashape`) : commande, motifs, aucun repli silencieux — sans carte.

Le moteur réel tourne dans son environnement à part ; ici un faux lanceur joue son rôle (il écrit ou non le GLB
et le rapport), pour vérifier que l'adaptateur rend un candidat seulement quand le moteur a réellement réussi et
dit son motif dans tous les autres cas. Les substituts exacts du moteur (attention, extraction) sont vérifiés à part
contre leurs références.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import raffinage_ultrashape as ru  # noqa: E402


def _image(chemin: Path, alpha: bool = True) -> Path:
    from PIL import Image

    im = np.zeros((32, 32, 4 if alpha else 3), np.uint8)
    im[8:24, 8:24] = 200
    Image.fromarray(im, "RGBA" if alpha else "RGB").save(chemin)
    return chemin


@pytest.fixture()
def environnement(tmp_path, monkeypatch):
    racine = tmp_path / "UltraShape-1.0"
    (racine / "ultrashape").mkdir(parents=True)
    (racine / "configs").mkdir()
    (racine / "configs" / "infer_dit_refine.yaml").write_text("model: {}\n")
    python = tmp_path / "env" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    poids = tmp_path / "ultrashape_v1.pt"
    poids.write_bytes(b"0")
    monkeypatch.setattr(ru, "RACINE", racine)
    monkeypatch.setattr(ru, "PYTHON", python)
    monkeypatch.setenv("AURORA_ULTRASHAPE_CHECKPOINT", str(poids))
    maillage = tmp_path / "grossier.glb"
    maillage.write_bytes(b"glTF")
    return tmp_path, maillage


def _faux(ecrit: bool, ok: bool, code: int = 0):
    vu = {}

    def lanceur(commande, **kw):
        vu["commande"], vu["env"] = commande, kw["env"]
        sortie = Path(commande[commande.index("--sortie") + 1])
        rapport = Path(commande[commande.index("--rapport") + 1])
        if ecrit:
            sortie.write_bytes(b"glTF-raffine")
        rapport.write_text(json.dumps({"ok": ok, **({} if ok else {"motif": "panne simulée"})}))
        return subprocess.CompletedProcess(commande, code)

    return lanceur, vu


def test_un_moteur_qui_reussit_rend_un_candidat_et_la_commande_est_hors_ligne(environnement):
    dossier, maillage = environnement
    lanceur, vu = _faux(True, True)
    r = ru.raffiner(maillage, _image(dossier / "ref.png"), dossier / "sortie", lanceur=lanceur)
    assert r["ok"] and Path(r["candidat"]).read_bytes() == b"glTF-raffine"
    assert vu["env"]["HF_HUB_OFFLINE"] == "1"
    c = vu["commande"]
    assert c[c.index("--octree-res") + 1] == "1024" and c[c.index("--steps") + 1] == "50"


@pytest.mark.parametrize("ecrit,ok,code", [(False, True, 0), (True, False, 1), (True, True, 1), (False, False, 0)])
def test_un_moteur_en_echec_est_dit_et_aucun_candidat_n_est_rendu(environnement, ecrit, ok, code):
    dossier, maillage = environnement
    lanceur, _ = _faux(ecrit, ok, code)
    r = ru.raffiner(maillage, _image(dossier / "ref.png"), dossier / "sortie", lanceur=lanceur)
    assert r["ok"] is False and r["candidat"] is None and r["motif"].startswith("moteur en échec")


def test_une_image_sans_silhouette_est_refusee_avant_la_carte(environnement):
    dossier, maillage = environnement
    lanceur, vu = _faux(True, True)
    r = ru.raffiner(maillage, _image(dossier / "ref.png", alpha=False), dossier / "sortie", lanceur=lanceur)
    assert r["ok"] is False and "silhouette" in r["motif"] and "commande" not in vu


def test_un_environnement_absent_est_dit(environnement, monkeypatch, tmp_path):
    dossier, maillage = environnement
    monkeypatch.setattr(ru, "PYTHON", tmp_path / "absent" / "python")
    r = ru.raffiner(maillage, _image(dossier / "ref.png"), dossier / "sortie", lanceur=_faux(True, True)[0])
    assert r["ok"] is False and "environnement à part absent" in r["motif"]


def test_un_delai_depasse_est_dit(environnement):
    dossier, maillage = environnement

    def lent(commande, **kw):
        raise subprocess.TimeoutExpired(commande, kw["timeout"])

    r = ru.raffiner(maillage, _image(dossier / "ref.png"), dossier / "sortie", lanceur=lent, delai_s=1)
    assert r["ok"] is False and "hors délai" in r["motif"]


def test_le_substitut_d_attention_egale_l_attention_par_sequence():
    torch = pytest.importorskip("torch")
    import ultrashape_moteur as um

    f = um.attention_varlen
    g = torch.Generator().manual_seed(0)
    h, d = 4, 16
    lq, lk = [5, 7], [3, 9]
    q = torch.randn(sum(lq), h, d, generator=g)
    k = torch.randn(sum(lk), h, d, generator=g)
    v = torch.randn(sum(lk), h, d, generator=g)
    cq = torch.tensor([0, 5, 12], dtype=torch.int32)
    ck = torch.tensor([0, 3, 12], dtype=torch.int32)
    sortie = f(q, k, v, cq, ck, 7, 9)
    for i in range(2):
        qi, ki, vi = q[cq[i]:cq[i + 1]], k[ck[i]:ck[i + 1]], v[ck[i]:ck[i + 1]]
        poids = torch.softmax(torch.einsum("qhd,khd->hqk", qi, ki) / d ** 0.5, dim=-1)
        attendu = torch.einsum("hqk,khd->qhd", poids, vi)
        assert torch.allclose(sortie[cq[i]:cq[i + 1]], attendu, atol=1e-5)


def test_l_extraction_par_tranches_rend_une_sphere_fermee_et_soudee():
    torch = pytest.importorskip("torch")
    import trimesh

    import ultrashape_moteur as um

    class Base:
        def _compute_box_stat(self, bounds, octree_resolution):
            g = [octree_resolution + 1] * 3
            return g, np.array([-bounds] * 3), np.array([2 * bounds] * 3)

    n = 150                                         # plus de deux tranches de 64 plans
    x = torch.linspace(-1, 1, n + 1)
    X, Y, Z = torch.meshgrid(x, x, x, indexing="ij")
    logits = 0.6 - torch.sqrt(X ** 2 + Y ** 2 + Z ** 2)    # positif dedans, comme les logits d'occupation
    logits[torch.sqrt(X ** 2 + Y ** 2 + Z ** 2) > 0.9] = float("nan")   # hors de la bande décodée
    v, f = um._extracteur_par_tranches(Base)().run(logits, mc_level=0.0, bounds=1.0, octree_resolution=n)
    m = trimesh.Trimesh(v, f[:, ::-1], process=False)       # même retournement que export_to_trimesh
    assert m.is_watertight                                   # plans de tranches soudés : aucune arête libre
    r = np.linalg.norm(v, axis=1)
    assert abs(np.median(r) - 0.6) < 2.0 / n
    assert abs(abs(m.volume) / (4 / 3 * np.pi * 0.6 ** 3) - 1) < 0.02


def test_l_extraction_lit_la_taille_reelle_de_la_grille_et_non_la_resolution_demandee():
    """FlashVDM rend 1 008 intervalles pour 1 024 demandés : la sphère doit rester centrée et à son rayon."""
    torch = pytest.importorskip("torch")

    import ultrashape_moteur as um

    class Base:
        def _compute_box_stat(self, bounds, octree_resolution):
            return [octree_resolution + 1] * 3, np.array([-bounds] * 3), np.array([2 * bounds] * 3)

    demande = 128
    reel = um.resolution_finale_flashvdm(demande)
    assert reel == 126 and um.resolution_finale_flashvdm(1024) == 1008 and um.resolution_finale_flashvdm(512) == 504
    x = torch.linspace(-1, 1, reel + 1)
    X, Y, Z = torch.meshgrid(x, x, x, indexing="ij")
    logits = 0.5 - torch.sqrt((X - 0.2) ** 2 + Y ** 2 + Z ** 2)
    v, _ = um._extracteur_par_tranches(Base)().run(logits, mc_level=0.0, bounds=1.0, octree_resolution=demande)
    centre = (v.max(axis=0) + v.min(axis=0)) / 2
    assert np.allclose(centre, [0.2, 0.0, 0.0], atol=0.5 / reel)
    assert np.allclose(v.max(axis=0) - v.min(axis=0), 1.0, atol=2.0 / reel)


def test_le_recalage_d_une_ancienne_sortie_egale_la_conversion_exacte():
    import ultrashape_moteur as um

    rng = np.random.default_rng(0)
    indices = rng.uniform(0, 1008, size=(50, 3))
    bmin, taille = np.array([-1.01] * 3), np.array([2.02] * 3)
    ancien = indices / 1024 * taille + bmin
    exact = um.indices_vers_boite(indices, (1009, 1009, 1009), bmin, taille)
    assert np.allclose(um.recaler_grille_supposee(ancien, 1024, 1008, bmin), exact, atol=1e-12)


def _verdict(mesures: dict, statuts: dict | None = None, exigences: dict | None = None):
    controles = [{"cle": c, "instrument": c.split(".")[0], "sens": s, "mesure": m,
                  "statut": (statuts or {}).get(c, "tenu")} for c, (s, m) in mesures.items()]
    return {"verdict": "accepte", "exigences": {"fidelite_geometrique": {
        "statut": (exigences or {}).get("fidelite_geometrique", "tenue"), "controles": controles}}}


def test_l_adoption_exige_un_progres_decisif_sans_aucun_recul():
    avant = _verdict({"verite.f_score": ("min", 0.89), "verite.f_score_2": ("min", 0.76), "aire.x": ("max", 1.0)})
    assert ru.comparer(avant, _verdict({"verite.f_score": ("min", 0.90), "verite.f_score_2": ("min", 0.80),
                                        "aire.x": ("max", 1.2)}))["adopte"]
    recul = ru.comparer(avant, _verdict({"verite.f_score": ("min", 0.95), "verite.f_score_2": ("min", 0.75),
                                         "aire.x": ("max", 1.0)}))
    assert not recul["adopte"] and any("f_score_2" in r for r in recul["raisons"])
    egal = ru.comparer(avant, avant)
    assert not egal["adopte"] and "aucune mesure décisive ne progresse" in egal["raisons"]
    perdu = ru.comparer(avant, _verdict({"verite.f_score": ("min", 0.99), "verite.f_score_2": ("min", 0.9),
                                         "aire.x": ("max", 9.0)}, {"aire.x": "non tenu"},
                                        {"fidelite_geometrique": "manquee"}))
    assert not perdu["adopte"] and len(perdu["raisons"]) >= 2
    absent = ru.comparer(avant, _verdict({"verite.f_score": ("min", 0.99)}))
    assert not absent["adopte"]


def test_le_repere_normalise_s_inverse_exactement(tmp_path):
    pytest.importorskip("torch")
    import trimesh

    import ultrashape_moteur as um

    m = trimesh.creation.box(extents=(0.8, 0.3, 0.5))
    m.apply_translation((1.0, -2.0, 0.25))
    chemin = tmp_path / "boite.glb"
    m.export(chemin)
    import glb_monde

    lu = glb_monde.maillage_monde(chemin)
    r = um._repere_normalise(lu, 0.99)
    norme = (lu.vertices - r["centre"]) * r["facteur"]
    assert abs(np.ptp(norme, axis=0).max() - 2 * 0.99) < 1e-9          # comme normalize_mesh
    retour = norme / r["facteur"] + r["centre"]                          # la transformation du moteur
    assert np.allclose(retour, lu.vertices, atol=1e-12)


def test_le_lot_du_guidage_passe_element_par_element_sans_changer_la_sortie():
    torch = pytest.importorskip("torch")
    import ultrashape_moteur as um

    class Jouet(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lin = torch.nn.Linear(8, 8)

        def forward(self, x, t, contexts, **kwargs):
            a = torch.softmax(x @ contexts["main"].transpose(1, 2), dim=-1) @ contexts["main"]
            return self.lin(a + x) * t[:, None, None] + kwargs["voxel_cond"].sum(dim=1, keepdim=True)

    torch.manual_seed(0)
    m = Jouet()
    x, t = torch.randn(2, 5, 8), torch.rand(2)
    ctx, vox = {"main": torch.randn(2, 3, 8)}, torch.randn(2, 4, 8)
    attendu = m(x, t, ctx, voxel_cond=vox, guidance_cond=None)
    um._un_element_a_la_fois(m, torch)
    assert torch.allclose(m(x, t, ctx, voxel_cond=vox, guidance_cond=None), attendu, atol=1e-6)


def test_la_boucle_aux_sauts_sur_le_processeur_rend_la_sortie_du_dit_d_origine():
    torch = pytest.importorskip("torch")
    racine = Path.home() / ".local/share/auroraia/external/UltraShape-1.0"
    if not (racine / "ultrashape").is_dir():
        pytest.skip("code UltraShape absent")
    sys.path.insert(0, str(racine))
    import ultrashape_moteur as um

    um._substituts()
    from ultrashape.models.denoisers.dit_mask import RefineDiT
    from ultrashape.utils import voxelize_from_point

    torch.manual_seed(0)
    n = 64
    dit = RefineDiT(input_size=n, in_channels=4, hidden_size=64, context_dim=32, depth=5, num_heads=4,
                    qk_norm=True, text_len=10, qkv_bias=False, num_moe_layers=2, num_experts=2, moe_top_k=1,
                    voxel_query_res=16).eval()
    _, voxels = voxelize_from_point(torch.rand(2, 2000, 3) * 2 - 1, n, resolution=16)
    x, t, ctx = torch.randn(2, n, 4), torch.rand(2), {"main": torch.randn(2, 10, 32)}
    with torch.no_grad():
        attendu = dit(x, t, ctx, voxel_cond=voxels)
        um._sauts_sur_le_processeur(dit, torch)
        um._un_element_a_la_fois(dit, torch)
        obtenu = dit(x, t, ctx, voxel_cond=voxels)
    assert torch.allclose(obtenu, attendu, atol=1e-5)


def test_le_decodage_econome_rend_la_grille_et_les_paquets_de_l_original():
    """Mêmes logits partout, et mêmes paquets passés au décodeur : pour chaque appel, la même liste
    (cellule, effectif) donnée au processeur de sélection des latents, et le même ensemble de points."""
    torch = pytest.importorskip("torch")
    racine = Path.home() / ".local/share/auroraia/external/UltraShape-1.0"
    if not (racine / "ultrashape").is_dir():
        pytest.skip("code UltraShape absent")
    sys.path.insert(0, str(racine))
    import ultrashape_moteur as um

    um._substituts()
    import ultrashape.models.autoencoders.volume_decoders as vd

    class Decodeur:
        def __init__(self):
            self.appels = []

        def set_cross_attention_processor(self, p):
            self.p = p

        def __call__(self, queries, latents):
            q = queries.reshape(-1, 3).double()
            cle = self.p.topk if isinstance(self.p.topk, bool) else (tuple(self.p.topk[0]), tuple(self.p.topk[1]))
            self.appels.append((cle, np.array(sorted(map(tuple, q.numpy().round(6))))))
            d = ((q / torch.tensor([0.55, 0.35, 0.45], dtype=torch.float64)) ** 2).sum(-1).sqrt()
            return (4.0 * (1.0 - d)).reshape(*queries.shape[:-1], 1).to(latents.dtype)

    latents = torch.zeros(1, 4, 8)
    reglages = dict(bounds=1.01, num_chunks=700, mc_level=0.0, octree_resolution=128, enable_pbar=False)
    original, econome = Decodeur(), Decodeur()
    d_appel = vd.FlashVDMVolumeDecoding.__call__
    try:
        attendu = vd.FlashVDMVolumeDecoding()(latents, original, **reglages)
        um._decodage_econome(vd, torch, np)
        obtenu = vd.FlashVDMVolumeDecoding()(latents, econome, **reglages)
    finally:
        vd.FlashVDMVolumeDecoding.__call__ = d_appel
    assert attendu.shape == obtenu.shape
    a, b = attendu.cpu().numpy(), obtenu.cpu().numpy()
    assert np.array_equal(np.isnan(a), np.isnan(b)) and np.array_equal(a[~np.isnan(a)], b[~np.isnan(b)])
    assert len(original.appels) == len(econome.appels) > 3
    for (ca, qa), (cb, qb) in zip(original.appels, econome.appels):
        assert ca == cb and qa.shape == qb.shape
    # dans un paquet, l'ordre des points d'une même cellule n'est pas fixé par l'original (tri instable) :
    # l'ensemble des points de chaque cellule, sur toute la passe, est le même
    tous_a = np.concatenate([q for c, q in original.appels if not isinstance(c, bool)])
    tous_b = np.concatenate([q for c, q in econome.appels if not isinstance(c, bool)])
    assert np.array_equal(np.array(sorted(map(tuple, tous_a))), np.array(sorted(map(tuple, tous_b))))


def test_le_budget_ramene_le_raffine_au_nombre_de_faces_sans_deformer(tmp_path):
    import trimesh

    import raffinage_ultrashape as ru

    fine = trimesh.creation.icosphere(subdivisions=6, radius=0.4)
    fine.export(tmp_path / "fine.glb")
    r = ru.ramener_au_budget(tmp_path / "fine.glb", 4000, tmp_path / "budget.glb")
    m = trimesh.load(tmp_path / "budget.glb", force="mesh")
    assert r["decime"] and len(m.faces) <= 4000 and r["faces_apres"] == len(m.faces)
    assert m.is_watertight and abs(np.linalg.norm(m.vertices, axis=1) - 0.4).max() < 0.004
    r = ru.ramener_au_budget(tmp_path / "budget.glb", 10 ** 6, tmp_path / "meme.glb")
    assert not r["decime"] and r["faces_apres"] == len(m.faces)


def test_le_raffine_porte_le_materiau_sans_texture_du_maillage_remplace(tmp_path):
    import pygltflib
    import trimesh

    import raffinage_ultrashape as ru

    original = trimesh.creation.icosphere(3)
    original.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        name="Argile", baseColorFactor=[0.84, 0.84, 0.84, 1.0], metallicFactor=0.08, roughnessFactor=0.34))
    original.export(str(tmp_path / "original.glb"))
    trimesh.creation.icosphere(5).export(str(tmp_path / "brut.glb"))
    materiau = ru.materiau_sans_texture(tmp_path / "original.glb")
    assert materiau is not None
    ru.ramener_au_budget(tmp_path / "brut.glb", 500, tmp_path / "budget.glb", materiau=materiau)
    g = pygltflib.GLTF2().load(str(tmp_path / "budget.glb"))
    pbr = g.materials[0].pbrMetallicRoughness
    assert np.allclose(pbr.baseColorFactor, [0.84, 0.84, 0.84, 1.0], atol=1e-3)
    assert abs(pbr.roughnessFactor - 0.34) < 1e-3 and abs(pbr.metallicFactor - 0.08) < 1e-3
    assert g.meshes[0].primitives[0].material == 0


def test_la_lecture_directe_du_glb_egale_trimesh_avec_les_transformations_de_noeuds(tmp_path):
    import trimesh

    import raffinage_ultrashape as ru

    a = trimesh.creation.icosphere(2)
    b = trimesh.creation.box()
    scene = trimesh.Scene()
    scene.add_geometry(a, transform=trimesh.transformations.translation_matrix([1.0, 2.0, 3.0]))
    scene.add_geometry(b, transform=trimesh.transformations.rotation_matrix(0.7, [0, 1, 0]))
    scene.export(str(tmp_path / "s.glb"))
    v, f = ru.lire_sommets_faces(tmp_path / "s.glb")
    attendu = trimesh.load(str(tmp_path / "s.glb"), force="mesh", process=False)
    assert len(f) == len(attendu.faces)
    assert abs(trimesh.Trimesh(v, f, process=False).area - attendu.area) < 1e-6 * attendu.area
    assert np.allclose(np.sort(v, axis=0), np.sort(np.asarray(attendu.vertices), axis=0), atol=1e-6)


def test_la_premiere_passe_legere_ne_deforme_pas(tmp_path):
    import trimesh

    import raffinage_ultrashape as ru

    trimesh.creation.icosphere(6).export(str(tmp_path / "brut.glb"))       # 81 920 faces
    r = ru.ramener_au_budget(tmp_path / "brut.glb", 2000, tmp_path / "b.glb", faces_max_meshlab=20_000)
    assert [p["methode"].split()[0] for p in r["passes"]] == ["décimation", "pymeshlab"]
    m = trimesh.load(str(tmp_path / "b.glb"), force="mesh", process=False)
    assert abs(len(m.faces) - 2000) <= 20
    rayon = np.linalg.norm(m.vertices, axis=1)
    assert np.abs(rayon - 1.0).max() < 0.01


def test_la_decimation_par_tranches_recoud_exactement_les_coupes():
    import trimesh

    import raffinage_ultrashape as ru

    sphere = trimesh.creation.icosphere(6)                          # 81 920 faces
    v, f = ru.decimer_par_tranches(sphere.vertices, sphere.faces, 8000, faces_par_tranche=20_000)
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, n = np.unique(e, axis=0, return_counts=True)
    assert (n == 2).all()                                           # fermée, sans couture ni pincement
    assert len(f) < 0.3 * len(sphere.faces)
    assert np.abs(np.linalg.norm(v, axis=1) - 1.0).max() < 0.01


def test_entre_deux_geometries_sans_texture_l_albedo_ne_decide_pas_mais_un_controle_perdu_refuse_toujours():
    import raffinage_ultrashape as ru

    mesures = {"fidelite.recouvrement": ("min", (0.92, 0.95)), "fidelite.couleur": ("max", (8.52, 8.56)),
               "fidelite.structure": ("min", (0.0056, -0.01))}

    def v(i, statut_couleur="tenu"):
        return _verdict({c: (s, m[i]) for c, (s, m) in mesures.items()},
                        statuts={"fidelite.structure": "manque",
                                 "fidelite.couleur": statut_couleur if i else "tenu"})

    assert not ru.comparer(v(0), v(1), instruments_decisifs=("fidelite",))["adopte"]
    assert ru.comparer(v(0), v(1), instruments_decisifs=("fidelite",),
                       cles_non_decisives=ru.CLES_D_ALBEDO)["adopte"]
    perdu = ru.comparer(v(0), v(1, "manque"), instruments_decisifs=("fidelite",), cles_non_decisives=ru.CLES_D_ALBEDO)
    assert not perdu["adopte"] and any("tenu avant" in r for r in perdu["raisons"])


def test_une_texture_ou_des_couleurs_de_sommets_rendent_l_albedo_decisif(tmp_path):
    import trimesh

    import raffinage_ultrashape as ru

    nu = trimesh.creation.icosphere(2)
    nu.export(str(tmp_path / "nu.glb"))
    assert ru.geometrie_sans_albedo(tmp_path / "nu.glb")
    peint = trimesh.creation.icosphere(2)
    peint.visual.vertex_colors = np.tile([200, 30, 30, 255], (len(peint.vertices), 1))
    peint.export(str(tmp_path / "peint.glb"))
    assert not ru.geometrie_sans_albedo(tmp_path / "peint.glb")


def test_la_lecture_monde_garde_l_echelle_posee_au_dessus_d_un_noeud_world(tmp_path):
    """Le livrable du buste de lion : échelle réelle sur un parent du nœud « world », que trimesh ignore."""
    import pygltflib
    import trimesh

    import glb_monde

    trimesh.creation.box(extents=(1.0, 1.0, 1.0)).export(str(tmp_path / "b.glb"))
    g = pygltflib.GLTF2().load(str(tmp_path / "b.glb"))
    racine = g.scenes[g.scene or 0].nodes[0]
    g.nodes[racine].name = "world"
    g.nodes.append(pygltflib.Node(name="echelle_reelle", scale=[0.15, 0.15, 0.15], translation=[0.0, 0.075, 0.0],
                                  children=[racine]))
    g.scenes[g.scene or 0].nodes = [len(g.nodes) - 1]
    g.save(str(tmp_path / "echelle.glb"))
    v, _ = glb_monde.lire_sommets_faces(tmp_path / "echelle.glb")
    assert np.allclose(v.min(axis=0), [-0.075, 0.0, -0.075]) and np.allclose(v.max(axis=0), [0.075, 0.15, 0.075])


def test_la_decimation_garde_une_surface_fermee_sans_arete_non_variete(tmp_path):
    """Deux sphères presque tangentes : la contraction d'arêtes ne doit pas les coller par une arête partagée."""
    import trimesh

    import raffinage_ultrashape as ru

    a = trimesh.creation.icosphere(6)
    b = trimesh.creation.icosphere(6)
    b.apply_translation([2.0005, 0.0, 0.0])
    trimesh.util.concatenate([a, b]).export(str(tmp_path / "deux.glb"))
    ru.ramener_au_budget(tmp_path / "deux.glb", 1500, tmp_path / "d.glb")
    import glb_monde
    _, f = glb_monde.lire_sommets_faces(tmp_path / "d.glb")
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, n = np.unique(e, axis=0, return_counts=True)
    assert (n == 2).all()


def test_sans_instrument_choisi_mesure_toutes_les_mesures_de_la_demande_decident(tmp_path, monkeypatch):
    import trimesh

    import raffinage_ultrashape as ru
    from juge_3d import seuils, verdict

    def v(auto, echelle):
        return {"verdict": "refuse", "exigences": {"imprimable": {"statut": "manquee", "controles": [
            {"cle": "impression.auto_intersections", "instrument": "impression", "sens": "max", "mesure": auto,
             "statut": "manque"},
            {"cle": "echelle.ecart_relatif", "instrument": "echelle", "sens": "max", "mesure": echelle,
             "statut": "tenu"}]}}}

    for f in ("a.glb", "b.glb"):
        trimesh.creation.icosphere(1).export(str(tmp_path / f))
    monkeypatch.setattr(seuils, "lire", lambda: {})
    jeux = {"a.glb": v(9.3, 0.0), "b.glb": v(0.1, 0.0)}
    monkeypatch.setattr(verdict, "juger", lambda f, e, contexte, etat_seuils: jeux[Path(f).name])
    r = ru.epreuve(tmp_path / "a.glb", tmp_path / "b.glb", ["imprimable"], {}, tmp_path / "e")
    assert r["adopte"] and set(r["instruments_decisifs"]) == {"impression", "echelle"}
    jeux["b.glb"] = v(0.1, 0.004)                                    # une mesure de la demande recule : refus
    assert not ru.epreuve(tmp_path / "a.glb", tmp_path / "b.glb", ["imprimable"], {}, tmp_path / "e")["adopte"]


def test_les_pincements_sont_separes_sans_deplacer_ni_retirer_de_face():
    import trimesh

    import raffinage_ultrashape as ru

    def aretes(f):
        e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        return np.unique(e, axis=0, return_counts=True)[1]

    # Deux tétraèdres qui se touchent par un sommet, et un troisième qui partage une arête avec le premier.
    t = trimesh.creation.box().subdivide()
    a = trimesh.Trimesh(t.vertices, t.faces)
    b = trimesh.Trimesh(t.vertices - [1.0, 1.0, 1.0], t.faces)       # coin (−0,5 ; −0,5 ; −0,5) commun
    c = trimesh.Trimesh(t.vertices + [1.0, 1.0, 0.0], t.faces)       # arête x = 0,5, y = 0,5 commune
    m = trimesh.util.concatenate([a, b, c])
    m.merge_vertices()
    assert (aretes(m.faces) > 2).any()
    v, f = ru.separer_pincements(m.vertices, m.faces)
    assert len(f) == len(m.faces) and np.allclose(v[f], m.vertices[m.faces])
    assert (aretes(f) == 2).all()                                   # trois volumes fermés, séparés
    assert trimesh.Trimesh(v, f, process=False).body_count == 3
    v2, f2 = ru.separer_pincements(t.vertices, t.faces)              # une surface saine est rendue telle quelle
    assert len(v2) == len(t.vertices) and (aretes(f2) == 2).all()
