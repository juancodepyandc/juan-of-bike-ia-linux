"""Génération par pièces : réponses connues, sans carte ni réseau (faux moteurs injectés)."""
from __future__ import annotations


def test_ilot_ambigu_corrige_mais_frontiere_ou_preuve_forte_conservee():
    etiquettes = np.array([0, 1, 1, 0, 0, 1])
    centres = np.column_stack([np.arange(6.), np.zeros((6, 2))])
    adjacence = np.array([[0, 1], [0, 2], [3, 1], [3, 2], [4, 3], [4, 5]])
    distances = np.array([[0., .2], [2., 0.], [2., 0.], [0., 5.], [0., .2], [2., 0.]])
    assert gp._corriger_ilots(etiquettes, distances, centres, adjacence).tolist() == [1, 1, 1, 0, 0, 1]


def test_adjacence_soudee_conserve_les_indices_des_faces():
    import numpy as np
    import trimesh
    from generation_par_pieces import _adjacence_geometrique

    cube = trimesh.creation.box()
    triangles = cube.vertices[cube.faces].reshape(-1, 3)
    faces = np.arange(len(triangles)).reshape(-1, 3)
    # Une face dégénérée avant le cube décale tous les indices d'origine.
    maillage = trimesh.Trimesh(triangles, np.vstack([[0, 0, 0], faces]), process=False)
    assert not len(maillage.face_adjacency)
    assert {tuple(sorted(paire)) for paire in _adjacence_geometrique(maillage)} == {
        tuple(sorted(paire + 1)) for paire in cube.face_adjacency
    }


def test_coutures_uv_ne_creent_pas_de_bords():
    import numpy as np
    import trimesh
    from generation_par_pieces import mesurer_piece

    cube = trimesh.creation.box()
    triangles = cube.vertices[cube.faces].reshape(-1, 3)
    faces = np.arange(len(triangles)).reshape(-1, 3)
    mesures = mesurer_piece(trimesh.Trimesh(triangles, faces, process=False))
    assert mesures['fermee']
    assert mesures['aretes_bord'] == 0
    assert mesures['composantes'] == 1
    assert np.isclose(mesures['volume'], cube.volume)

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import generation_par_pieces as gp  # noqa: E402


def _boite(centre, cote=1.0):
    m = trimesh.creation.box(extents=(cote, cote, cote))
    m.apply_translation(centre)
    return m


def _deux_boites():
    a, b = _boite((0, 0, 0)), _boite((3, 0, 0))
    return a, b, trimesh.util.concatenate([a, b])


def test_rotations_du_cube_sont_24_rotations_distinctes():
    r = gp.rotations_du_cube()
    assert r.shape == (24, 3, 3)
    assert np.allclose([np.linalg.det(m) for m in r], 1)
    assert len({m.tobytes() for m in r}) == 24


def test_etiquetage_par_piece_la_plus_proche_reponse_connue():
    a, b, union = _deux_boites()
    pieces = [trimesh.sample.sample_surface(m, 3000, seed=0)[0] for m in (a, b)]
    r = gp.etiqueter_faces(union.vertices, union.faces, pieces, union.face_adjacency, union.area_faces)
    assert r["ok"]
    e = r["mesures"]["etiquettes"]
    assert (e[:12] == 0).all() and (e[12:] == 1).all()
    assert r["mesures"]["paires_frontiere"] == 0.0
    assert r["mesures"]["composantes"][0] == {"composantes": 1, "part_plus_grande": 1.0}
    assert r["mesures"]["marge_quantiles"]["99"] < 0.5          # loin de l'ambiguïté (marge 1)
    assert r["mesures"]["aire_par_piece"][0] == pytest.approx(0.5)


def test_etiquetage_frontiere_mesuree_sur_une_surface_partagee():
    plan = trimesh.creation.box(extents=(4, 1, 0.01)).subdivide().subdivide()
    gauche = np.array([[x, 0, 0] for x in np.linspace(-2, -0.05, 50)])
    droite = np.array([[x, 0, 0] for x in np.linspace(0.05, 2, 50)])
    r = gp.etiqueter_faces(plan.vertices, plan.faces, [gauche, droite], plan.face_adjacency, plan.area_faces)
    m = r["mesures"]
    assert 0 < m["paires_frontiere"] < 0.2
    assert set(np.unique(m["etiquettes"])) == {0, 1}
    assert m["aire_par_piece"][0] == pytest.approx(0.5, abs=0.1)


