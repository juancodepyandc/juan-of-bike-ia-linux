"""Matière et texture : mesurées sur des plans et des sphères texturés dont la réponse est connue.

Aucune forme ni aucune image ne représente un sujet : ce sont des plans, des sphères et des motifs élémentaires
(bruit, sinusoïde, aplats), écrits ici dans de vrais GLB, qui portent chacun une propriété (densité exacte,
étirement, atlas à moitié non peint, couture colorée, texture agrandie, matière à deux zones). Les mêmes
mesures doivent tenir quel que soit le découpage, l'indexation, l'unité et la transformation du nœud.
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

from juge_3d import texture  # noqa: E402


# ------------------------------------------------------------------------------------------ fabrication


def _png(pixels: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(pixels, dtype=np.uint8)).save(tampon, format="PNG")
    return tampon.getvalue()


def _glb(chemin: Path, primitives: list[dict], materiaux: list[dict] | None = None,
         images: list[np.ndarray] | None = None, matrice: np.ndarray | None = None) -> Path:
    """Écrit un GLB minimal : un nœud par primitive, l'image i est la texture i."""
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(vues) - 1

    def accesseur(valeurs: np.ndarray, type_: str, composante: int) -> int:
        vue = ajouter(valeurs.tobytes())
        acc = {"bufferView": vue, "componentType": composante, "count": int(len(valeurs)), "type": type_}
        if type_ == "VEC3":
            acc["min"] = [float(v) for v in valeurs.min(axis=0)]
            acc["max"] = [float(v) for v in valeurs.max(axis=0)]
        accesseurs.append(acc)
        return len(accesseurs) - 1

    maillages, noeuds = [], []
    for p in primitives:
        attributs = {"POSITION": accesseur(np.asarray(p["positions"], np.float32), "VEC3", 5126)}
        if p.get("uv") is not None:
            attributs["TEXCOORD_0"] = accesseur(np.asarray(p["uv"], np.float32), "VEC2", 5126)
        prim = {"attributes": attributs, "mode": 4}
        if p.get("indices") is not None:
            prim["indices"] = accesseur(np.asarray(p["indices"], np.uint32).reshape(-1), "SCALAR", 5125)
        if p.get("materiau") is not None:
            prim["material"] = p["materiau"]
        maillages.append({"primitives": [prim]})
        noeud = {"mesh": len(maillages) - 1}
        if matrice is not None:
            noeud["matrix"] = [float(v) for v in np.asarray(matrice, np.float64).T.reshape(-1)]
        noeuds.append(noeud)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(noeuds)))}],
            "nodes": noeuds, "meshes": maillages, "accessors": accesseurs}
    if materiaux:
        gltf["materials"] = materiaux
        utilisees = sorted({e for m in materiaux for e in m.get("extensions", {})})
        if utilisees:
            gltf["extensionsUsed"] = utilisees
    if images:
        gltf["images"] = [{"bufferView": ajouter(_png(im)), "mimeType": "image/png"} for im in images]
        gltf["textures"] = [{"source": i} for i in range(len(images))]
    while len(binaire) % 4:
        binaire.append(0)
    gltf["bufferViews"] = vues
    gltf["buffers"] = [{"byteLength": len(binaire)}]
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))
    return chemin


