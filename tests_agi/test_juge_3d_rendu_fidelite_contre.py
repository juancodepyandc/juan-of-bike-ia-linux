"""Contre-épreuve de l'instrument de mesure (rendu de mesure + fidélité à la référence).

Chaque test pose une situation dont la réponse se calcule à la main ou doit être indifférente à la façon dont
le fichier est écrit, et dit ce que l'instrument doit rendre. Un test rouge est un défaut reproductible.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import fidelite  # noqa: E402
from juge_3d import rendu  # noqa: E402
from monde import animation_gltf  # noqa: E402

import test_juge_3d_rendu_fidelite as base  # noqa: E402

FACE = base.FACE
POSE_FACE = base.POSE_FACE


@pytest.fixture(scope="module")
def motif() -> np.ndarray:
    return base._motif()


@pytest.fixture(scope="module")
def reference(motif) -> np.ndarray:
    return base._reference(motif)


@pytest.fixture(scope="module")
def parfait(tmp_path_factory, motif, reference) -> dict:
    chemin = base._quad_texture(tmp_path_factory.mktemp("p") / "q.glb", base._octets(motif))
    return base._fidelite(chemin, reference)


def _patch(chemin: Path, fonction) -> Path:
    gltf, binaire = animation_gltf._decoder(chemin.read_bytes())
    fonction(gltf)
    animation_gltf._ecrire(chemin, gltf, binaire)
    return chemin


def _ecrire_brut(chemin: Path, gltf: dict, binaire: bytes) -> Path:
    binaire = bytearray(binaire)
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"] = [{"byteLength": len(binaire)}]
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))
    return chemin


# ------------------------------------------------------------------------------------ valeurs à la main

def test_plan_incline_profondeur_et_normale_exactes(tmp_path):
    """Plan z = x vu de +Z : la profondeur d'un pixel est -x du point touché, la normale est (-1,0,1)/√2."""
    p, f, _ = base._quadrilatere()
    p = p.copy()
    p[:, 2] = p[:, 0]
    chemin = base._ecrire_glb(tmp_path / "incline.glb", [{"positions": p, "faces": f}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=65)
    cols = np.arange(65)
    x_monde = r.camera["centre_image"][0] + (cols - 32) * r.camera["taille_pixel"]
    ligne = 32
    np.testing.assert_allclose(r.profondeur[ligne, 1:-1], -x_monde[1:-1], atol=1e-9)
    n = r.normale[ligne, 32]
    assert abs(abs(n[0]) - np.sqrt(0.5)) < 1e-9 and abs(abs(n[2]) - np.sqrt(0.5)) < 1e-9 and abs(n[1]) < 1e-12
    assert not r.envers[r.couverture].any()


def test_couleurs_de_sommets_normalisees_en_octets(tmp_path):
    """COLOR_0 en octets normalisés (le plus courant dans les GLB réels) : 255 vaut 1,0, pas 255."""
    p, f, _ = base._quadrilatere()
    binaire = bytearray()
    vues, accs = [], []

    def ajouter(donnees: bytes, **acc) -> None:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        accs.append({"bufferView": len(vues) - 1, **acc})

    ajouter(p.astype(np.float32).tobytes(), componentType=5126, count=4, type="VEC3",
            min=p.min(axis=0).tolist(), max=p.max(axis=0).tolist())
    ajouter(np.asarray(f, dtype=np.uint16).tobytes(), componentType=5123, count=6, type="SCALAR")
    ajouter(np.array([[255, 0, 0, 255]] * 4, dtype=np.uint8).tobytes(), componentType=5121, count=4, type="VEC4",
            normalized=True)
    gltf = {"asset": {"version": "2.0"}, "bufferViews": vues, "accessors": accs,
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 2}, "indices": 1}]}],
            "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
    chemin = _ecrire_brut(tmp_path / "oct.glb", gltf, bytes(binaire))
    r = rendu.rendre(chemin, FACE, "Y", resolution=32)
    np.testing.assert_allclose(r.albedo[r.couverture][0], [1.0, 0.0, 0.0], atol=1e-9)


