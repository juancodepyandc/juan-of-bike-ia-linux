"""Projection haute définition de la vue de référence (`texture_reference_hd`), sur des plans dont la réponse est
connue : une face avant peinte d'une version floutée d'un motif, une face arrière cachée, et la vue de face qui
montre le motif net. Aucune forme ni image ne représente un sujet.
"""
from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import numpy as np
import pytest

ICI = Path(__file__).resolve().parent
SERVICES = ICI.parents[0] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import texture_reference_hd as hd  # noqa: E402

_spec = importlib.util.spec_from_file_location("_fabrique_texture", ICI / "test_juge_3d_texture.py")
_fab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fab)

CAMERA_FACE = {"depuis": [0.0, 0.0, 1.0], "verticale": "Y", "roulis_deg": 0.0, "distance_relative": None}
COTE = 256


def _motif(graine: int = 0) -> np.ndarray:
    """Motif net : bruit à toutes les échelles plus une sinusoïde, en octets sRGB."""
    from scipy import ndimage

    g = np.random.default_rng(graine)
    base = np.zeros((COTE, COTE, 3))
    for s in (1.0, 3.0, 9.0, 27.0):
        base += ndimage.gaussian_filter(g.normal(size=(COTE, COTE, 3)), (s, s, 0)) * s
    base = (base - base.min()) / np.ptp(base)
    y, x = np.mgrid[0:COTE, 0:COTE]
    base[..., 1] = 0.7 * base[..., 1] + 0.3 * (0.5 + 0.5 * np.sin(x / 3.0))
    return np.clip(base * 255, 0, 255).astype(np.uint8)


def _flou(img: np.ndarray, sigma: float) -> np.ndarray:
    from scipy import ndimage

    return np.clip(ndimage.gaussian_filter(img.astype(np.float64), (sigma, sigma, 0)), 0, 255).astype(np.uint8)


def _rgba(img: np.ndarray) -> np.ndarray:
    return np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])


def _scene(chemin: Path, avant: np.ndarray, arriere: np.ndarray, transmission: bool = False) -> Path:
    pa, ua, fa = _fab._plan(n=24, origine=(0.0, 0.0, 0.05))
    pb, ub, fb = _fab._plan(n=24, origine=(0.0, 0.0, -0.05), dos=True)
    # metallicFactor vaut 1 par défaut en glTF 2.0 : une matière peinte non métallique le déclare.
    mat_avant = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0}}
    if transmission:
        mat_avant["extensions"] = {"KHR_materials_transmission": {"transmissionFactor": 1.0}}
    return _fab._glb(chemin, [{"positions": pa, "uv": ua, "indices": fa, "materiau": 0},
                              {"positions": pb, "uv": ub, "indices": fb, "materiau": 1}],
                     materiaux=[mat_avant, {"pbrMetallicRoughness": {"baseColorTexture": {"index": 1}, "metallicFactor": 0.0}}],
                     images=[_rgba(avant), _rgba(arriere)])


def _images(chemin: Path) -> list[np.ndarray]:
    from monde import glb_lecture
    from PIL import Image

    gltf, binaire = glb_lecture.lire(chemin)
    sortie = []
    for im in gltf["images"]:
        v = gltf["bufferViews"][im["bufferView"]]
        d = v.get("byteOffset", 0)
        sortie.append(np.asarray(Image.open(io.BytesIO(bytes(binaire[d:d + v["byteLength"]]))).convert("RGB")))
    return sortie


def _correlation_fine(a: np.ndarray, b: np.ndarray) -> float:
    """Corrélation des détails fins de luminance (image moins son flou σ = 2) dans l'intérieur du plan. Le
    module ne reporte que la luminance (la chrominance reste celle du modèle)."""
    from scipy import ndimage

    def fin(x):
        x = x.astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722])
        return (x - ndimage.gaussian_filter(x, 2.0))[24:-24, 24:-24].ravel()

    return float(np.corrcoef(fin(a), fin(b))[0, 1])