def _plan(largeur=1.0, hauteur=1.0, u=(0.0, 1.0), v=(0.0, 1.0), n=1, origine=(0.0, 0.0, 0.0), dos=False):
    """Plan de n×n quadrilatères dans XY tourné vers +Z (vers -Z si `dos`) ; le haut du plan est v = v0."""
    s = np.linspace(0.0, 1.0, n + 1)
    gx, gy = np.meshgrid(s, s, indexing="xy")
    positions = np.stack([gx * largeur, gy * hauteur, np.zeros_like(gx)], axis=-1).reshape(-1, 3)
    if dos:
        positions[:, 0] = largeur - positions[:, 0]
    positions = positions + np.asarray(origine)
    uv = np.stack([u[0] + gx * (u[1] - u[0]), v[1] - gy * (v[1] - v[0])], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = i * (n + 1) + j, i * (n + 1) + j + 1, (i + 1) * (n + 1) + j + 1, (i + 1) * (n + 1) + j
            faces += [(a, b, c), (a, c, d)]
    return positions, uv, np.asarray(faces)


def _primitive(positions, uv, faces, materiau=0, soupe=False):
    if soupe:
        return {"positions": positions[faces].reshape(-1, 3), "uv": uv[faces].reshape(-1, 2),
                "indices": None, "materiau": materiau}
    return {"positions": positions, "uv": uv, "indices": faces, "materiau": materiau}


def _couleur(texture_index=0, **pbr):
    return {"pbrMetallicRoughness": {"baseColorTexture": {"index": texture_index}, **pbr}}


def _bruit(cote, graine=0, bas=0, haut=256):
    return np.random.default_rng(graine).integers(bas, haut, size=(cote, cote, 3), dtype=np.uint8)


def _sphere(paralleles=32, meridiens=64):
    """Sphère latitude-longitude dont la couture u = 0 / u = 1 dédouble une colonne de sommets."""
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens + 1)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    positions = np.stack([np.sin(t) * np.sin(p), np.cos(t), np.sin(t) * np.cos(p)], axis=-1).reshape(-1, 3)
    uv = np.stack([p / (2 * np.pi), t / np.pi], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * (meridiens + 1) + j, i * (meridiens + 1) + j + 1
            c, d = a + meridiens + 1, b + meridiens + 1
            faces += [(a, c, d), (a, d, b)]
    return positions, uv, np.asarray(faces)


def _atlas_a_moitie_peint():
    """Atlas 256² : l'îlot occupe la moitié gauche (colonnes 0 à 127) ; il n'est peint que sur sa moitié
    droite (colonnes 64 à 127, qui bordent le fond), dont la moitié haute est noire. Le reste porte la couleur
    de remplissage. La partie peinte touche le fond : c'est ce qui distingue un remplissage (le fond reste de
    sa couleur face à un bord peint) d'une dilatation (le fond recopierait ce bord)."""
    remplissage = np.array([10, 200, 30], np.uint8)
    atlas = np.tile(remplissage, (256, 256, 1))
    atlas[:, 64:128] = _bruit(256, graine=3, bas=100)[:, 64:128]
    atlas[:128, 64:128] = 0
    return atlas


def _dilater(atlas: np.ndarray, utilise: np.ndarray, marge: float | None = None) -> np.ndarray:
    """Le fond recopie le texel utilisé le plus proche (la dilatation d'un baker), jusqu'à `marge` texels."""
    from scipy import ndimage

    distance, idx = ndimage.distance_transform_edt(~utilise, return_indices=True)
    dilate = atlas[idx[0], idx[1]]
    if marge is not None:
        dilate[distance > marge] = atlas[distance > marge]
    return dilate


# ------------------------------------------------------------------------------------------ cas connus


def test_plan_texture_a_densite_exacte(tmp_path):
    p, uv, f = _plan(largeur=2.0, hauteur=1.0)
    atlas = np.random.default_rng(1).integers(0, 256, size=(256, 512, 3), dtype=np.uint8)
    chemin = _glb(tmp_path / "plan.glb", [_primitive(p, uv, f)], [_couleur()], [atlas])
    r = texture.mesurer(chemin)
    assert r["mesurable"] is True
    assert r["materiaux"]["textures"][0]["largeur"] == 512 and r["materiaux"]["textures"][0]["hauteur"] == 256
    d = r["densite_texels"]
    assert d["mediane"] == pytest.approx(256.0, rel=1e-4)          # 512 texels sur 2 m, 256 sur 1 m
    assert d["p5"] == pytest.approx(256.0, rel=1e-4) and d["p95"] == pytest.approx(256.0, rel=1e-4)
    assert r["etirement"]["anisotropie_mediane"] == pytest.approx(1.0, abs=1e-4)
    assert r["etirement"]["recouvrement"]["part_de_l_espace_couvert"] == 0.0
    assert r["etirement"]["recouvrement"]["couverture_de_l_atlas"] == pytest.approx(1.0)
    # Tout l'atlas est utilisé : il n'y a pas de couleur de remplissage, ce n'est pas « zéro non peint ».
    assert r["peinture"]["mesurable"] is False and "part_non_peinte" not in r["peinture"]


def test_uv_etirees_quatre_fois_sur_un_axe(tmp_path):
    p, uv, f = _plan(v=(0.0, 0.25))
    r = texture.mesurer(_glb(tmp_path / "etire.glb", [_primitive(p, uv, f)], [_couleur()], [_bruit(256)]))
    assert r["etirement"]["anisotropie_mediane"] == pytest.approx(4.0, rel=1e-4)
    assert r["etirement"]["anisotropie_p95"] == pytest.approx(4.0, rel=1e-4)
    assert r["densite_texels"]["mediane"] == pytest.approx(128.0, rel=1e-4)    # √(256 × 64)
    assert r["etirement"]["part_aire_uv_degenerees"] == 0.0
    # L'étirement vient d'un axe entier écrasé : v porte quatre fois moins de texels par unité que u, et une
    # fois ce rapport retiré il ne reste aucun étirement local.
    assert r["etirement"]["rapport_des_axes"] == pytest.approx(0.25, rel=1e-4)
    assert r["etirement"]["anisotropie_mediane_hors_axes"] == pytest.approx(1.0, abs=1e-4)
    assert r["etirement"]["anisotropie_p95_hors_axes"] == pytest.approx(1.0, abs=1e-4)


def test_un_etirement_local_ne_se_lit_pas_comme_un_axe_ecrase(tmp_path):
    # Deux moitiés d'un même plan, l'une étirée quatre fois le long de u, l'autre quatre fois le long de v :
    # aucun axe n'est écrasé d'un seul tenant (rapport médian entre les deux), l'étirement est local et reste.
    p1, uv1, f1 = _plan(largeur=1.0, hauteur=1.0, u=(0.0, 0.25), v=(0.0, 1.0))
    p2, uv2, f2 = _plan(largeur=1.0, hauteur=1.0, u=(0.5, 1.0), v=(0.0, 0.125))
    p2 = p2 + np.array([2.0, 0.0, 0.0])
    r = texture.mesurer(_glb(tmp_path / "local.glb", [_primitive(p1, uv1, f1), _primitive(p2, uv2, f2)],
                             [_couleur()], [_bruit(256)]))
    e = r["etirement"]
    assert e["anisotropie_mediane"] == pytest.approx(4.0, rel=1e-3)
    assert 0.25 - 1e-3 <= e["rapport_des_axes"] <= 4.0 + 1e-3
    assert e["anisotropie_p95_hors_axes"] >= 3.9                    # retirer un rapport global n'efface rien


def test_un_plan_sans_etirement_a_des_axes_egaux(tmp_path):
    p, uv, f = _plan(largeur=2.0, hauteur=1.0)
    atlas = np.random.default_rng(1).integers(0, 256, size=(256, 512, 3), dtype=np.uint8)
    r = texture.mesurer(_glb(tmp_path / "plan.glb", [_primitive(p, uv, f)], [_couleur()], [atlas]))
    assert r["etirement"]["rapport_des_axes"] == pytest.approx(1.0, abs=1e-4)
    assert r["etirement"]["anisotropie_mediane_hors_axes"] == pytest.approx(1.0, abs=1e-4)


def test_atlas_a_moitie_non_peint(tmp_path):
    p, uv, f = _plan(u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "moitie.glb", [_primitive(p, uv, f)], [_couleur()],
                             [_atlas_a_moitie_peint()]))
    peinture = r["peinture"]
    assert peinture["mesurable"] is True
    assert peinture["couleur_de_remplissage"][0]["rgba"] == [10, 200, 30, 255]
    assert peinture["part_non_peinte"] == pytest.approx(0.5, abs=0.01)
    assert peinture["par_direction"]["+Z"] == pytest.approx(0.5, abs=0.01)
    assert peinture["part_noire"] == pytest.approx(0.25, abs=0.01)           # grandeur distincte
    assert peinture["part_transparente"] == 0.0
    assert r["etirement"]["recouvrement"]["couverture_de_l_atlas"] == pytest.approx(0.5, abs=0.01)