def test_etiquetage_panne_dite():
    assert not gp.etiqueter_faces(np.zeros((3, 3)), np.array([[0, 1, 2]]), [])["ok"]
    assert not gp.etiqueter_faces(np.zeros((3, 3)), np.zeros((0, 3), int), [np.zeros((4, 3))])["ok"]


def test_etiquetage_utilise_la_surface_plutot_que_le_seul_centre():
    triangle = np.array([[0., 0., 0.], [6., 0., 0.], [0., 6., 0.]])
    centre = triangle.mean(axis=0)
    surface = (triangle + centre) / 2
    resultat = gp.etiqueter_faces(triangle, np.array([[0, 1, 2]]), [centre[None], surface])
    assert resultat["mesures"]["etiquettes"].tolist() == [1]


def test_recalage_retrouve_une_similitude_connue():
    rng = np.random.default_rng(3)
    nuage = rng.normal(size=(1500, 3)) * [1.0, 2.0, 0.5]          # anisotrope : pas de symétrie ambiguë
    nuage[:, 0] += np.abs(nuage[:, 1]) ** 2 * 0.3                 # et sans plan de symétrie
    r0 = gp.rotations_du_cube()[7]
    fixe = (nuage @ r0.T) * 2.5 + [10, -3, 4]
    r = gp.recaler(nuage, fixe)
    assert r["ok"] and r["mesures"]["ecart"] < 2e-3
    pose = gp._appliquer(np.array(r["mesures"]["matrice"]), nuage)
    assert np.abs(pose - fixe).max() < 1e-2 * np.linalg.norm(np.ptp(fixe, 0))


def test_recalage_panne_dite():
    assert not gp.recaler(np.zeros((2, 3)), np.ones((10, 3)))["ok"]


def test_ecart_surfaces_dans_les_deux_sens():
    a = np.zeros((10, 3))
    b = np.vstack([np.zeros((10, 3)), [[1.0, 0, 0]]])
    e = gp.ecart_surfaces(a, b, 1.0)
    assert e["a_vers_b"]["moyen"] == 0.0
    assert e["b_vers_a"]["moyen"] == pytest.approx(1 / 11)


def test_mesure_piece_fermee_et_ouverte():
    fermee = gp.mesurer_piece(_boite((0, 0, 0)))
    assert fermee["fermee"] and fermee["aretes_bord"] == 0 and fermee["volume"] == pytest.approx(1.0)
    ouverte = _boite((0, 0, 0))
    ouverte.update_faces(np.arange(10))
    m = gp.mesurer_piece(ouverte)
    assert not m["fermee"] and m["aretes_bord"] > 0 and m["volume"] is None


def test_mesure_de_fragmentation_ponderee_par_aire():
    principale = _boite((0, 0, 0), 2.0)
    fragment = _boite((5, 0, 0), 1.0)
    mesures = gp.mesurer_piece(trimesh.util.concatenate([principale, fragment]))
    assert mesures["composantes"] == 2
    assert mesures["part_aire_composante_principale"] == pytest.approx(0.8)


def test_penetrations_mesurees_ou_dites_non_mesurables():
    a, dedans = _boite((0, 0, 0), 2.0), _boite((0, 0, 0), 1.0)
    p = gp.penetrations([a, dedans], taille=1.0, n=400)
    assert p["1->0"]["mesurable"] and p["1->0"]["part_dedans"] == pytest.approx(1.0)
    assert p["0->1"]["part_dedans"] == 0.0
    ouverte = _boite((0, 0, 0))
    ouverte.update_faces(np.arange(10))
    q = gp.penetrations([a, ouverte], taille=1.0, n=100)
    assert q["0->1"] == {"mesurable": False}