def test_le_detail_de_la_vue_remplace_un_detail_perdu(tmp_path):
    vrai = _motif()
    arriere = _motif(7)
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), arriere)
    rapport = hd.projeter(entree, [hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")], tmp_path / "s.glb")
    assert rapport.get("ecrit"), rapport
    avant_e, arriere_e = _images(entree)
    avant_s, arriere_s = _images(tmp_path / "s.glb")
    assert _correlation_fine(avant_s, vrai) > _correlation_fine(avant_e, vrai) + 0.3
    # La face arrière est cachée et tourne le dos à la vue : pas un texel ne change.
    assert np.array_equal(arriere_s, arriere_e)
    oct_ = rapport["vues"][0]["composition"]
    assert oct_["octaves_prises"] >= 1


def test_une_texture_deja_fidele_n_est_pas_touchee(tmp_path):
    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", vrai, _motif(7))
    rapport = hd.projeter(entree, [hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")], tmp_path / "s.glb")
    # Toutes les octaves sont cohérentes : rien à reporter, aucun fichier écrit, et la raison est dite.
    assert not rapport.get("ecrit")
    assert "rien à reporter" in rapport["vues"][0].get("panne", "")


def test_une_matiere_transmissive_ne_recoit_pas_la_vue(tmp_path):
    vrai = _motif()
    flou = _flou(vrai, 3.0)
    entree = _scene(tmp_path / "e.glb", flou, _motif(7), transmission=True)
    rapport = hd.projeter(entree, [hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")], tmp_path / "s.glb")
    if rapport.get("ecrit"):
        avant_s, _ = _images(tmp_path / "s.glb")
        assert np.array_equal(avant_s, flou)
    for im in rapport["images"]:
        assert im["part_des_texels_modifies"] == 0.0


def test_sans_texture_rien_n_est_ecrit(tmp_path):
    p, u, f = _fab._plan(n=4)
    entree = _fab._glb(tmp_path / "e.glb", [{"positions": p, "uv": u, "indices": f, "materiau": 0}],
                       materiaux=[{"pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1]}}])
    rapport = hd.projeter(entree, [hd.Vue(_rgba(_motif()), dict(CAMERA_FACE), "face")], tmp_path / "s.glb")
    assert not rapport.get("ecrit")
    assert rapport["pannes"]
    assert not (tmp_path / "s.glb").exists()


def test_un_metal_ne_recoit_pas_le_reflet_photographie(tmp_path):
    """Sur un métal (glTF : metallic = 1), la photographie montre le reflet de l'environnement, pas la couleur
    de base : rien n'est reporté."""
    import json as _json

    from monde import glb_lecture

    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    gltf, _ = glb_lecture.lire(entree)
    assert gltf["materials"][0]["pbrMetallicRoughness"]["metallicFactor"] == 0.0
    metal = tmp_path / "metal.glb"
    donnees = entree.read_bytes().replace(b'"metallicFactor":0.0', b'"metallicFactor":1.0', 1)
    if donnees == entree.read_bytes():
        donnees = entree.read_bytes().replace(b'"metallicFactor": 0.0', b'"metallicFactor": 1.0', 1)
    metal.write_bytes(donnees)
    assert glb_lecture.lire(metal)[0]["materials"][0]["pbrMetallicRoughness"]["metallicFactor"] == 1.0
    rapport = hd.projeter(metal, [hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")], tmp_path / "s.glb")
    assert not rapport.get("ecrit") or np.array_equal(_images(tmp_path / "s.glb")[0], _images(metal)[0]), \
        _json.dumps(rapport)[:400]


def test_une_vue_sans_structure_partagee_est_ecartee(tmp_path):
    """Une vue qui montre un autre contenu que le modèle (motif indépendant) ne peint rien."""
    modele = _flou(_motif(), 3.0)
    entree = _scene(tmp_path / "e.glb", modele, _motif(7))
    # Motif indépendant SANS la sinusoïde commune à tous les `_motif` (qui serait une vraie structure partagée).
    from scipy import ndimage
    g = np.random.default_rng(123)
    autre = sum(ndimage.gaussian_filter(g.normal(size=(COTE, COTE, 3)), (s, s, 0)) * s for s in (1.0, 3.0, 9.0))
    autre = np.clip((autre - autre.min()) / np.ptp(autre) * 255, 0, 255).astype(np.uint8)
    rapport = hd.projeter(entree, [hd.Vue(_rgba(autre), dict(CAMERA_FACE), "autre")], tmp_path / "s.glb")
    vue = rapport["vues"][0]
    assert "structure partagée" in vue.get("panne", ""), vue
    assert not rapport.get("ecrit")


def test_etage_de_recalage_garde_seulement_s_il_ameliore():
    """L'affine et le flux ne sont gardés que s'ils dépassent l'accord du cadre (ou de l'étage retenu)."""
    vrai = _motif()
    rapport = None
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        entree = _scene(Path(d) / "e.glb", _flou(vrai, 3.0), _motif(7))
        rapport = hd.projeter(entree, [hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")], Path(d) / "s.glb")
    rc = rapport["vues"][0]["recalage"]
    c = rc["correlation_gradients"]
    retenu = max(c["cadre"], c["affine"] if rc["ecc_garde"] else c["cadre"])
    assert rc["ecc_garde"] == (c["affine"] > c["cadre"])
    assert rc["correlation_retenue"] >= retenu - 1e-9


def test_controle_retire_la_vue_qui_fait_baisser_son_accord(tmp_path):
    """Boucle fermée : une vue dont l'accord de structure baisse après projection est retirée, la projection refaite."""
    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    bonne, mauvaise = _rgba(vrai), _rgba(vrai.copy())
    mauvaise[0, 0, 0] ^= 1  # même contenu, image distincte pour l'instrument simulé
    appels = []

    def mesurer(glb, image):
        appels.append(Path(glb).name)
        if Path(glb) == entree:
            return {"structure": {"correlation_gradients": 0.5}}
        bonne_image = np.array_equal(image, bonne)
        return {"structure": {"correlation_gradients": 0.6 if bonne_image else 0.4}}

    vues = [hd.Vue(bonne, dict(CAMERA_FACE), "bonne"), hd.Vue(mauvaise, dict(CAMERA_FACE), "mauvaise")]
    rapport = hd.projeter_controle(entree, vues, tmp_path / "s.glb", mesurer=mesurer)
    c = rapport["controle"]
    assert c["tours"][0]["baisses"] == ["mauvaise"]
    assert c["vues_gardees"] == ["bonne"] and c["tours"][-1]["baisses"] == []
    assert rapport.get("ecrit") and (tmp_path / "s.glb").exists()
    # La vue retirée reste témoin (sans recalage) et elle est rejugée : elle baisse encore, c'est dit.
    assert [(v["nom"], v.get("role")) for v in rapport["vues"]] == [("bonne", None), ("mauvaise", "temoin")]
    assert c["temoins"] == ["mauvaise"] and set(c["tours"][-1]["accord_apres"]) == {"bonne", "mauvaise"}
    assert c["vues_degradees"] == ["mauvaise"] and c["sans_degradation"] is False


def _changement(entree: Path, sortie: Path) -> float:
    return float(np.abs(_images(sortie)[0].astype(np.int32) - _images(entree)[0].astype(np.int32)).mean())


def test_un_temoin_mieux_place_garde_sa_surface(tmp_path):
    """Un texel que regarde de plus face une vue témoin n'est pas repeint par une vue qui le voit en rasant ; à
    angle égal le poids est moitié ; un témoin plus rasant que la vue peinte ne change rien."""
    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    face = lambda: hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "face")  # noqa: E731
    oblique = {"depuis": [float(np.sin(np.radians(40))), 0.0, float(np.cos(np.radians(40)))], "verticale": "Y",
               "roulis_deg": 0.0, "distance_relative": None}
    seule = hd.projeter(entree, [face()], tmp_path / "seule.glb")
    temoin_rasant = hd.projeter(entree, [face(), hd.Vue(_rgba(vrai), oblique, "t", temoin=True)],
                                tmp_path / "rasant.glb")
    temoin_egal = hd.projeter(entree, [face(), hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "t", temoin=True)],
                              tmp_path / "egal.glb")
    assert seule.get("ecrit") and temoin_rasant.get("ecrit") and temoin_egal.get("ecrit")
    assert np.array_equal(_images(tmp_path / "rasant.glb")[0], _images(tmp_path / "seule.glb")[0])
    d_seule, d_egal = _changement(entree, tmp_path / "seule.glb"), _changement(entree, tmp_path / "egal.glb")
    assert 0.2 * d_seule < d_egal < 0.9 * d_seule
    assert [v.get("role") for v in temoin_egal["vues"]] == [None, "temoin"]
    # Témoin de face, vue peinte oblique de 40° : plus d'un demi-pas d'écart, la surface reste au témoin.
    vue_oblique = hd.Vue(_rgba(vrai), dict(oblique), "o")
    r = hd.projeter(entree, [vue_oblique, hd.Vue(_rgba(vrai), dict(CAMERA_FACE), "t", temoin=True)],
                    tmp_path / "garde.glb")
    for im in r.get("images", []):
        for pv in im["par_vue"]:
            assert pv["texels_repeints"] == 0


def test_une_vue_agrandie_est_jugee_contre_son_image_d_origine(tmp_path):
    """La boucle juge une vue super-résolue contre l'image vue à l'origine, pas contre le détail que l'agrandissement
    a pu inventer : une vue qui s'accorde avec elle-même mais baisse contre son origine est retirée."""
    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    agrandie, origine = _rgba(vrai), _rgba(vrai.copy())
    origine[0, 0, 0] ^= 1  # image distincte pour l'instrument simulé
    vues_jugees = []

    def mesurer(glb, image):
        vues_jugees.append("origine" if np.array_equal(image, origine) else "agrandie")
        if Path(glb) == entree:
            return {"structure": {"correlation_gradients": 0.5}}
        # Contre elle-même la vue agrandie monte, contre son origine elle baisse.
        return {"structure": {"correlation_gradients": 0.4 if np.array_equal(image, origine) else 0.6}}

    vue = hd.Vue(agrandie, dict(CAMERA_FACE), "face", juge=origine)
    c = hd.projeter_controle(entree, [vue], tmp_path / "s.glb", mesurer=mesurer)["controle"]
    assert set(vues_jugees) == {"origine"}
    assert c["tours"][0]["baisses"] == ["face"] and c["vues_gardees"] == []


@pytest.mark.parametrize("apres,adopte", [(0.6, True), (0.4, False), (0.5, False)])
def test_l_etape_du_pipeline_n_adopte_que_sur_un_gain(tmp_path, apres, adopte):
    """Garde du juge : la texture projetée n'est livrée que si l'accord monte sans qu'aucune vue ne baisse ; sinon
    le fichier d'origine reste celui à livrer et la sortie est effacée."""
    from PIL import Image

    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    Image.fromarray(_rgba(vrai)).save(tmp_path / "ref.png")
    hd_camera = dict(CAMERA_FACE)

    def mesurer(glb, image):
        return {"structure": {"correlation_gradients": 0.5 if Path(glb) == entree else apres}}

    original = hd._camera_du_juge
    hd._camera_du_juge = lambda modele, image: (dict(hd_camera), {})
    try:
        r = hd.affiner_depuis_reference(entree, tmp_path / "ref.png", tmp_path / "s.glb", mesurer=mesurer)
    finally:
        hd._camera_du_juge = original
    assert r["adopte"] is adopte, r
    assert Path(r["glb"]) == ((tmp_path / "s.glb") if adopte else entree)
    assert (tmp_path / "s.glb").exists() is adopte


@pytest.mark.parametrize("ref,sr,source", [(0.6, 0.7, "super_resolue"), (0.7, 0.6, "reference"),
                                           (0.4, 0.6, "super_resolue"), (0.4, 0.45, None)])
def test_le_juge_choisit_entre_reference_et_super_resolution(tmp_path, ref, sr, source):
    """La super-résolution n'est livrée que si sa projection, jugée contre la référence d'origine, fait mieux que
    la référence seule ; aucune des deux adoptée (pas de gain sur 0,5) : le fichier d'origine reste."""
    from PIL import Image

    vrai = _motif()
    entree = _scene(tmp_path / "e.glb", _flou(vrai, 3.0), _motif(7))
    Image.fromarray(_rgba(vrai)).save(tmp_path / "ref.png")
    grande = np.repeat(np.repeat(_rgba(vrai), 2, axis=0), 2, axis=1)
    Image.fromarray(grande).save(tmp_path / "ref_sr.png")

    def mesurer(glb, image):
        if Path(glb) == entree:
            return {"structure": {"correlation_gradients": 0.5}}
        return {"structure": {"correlation_gradients": sr if Path(glb).stem.endswith("_sr") else ref}}

    original = hd._camera_du_juge
    hd._camera_du_juge = lambda modele, image: (dict(CAMERA_FACE), {})
    try:
        r = hd.affiner_meilleur(entree, tmp_path / "ref.png", tmp_path / "s.glb",
                                super_resolue=tmp_path / "ref_sr.png", mesurer=mesurer)
    finally:
        hd._camera_du_juge = original
    assert r.get("source") == source, r
    if source:
        assert Path(r["glb"]) == tmp_path / "s.glb" and (tmp_path / "s.glb").exists()
    else:
        assert Path(r["glb"]) == entree and not (tmp_path / "s.glb").exists()
    assert not (tmp_path / "s_sr.glb").exists()


def test_super_resolution_sans_poids_ne_telecharge_rien(tmp_path, monkeypatch):
    """Poids absents ou tronqués : l'étape répond « non disponible » avec le motif, sans lancer le CLI (qui
    téléchargerait seul 16,5 Go)."""
    import super_resolution_vues as srv

    monkeypatch.setattr(srv, "POIDS", tmp_path)
    appels = []
    monkeypatch.setattr(srv.subprocess, "run", lambda *a, **k: appels.append(a))
    ok, motif = srv.disponible()
    if (srv.NOEUD / "inference_cli.py").is_file() and srv.PYTHON.is_file():
        assert not ok and motif.startswith("poids absent")
        (tmp_path / srv.MODELE).write_bytes(b"0" * 10)
        (tmp_path / srv.VAE).write_bytes(b"0" * 10)
        assert srv.disponible()[1].startswith("poids incomplet")
    r = srv.agrandir(tmp_path / "rien.png", tmp_path / "s.png")
    assert not r["ok"] and not appels and not (tmp_path / "s.png").exists()