def test_un_remplissage_borde_d_une_marge_dilatee_reste_reconnu(tmp_path):
    """Le baker a dilaté quatre texels autour de l'îlot, le reste du fond garde sa couleur : le remplissage
    reste la majorité du fond, y compris face au bord peint, et la part non peinte vaut toujours 0,5."""
    utilise = np.zeros((256, 256), bool)
    utilise[:, :128] = True
    atlas = _dilater(_atlas_a_moitie_peint(), utilise, marge=4.0)
    p, uv, f = _plan(u=(0.0, 0.5))
    peinture = texture.mesurer(_glb(tmp_path / "marge.glb", [_primitive(p, uv, f)], [_couleur()], [atlas]))["peinture"]
    assert peinture["mesurable"] is True
    assert peinture["couleur_de_remplissage"][0]["rgba"] == [10, 200, 30, 255]
    assert peinture["couleur_de_remplissage"][0]["part_des_texels_libres"] == pytest.approx(124 / 128, abs=1e-3)
    assert peinture["part_non_peinte"] == pytest.approx(0.5, abs=0.01)


def test_un_atlas_dilate_jusqu_au_bord_n_a_pas_de_part_non_peinte(tmp_path):
    """Le même atlas, dilaté jusqu'au bord : le fond n'est plus que la recopie du bord peint. La couleur de
    remplissage n'existe plus ; la part non peinte n'est pas zéro, elle est indéfinie, avec son motif."""
    utilise = np.zeros((256, 256), bool)
    utilise[:, :128] = True
    atlas = _dilater(_atlas_a_moitie_peint(), utilise)
    p, uv, f = _plan(u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "dilate.glb", [_primitive(p, uv, f)], [_couleur()], [atlas]))
    peinture = r["peinture"]
    assert peinture["mesurable"] is False and "part_non_peinte" not in peinture
    assert "dilat" in peinture["motif"] or "fond" in peinture["motif"]
    assert peinture["part_noire"] == pytest.approx(0.25, abs=0.01)          # grandeur distincte, toujours lue
    assert r["mesurable"] is True                                          # la densité, elle, se mesure


