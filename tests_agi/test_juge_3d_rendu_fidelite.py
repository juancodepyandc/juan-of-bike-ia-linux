"""Rendu de mesure et fidélité à la référence — mesurés sur des formes dont la réponse est connue.

Aucune forme ne représente un sujet : un quadrilatère, un pavé, et une image de référence synthétique faite
d'aplats, de disques, de barres et d'un grain fin, asymétrique pour qu'un miroir se voie. Le modèle porte cette
image en texture : sa fidélité doit être quasi parfaite, puis se dégrader exactement là où on l'abîme (flou,
teinte, exposition, étirement, miroir), et ne pas bouger quand seule la façon de l'écrire change (découpage en
triangles, transformation du nœud, résolution de la texture, coordonnées de texture répétées).
"""
from __future__ import annotations

import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import fidelite  # noqa: E402
from juge_3d import rendu  # noqa: E402

FACE = [0.0, 0.0, 1.0]          # caméra posée sur +Z, verticale Y : la face avant du quadrilatère
POSE_FACE = {"position": FACE, "verticale": "Y"}


# ----------------------------------------------------------------------------------- écriture d'un GLB

def _png(image: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    Image.fromarray(np.asarray(image, dtype=np.uint8)).save(tampon, format="PNG")
    return tampon.getvalue()


def _ecrire_glb(chemin: Path, morceaux: list[dict], noeud: dict | None = None) -> Path:
    """GLB minimal : un nœud (transformation optionnelle), un maillage, une primitive par morceau.

    Morceau : positions (n, 3), faces (m, 3), et au choix uv (n, 2), couleurs (n, 3|4), facteur RGBA, image
    (uint8 RGB ou RGBA), mode_alpha, enveloppement (wrapS, wrapT).
    """
    binaire = bytearray()
    gltf: dict = {"asset": {"version": "2.0"}, "buffers": [{}], "bufferViews": [], "accessors": [],
                  "materials": [], "meshes": [{"primitives": []}], "nodes": [dict(noeud or {}, mesh=0)],
                  "scenes": [{"nodes": [0]}], "scene": 0}

    def vue(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(gltf["bufferViews"]) - 1

    def accesseur(valeurs: np.ndarray, type_: str, composant: int) -> int:
        dtype = np.float32 if composant == 5126 else np.uint32
        a = np.ascontiguousarray(valeurs, dtype=dtype)
        entree = {"bufferView": vue(a.tobytes()), "componentType": composant, "count": int(len(a)), "type": type_}
        if type_ == "VEC3" and composant == 5126:
            entree.update({"min": a.min(axis=0).tolist(), "max": a.max(axis=0).tolist()})
        gltf["accessors"].append(entree)
        return len(gltf["accessors"]) - 1

    for m in morceaux:
        attributs = {"POSITION": accesseur(m["positions"], "VEC3", 5126)}
        if m.get("uv") is not None:
            attributs["TEXCOORD_0"] = accesseur(m["uv"], "VEC2", 5126)
        if m.get("couleurs") is not None:
            c = np.asarray(m["couleurs"])
            attributs["COLOR_0"] = accesseur(c, "VEC%d" % c.shape[1], 5126)
        pbr: dict = {"baseColorFactor": list(m.get("facteur", [1.0, 1.0, 1.0, 1.0]))}
        if m.get("image") is not None:
            gltf.setdefault("images", []).append({"bufferView": vue(_png(m["image"])), "mimeType": "image/png"})
            texture = {"source": len(gltf["images"]) - 1}
            if m.get("enveloppement"):
                gltf.setdefault("samplers", []).append({"wrapS": m["enveloppement"][0], "wrapT": m["enveloppement"][1]})
                texture["sampler"] = len(gltf["samplers"]) - 1
            gltf.setdefault("textures", []).append(texture)
            pbr["baseColorTexture"] = {"index": len(gltf["textures"]) - 1}
        gltf["materials"].append({"pbrMetallicRoughness": pbr, "alphaMode": m.get("mode_alpha", "OPAQUE")})
        gltf["meshes"][0]["primitives"].append({"attributes": attributs, "material": len(gltf["materials"]) - 1,
                                                "indices": accesseur(np.asarray(m["faces"]).reshape(-1), "SCALAR", 5125)})
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"][0]["byteLength"] = len(binaire)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))
    return chemin


# --------------------------------------------------------------------------------------- formes et images

def _quadrilatere(subdivisions: int = 1, largeur: float = 2.0, hauteur: float = 2.0):
    """Quadrilatère dans le plan z = 0, face vers +Z ; la texture s'y lit droite, haut de l'image en haut."""
    k = subdivisions + 1
    s, t = np.meshgrid(np.linspace(0.0, 1.0, k), np.linspace(0.0, 1.0, k), indexing="xy")
    positions = np.stack([(s - 0.5) * largeur, (0.5 - t) * hauteur, np.zeros_like(s)], axis=-1).reshape(-1, 3)
    uv = np.stack([s, t], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(subdivisions):
        for j in range(subdivisions):
            a, b, c, d = i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j
            faces += [(a, d, c), (a, c, b)]
    return positions, np.asarray(faces), uv


def _motif(n: int = 1024) -> np.ndarray:
    """Image de référence synthétique, en lumière linéaire dans [0,02 ; 0,6] (place pour l'éclaircir).

    1024 px pour une grille de mesure de 256 : quatre texels par pixel de grille, comme l'atlas d'un vrai
    modèle. Le grain a une taille fixe rapportée à l'image, pour porter du détail à l'échelle de la grille.
    """
    from scipy import ndimage

    y, x = np.mgrid[0:n, 0:n] / n
    lin = np.stack([0.10 + 0.30 * x, 0.08 + 0.25 * y * (1 - x), 0.12 + 0.20 * (1 - y)], axis=-1)
    for cx, cy, r, couleur in ((0.30, 0.28, 0.12, (0.55, 0.10, 0.05)), (0.70, 0.62, 0.18, (0.05, 0.40, 0.15)),
                               (0.22, 0.75, 0.08, (0.50, 0.50, 0.10))):
        lin[(x - cx) ** 2 + (y - cy) ** 2 < r * r] = couleur
    lin[(np.abs(y - 0.45) < 0.02) & (x > 0.55)] = (0.02, 0.02, 0.30)
    lin[(np.abs(x - 0.85) < 0.015) & (y < 0.4)] = (0.58, 0.55, 0.50)
    grain = ndimage.gaussian_filter(np.random.default_rng(11).normal(size=(n, n)), 1.2 * n / 512)
    lin *= 1.0 + 0.9 * grain[..., None] / np.abs(grain).max()
    return np.clip(lin, 0.02, 0.6)


def _octets(lineaire: np.ndarray) -> np.ndarray:
    return np.rint(rendu.lineaire_vers_srgb(lineaire) * 255).astype(np.uint8)


def _reference(lineaire: np.ndarray, marge: int = 128) -> np.ndarray:
    """Image détourée : le motif opaque au milieu d'un fond transparent."""
    n = lineaire.shape[0]
    sortie = np.zeros((n + 2 * marge, n + 2 * marge, 4), dtype=np.uint8)
    sortie[marge:marge + n, marge:marge + n, :3] = _octets(lineaire)
    sortie[marge:marge + n, marge:marge + n, 3] = 255
    return sortie


@pytest.fixture(scope="module")
def motif() -> np.ndarray:
    return _motif()


@pytest.fixture(scope="module")
def reference(motif) -> np.ndarray:
    return _reference(motif)


def _quad_texture(chemin: Path, texture: np.ndarray, subdivisions: int = 1, noeud: dict | None = None,
                  largeur: float = 2.0, decalage_uv=(0.0, 0.0)) -> Path:
    positions, faces, uv = _quadrilatere(subdivisions, largeur=largeur)
    return _ecrire_glb(chemin, [{"positions": positions, "faces": faces, "uv": uv + np.asarray(decalage_uv),
                                 "image": texture}], noeud)


def _fidelite(chemin: Path, reference: np.ndarray, pose=POSE_FACE) -> dict:
    r = fidelite.mesurer(chemin, reference, pose=pose)
    assert r["mesurable"] is True, r
    return r


# ------------------------------------------------------------------------------------------------- rendu

def test_un_quadrilatere_couvre_exactement_les_centres_de_pixels_qu_il_contient(tmp_path):
    positions, faces, _ = _quadrilatere()
    chemin = _ecrire_glb(tmp_path / "q.glb", [{"positions": positions, "faces": faces, "facteur": [0.2, 0.4, 0.6, 1.0]}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=64)
    # Une marge d'un pixel de chaque côté : les centres 1 à 62 sont dans le carré, sur les deux axes.
    assert int(r.couverture.sum()) == 62 * 62
    assert not r.couverture[0].any() and not r.couverture[:, -1].any()
    np.testing.assert_allclose(r.albedo[r.couverture], np.tile([0.2, 0.4, 0.6], (62 * 62, 1)), atol=1e-12)
    np.testing.assert_allclose(r.normale[r.couverture], np.tile([0.0, 0.0, 1.0], (62 * 62, 1)), atol=1e-12)
    assert not r.envers.any() and r.albedo_connu[r.couverture].all()
    assert set(np.unique(r.face[r.couverture])) == {0, 1} and (r.primitive[r.couverture] == 0).all()
    assert np.isnan(r.albedo[~r.couverture]).all() and (r.face[~r.couverture] == -1).all()
    dos = rendu.rendre(chemin, [0.0, 0.0, -1.0], "Y", resolution=64)
    assert dos.envers[dos.couverture].all(), "vue de dos, la face tourne le dos à la caméra"


def test_la_premiere_surface_l_emporte_et_sa_profondeur_est_mesuree(tmp_path):
    p, f, _ = _quadrilatere()
    devant = p * [0.5, 0.5, 1.0] + [0.5, 0.0, 0.5]           # plus petit, plus près de la caméra
    chemin = _ecrire_glb(tmp_path / "deux.glb", [{"positions": p, "faces": f, "facteur": [1, 0, 0, 1]},
                                                 {"positions": devant, "faces": f, "facteur": [0, 0, 1, 1]}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=128)
    recouvre = r.primitive == 1
    assert 0.2 < recouvre.sum() / r.couverture.sum() < 0.3      # un quart de l'aire, devant
    np.testing.assert_allclose(r.albedo[recouvre], np.tile([0, 0, 1], (int(recouvre.sum()), 1)))
    fond = r.couverture & ~recouvre
    assert abs(float(np.nanmean(r.profondeur[fond]) - np.nanmean(r.profondeur[recouvre])) - 0.5) < 1e-9
    # La plus grande étendue va d'un bord de pixel à l'autre, un pixel de marge de chaque côté.
    assert np.isclose(r.camera["taille_pixel"] * (128 - 2), 2.0)


def test_couleur_de_base_texture_srgb_facteur_et_couleurs_de_sommets(tmp_path):
    p, f, uv = _quadrilatere()
    texture = np.full((4, 4, 3), 128, dtype=np.uint8)
    couleurs = np.array([[1, 0, 0], [0, 0, 1], [1, 0, 0], [0, 0, 1]], dtype=np.float64)  # gauche rouge, droite bleu
    chemin = _ecrire_glb(tmp_path / "c.glb", [{"positions": p, "faces": f, "uv": uv, "image": texture,
                                               "couleurs": couleurs, "facteur": [0.5, 1.0, 1.0, 1.0]}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=65)
    gris = rendu.SRGB_VERS_LINEAIRE[128]
    milieu = r.albedo[32, 32]                               # à mi-chemin du rouge et du bleu
    np.testing.assert_allclose(milieu, [0.5 * gris * 0.5, 0.0, gris * 0.5], atol=1e-9)
    # Le quadrilatère va du bord gauche du pixel 1 au bord droit du pixel 63 : le centre du pixel 1 est à
    # un demi-pixel du bord, soit 0,5 / 63 de la largeur.
    t = 0.5 / 63
    np.testing.assert_allclose(r.albedo[32, 1], [0.5 * gris * (1 - t), 0.0, gris * t], atol=1e-9)


def test_decoupe_alpha_et_noeud_en_miroir(tmp_path):
    p, f, uv = _quadrilatere()
    texture = np.zeros((8, 8, 4), dtype=np.uint8)
    texture[:, :4] = [255, 0, 0, 255]                       # moitié gauche rouge et opaque
    texture[:, 4:] = [0, 255, 0, 0]                         # moitié droite transparente
    # Bornée : en répétition, le bord droit se mêlerait à bon droit à la première colonne de texels.
    chemin = _ecrire_glb(tmp_path / "m.glb", [{"positions": p, "faces": f, "uv": uv, "image": texture,
                                               "mode_alpha": "MASK", "enveloppement": (33071, 33071)}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=66)
    assert abs(r.couverture.sum() / (64 * 64) - 0.5) < 0.03
    assert r.couverture[:, :30].any() and not r.couverture[:, 36:].any()
    # Le dernier centre de pixel est à un demi-pixel du bord droit (u = 63,5 / 64) : en répétition, son alpha
    # mêle le dernier texel (transparent) au premier (opaque) ; borné, il reste celui du dernier.
    lu = {}
    for nom, env in (("repete", None), ("borne", (33071, 33071))):
        lu[nom] = rendu.rendre(_ecrire_glb(tmp_path / ("%s.glb" % nom), [
            {"positions": p, "faces": f, "uv": uv, "image": texture, "enveloppement": env}]),
            FACE, "Y", resolution=66).alpha[1:-1, -2]
    u = 63.5 / 64 * 8 - 0.5                                    # abscisse en texels du dernier centre
    np.testing.assert_allclose(lu["repete"], u - 7.0, atol=1e-6)
    np.testing.assert_allclose(lu["borne"], 0.0, atol=1e-12)

    opaque = texture.copy()
    opaque[..., 3] = 255
    miroir = _ecrire_glb(tmp_path / "miroir.glb", [{"positions": p, "faces": f, "uv": uv, "image": opaque}],
                         {"scale": [-1.0, 1.0, 1.0]})
    r = rendu.rendre(miroir, FACE, "Y", resolution=66)
    assert r.couverture.sum() == 64 * 64
    assert not r.envers[r.couverture].any(), "le miroir rétablit l'enroulement : la face regarde toujours +Z"
    assert r.albedo[32, 60, 0] > 0.9 and r.albedo[32, 5, 1] > 0.9, "l'image est retournée gauche-droite"


def test_un_rendu_s_enregistre_pour_inspection(tmp_path, motif):
    chemin = _quad_texture(tmp_path / "t.glb", _octets(motif))
    r = rendu.rendre(chemin, FACE, "Y", resolution=96)
    for canal in ("albedo", "normale", "profondeur", "primitive"):
        sortie = rendu.enregistrer(r, tmp_path / ("%s.png" % canal), canal)
        assert sortie.stat().st_size > 0
    meta = r.metadonnees()
    json.dumps(meta)
    assert meta["mesurable"] is True and meta["part_albedo_connu"] == 1.0


def test_un_fichier_sans_triangle_ne_rend_rien(tmp_path):
    chemin = _ecrire_glb(tmp_path / "vide.glb", [{"positions": np.zeros((3, 3)), "faces": np.zeros((0, 3))}])
    r = rendu.rendre(chemin, FACE, "Y", resolution=32)
    assert r.mesurable is False and not r.couverture.any()


# --------------------------------------------------------------------------------------------- fidélité

@pytest.fixture(scope="module")
def parfait(tmp_path_factory, motif, reference) -> dict:
    chemin = _quad_texture(tmp_path_factory.mktemp("parfait") / "q.glb", _octets(motif))
    return _fidelite(chemin, reference)


def test_un_modele_qui_porte_la_reference_est_quasi_parfait(parfait):
    r = parfait
    assert r["silhouette"]["recouvrement"] > 0.98
    assert r["silhouette"]["ecart_contour_moyen"] < 0.005
    assert r["silhouette"]["part_reference_non_couverte"] < 0.01
    assert r["silhouette"]["part_modele_hors_reference"] < 0.01
    assert r["couleur"]["fine"]["mediane"] < 1.0 and r["couleur"]["fine"]["centile_90"] < 2.5
    assert r["couleur"]["grossiere"]["mediane"] < 0.5
    assert abs(r["decalage_global"]["exposition_ev"]) < 0.02
    assert r["structure"]["correlation_gradients"] > 0.95
    assert 0.8 < r["detail"]["rapport_energie_haute_frequence"] < 1.2
    assert max(abs(v) for v in r["recalage_contenu"]["deplacement_relatif"]) < 0.01
    json.dumps(r)


def test_une_texture_floutee_perd_le_detail_mais_garde_la_structure(tmp_path, motif, reference, parfait):
    from scipy import ndimage

    flou = np.stack([ndimage.gaussian_filter(motif[..., k], 8.0) for k in range(3)], axis=-1)
    r = _fidelite(_quad_texture(tmp_path / "flou.glb", _octets(flou)), reference)
    assert r["detail"]["rapport_energie_haute_frequence"] < 0.3 * parfait["detail"]["rapport_energie_haute_frequence"]
    assert r["structure"]["par_echelle"]["4"] > 0.8
    assert r["structure"]["correlation_gradients"] > 0.6
    assert r["couleur"]["grossiere"]["mediane"] < 1.0, "les aplats restent à leur place"


def test_une_teinte_decalee_fait_monter_l_ecart_de_couleur(tmp_path, motif, reference, parfait):
    r = _fidelite(_quad_texture(tmp_path / "teinte.glb", _octets(motif[..., [1, 2, 0]])), reference)
    assert r["couleur"]["fine"]["mediane"] > 10 * max(parfait["couleur"]["fine"]["mediane"], 0.5)
    assert r["couleur"]["grossiere"]["mediane"] > 8
    assert r["silhouette"]["recouvrement"] > 0.98, "la forme, elle, n'a pas changé"


def test_un_eclaircissement_uniforme_est_capte_par_le_decalage_global(tmp_path, motif, reference):
    r = _fidelite(_quad_texture(tmp_path / "clair.glb", _octets(motif * 1.5)), reference)
    assert abs(r["decalage_global"]["exposition_ev"] - np.log2(1.5)) < 0.03
    assert r["decalage_global"]["moyenne_lab"]["L"] > 5
    np.testing.assert_allclose(r["decalage_global"]["balance_rvb"], [1.0, 1.0, 1.0], atol=0.02)
    assert r["couleur"]["fine"]["mediane"] > 5
    assert r["couleur"]["fine_apres_correction"]["mediane"] < 1.0
    assert abs(r["decalage_global"]["moyenne_lab_apres_correction"]["L"]) < 0.5
    assert r["structure"]["correlation_gradients"] > 0.95


def test_un_objet_etire_ne_recouvre_plus_la_reference(tmp_path, motif, reference):
    r = _fidelite(_quad_texture(tmp_path / "etire.glb", _octets(motif), largeur=3.2), reference)
    # Ramené à la même plus grande dimension, un rectangle 1,6:1 ne couvre que 1/1,6 du carré.
    assert abs(r["silhouette"]["recouvrement"] - 1 / 1.6) < 0.02
    assert r["silhouette"]["part_reference_non_couverte"] > 0.3
    assert r["silhouette"]["ecart_contour_moyen"] > 0.05


def test_une_reference_en_miroir_fait_chuter_la_structure(motif, parfait, tmp_path):
    miroir = _reference(motif[:, ::-1])
    r = _fidelite(_quad_texture(tmp_path / "q.glb", _octets(motif)), miroir)
    assert r["silhouette"]["recouvrement"] > 0.98
    assert r["structure"]["correlation_gradients"] < 0.3
    assert r["recalage_contenu"]["correlation_gradients"] < 0.5, "aucune translation ne répare un miroir"


def test_un_noeud_en_miroir_porte_l_image_retournee(tmp_path, motif):
    chemin = _quad_texture(tmp_path / "m.glb", _octets(motif), noeud={"scale": [-1.0, 1.0, 1.0]})
    r = _fidelite(chemin, _reference(motif[:, ::-1]))
    assert r["structure"]["correlation_gradients"] > 0.95 and r["couleur"]["fine"]["mediane"] < 1.0


def _proche(a: dict, b: dict) -> None:
    assert abs(a["silhouette"]["recouvrement"] - b["silhouette"]["recouvrement"]) < 0.01
    assert abs(a["couleur"]["fine"]["mediane"] - b["couleur"]["fine"]["mediane"]) < 0.3
    assert abs(a["couleur"]["fine"]["centile_90"] - b["couleur"]["fine"]["centile_90"]) < 0.5
    assert abs(a["structure"]["correlation_gradients"] - b["structure"]["correlation_gradients"]) < 0.02
    assert abs(a["detail"]["rapport_energie_haute_frequence"] - b["detail"]["rapport_energie_haute_frequence"]) < 0.1


def test_la_fidelite_ne_depend_pas_du_decoupage_en_triangles(tmp_path, motif, reference, parfait):
    r = _fidelite(_quad_texture(tmp_path / "dense.glb", _octets(motif), subdivisions=32), reference)
    _proche(r, parfait)


def test_la_fidelite_ne_depend_pas_de_la_transformation_du_noeud(tmp_path, motif, reference, parfait):
    a = np.radians(90.0)
    noeud = {"scale": [2.5, 2.5, 2.5], "rotation": [0.0, np.sin(a / 2), 0.0, np.cos(a / 2)],
             "translation": [10.0, -3.0, 7.0]}
    chemin = _quad_texture(tmp_path / "tourne.glb", _octets(motif), noeud=noeud)
    # Tourné de 90° autour de la verticale, la face regarde désormais +X.
    _proche(_fidelite(chemin, reference, pose={"position": [1.0, 0.0, 0.0], "verticale": "Y"}), parfait)


def test_la_fidelite_ne_depend_pas_de_la_resolution_de_la_texture(tmp_path, motif, reference, parfait):
    """Tant que la texture reste plus fine que la grille de mesure : en deçà, le détail baisse à bon droit."""
    from PIL import Image

    image = Image.fromarray(_octets(motif))
    for cote in (768, 2048):
        texture = np.asarray(image.resize((cote, cote), Image.LANCZOS))
        _proche(_fidelite(_quad_texture(tmp_path / ("t%d.glb" % cote), texture), reference), parfait)


def test_des_coordonnees_de_texture_hors_de_l_unite_se_repetent(tmp_path, motif, reference, parfait):
    _proche(_fidelite(_quad_texture(tmp_path / "rep.glb", _octets(motif), decalage_uv=(1.0, -2.0)), reference),
            parfait)


def test_une_silhouette_symetrique_rapporte_la_pose_rivale(tmp_path, motif, reference):
    """Un pavé plat dont seule la face avant porte la référence : de face et de dos, même silhouette."""
    x, y, z = 1.0, 1.0, 0.25
    p, f, uv = _quadrilatere()
    avant = p + [0, 0, z]
    dos = p * [-1, 1, 1] - [0, 0, z]                          # retourné : regarde -Z
    cotes = []
    for axe, signe in ((0, 1), (0, -1), (1, 1), (1, -1)):
        s = np.zeros((4, 3))
        s[:, axe] = signe * (x if axe == 0 else y)
        autre = 1 - axe
        s[:, autre] = np.array([-1, 1, 1, -1]) * (y if axe == 0 else x)
        s[:, 2] = np.array([-z, -z, z, z])
        normale = np.zeros(3)
        normale[axe] = signe
        if np.cross(s[1] - s[0], s[2] - s[0]) @ normale < 0:
            s = s[::-1]
        cotes.append(s)
    murs = np.concatenate(cotes)
    faces_murs = np.concatenate([[(4 * i, 4 * i + 1, 4 * i + 2), (4 * i, 4 * i + 2, 4 * i + 3)] for i in range(4)])
    chemin = _ecrire_glb(tmp_path / "pave.glb", [
        {"positions": avant, "faces": f, "uv": uv, "image": _octets(motif)},
        {"positions": dos, "faces": f, "facteur": [0.3, 0.3, 0.3, 1.0]},
        {"positions": murs, "faces": faces_murs, "facteur": [0.3, 0.3, 0.3, 1.0]}])
    r = fidelite.mesurer(chemin, reference)
    assert r["mesurable"] is True
    assert r["pose"]["marge_faible"] is True and "pose_rivale" in r
    poses = [r, r["pose_rivale"]]
    ecarts = sorted(p["couleur"]["fine"]["mediane"] for p in poses)
    assert ecarts[0] < 1.0, "l'une des deux lectures est la face texturée"
    assert ecarts[1] > 10, "l'autre est le dos uni"


def test_une_reference_sans_alpha_ou_un_modele_vide_n_est_jamais_un_succes(tmp_path, motif, reference):
    chemin = _quad_texture(tmp_path / "q.glb", _octets(motif))
    from PIL import Image

    rvb = tmp_path / "rvb.png"
    Image.fromarray(reference[..., :3]).save(rvb)
    r = fidelite.mesurer(chemin, rvb)
    assert r["mesurable"] is False and "alpha" in r["motif"]
    transparent = reference.copy()
    transparent[..., 3] = 0
    assert fidelite.mesurer(chemin, transparent)["mesurable"] is False
    vide = _ecrire_glb(tmp_path / "vide.glb", [{"positions": np.zeros((3, 3)), "faces": np.zeros((0, 3))}])
    r = fidelite.mesurer(vide, reference)
    assert r["mesurable"] is False and "triangle" in r["motif"]


def test_une_pose_imposee_est_affinee_sauf_si_on_l_interdit(tmp_path, motif, reference):
    """Imposée à 6° de la vraie : affinée, elle revient sur la face ; avec `affiner: False`, elle reste où on l'a mise."""
    chemin = _quad_texture(tmp_path / "q.glb", _octets(motif))
    a = np.radians(6.0)
    pose = {"position": [np.sin(a), 0.0, np.cos(a)], "verticale": "Y"}
    affinee = _fidelite(chemin, reference, pose=pose)
    telle = _fidelite(chemin, reference, pose=dict(pose, affiner=False))
    # Une face plate vue à 2° près ne change qu'au second ordre (1 - cos 2° < 0,1 %) : aucune mesure ne
    # départage mieux, l'affinage s'arrête dans ces 2°.
    assert abs(affinee["pose"]["azimut_deg"]) < 2.0 and affinee["pose"]["methode"] == "imposee"
    assert abs(telle["pose"]["azimut_deg"] - 6.0) < 1e-6
    np.testing.assert_allclose(telle["pose"]["camera_depuis"], pose["position"], atol=1e-6)
    assert affinee["structure"]["correlation_gradients"] > 0.95


def test_la_source_de_l_albedo_est_rapportee(tmp_path, motif, reference, parfait):
    """Texture → « texture » ; facteur seul → « facteur_seul » et une limite qui le dit ; aucun matériau → inconnue."""
    assert parfait["source_albedo"]["texture"] == 1.0
    p, f, _ = _quadrilatere()
    aplat = _fidelite(_ecrire_glb(tmp_path / "aplat.glb", [{"positions": p, "faces": f, "facteur": [0.2, 0.3, 0.4, 1]}]),
                      reference)
    assert aplat["source_albedo"]["facteur_seul"] == 1.0 and aplat["couleur"]["mesurable"] is True
    assert any("facteur constant" in l for l in aplat["limites"])
    from monde import animation_gltf

    nu = _ecrire_glb(tmp_path / "nu.glb", [{"positions": p, "faces": f}])
    gltf, binaire = animation_gltf._decoder(nu.read_bytes())
    del gltf["materials"], gltf["meshes"][0]["primitives"][0]["material"]
    animation_gltf._ecrire(nu, gltf, binaire)
    sans = rendu.rendre(nu, FACE, "Y", 32)
    assert sans.couverture.sum() == 30 * 30 and not sans.albedo_connu.any(), "sans matériau, rien n'est déclaré"
    assert sans.parts_sources()["inconnue"] == 1.0