def test_mesurer_pieces_contrat_et_fidelite_visible():
    a, b, _ = _deux_boites()
    r = gp.mesurer_pieces([a, b], patchs=[a, b])
    assert r["ok"] and set(r) == {"schema", "ok", "mesures", "motif"}
    # le nuage dense de la pièce borne l'erreur à son espacement (√(aire / points))
    espacement = np.sqrt(a.area / gp.MESURE_POINTS) / r["mesures"]["taille"]
    assert r["mesures"]["fidelite_visible"][0]["p95"] < espacement
    assert not gp.mesurer_pieces([])["ok"]
    incomplet = gp.mesurer_pieces([a], patchs=[a, b])
    assert not incomplet["ok"]
    assert incomplet["mesures"] == {"pieces_recues": 1, "patchs_attendus": 2}



def test_mesure_par_nom_retrouve_les_patchs_permutés_dans_le_repere_mondial(tmp_path):
    patch = trimesh.creation.box()
    scene = trimesh.Scene()
    chemins = []
    for nom, translation in (("a", (0, 0, 0)), ("b", (20, 0, 0))):
        matrice = trimesh.transformations.translation_matrix(translation)
        scene.add_geometry(patch.copy(), geom_name=nom, node_name=nom, transform=matrice)
        chemin = tmp_path / f"complete_{nom}.glb"
        patch.copy().apply_transform(matrice).export(chemin)
        chemins.append(chemin)
    source = tmp_path / "patchs.glb"
    scene.export(source)

    inverse = gp._mesurer_fichiers(chemins[::-1], None, str(source))
    assert inverse["ok"]
    assert inverse["mesures"]["noms_pieces"] == ["b", "a"]
    assert all(m["p95"] < 0.01 for m in inverse["mesures"]["fidelite_visible"])

    doublon = gp._mesurer_fichiers([chemins[0]] * 2, None, str(source))
    assert not doublon["ok"]


def test_entree_holopart_une_geometrie_par_etiquette(tmp_path):
    a, b, union = _deux_boites()
    etiquettes = np.array([0] * 12 + [1] * 12)
    r = gp.preparer_entree_holopart(union, etiquettes, tmp_path / "entree.glb")
    assert r["ok"] and r["mesures"]["pieces"] == ["piece_00", "piece_01"]
    relue = trimesh.load(tmp_path / "entree.glb")
    assert sorted(len(g.faces) for g in relue.geometry.values()) == [12, 12]
    assert not gp.preparer_entree_holopart(union, etiquettes[:5], tmp_path / "x.glb")["ok"]


def _faux_python(tmp_path):
    p = tmp_path / "python"
    p.write_text("")
    return p


def test_moteur_rapport_lu(tmp_path):
    def faux(commande, **_):
        sortie = Path(commande[commande.index("--sortie") + 1])
        (sortie / "rapport_moteur.json").write_text(json.dumps(gp._rapport(True, {"essais": {}}, "rendu")))
        return SimpleNamespace(returncode=0)
    r = gp.generer_pieces("image.png", tmp_path / "s", [3, 5], python=_faux_python(tmp_path), executer=faux)
    assert r["ok"] and "duree_totale_s" in r["mesures"]


def test_moteur_muet_est_une_panne(tmp_path):
    r = gp.generer_pieces("image.png", tmp_path / "s", [3], python=_faux_python(tmp_path),
                          executer=lambda *a, **k: SimpleNamespace(returncode=0))
    assert not r["ok"] and "aucun rapport" in r["motif"]


def test_code_de_sortie_contredit_le_rapport(tmp_path):
    def faux(commande, **_):
        sortie = Path(commande[commande.index("--sortie") + 1])
        (sortie / "rapport_moteur.json").write_text(json.dumps(gp._rapport(True, {}, "rendu")))
        return SimpleNamespace(returncode=3)
    r = gp.completer_pieces("scene.glb", tmp_path / "s", python=_faux_python(tmp_path), executer=faux)
    assert not r["ok"] and "code de sortie 3" in r["motif"]