@pytest.mark.parametrize("mode, noir, nettete_relative", [(33648, 0.5, np.sqrt(0.5)), (33071, 0.25, 0.5)])
def test_l_enroulement_de_l_echantillonneur_est_lu_comme_le_viewer(tmp_path, mode, noir, nettete_relative):
    """u ∈ [0, 2] sur un atlas moitié noir, moitié blanc. En répétition le plan montre N B N B (huit colonnes
    de texels au bord d'un changement, en comptant le raccord de la répétition) ; en miroir N B B N (quatre) ;
    écrasé sur le bord N B B B (deux). La variation par mètre suit √(colonnes), la part noire la surface."""
    p, uv, f = _plan(u=(0.0, 2.0))
    atlas = np.zeros((128, 128, 3), np.uint8)
    atlas[:, 64:] = 255
    repete = texture.mesurer(_glb(tmp_path / "rep.glb", [_primitive(p, uv, f)], [_couleur()], [atlas]))
    chemin = _glb(tmp_path / ("m%d.glb" % mode), [_primitive(p, uv, f)], [_couleur()], [atlas])
    donnees = bytearray(chemin.read_bytes())
    longueur = struct.unpack_from("<I", donnees, 12)[0]
    gltf = json.loads(donnees[20:20 + longueur])
    gltf["samplers"] = [{"wrapS": mode, "wrapT": mode}]
    gltf["textures"][0]["sampler"] = 0
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    reste = bytes(donnees[20 + longueur:])
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 20 + len(texte) + len(reste))
                       + struct.pack("<II", len(texte), 0x4E4F534A) + texte + reste)
    r = texture.mesurer(chemin)
    assert repete["peinture"]["part_noire"] == pytest.approx(0.5, abs=0.01)
    assert r["peinture"]["part_noire"] == pytest.approx(noir, abs=0.01)
    assert r["nettete"]["rms"] == pytest.approx(nettete_relative * repete["nettete"]["rms"], rel=0.03)
    assert r["materiaux"]["textures"][0]["enroulement"][0] in ("MIRRORED_REPEAT", "CLAMP_TO_EDGE")


def test_une_charniere_n_est_pas_une_discontinuite_de_la_carte_de_normales(tmp_path):
    """Deux plans pliés à 90° le long d'une couture. Carte plate d'un côté, inclinée de 30° de l'autre : la
    discontinuité de la carte vaut 30°, la charnière (90°) est rapportée à part et n'y entre pas."""
    g, d = _plan(u=(0.05, 0.45)), _plan(u=(0.55, 0.95))
    pd = d[0].copy()
    pd[:, 0], pd[:, 2] = 1.0, -d[0][:, 0]
    normales = np.full((256, 256, 3), (128, 128, 255), np.uint8)
    incline = np.array([np.sin(np.radians(30)), 0.0, np.cos(np.radians(30))])
    normales[:, 128:] = np.rint((incline + 1.0) / 2.0 * 255.0).astype(np.uint8)
    materiau = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "normalTexture": {"index": 1}}
    prim = _primitive(np.concatenate([g[0], pd]), np.concatenate([g[1], d[1]]), np.concatenate([g[2], d[2] + 4]))
    c = texture.mesurer(_glb(tmp_path / "pli.glb", [prim], [materiau], [_bruit(256), normales]))["coutures"]
    assert c["aretes_de_couture"] == 1
    assert c["angle_geometrique_deg"]["mediane"] == pytest.approx(90.0, abs=1e-3)
    assert c["normales_angle_deg"]["mediane"] == pytest.approx(30.0, abs=1.0)