def test_transformation_de_texture_echelle_repetition(tmp_path):
    """KHR_texture_transform scale 2 + répétition : quatre copies de la texture 2×2 sur le quadrilatère."""
    p, f, uv = base._quadrilatere()
    texture = np.zeros((64, 64, 3), dtype=np.uint8)
    texture[:32, :32], texture[:32, 32:], texture[32:, :32], texture[32:, 32:] = (
        [255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255])
    chemin = base._ecrire_glb(tmp_path / "tt.glb", [{"positions": p, "faces": f, "uv": uv, "image": texture}])

    def poser(gltf):
        gltf["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["extensions"] = {
            "KHR_texture_transform": {"scale": [2.0, 2.0]}}
    _patch(chemin, poser)
    r = rendu.rendre(chemin, FACE, "Y", resolution=66)
    a = rendu.lineaire_vers_srgb
    # Le point (x, y) de l'image lit la texture en (2x mod 1, 2y mod 1) ; au quart haut-gauche : rouge.
    np.testing.assert_allclose(a(r.albedo[8, 8]), [1, 0, 0], atol=0.02)
    np.testing.assert_allclose(a(r.albedo[8, 40]), [1, 0, 0], atol=0.02)        # deuxième copie, à droite
    np.testing.assert_allclose(a(r.albedo[40, 8]), [1, 0, 0], atol=0.02)        # troisième copie, en bas


# ---------------------------------------------------------------------------------------------- invariances

def _soupe(positions, faces, uv, rng):
    """Mêmes triangles en soupe : sommets non partagés, ordre des faces mélangé."""
    ordre = rng.permutation(len(faces))
    f = np.asarray(faces)[ordre]
    return positions[f].reshape(-1, 3), np.arange(3 * len(f)).reshape(-1, 3), uv[f].reshape(-1, 2)