@pytest.mark.parametrize("exporter", [False, True])
def test_completion_verifie_le_glb_effectivement_annonce(tmp_path, exporter):
    patchs = tmp_path / "patchs.glb"
    piece = trimesh.creation.box()
    gp.preparer_entree_holopart(piece, np.zeros(len(piece.faces), dtype=int), patchs)

    def faux(commande, **_):
        sortie = Path(commande[commande.index("--sortie") + 1])
        glb = sortie / "complete_piece_00.glb"
        if exporter:
            piece.export(glb)
        (sortie / "rapport_moteur.json").write_text(json.dumps(gp._rapport(True, {"fichiers": [str(glb)]}, "rendu")))
        return SimpleNamespace(returncode=0)

    resultat = gp.completer_pieces(patchs, tmp_path / "sortie", python=_faux_python(tmp_path), executer=faux)
    assert resultat["ok"] is exporter
    verification = resultat["mesures"]["verification"]
    if exporter:
        assert verification["mesures"]["noms_pieces"] == ["piece_00"]
        assert verification["mesures"]["fidelite_visible"][0]["p95"] < 0.01
    else:
        assert "absente" in verification["motif"]


def test_completion_refuse_deux_coques_soudees_par_une_arete(tmp_path):
    patch = trimesh.creation.box()
    source = tmp_path / "patchs.glb"
    gp.preparer_entree_holopart(patch, np.zeros(len(patch.faces), dtype=int), source)
    voisin = patch.copy().apply_translation([1, 1, 0])
    glb = tmp_path / "complete_piece_00.glb"
    trimesh.util.concatenate([patch, voisin]).export(glb)
    moteur = gp._rapport(True, {"fichiers": [str(glb)]}, "rendu")
    rapport = gp.verifier_completion(source, tmp_path, moteur)
    mesure = rapport["mesures"]["pieces"][0]
    assert mesure["fermee"] and mesure["aretes_non_varietes"] == 1
    assert not rapport["ok"]
    assert rapport["mesures"]["pieces_a_aretes_non_varietes"] == {"piece_00": 1}


def test_ancien_rapport_jamais_relu(tmp_path):
    dossier = tmp_path / "s"
    dossier.mkdir()
    (dossier / "rapport_moteur.json").write_text(json.dumps(gp._rapport(True, {}, "ancien")))
    r = gp.generer_pieces("i.png", dossier, [3], python=_faux_python(tmp_path),
                          executer=lambda *a, **k: SimpleNamespace(returncode=1))
    assert not r["ok"]


def test_environnement_absent_et_bornes_dites(tmp_path):
    assert not gp.generer_pieces("i.png", tmp_path, [3], python=tmp_path / "absent")["ok"]
    r = gp.generer_pieces("i.png", tmp_path, [0, 17], python=_faux_python(tmp_path))
    assert not r["ok"] and "[1, 16]" in r["motif"]


def test_image_sans_detourage_refusee(tmp_path):
    from PIL import Image
    Image.new("RGB", (32, 32), (10, 20, 30)).save(tmp_path / "plein.png")
    with pytest.raises(ValueError):
        gp.preparer_image(tmp_path / "plein.png")
    im = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    im.paste((255, 0, 0, 255), (10, 5, 30, 15))
    im.save(tmp_path / "detoure.png")
    sortie = gp.preparer_image(tmp_path / "detoure.png")
    assert sortie.size[0] == sortie.size[1] == 24                  # 20 px de sujet + 10 % de chaque côté


def test_couleurs_reportees_depuis_les_sommets():
    source = _boite((0, 0, 0))
    source.visual.vertex_colors = np.tile([200, 10, 10, 255], (len(source.vertices), 1))
    cible = _boite((0, 0, 0), 0.98)
    r = gp.reporter_couleurs(cible, source)
    assert r["ok"] and r["mesures"]["voie"] == "sommets"
    assert (r["mesures"]["couleurs"][:, 0] == 200).all()
    nue = trimesh.Trimesh(source.vertices, source.faces, process=False)
    assert not gp.reporter_couleurs(cible, nue)["ok"]