def _deux_ilots(tmp_path, nom="couture.glb"):
    """Deux carrés côte à côte, cousus le long de x = 1 mais rangés dans deux îlots UV : rouge et bleu."""
    gauche = _plan(u=(0.05, 0.45))
    droite = _plan(u=(0.55, 0.95), origine=(1.0, 0.0, 0.0))
    positions = np.concatenate([gauche[0], droite[0]])
    uv = np.concatenate([gauche[1], droite[1]])
    faces = np.concatenate([gauche[2], droite[2] + len(gauche[0])])
    couleur = np.zeros((256, 256, 3), np.uint8)
    couleur[:, :128] = (255, 0, 0)
    couleur[:, 128:] = (0, 0, 255)
    normales = np.full((256, 256, 3), (128, 128, 255), np.uint8)
    incline = np.array([np.sin(np.radians(30)), 0.0, np.cos(np.radians(30))])
    normales[:, 128:] = np.rint((incline + 1.0) / 2.0 * 255.0).astype(np.uint8)
    materiau = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "normalTexture": {"index": 1}}
    return _glb(tmp_path / nom, [_primitive(positions, uv, faces)], [materiau], [couleur, normales])


def test_couture_entre_deux_ilots_porte_l_ecart_de_couleur_connu(tmp_path):
    from skimage.color import rgb2lab

    r = texture.mesurer(_deux_ilots(tmp_path))
    c = r["coutures"]
    attendu = float(np.linalg.norm(rgb2lab(np.array([[[1.0, 0, 0]]]))[0, 0] - rgb2lab(np.array([[[0, 0, 1.0]]]))[0, 0]))
    assert c["aretes_de_couture"] == 1
    assert c["longueur_relative"] == pytest.approx(1.0 / np.sqrt(2.0), rel=1e-4)   # 1 m de couture, 2 m²
    assert c["couleur_delta_e"]["mediane"] == pytest.approx(attendu, abs=0.5)
    assert c["couleur_delta_e"]["p95"] == pytest.approx(attendu, abs=0.5)
    assert c["couleur_delta_e_temoin"]["mediane"] < 0.5                      # dans un aplat : rien
    assert c["normales_angle_deg"]["mediane"] == pytest.approx(30.0, abs=1.0)
    assert c["normales_angle_deg_temoin"]["mediane"] < 1.0


def test_une_texture_agrandie_huit_fois_perd_ses_octaves_fines(tmp_path):
    from PIL import Image

    p, uv, f = _plan(n=2)
    fine = _bruit(512, graine=5)
    petite = _bruit(64, graine=6)
    voisine = petite.repeat(8, axis=0).repeat(8, axis=1)
    lissee = np.asarray(Image.fromarray(petite).resize((512, 512), Image.BILINEAR))
    mesures = {nom: texture.mesurer(_glb(tmp_path / ("%s.glb" % nom), [_primitive(p, uv, f)], [_couleur()], [im]))
               for nom, im in (("fine", fine), ("voisine", voisine), ("lissee", lissee))}
    fine_r, voisine_r, lissee_r = (mesures[n]["resolution_effective"] for n in ("fine", "voisine", "lissee"))
    assert fine_r["part_octave_la_plus_fine"] > 0.6          # bruit blanc : les trois quarts de la variance
    assert fine_r["longueur_d_onde_mediane_texels"] == 2
    # Agrandie par recopie, la texture n'a strictement rien sous huit texels.
    assert voisine_r["part_octave_la_plus_fine"] < 1e-6
    assert sum(o["part"] for o in voisine_r["octaves"][:3]) < 1e-6
    assert voisine_r["longueur_d_onde_mediane_texels"] >= 16
    # Agrandie en bilinéaire, elle est affine par morceaux de huit texels : l'octave fine ne garde que la
    # courbure aux nœuds, quelques pour cent au plus, contre les trois quarts pour une vraie texture fine.
    assert lissee_r["part_octave_la_plus_fine"] < fine_r["part_octave_la_plus_fine"] / 20
    assert lissee_r["longueur_d_onde_mediane_texels"] >= 16
    # La densité, elle, ne voit rien : c'est la même grille de texels.
    assert mesures["voisine"]["densite_texels"]["mediane"] == pytest.approx(mesures["fine"]["densite_texels"]["mediane"])