def test_une_soupe_de_triangles_rend_le_meme_albedo_que_le_maillage_indexe(tmp_path, motif):
    p, f, uv = base._quadrilatere(24)
    tex = base._octets(motif)
    a = base._ecrire_glb(tmp_path / "a.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex}])
    ps, fs, uvs = _soupe(p, f, uv, np.random.default_rng(3))
    b = base._ecrire_glb(tmp_path / "b.glb", [{"positions": ps, "faces": fs, "uv": uvs, "image": tex}])
    ra, rb = rendu.rendre(a, FACE, "Y", 96), rendu.rendre(b, FACE, "Y", 96)
    assert (ra.couverture == rb.couverture).all()
    np.testing.assert_allclose(ra.albedo[ra.couverture], rb.albedo[rb.couverture], atol=1e-6)


def test_l_unite_multipliee_par_mille_rend_la_meme_image(tmp_path, motif):
    p, f, uv = base._quadrilatere(8)
    tex = base._octets(motif)
    a = base._ecrire_glb(tmp_path / "a.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex}])
    b = base._ecrire_glb(tmp_path / "b.glb", [{"positions": p * 1000.0, "faces": f, "uv": uv, "image": tex}])
    ra, rb = rendu.rendre(a, FACE, "Y", 96), rendu.rendre(b, FACE, "Y", 96)
    assert (ra.couverture == rb.couverture).all()
    np.testing.assert_allclose(ra.albedo[ra.couverture], rb.albedo[rb.couverture], atol=1e-5)
    assert np.isclose(rb.camera["taille_pixel"], 1000.0 * ra.camera["taille_pixel"], rtol=1e-6)


def _rotation(axe, degres):
    axe = np.asarray(axe, dtype=np.float64) / np.linalg.norm(axe)
    a = np.radians(degres)
    k = np.array([[0, -axe[2], axe[1]], [axe[2], 0, -axe[0]], [-axe[1], axe[0], 0]])
    return np.eye(3) + np.sin(a) * k + (1 - np.cos(a)) * k @ k


def _paire_tournee(tmp_path, motif):
    p, f, uv = base._quadrilatere(8)
    tex = base._octets(motif)
    R = _rotation([1.0, 2.0, -0.5], 37.0)
    a = base._ecrire_glb(tmp_path / "a.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex}])
    b = base._ecrire_glb(tmp_path / "b.glb", [{"positions": p @ R.T + [40.0, -12.0, 7.0], "faces": f, "uv": uv,
                                                "image": tex}])
    return (rendu.rendre(a, FACE, "Y", 96),
            rendu.rendre(b, R @ np.array(FACE), R @ np.array([0.0, 1.0, 0.0]), 96))


def test_rotation_et_translation_rigides_rendent_le_meme_albedo(tmp_path, motif):
    """Fichier tourné autour d'un axe quelconque + translaté, caméra et verticale tournées de même : albédo identique
    sur les pixels couverts par les deux rendus."""
    ra, rb = _paire_tournee(tmp_path, motif)
    commun = ra.couverture & rb.couverture
    assert commun.sum() > 0.9 * ra.couverture.sum()
    assert np.abs(ra.albedo[commun] - rb.albedo[commun]).max() < 1e-3


def test_rotation_et_translation_rigides_rendent_la_meme_couverture(tmp_path, motif):
    """Même objet, même caméra relative : la couverture ne doit pas dépendre du bruit float32 de l'écriture."""
    ra, rb = _paire_tournee(tmp_path, motif)
    assert abs(int(ra.couverture.sum()) - int(rb.couverture.sum())) <= 0.005 * ra.couverture.sum(), (
        int(ra.couverture.sum()), int(rb.couverture.sum()))


def test_noeud_a_echelle_non_uniforme_negative_et_enfants(tmp_path, motif):
    """Nœud mis à l'échelle (2, 1, 1) et en miroir : la silhouette est un rectangle 2:1, l'image est retournée."""
    p, f, uv = base._quadrilatere()
    tex = np.zeros((4, 4, 3), dtype=np.uint8)
    tex[:, :2] = [255, 0, 0]
    tex[:, 2:] = [0, 0, 255]
    chemin = base._ecrire_glb(tmp_path / "n.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex}],
                              {"scale": [-2.0, 1.0, 1.0]})
    r = rendu.rendre(chemin, FACE, "Y", 130)
    lignes, colonnes = np.nonzero(r.couverture)
    assert abs((np.ptp(colonnes) + 1) / (np.ptp(lignes) + 1) - 2.0) < 0.05
    assert r.albedo[65, 100, 0] > 0.9 and r.albedo[65, 30, 2] > 0.9       # rouge à droite après le miroir
    assert not r.envers[r.couverture].any()


# --------------------------------------------------------------------------------- entrées dégénérées

def _un_triangle(tmp_path, avec_uv=True, avec_image=True):
    p = np.array([[-1, -1, 0], [1, -1, 0], [0, 1, 0]], dtype=np.float64)
    m = {"positions": p, "faces": np.array([[0, 1, 2]])}
    if avec_uv:
        m["uv"] = np.array([[0, 1], [1, 1], [0.5, 0]])
    if avec_image:
        m["image"] = np.full((8, 8, 3), 200, dtype=np.uint8)
    return base._ecrire_glb(tmp_path / "tri.glb", [m])


@pytest.fixture()
def reference_carree(reference):
    return reference


def _jamais_un_succes(r: dict) -> None:
    """Un rapport d'entrée dégénérée : jamais `mesurable` vrai, et la clé existe."""
    assert "mesurable" in r, "le rapport doit dire explicitement s'il est mesurable : %s" % sorted(r)
    assert r["mesurable"] is False, r


def test_fichier_absent_est_non_mesurable(tmp_path, reference):
    r = fidelite.mesurer(tmp_path / "absent.glb", reference)
    _jamais_un_succes(r)


def test_fichier_corrompu_est_non_mesurable(tmp_path, reference):
    chemin = tmp_path / "corrompu.glb"
    chemin.write_bytes(b"glTF" + b"\x00" * 60)
    _jamais_un_succes(fidelite.mesurer(chemin, reference))
    chemin2 = tmp_path / "texte.glb"
    chemin2.write_bytes(b"pas un fichier 3d")
    _jamais_un_succes(fidelite.mesurer(chemin2, reference))


def test_reference_absente_ou_illisible_est_non_mesurable(tmp_path, motif):
    chemin = base._quad_texture(tmp_path / "q.glb", base._octets(motif))
    _jamais_un_succes(fidelite.mesurer(chemin, tmp_path / "absente.png"))
    (tmp_path / "x.png").write_bytes(b"pas une image")
    _jamais_un_succes(fidelite.mesurer(chemin, tmp_path / "x.png"))


def test_un_modele_sans_uv_mais_avec_texture_est_non_mesurable_en_couleur(tmp_path, reference):
    r = fidelite.mesurer(_un_triangle(tmp_path, avec_uv=False), reference, pose=POSE_FACE)
    assert r.get("couleur", {}).get("mesurable") is False or r.get("mesurable") is False, r
    _jamais_un_succes(r)


def test_texture_illisible_est_non_mesurable_en_couleur(tmp_path, reference):
    chemin = _un_triangle(tmp_path)

    def casser(gltf):
        gltf["images"][0]["mimeType"] = "image/png"

    gltf, binaire = animation_gltf._decoder(chemin.read_bytes())
    vue = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
    for i in range(vue["byteOffset"], vue["byteOffset"] + vue["byteLength"]):
        binaire[i] = 0
    animation_gltf._ecrire(chemin, gltf, binaire)
    r = fidelite.mesurer(chemin, reference, pose=POSE_FACE)
    _jamais_un_succes(r)


def test_un_modele_sans_texture_ni_couleur_n_a_pas_de_fidelite_de_couleur(tmp_path, reference):
    """Sans texture ni couleur de sommet, la « couleur » est un facteur : le dire, pas la mesurer comme un rendu."""
    r = fidelite.mesurer(_un_triangle(tmp_path, avec_uv=False, avec_image=False), reference, pose=POSE_FACE)
    couleur_mesuree = r.get("couleur", {}).get("mesurable") is True
    signale = any("texture" in l or "couleur" in l for l in r.get("limites", [])) or "albedo_source" in r
    assert (not couleur_mesuree) or signale, r


def test_maillage_vide_une_seule_face_et_stl(tmp_path, reference):
    vide = base._ecrire_glb(tmp_path / "vide.glb", [{"positions": np.zeros((3, 3)), "faces": np.zeros((0, 3))}])
    _jamais_un_succes(fidelite.mesurer(vide, reference))
    r = fidelite.mesurer(_un_triangle(tmp_path), reference)           # pose retrouvée : ne doit pas planter
    assert "mesurable" in r
    if r["mesurable"]:
        assert np.isfinite(r["silhouette"]["recouvrement"])
    stl = tmp_path / "t.stl"
    stl.write_text("solid t\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n"
                   "endloop\nendfacet\nendsolid t\n")
    r = fidelite.mesurer(stl, reference, pose=POSE_FACE)
    _jamais_un_succes(r)


def test_positions_non_finies_ne_donnent_pas_un_rapport_mesurable(tmp_path, reference):
    p, f, uv = base._quadrilatere(2)
    p = p.copy()
    p[3] = np.nan
    chemin = base._ecrire_glb(tmp_path / "nan.glb", [{"positions": p, "faces": f, "uv": uv,
                                                       "image": np.full((8, 8, 3), 90, np.uint8)}])
    r = fidelite.mesurer(chemin, reference, pose=POSE_FACE)
    if r.get("mesurable"):
        flat = json.dumps(r)
        assert "NaN" not in flat and "Infinity" not in flat, r


@pytest.mark.parametrize("position", [[0.0, 0.0, 0.0], [0.0, 1.0, 0.0], [np.nan, 0.0, 1.0]])
def test_pose_imposee_degeneree_est_non_mesurable(tmp_path, motif, reference, position):
    chemin = base._quad_texture(tmp_path / "q.glb", base._octets(motif))
    r = fidelite.mesurer(chemin, reference, pose={"position": position, "verticale": "Y"})
    _jamais_un_succes(r)


def test_reference_minuscule_ou_pleine_ne_plante_pas(tmp_path, motif):
    chemin = base._quad_texture(tmp_path / "q.glb", base._octets(motif))
    petite = np.zeros((20, 20, 4), np.uint8)
    petite[5:15, 5:15] = [200, 10, 10, 255]
    _jamais_un_succes(fidelite.mesurer(chemin, petite, pose=POSE_FACE))
    un_pixel = np.zeros((9, 9, 4), np.uint8)
    un_pixel[4, 4] = [200, 10, 10, 255]
    _jamais_un_succes(fidelite.mesurer(chemin, un_pixel, pose=POSE_FACE))


def test_un_canal_nul_ne_fait_pas_disparaitre_le_verdict(tmp_path, reference):
    """Un modèle et une référence rouges purs : le gain par canal est indéfini, le rapport doit rester explicite."""
    p, f, uv = base._quadrilatere()
    rouge = np.zeros((16, 16, 3), np.uint8)
    rouge[..., 0] = 200
    chemin = base._ecrire_glb(tmp_path / "rouge.glb", [{"positions": p, "faces": f, "uv": uv, "image": rouge}])
    ref = np.zeros((300, 300, 4), np.uint8)
    ref[20:280, 20:280] = [200, 0, 0, 255]
    r = fidelite.mesurer(chemin, ref, pose=POSE_FACE)
    assert "mesurable" in r, sorted(r)
    if r["couleur"].get("mesurable") is False:
        # la silhouette, elle, est mesurée : l'écart de couleur brut aussi devrait l'être
        assert "fine" in r["couleur"], r["couleur"]


# --------------------------------------------------------------------------- finesse du maillage et du tramage

def test_des_faces_longues_et_minces_couvrent_la_meme_surface(tmp_path, motif):
    """20 000 bandes de 0,006 px de large, 62 px de long : la surface rendue doit rester pleine."""
    n = 20000
    s = np.linspace(-1, 1, n + 1)
    positions = np.concatenate([np.stack([s, np.full_like(s, -1.0), np.zeros_like(s)], axis=-1),
                                np.stack([s, np.full_like(s, 1.0), np.zeros_like(s)], axis=-1)])
    bas, haut = np.arange(n + 1), np.arange(n + 1) + n + 1
    faces = np.concatenate([np.stack([bas[:-1], bas[1:], haut[1:]], axis=-1),
                            np.stack([bas[:-1], haut[1:], haut[:-1]], axis=-1)])
    chemin = base._ecrire_glb(tmp_path / "bandes.glb", [{"positions": positions, "faces": faces,
                                                          "facteur": [0.5, 0.5, 0.5, 1.0]}])
    r = rendu.rendre(chemin, FACE, "Y", 64)
    assert r.couverture.sum() >= 0.98 * 62 * 62, "couverture %d / %d" % (r.couverture.sum(), 62 * 62)


def test_une_surface_dense_en_faces_sous_le_pixel_garde_la_meme_image(tmp_path, motif):
    """Même surface en 2 triangles et en 720 000 faces d'environ 0,05 px² : l'image doit être la même."""
    tex = base._octets(motif)
    p, f, uv = base._quadrilatere(1)
    a = base._ecrire_glb(tmp_path / "a.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex}])
    p2, f2, uv2 = base._quadrilatere(600)
    b = base._ecrire_glb(tmp_path / "b.glb", [{"positions": p2, "faces": f2, "uv": uv2, "image": tex}])
    ra, rb = rendu.rendre(a, FACE, "Y", 195), rendu.rendre(b, FACE, "Y", 195)
    assert abs(int(ra.couverture.sum()) - int(rb.couverture.sum())) <= 0.005 * ra.couverture.sum()
    commun = ra.couverture & rb.couverture
    e = np.abs(ra.albedo[commun] - rb.albedo[commun])
    assert e.mean() < 0.01 and np.percentile(e, 99) < 0.08, (e.mean(), np.percentile(e, 99))


def test_biais_de_position_des_faces_minuscules(tmp_path):
    """Dégradé horizontal exact : la moyenne de l'albédo rendu ne doit pas se décaler quand on découpe fin."""
    tex = np.zeros((2, 256, 3), np.uint8)
    tex[:, :, 0] = np.arange(256)[None, :]
    p1, f1, uv1 = base._quadrilatere(1)
    p2, f2, uv2 = base._quadrilatere(600)
    a = base._ecrire_glb(tmp_path / "a.glb", [{"positions": p1, "faces": f1, "uv": uv1, "image": tex,
                                                "enveloppement": (33071, 33071)}])
    b = base._ecrire_glb(tmp_path / "b.glb", [{"positions": p2, "faces": f2, "uv": uv2, "image": tex,
                                                "enveloppement": (33071, 33071)}])
    ra, rb = rendu.rendre(a, FACE, "Y", 195), rendu.rendre(b, FACE, "Y", 195)
    ligne = 97
    ecart_px = np.nanmean(ra.albedo[ligne, 2:-2, 0] - rb.albedo[ligne, 2:-2, 0]) \
        / np.nanmean(np.diff(ra.albedo[ligne, 2:-2, 0]))
    assert abs(ecart_px) < 0.15, "décalage systématique de %.2f pixel de rendu" % ecart_px


def _texture_fine(n, sigma_texels):
    from scipy import ndimage

    rng = np.random.default_rng(5)
    bruit = ndimage.gaussian_filter(rng.normal(size=(n, n, 3)), (sigma_texels, sigma_texels, 0))
    bruit /= np.abs(bruit).max()
    return np.clip(128 + 110 * bruit, 0, 255).astype(np.uint8)


def test_la_fidelite_ne_depend_pas_de_la_resolution_d_une_texture_tres_fine(tmp_path):
    """Même image fine portée à 1024 px et à 4096 px (mêmes détails visibles à l'échelle de la grille)."""
    from PIL import Image

    grande = _texture_fine(4096, 1.5)
    petite = np.asarray(Image.fromarray(grande).resize((1024, 1024), Image.BOX))
    reduite = np.asarray(Image.fromarray(grande).resize((512, 512), Image.BOX)) / 255.0
    ref = base._reference(rendu.srgb_vers_lineaire(reduite), marge=64)
    r_grande = base._fidelite(base._quad_texture(tmp_path / "g.glb", grande), ref)
    r_petite = base._fidelite(base._quad_texture(tmp_path / "p.glb", petite), ref)
    assert abs(r_grande["couleur"]["fine"]["mediane"] - r_petite["couleur"]["fine"]["mediane"]) < 0.5, (
        r_grande["couleur"]["fine"], r_petite["couleur"]["fine"])
    assert abs(r_grande["detail"]["rapport_energie_haute_frequence"]
               - r_petite["detail"]["rapport_energie_haute_frequence"]) < 0.1, (
        r_grande["detail"], r_petite["detail"])


@pytest.mark.parametrize("taille", [64, 128, 512])
def test_un_modele_parfait_reste_parfait_quelle_que_soit_la_taille_de_la_reference(tmp_path, motif, taille):
    from PIL import Image

    image = np.asarray(Image.fromarray(base._octets(motif)).resize((taille, taille), Image.LANCZOS))
    ref = np.zeros((taille + 32, taille + 32, 4), np.uint8)
    ref[16:16 + taille, 16:16 + taille, :3] = image
    ref[16:16 + taille, 16:16 + taille, 3] = 255
    r = base._fidelite(base._quad_texture(tmp_path / "q.glb", base._octets(motif)), ref)
    assert r["couleur"]["fine"]["mediane"] < 1.5, r["couleur"]
    assert r["structure"]["correlation_gradients"] > 0.9, r["structure"]
    assert 0.7 < r["detail"].get("rapport_energie_haute_frequence", 0.9) < 1.3, r["detail"]


def test_la_couleur_du_fond_transparent_de_la_reference_est_sans_effet(tmp_path, motif, reference, parfait):
    sale = reference.copy()
    fond = sale[..., 3] == 0
    sale[fond, :3] = [0, 255, 0]
    r = base._fidelite(base._quad_texture(tmp_path / "q.glb", base._octets(motif)), sale)
    assert abs(r["couleur"]["fine"]["mediane"] - parfait["couleur"]["fine"]["mediane"]) < 0.05
    assert abs(r["structure"]["correlation_gradients"] - parfait["structure"]["correlation_gradients"]) < 0.01


def test_la_reference_entierement_opaque_est_mesuree_comme_les_autres(tmp_path, motif, parfait):
    plein = np.zeros((1024, 1024, 4), np.uint8)
    plein[..., :3] = base._octets(motif)
    plein[..., 3] = 255
    r = base._fidelite(base._quad_texture(tmp_path / "q.glb", base._octets(motif)), plein)
    assert abs(r["couleur"]["fine"]["mediane"] - parfait["couleur"]["fine"]["mediane"]) < 0.3


def test_pose_retrouvee_sur_un_objet_dont_la_verticale_est_z(tmp_path, motif, reference, parfait):
    """Le même quadrilatère couché (haut = +Z, face vers -Y) : la pose retrouvée doit redonner la même fidélité.

    Assertion sur la verticale corrigée le 28/11/2026 ; le reste du test est inchangé. Ce test exigeait
    `pose.verticale == "Z"` : l'instrument cherchait alors la verticale parmi Y et Z, et cette liberté laissait la
    recherche coucher un modèle à la forme fausse pour lui faire recouvrir sa référence (pavé 1,35 fois trop
    large lu à plus de 0,9 : tests_agi/test_fidelite_perspective_contre.py, section 3). La mesure se fait
    désormais sur la verticale que le format définit (glTF 2.0 § 3.4 : +Y en haut). La pose est toujours
    retrouvée, avec la même fidélité (mesuré : recouvrement 1,0, contours 0,9997), mais elle se dit autrement :
    caméra SOUS le modèle (élévation mesurée -87,5°), ce qui est la vérité d'un fichier livré couché et ce que
    doit lire un contrôle « livré droit »."""
    p, f, uv = base._quadrilatere()
    R = _rotation([1, 0, 0], 90.0)
    chemin = base._ecrire_glb(tmp_path / "z.glb", [{"positions": p @ R.T, "faces": f, "uv": uv,
                                                    "image": base._octets(motif)}])
    r = fidelite.mesurer(chemin, reference)
    assert r["mesurable"] is True and r["pose"]["verticale"] == "Y", r["pose"]
    assert r["camera"]["elevation_deg"] < -80.0, r["camera"]
    assert r["silhouette"]["recouvrement"] > 0.99, r["silhouette"]
    # Quad plat : face et dos de même silhouette. L'instrument doit rapporter les deux lectures, l'une est exacte.
    lectures = [r] + ([r["pose_rivale"]] if "pose_rivale" in r else [])
    assert min(x["couleur"]["fine"]["mediane"] for x in lectures) < 1.0


# ------------------------------------------------------------------------------------- pose et référence

def _ellipsoide(nu=72, nv=36, axes=(1.0, 1.3, 0.6)):
    u, v = np.meshgrid(np.linspace(0, 1, nu + 1), np.linspace(0, 1, nv + 1), indexing="xy")
    th, ph = u * 2 * np.pi, v * np.pi
    p = np.stack([axes[0] * np.sin(ph) * np.sin(th), axes[1] * np.cos(ph), axes[2] * np.sin(ph) * np.cos(th)],
                 axis=-1).reshape(-1, 3)
    uv = np.stack([u, v], axis=-1).reshape(-1, 2)
    faces = []
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            faces += [(a, a + 1, a + nu + 2), (a, a + nu + 2, a + nu + 1)]
    faces = np.array(faces)
    n = np.cross(p[faces[:, 1]] - p[faces[:, 0]], p[faces[:, 2]] - p[faces[:, 0]])
    retourner = (n * p[faces].mean(axis=1)).sum(axis=1) < 0
    faces[retourner] = faces[retourner][:, ::-1]
    return p, faces, uv


def _reference_rendue(modele, azimut, hauteur, cote=600):
    a, e = np.radians(azimut), np.radians(hauteur)
    r = rendu.rendre(modele, [np.cos(e) * np.sin(a), np.sin(e), np.cos(e) * np.cos(a)], "Y", cote)
    sortie = np.zeros((cote, cote, 4), np.uint8)
    sortie[r.couverture, :3] = np.rint(rendu.lineaire_vers_srgb(r.albedo[r.couverture]) * 255)
    sortie[r.couverture, 3] = 255
    return sortie


@pytest.mark.parametrize("azimut,hauteur", [(15.0, 0.0), (7.5, 0.0), (10.0, 5.0), (-12.0, 0.0)])
def test_un_modele_qui_est_sa_propre_reference_mesure_une_fidelite_quasi_parfaite(tmp_path, motif, azimut, hauteur):
    """Ellipsoïde texturé, référence = son rendu depuis un point de vue quelconque. Quelle que soit la pose, la
    fidélité du modèle à une image qui EST le modèle doit être bonne : sinon la pose retrouvée ou la mesure est fausse."""
    p, f, uv = _ellipsoide()
    chemin = base._ecrire_glb(tmp_path / "e.glb", [{"positions": p, "faces": f, "uv": uv, "image": base._octets(motif)}])
    modele = rendu.charger(chemin)
    r = fidelite.mesurer(modele, _reference_rendue(modele, azimut, hauteur))
    assert r["mesurable"] is True
    lectures = [r] + ([r["pose_rivale"]] if "pose_rivale" in r else [])
    meilleure = max(x["structure"]["correlation_gradients"] for x in lectures)
    assert meilleure > 0.8, "structure %s, ΔE %s, pose %s" % (
        [x["structure"]["correlation_gradients"] for x in lectures], [x["couleur"]["fine"] for x in lectures], r["pose"])
    assert min(x["couleur"]["fine"]["mediane"] for x in lectures) < 2.0


def test_une_pose_hors_grille_ne_fait_pas_chuter_la_structure_d_un_modele_parfait(tmp_path, motif):
    """Même ellipsoïde, pose imposée à 7,5° de la bonne : l'écart de pose seul ne doit pas diviser la structure par deux."""
    p, f, uv = _ellipsoide()
    chemin = base._ecrire_glb(tmp_path / "e.glb", [{"positions": p, "faces": f, "uv": uv, "image": base._octets(motif)}])
    modele = rendu.charger(chemin)
    ref = _reference_rendue(modele, 30.0, 0.0)
    juste = fidelite.mesurer(modele, ref, pose={"position": [np.sin(np.radians(30)), 0, np.cos(np.radians(30))],
                                                 "verticale": "Y"})
    decale = fidelite.mesurer(modele, ref, pose={"position": [np.sin(np.radians(37.5)), 0, np.cos(np.radians(37.5))],
                                                  "verticale": "Y"})
    assert juste["structure"]["correlation_gradients"] > 0.95
    assert decale["structure"]["correlation_gradients"] > 0.5 * juste["structure"]["correlation_gradients"], (
        juste["structure"]["correlation_gradients"], decale["structure"]["correlation_gradients"])


def test_recalage_du_contenu_donne_le_bon_signe_et_la_bonne_amplitude(tmp_path, motif, reference):
    dec = np.roll(motif, 12, axis=1)                      # le contenu du modèle est 12 texels trop à droite
    r = base._fidelite(base._quad_texture(tmp_path / "s.glb", base._octets(dec)), reference)
    dx, dy = r["recalage_contenu"]["deplacement_relatif"]
    assert abs(dx + 12 / 1024) < 0.003 and abs(dy) < 0.003
    assert r["recalage_contenu"]["correlation_gradients"] > 0.95 > r["structure"]["correlation_gradients"]


@pytest.mark.parametrize("fabrique", [lambda a: a.astype(np.float32), lambda a: a.astype(np.uint16) * 257])
def test_une_reference_en_tableau_d_une_autre_echelle_n_est_pas_prise_pour_du_0_1(tmp_path, motif, reference,
                                                                                   fabrique):
    """Un tableau float 0..255 ou uint16 0..65535 (imageio, cv2) doit être refusé ou correctement mis à l'échelle."""
    chemin = base._quad_texture(tmp_path / "q.glb", base._octets(motif))
    r = fidelite.mesurer(chemin, fabrique(reference), pose=POSE_FACE)
    assert r["mesurable"] is False or r["couleur"]["fine"]["mediane"] < 1.0, r["couleur"]["fine"]


def test_un_maillage_skinne_ignore_la_transformation_de_son_noeud(tmp_path):
    """glTF 2.0 § 3.7.3.3 : la transformation du nœud d'un maillage skinné est ignorée, seuls les joints comptent."""
    p, f, _ = base._quadrilatere()
    g = base._ecrire_glb(tmp_path / "s.glb", [{"positions": p, "faces": f}, {"positions": p * 0.5, "faces": f}])

    def poser(gltf):
        prims = gltf["meshes"][0]["primitives"]
        gltf["meshes"] = [{"primitives": [prims[0]]}, {"primitives": [prims[1]]}]
        gltf["nodes"] = [{"mesh": 0, "skin": 0}, {"mesh": 1, "skin": 0, "translation": [10.0, 0.0, 0.0]}, {}]
        gltf["scenes"] = [{"nodes": [0, 1, 2]}]
        gltf["skins"] = [{"joints": [2]}]
    _patch(g, poser)
    m = rendu.charger(g)
    assert m.sommets[:, 0].max() <= 1.0 + 1e-6, "la translation du nœud skinné a été appliquée (x max %.2f)" % (
        m.sommets[:, 0].max())