def test_holopart_diffusion_native_puis_decodage_etage(tmp_path, monkeypatch):
    import torch

    device = torch.device("cuda:0")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(gp, "_bouchons_torch", lambda: None)
    monkeypatch.setattr(gp, "_poids", lambda _: "poids-locaux")
    monkeypatch.setattr(torch.cuda, "current_device", lambda: 0)
    monkeypatch.setattr(torch.cuda, "reset_peak_memory_stats", lambda _: None)
    monkeypatch.setattr(torch.cuda, "max_memory_allocated", lambda _: 0)
    monkeypatch.setattr(torch.cuda, "max_memory_reserved", lambda _: 0)
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    monkeypatch.setattr(torch, "Generator", lambda *, device: SimpleNamespace(manual_seed=lambda n: (device, n)))

    piece = trimesh.creation.box()
    monkeypatch.setattr(gp, "_patchs_par_nom", lambda _: {"a": piece, "b": piece})
    appels = []
    placements = []

    def deplacable(nom):
        return SimpleNamespace(to=lambda cible: placements.append((nom, cible)))

    lots = []

    def decode(latent, *, sampled_points, num_chunks):
        lots.append(num_chunks)
        if len(lots) == 1:
            raise torch.cuda.OutOfMemoryError("fixture")
        assert not torch.is_grad_enabled()
        assert sampled_points == "points"
        assert latent in (1, 2)
        assert placements == [(nom, device) for nom in ("decoder", "post_quant", "embedder")]
        return SimpleNamespace(sample=latent)

    class Pipeline:
        vae = SimpleNamespace(decoder=deplacable("decoder"), post_quant=deplacable("post_quant"),
                              embedder=deplacable("embedder"), decode=decode)

        @classmethod
        def from_pretrained(cls, chemin, *, torch_dtype):
            assert chemin == "poids-locaux" and torch_dtype == torch.float16
            return cls()

        def to(self, *, dtype, silence_dtype_warnings):
            assert dtype == torch.float16 and silence_dtype_warnings

        def enable_model_cpu_offload(self, *, device):
            assert device == torch.device("cuda:0")
            assert self.model_cpu_offload_seq == "part_encoder->transformer"
            appels.append("offload")

        def __call__(self, *, part_surface, whole_surface, part_local_surface, **options):
            assert all(t.device.type == "cpu" for t in (part_surface, whole_surface, part_local_surface))
            assert not placements
            assert options == dict(num_inference_steps=gp.HOLOPART_PAS, guidance_scale=gp.HOLOPART_GUIDAGE,
                                   generator=(device, 42), output_type="latent")
            appels.append("diffusion")
            indice = appels.count("diffusion")

            def charger(cible):
                assert cible == device
                return indice

            return SimpleNamespace(samples=SimpleNamespace(cpu=lambda: SimpleNamespace(to=charger)))

        def remove_all_hooks(self):
            appels.append("retrait des hooks")

    def extraire(geometrie, cible, **options):
        assert cible == device
        b = gp.HOLOPART_BORNES
        assert options == dict(bounds=(-b, -b, -b, b, b, b), dense_octree_depth=8, hierarchical_octree_depth=9)
        indice = geometrie("points")
        appels.append("extraction")
        return [(piece.vertices, piece.faces)] if indice == 1 else [(None, None)]

    monkeypatch.setitem(sys.modules, "holopart.pipelines.pipeline_holopart",
                        SimpleNamespace(HoloPartPipeline=Pipeline))
    monkeypatch.setitem(sys.modules, "holopart.inference_utils",
                        SimpleNamespace(hierarchical_extract_geometry=extraire))

    resultat = gp._moteur_holopart(SimpleNamespace(scene="scene.glb", sortie=tmp_path, graine=42))
    assert lots == [gp.HOLOPART_POINTS_PAR_LOT, gp.HOLOPART_POINTS_PAR_LOT // 2, gp.HOLOPART_POINTS_PAR_LOT // 2]
    assert appels == ["offload", "diffusion", "diffusion", "retrait des hooks", "extraction", "extraction"]
    assert not resultat["ok"]
    assert resultat["mesures"]["pieces_vides"] == ["b"]
    assert resultat["mesures"]["fichiers"] == [str(tmp_path / "complete_a.glb")]
    assert (tmp_path / "complete_a.glb").is_file()
    assert not (tmp_path / "complete_b.glb").exists()