def test_rugosite_uniforme_contre_rugosite_a_deux_zones(tmp_path):
    p, uv, f = _plan(n=4)
    uniforme = np.zeros((64, 64, 3), np.uint8)
    uniforme[..., 1] = 128
    deux_zones = np.zeros((64, 64, 3), np.uint8)
    deux_zones[:, :32, 1], deux_zones[:, 32:, 1] = 64, 192
    deux_zones[:, 32:, 2] = 255
    mesures = []
    for nom, carte in (("uniforme", uniforme), ("zones", deux_zones)):
        materiau = _couleur(0, metallicRoughnessTexture={"index": 1})
        mesures.append(texture.mesurer(_glb(tmp_path / ("%s.glb" % nom), [_primitive(p, uv, f)], [materiau],
                                            [_bruit(64), carte]))["variation_matiere"])
    u, z = mesures
    assert u["carte_metal_rugosite"] is True
    assert u["rugosite_ecart_type"] == pytest.approx(0.0, abs=1e-9)
    assert u["rugosite_moyenne"] == pytest.approx(128 / 255, abs=1e-3)
    assert u["part_aire_metallique"] == 0.0
    assert z["rugosite_ecart_type"] == pytest.approx(64 / 255, abs=0.005)    # 64 et 192 : écart-type 64
    assert z["rugosite_moyenne"] == pytest.approx(128 / 255, abs=0.005)
    assert z["part_aire_metallique"] == pytest.approx(0.5, abs=0.01)


def test_un_dos_peint_a_demi_densite_se_lit_dans_la_densite_et_la_nettete(tmp_path):
    """Même motif physique de part et d'autre, mais le dos n'a reçu que la moitié des texels par mètre."""
    atlas = np.full((256, 256, 3), 40, np.uint8)
    x = np.arange(128)
    atlas[:128, :128] = (128 + 60 * np.sin(2 * np.pi * x / 16.0)).astype(np.uint8)[None, :, None]
    atlas[128:192, 128:192] = (128 + 60 * np.sin(2 * np.pi * np.arange(64) / 16.0)).astype(np.uint8)[None, :, None]
    face = _plan(u=(0.0, 0.5), v=(0.0, 0.5))
    dos = _plan(u=(0.5, 0.75), v=(0.5, 0.75), origine=(0.0, 0.0, -0.5), dos=True)
    r = texture.mesurer(_glb(tmp_path / "dos.glb", [_primitive(*face), _primitive(*dos)], [_couleur()], [atlas]))
    assert r["directions_part_aire"]["+Z"] == pytest.approx(0.5) and r["directions_part_aire"]["-Z"] == pytest.approx(0.5)
    d = r["densite_texels"]
    assert d["par_direction"]["+Z"]["mediane"] == pytest.approx(128.0, rel=1e-4)
    assert d["par_direction"]["-Z"]["mediane"] == pytest.approx(64.0, rel=1e-4)
    assert d["rapport_dos_sur_face"] == pytest.approx(0.5, rel=1e-4)
    assert d["rapport_cotes_sur_face"] is None                    # aucune face de côté : non défini, pas 0
    assert r["nettete"]["rapport_dos_sur_face"] == pytest.approx(0.5, abs=0.03)


def test_un_eclairage_peint_dans_l_albedo_correle_avec_l_orientation(tmp_path):
    p, uv, f = _sphere()
    degrade = np.repeat(np.linspace(250, 20, 256).astype(np.uint8)[:, None], 256, axis=1)
    eclaire = np.repeat(degrade[..., None], 3, axis=2)                     # clair en haut (v petit)
    cuit = texture.mesurer(_glb(tmp_path / "cuit.glb", [_primitive(p, uv, f)], [_couleur()], [eclaire]))
    pur = texture.mesurer(_glb(tmp_path / "pur.glb", [_primitive(p, uv, f)], [_couleur()], [_bruit(256, 9)]))
    assert cuit["eclairage_cuit"]["indicatif"] is True
    assert cuit["eclairage_cuit"]["correlation_luminance_haut"] > 0.9
    assert abs(cuit["eclairage_cuit"]["correlation_luminance_face"]) < 0.1
    assert abs(pur["eclairage_cuit"]["correlation_luminance_haut"]) < 0.1
    assert abs(pur["eclairage_cuit"]["correlation_luminance_face"]) < 0.1
    # La couture u = 0 / u = 1 de la sphère est réelle mais invisible : même colonne de texels des deux côtés.
    assert cuit["coutures"]["aretes_de_couture"] > 0
    assert cuit["coutures"]["couleur_delta_e"]["mediane"] < 1.0


def test_recouvrement_uv_hors_unite_et_uv_degenerees(tmp_path):
    p, uv, f = _plan()
    double = [_primitive(p, uv, f), _primitive(p + (0.0, 0.0, -1.0), uv, f)]
    r = texture.mesurer(_glb(tmp_path / "double.glb", double, [_couleur()], [_bruit(128)]))
    assert r["etirement"]["recouvrement"]["part_de_l_espace_couvert"] == pytest.approx(1.0)

    hors = texture.mesurer(_glb(tmp_path / "hors.glb", [_primitive(*_plan(u=(0.0, 2.0)))], [_couleur()],
                                [_bruit(128)]))
    assert hors["etirement"]["part_aire_uv_hors_unite"] == pytest.approx(1.0)

    ecrase = uv.copy()
    ecrase[2] = 0.5 * (uv[0] + uv[3])                                     # la face (0, 3, 2) devient un segment
    deg = texture.mesurer(_glb(tmp_path / "deg.glb", [_primitive(p, ecrase, f)], [_couleur()], [_bruit(128)]))
    assert deg["etirement"]["part_aire_uv_degenerees"] == pytest.approx(0.5)


def test_materiaux_cartes_et_extensions_sont_inventories(tmp_path):
    p, uv, f = _plan()
    materiau = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicRoughnessTexture": {"index": 1}},
                "normalTexture": {"index": 2}, "occlusionTexture": {"index": 1}, "emissiveTexture": {"index": 0},
                "extensions": {"KHR_materials_transmission": {"transmissionFactor": 1.0},
                               "KHR_materials_ior": {"ior": 1.5}}}
    r = texture.mesurer(_glb(tmp_path / "mat.glb", [_primitive(p, uv, f)], [materiau],
                             [_bruit(64), _bruit(32), _bruit(16)]))
    m = r["materiaux"]
    assert m["primitives"] == 1 and m["materiaux_utilises"] == 1
    assert [(t["largeur"], t["hauteur"]) for t in m["textures"]] == [(64, 64), (32, 32), (16, 16)]
    detail = m["detail"][0]
    assert all(detail["cartes"][c] is not None for c in texture.CARTES)
    assert detail["transmission"] and detail["ior"] and not detail["sheen"] and not detail["unlit"]


def test_sans_texture_rien_ne_se_presente_comme_un_succes(tmp_path):
    p, uv, f = _plan()
    r = texture.mesurer(_glb(tmp_path / "nu.glb", [_primitive(p, uv, f)],
                             [{"pbrMetallicRoughness": {"roughnessFactor": 0.4, "metallicFactor": 0.0}}]))
    # Aucune grandeur de texture n'est mesurable : le champ de tête le dit, avec son motif.
    assert r["mesurable"] is False and "texture" in r["motif"]
    for section in ("densite_texels", "etirement", "peinture", "nettete", "resolution_effective", "coutures",
                    "eclairage_cuit"):
        assert r[section]["mesurable"] is False and r[section]["motif"], section
    assert r["densite_texels"]["part_aire_texturee"] == 0.0
    # La matière, elle, existe : un réglage unique, sans aucune variation.
    assert r["variation_matiere"]["rugosite_moyenne"] == pytest.approx(0.4)
    assert r["variation_matiere"]["rugosite_ecart_type"] == 0.0


def test_un_fichier_vide_ou_illisible_n_est_jamais_un_succes(tmp_path):
    vide = texture.mesurer(_glb(tmp_path / "vide.glb", []))
    assert vide["mesurable"] is False and vide["motif"]
    faux = tmp_path / "faux.glb"
    faux.write_bytes(b"pas un glb")
    assert texture.mesurer(faux)["mesurable"] is False
    assert texture.mesurer(tmp_path / "modele.obj")["mesurable"] is False


def test_une_image_illisible_est_rapportee(tmp_path):
    p, uv, f = _plan()
    chemin = _glb(tmp_path / "casse.glb", [_primitive(p, uv, f)], [_couleur()], [_bruit(16)])
    donnees = bytearray(chemin.read_bytes())
    debut = donnees.find(b"\x89PNG")
    donnees[debut:debut + 8] = b"\x00" * 8
    chemin.write_bytes(bytes(donnees))
    r = texture.mesurer(chemin)
    assert r["materiaux"]["textures"][0]["lisible"] is False and r["materiaux"]["textures"][0]["motif"]
    assert r["densite_texels"]["mesurable"] is False
    assert any("sans image lisible" in limite for limite in r["limites"])


# ------------------------------------------------------------------------------------------ invariances


def _resume(r: dict, echelle: float = 1.0) -> dict:
    return {"densite": r["densite_texels"]["mediane"] * echelle,
            "anisotropie": r["etirement"]["anisotropie_mediane"],
            "non_peint": r["peinture"]["part_non_peinte"],
            "noir": r["peinture"]["part_noire"],
            "nettete": r["nettete"]["rms"] * echelle,
            "recouvrement": r["etirement"]["recouvrement"]["part_de_l_espace_couvert"],
            "fine": r["resolution_effective"]["part_octave_la_plus_fine"]}


@pytest.fixture
def reference(tmp_path):
    p, uv, f = _plan(u=(0.0, 0.5))
    chemin = _glb(tmp_path / "ref.glb", [_primitive(p, uv, f)], [_couleur()], [_atlas_a_moitie_peint()])
    return _resume(texture.mesurer(chemin))


def _comparer(a: dict, b: dict) -> None:
    for cle in a:
        assert b[cle] == pytest.approx(a[cle], rel=0.01, abs=0.005), cle


@pytest.mark.parametrize("n", [3, 16])
def test_la_mesure_ne_depend_pas_du_decoupage(tmp_path, reference, n):
    p, uv, f = _plan(u=(0.0, 0.5), n=n)
    r = texture.mesurer(_glb(tmp_path / "fin.glb", [_primitive(p, uv, f)], [_couleur()], [_atlas_a_moitie_peint()]))
    _comparer(reference, _resume(r))
    assert r["coutures"]["aretes_de_couture"] == 0


def test_la_mesure_ne_depend_pas_de_l_indexation(tmp_path, reference):
    p, uv, f = _plan(u=(0.0, 0.5), n=4)
    r = texture.mesurer(_glb(tmp_path / "soupe.glb", [_primitive(p, uv, f, soupe=True)], [_couleur()],
                             [_atlas_a_moitie_peint()]))
    _comparer(reference, _resume(r))
    assert r["coutures"]["aretes_de_couture"] == 0          # des sommets dédoublés aux mêmes UV ne cousent rien


def test_en_millimetres_seules_les_grandeurs_par_metre_changent_de_mille(tmp_path, reference):
    p, uv, f = _plan(largeur=1000.0, hauteur=1000.0, u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "mm.glb", [_primitive(p, uv, f)], [_couleur()], [_atlas_a_moitie_peint()]))
    assert r["densite_texels"]["mediane"] == pytest.approx(reference["densite"] / 1000.0, rel=1e-4)
    _comparer(reference, _resume(r, echelle=1000.0))


def test_rapports_identiques_en_millimetres(tmp_path):
    atlas = _bruit(256, 11)
    face = _plan(u=(0.0, 0.5), v=(0.0, 0.5))
    dos = _plan(u=(0.5, 0.75), v=(0.5, 0.75), origine=(0.0, 0.0, -0.5), dos=True)
    m = [_primitive(face[0] * 1000.0, *face[1:]), _primitive(dos[0] * 1000.0, *dos[1:])]
    metre = texture.mesurer(_glb(tmp_path / "m.glb", [_primitive(*face), _primitive(*dos)], [_couleur()], [atlas]))
    milli = texture.mesurer(_glb(tmp_path / "mm.glb", m, [_couleur()], [atlas]))
    for section in ("densite_texels", "nettete"):
        assert milli[section]["rapport_dos_sur_face"] == pytest.approx(metre[section]["rapport_dos_sur_face"], rel=1e-3)


def test_le_noeud_transforme_est_mesure_tel_que_le_viewer_l_affiche(tmp_path, reference):
    """Plan modélisé tourné vers +X, mis en face (+Z) et agrandi deux fois par la matrice de son nœud."""
    p, uv, f = _plan(u=(0.0, 0.5))
    vers_x = p[:, [2, 1, 0]] * (1.0, 1.0, -1.0)            # le plan XY devient le plan ZY, normale +X
    rotation = np.array([[0.0, 0.0, -1.0], [0.0, 1.0, 0.0], [1.0, 0.0, 0.0]])   # +X → +Z
    matrice = np.eye(4)
    matrice[:3, :3] = 2.0 * rotation
    sans = texture.mesurer(_glb(tmp_path / "x.glb", [_primitive(vers_x, uv, f)], [_couleur()],
                                [_atlas_a_moitie_peint()]))
    avec = texture.mesurer(_glb(tmp_path / "n.glb", [_primitive(vers_x, uv, f)], [_couleur()],
                                [_atlas_a_moitie_peint()], matrice=matrice))
    assert sans["directions_part_aire"]["+X"] == pytest.approx(1.0)
    assert avec["directions_part_aire"]["+Z"] == pytest.approx(1.0)
    assert avec["densite_texels"]["mediane"] == pytest.approx(reference["densite"] / 2.0, rel=1e-4)
    _comparer(reference, _resume(avec, echelle=2.0))
    # La même remise en face peut venir d'une rotation donnée par le recalage sur la référence.
    recale = texture.mesurer(tmp_path / "x.glb", rotation=rotation)
    assert recale["directions_part_aire"]["+Z"] == pytest.approx(1.0)
