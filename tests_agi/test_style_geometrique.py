"""Construction de style : facettes et blocs, vérifiés par la mesure sur des formes à réponse connue.

Sphère texturée dense, tore, sphère ouverte, nappe sans volume, construits ici dans des GLB écrits à la main.
La texture est faite de deux moitiés de couleurs connues : chaque facette, chaque cube, doit en garder la
couleur. Rien ici ne représente un sujet.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import style_geometrique  # noqa: E402
from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import style  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402

HAUT_SRGB = np.array([200, 40, 30], dtype=np.uint8)       # moitié haute de la texture (v < 0,5)
BAS_SRGB = np.array([30, 60, 190], dtype=np.uint8)


def _lineaire(srgb):
    c = np.asarray(srgb, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _sphere(paralleles=48, meridiens=96, rayon=1.0, jusqu_a=np.pi):
    theta = np.linspace(0.0, jusqu_a, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens + 1)                     # couture UV dédoublée
    t, p = np.meshgrid(theta, phi, indexing="ij")
    sommets = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    uv = np.column_stack([(p / (2 * np.pi)).reshape(-1), (t / np.pi).reshape(-1)])
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * (meridiens + 1) + j, i * (meridiens + 1) + j + 1
            faces += [(a, b, b + meridiens + 1), (a, b + meridiens + 1, a + meridiens + 1)]
    return sommets * rayon, np.asarray(faces), uv


def _tore(grand=1.0, petit=0.35, n=72, m=36):
    u, v = np.meshgrid(np.linspace(0, 2 * np.pi, n, endpoint=False), np.linspace(0, 2 * np.pi, m, endpoint=False),
                       indexing="ij")
    sommets = np.stack([(grand + petit * np.cos(v)) * np.cos(u), petit * np.sin(v),
                        (grand + petit * np.cos(v)) * np.sin(u)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(n):
        for j in range(m):
            a, b = i * m + j, ((i + 1) % n) * m + j
            c, d = ((i + 1) % n) * m + (j + 1) % m, i * m + (j + 1) % m
            faces += [(a, d, c), (a, c, b)]
    return sommets, np.asarray(faces)


def _texture():
    image = np.zeros((32, 32, 3), dtype=np.uint8)
    image[:16] = HAUT_SRGB
    image[16:] = BAS_SRGB
    return image


def _glb(chemin, sommets, faces, uv=None, materiau=None, image=None, normales=None):
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}], "accessors": [], "bufferViews": [], "buffers": [{}]}
    binaire = bytearray()

    def vue(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(gltf["bufferViews"]) - 1

    def acc(valeurs, type_, code=5126):
        a = np.ascontiguousarray(valeurs, dtype=np.uint32 if code == 5125 else np.float32)
        gltf["accessors"].append({"bufferView": vue(a.tobytes()), "componentType": code, "count": len(a),
                                  "type": type_})
        return len(gltf["accessors"]) - 1

    prim = {"attributes": {"POSITION": acc(sommets, "VEC3")},
            "indices": acc(np.asarray(faces).reshape(-1), "SCALAR", 5125)}
    if normales is not None:
        prim["attributes"]["NORMAL"] = acc(normales, "VEC3")
    if uv is not None:
        prim["attributes"]["TEXCOORD_0"] = acc(uv, "VEC2")
    if image is not None:
        tampon = io.BytesIO()
        Image.fromarray(image).save(tampon, "PNG")
        gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0}]
    if materiau is not None:
        gltf["materials"] = [materiau]
        prim["material"] = 0
    gltf["meshes"][0]["primitives"].append(prim)
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


MATIERE_TEXTUREE = {"name": "peau", "normalTexture": {"index": 0},
                    "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.25,
                                             "roughnessFactor": 0.6}}


@pytest.fixture(scope="module")
def sphere_texturee(tmp_path_factory):
    s, f, uv = _sphere()
    return _glb(tmp_path_factory.mktemp("sphere") / "sphere.glb", s, f, uv, MATIERE_TEXTUREE, _texture(), normales=s)


@pytest.fixture(scope="module")
def sphere_facettee(tmp_path_factory, sphere_texturee):
    """La construction par défaut, faite une fois pour les tests qui la lisent."""
    sortie = tmp_path_factory.mktemp("facettes") / "facettes.glb"
    return style_geometrique.facetter(sphere_texturee, sortie), sortie


# Les essais secondaires lisent le volume à un pas double de celui par défaut : huit fois moins de nœuds.
ERREUR_RAPIDE = 0.01


def _sommets_et_couleurs(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    positions, couleurs = [], []
    for p in gltf["meshes"][0]["primitives"]:
        positions.append(glb_lecture.accesseur(gltf, binaire, p["attributes"]["POSITION"]))
        couleurs.append(glb_lecture.accesseur(gltf, binaire, p["attributes"]["COLOR_0"]))
    return gltf, np.concatenate(positions), np.concatenate(couleurs)


def _euler(chemin):
    m = lecture.souder(lecture.lire(chemin))
    aretes = np.unique(np.sort(m.faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0)
    return len(m.sommets) - len(aretes) + len(m.faces)


# --------------------------------------------------------------------------------------------- facettes


def test_une_sphere_texturee_dense_devient_un_modele_a_facettes_unies(sphere_texturee, sphere_facettee):
    r, sortie = sphere_facettee
    assert r["ecrit"] is True and sortie.is_file(), r.get("motif")
    v = r["verification"]
    assert v["solidite"]["volume_ferme"] is True and v["solidite"]["fragments_flottants"] == 0
    assert v["ecart_de_forme"]["origine_vers_nouvelle"]["p99"] <= v["ecart_de_forme"]["borne_p99"]
    # Borne : l'erreur de forme demandée plus la lecture du volume (coque des parties minces, cubes marchants,
    # distance lue au point le plus proche), comptée en pas du volume ; le pas vaut l'erreur, ou un peu plus
    # quand le plafond de nœuds l'élargit (il est alors dit dans les limites).
    pas = r["critere"]["pas_du_volume_sur_diagonale"]
    assert pas >= style_geometrique.NOEUDS_PAR_ERREUR * style_geometrique.ERREUR_DE_FORME * (1 - 1e-9)
    assert pas == pytest.approx(style_geometrique.ERREUR_DE_FORME, rel=0.1)
    assert v["ecart_de_forme"]["borne_p99"] == pytest.approx(
        style_geometrique.ERREUR_DE_FORME + style_geometrique.LECTURE_DU_VOLUME_EN_PAS * pas, abs=2e-6)
    # Nombre de faces conforme au critère : le plus petit qui tient l'erreur de forme. Borne basse, vraie pour
    # tout polyèdre : une facette dont le cercle circonscrit a le rayon r s'écarte d'une boule de rayon R de
    # r²/(2R) entre son centre et ses sommets, soit au mieux ±r²/(4R) quand elle est sécante ; à l'écart atteint ε,
    # r² ≤ 4Rε et l'aire d'une facette ≤ (3√3/4)·r², d'où au moins 4πR / (3√3·ε) faces. (L'ancienne borne basse,
    # une facette tangente à l'erreur e·D seule, ignorait que le critère admet aussi l'écart du volume relu et
    # qu'une facette peut couper la surface : elle tombait dès que la réduction plaçait ses sommets au mieux.)
    # Borne haute : deux fois et demie le pavage tangent à l'erreur demandée e·D (D = 2R).
    c = r["critere"]
    assert c["atteint"] <= c["demande"] and c["faces"] == r["faces_apres"]
    assert c["ecart_des_facettes"] == pytest.approx(c["ecart_du_volume_relu"] + c["atteint"], abs=2e-6)
    epsilon = c["ecart_des_facettes"] * 2.0
    plancher = 4 * np.pi / (3 * np.sqrt(3) * epsilon)
    ideal_tangent = 4 * np.pi / (np.sqrt(3) / 4 * 6 * style_geometrique.ERREUR_DE_FORME * 2)
    assert plancher < r["faces_apres"] < 2.5 * ideal_tangent
    assert r["faces_avant"] > 10 * r["faces_apres"]
    gltf, positions, couleurs = _sommets_et_couleurs(sortie)
    assert "textures" not in gltf and "images" not in gltf
    assert all("TEXCOORD_0" not in p["attributes"] for p in gltf["meshes"][0]["primitives"])
    # Chaque facette posée tout entière sur une moitié de texture en garde la couleur ; une facette à cheval sur
    # la limite en prend la moyenne. (Choisir les facettes par un seul sommet au-delà de ±0,3 supposait des
    # facettes moins hautes que 0,3 : ce n'est pas une loi, et c'est faux dès que la réduction atteint le plus
    # petit nombre de faces — 226 facettes de côté ~0,4 le 28/11/2026.)
    triangles, couleur_face = positions.reshape(-1, 3, 3), couleurs.reshape(-1, 3, 3)[:, 0]
    haut, bas = triangles[:, :, 1].min(axis=1) > 0, triangles[:, :, 1].max(axis=1) < 0
    assert haut.mean() > 0.3 and bas.mean() > 0.3
    assert np.allclose(couleur_face[haut], _lineaire(HAUT_SRGB), atol=0.02)
    assert np.allclose(couleur_face[bas], _lineaire(BAS_SRGB), atol=0.02)
    # Matière : rugosité et métal reportés, la carte de normales nommée comme perdue.
    mat = gltf["materials"][0]["pbrMetallicRoughness"]
    assert mat["roughnessFactor"] == pytest.approx(0.6) and mat["metallicFactor"] == pytest.approx(0.25)
    assert any("normales" in x for x in r["matiere"]["perdue"])
    # L'instrument, qui ne connaît pas le traitement, y lit des facettes.
    m = style.mesurer(sortie)
    assert m["ombrage"]["ombrage"] == "par face"
    assert m["facettes"]["part_aire_grandes"] > 0.9
    assert m["couleur"]["texture_de_couleur"] is False and m["couleur"]["couleurs_de_sommets"] is True
    # Chaque triangle porte une seule couleur ; l'instrument réunit parfois deux triangles presque coplanaires
    # de part et d'autre de la limite des deux couleurs en une facette, qui n'est alors plus unie.
    assert np.allclose(couleurs.reshape(-1, 3, 3), couleurs.reshape(-1, 3, 3)[:, :1, :])
    assert m["couleur"]["part_aire_unie_par_facette"] > 0.95
    avant = style.mesurer(sphere_texturee)
    assert avant["facettes"]["part_aire_grandes"] == 0.0


def test_le_critere_regle_le_nombre_de_facettes(tmp_path, sphere_texturee):
    gros = style_geometrique.facetter(sphere_texturee, tmp_path / "gros.glb", erreur_de_forme=0.02)
    fin = style_geometrique.facetter(sphere_texturee, tmp_path / "fin.glb", erreur_de_forme=ERREUR_RAPIDE)
    assert gros["ecrit"] and fin["ecrit"]
    # La flèche croît comme le carré du côté : deux fois moins d'erreur, environ deux fois plus de faces.
    assert 1.5 <= fin["faces_apres"] / gros["faces_apres"] < 4.0
    assert gros["critere"]["atteint"] <= 0.02 and fin["critere"]["atteint"] <= ERREUR_RAPIDE


def test_un_tore_facette_garde_son_trou(tmp_path):
    s, f = _tore()
    source = _glb(tmp_path / "tore.glb", s, f, materiau={"pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.5, 0.3, 1]}})
    assert _euler(source) == 0
    r = style_geometrique.facetter(source, tmp_path / "tore_facettes.glb", ERREUR_RAPIDE)
    assert r["ecrit"] is True, r.get("motif")
    assert _euler(tmp_path / "tore_facettes.glb") == 0                     # genre 1 : le trou est là
    b = style_geometrique.en_blocs(source, tmp_path / "tore_blocs.glb", cellules=24)
    assert b["ecrit"] is True, b.get("motif")
    assert _euler(tmp_path / "tore_blocs.glb") == 0


def test_une_entree_sans_texture_prend_la_couleur_de_son_materiau(tmp_path):
    s, f, _ = _sphere(24, 48)
    source = _glb(tmp_path / "unie.glb", s, f, materiau={"pbrMetallicRoughness": {"baseColorFactor": [0.1, 0.4, 0.8, 1],
                                                                                    "metallicFactor": 1.0,
                                                                                    "roughnessFactor": 0.2}})
    r = style_geometrique.facetter(source, tmp_path / "unie_facettes.glb", ERREUR_RAPIDE)
    assert r["ecrit"] is True and "aucune texture" in r["entree"]["couleur"]
    gltf, _, couleurs = _sommets_et_couleurs(tmp_path / "unie_facettes.glb")
    assert np.allclose(couleurs, [0.1, 0.4, 0.8], atol=1e-5)
    assert gltf["materials"][0]["pbrMetallicRoughness"]["metallicFactor"] == pytest.approx(1.0)


def test_une_entree_ouverte_est_refermee_par_son_volume(tmp_path):
    s, f, uv = _sphere(48, 96, jusqu_a=0.9 * np.pi)                    # calotte du bas retirée : un trou
    source = _glb(tmp_path / "ouverte.glb", s, f, uv, MATIERE_TEXTUREE, _texture())
    r = style_geometrique.facetter(source, tmp_path / "ouverte_facettes.glb", ERREUR_RAPIDE)
    assert r["entree"]["aretes_libres"] > 0 and "refermée" in r["entree"]["ouverte"]
    assert r["ecrit"] is True and r["verification"]["solidite"]["volume_ferme"] is True
    # Le disque qui referme le trou est loin de toute surface d'origine : il est rapporté, pas refusé.
    assert r["verification"]["ecart_de_forme"]["part_nouvelle_surface_au_dela_de_la_borne"] > 0.005
    b = style_geometrique.en_blocs(source, tmp_path / "ouverte_blocs.glb", cellules=16)
    assert b["ecrit"] is True and b["verification"]["solidite"]["volume_ferme"] is True


def test_une_nappe_sans_volume_ne_se_facette_pas_mais_garde_ses_blocs(tmp_path):
    x, z = np.meshgrid(np.linspace(-1, 1, 20), np.linspace(-1, 1, 20), indexing="ij")
    s = np.stack([x, 0.1 * np.sin(2 * x), z], axis=-1).reshape(-1, 3)
    faces = [(i * 20 + j, (i + 1) * 20 + j, (i + 1) * 20 + j + 1) for i in range(19) for j in range(19)]
    faces += [(i * 20 + j, (i + 1) * 20 + j + 1, i * 20 + j + 1) for i in range(19) for j in range(19)]
    source = _glb(tmp_path / "nappe.glb", s, np.asarray(faces), materiau={"pbrMetallicRoughness": {}})
    r = style_geometrique.facetter(source, tmp_path / "nappe_facettes.glb", ERREUR_RAPIDE)
    assert r["ecrit"] is False and "volume" in r["motif"]
    assert not (tmp_path / "nappe_facettes.glb").exists()
    # Une partie plus mince qu'un cube ne disparaît pas : la nappe devient une couche de cubes fermée.
    b = style_geometrique.en_blocs(source, tmp_path / "nappe_blocs.glb", cellules=10)
    assert b["ecrit"] is True and b["verification"]["solidite"]["volume_ferme"] is True


# --------------------------------------------------------------------------------------------- blocs


def test_la_sphere_texturee_en_blocs(tmp_path, sphere_texturee):
    sortie = tmp_path / "blocs.glb"
    r = style_geometrique.en_blocs(sphere_texturee, sortie, cellules=16)
    assert r["ecrit"] is True, r.get("motif")
    assert r["critere"]["atteint"] == 16 and r["critere"]["pas"] == pytest.approx(2.0 / 16, rel=1e-3)
    v = r["verification"]
    assert v["solidite"]["volume_ferme"] is True and v["solidite"]["morceaux"] == 1
    assert v["ecart_de_forme"]["nouvelle_vers_origine"]["p99"] <= v["ecart_de_forme"]["borne_p99"]
    m = style.mesurer(sortie)
    assert m["blocs"]["part_aire_alignee_axes"] == pytest.approx(1.0)
    g = m["blocs"]["grille"]
    assert g["pas_commun"] == pytest.approx(2.0 / 16, rel=1e-4) and g["residu_max"] < 1e-3
    assert g["cellules_plus_grande_dimension"] == pytest.approx(16.0, abs=1e-3)
    assert m["ombrage"]["ombrage"] == "par face"
    assert m["couleur"]["texture_de_couleur"] is False and m["couleur"]["couleurs_de_sommets"] is True
    _, positions, couleurs = _sommets_et_couleurs(sortie)
    assert np.allclose(couleurs[positions[:, 1] > 0.5], _lineaire(HAUT_SRGB), atol=0.02)
    assert np.allclose(couleurs[positions[:, 1] < -0.5], _lineaire(BAS_SRGB), atol=0.02)


def _configurations_critiques(plein):
    """Compte, par force brute, les carrés 2×2 en damier et les cubes 2×2×2 réduits à deux coins opposés."""
    n = 0
    for i, j, k in np.ndindex(*(np.asarray(plein.shape) - 1)):
        w = plein[i:i + 2, j:j + 2, k:k + 2]
        for a in range(3):
            for tranche in (0, 1):
                q = np.take(w, tranche, axis=a)
                n += bool(q[0, 0] == q[1, 1] and q[0, 1] == q[1, 0] and q[0, 0] != q[0, 1])
        for valeur in (True, False):
            coins = np.argwhere(w == valeur)
            n += bool(len(coins) == 2 and np.abs(coins[0] - coins[1]).sum() == 3)
    return n


def test_aucun_contact_par_une_seule_arete_ou_un_seul_coin():
    plein = np.zeros((7, 7, 7), dtype=bool)
    plein[1, 1, 1] = plein[2, 2, 1] = True                       # deux cubes qui ne se touchent que par une arête
    plein[3, 3, 3] = plein[4, 4, 4] = True                       # deux cubes qui ne se touchent que par un coin
    plein[1:6, 1:6, 5] = True
    plein[3, 3, 5] = False                                       # un creux dans une dalle : rien de critique
    assert _configurations_critiques(plein) > 0
    ajoutes = style_geometrique._sans_contact_critique(plein, np.zeros(plein.shape))
    assert ajoutes > 0
    assert _configurations_critiques(plein) == 0


# --------------------------------------------------------------------------------------------- refus


def test_un_fichier_absent_illisible_ou_d_un_autre_format_est_dit_sans_exception(tmp_path):
    for fonction in (style_geometrique.facetter, style_geometrique.en_blocs):
        r = fonction(tmp_path / "absent.glb", tmp_path / "sortie.glb")
        assert r["ecrit"] is False and r["motif"]
        (tmp_path / "corrompu.glb").write_bytes(b"glTF\x02\x00\x00\x00\x00")
        r = fonction(tmp_path / "corrompu.glb", tmp_path / "sortie.glb")
        assert r["ecrit"] is False and "illisible" in r["motif"]
        (tmp_path / "x.stl").write_bytes(b"solid x\nendsolid x\n")
        assert "GLB" in fonction(tmp_path / "x.stl", tmp_path / "sortie.glb")["motif"]
        assert not (tmp_path / "sortie.glb").exists()


def test_une_texture_illisible_n_est_pas_remplacee_par_du_blanc(tmp_path):
    s, f, uv = _sphere(16, 32)
    source = _glb(tmp_path / "sans_image.glb", s, f, uv, {"pbrMetallicRoughness": {"baseColorTexture": {"index": 3}}})
    r = style_geometrique.facetter(source, tmp_path / "sortie.glb", ERREUR_RAPIDE)
    assert r["ecrit"] is False and "couleur" in r["motif"]


def test_la_sortie_ne_remplace_jamais_l_entree(tmp_path, sphere_texturee):
    r = style_geometrique.facetter(sphere_texturee, sphere_texturee)
    assert r["ecrit"] is False and "remplacerait" in r["motif"]


def test_un_resultat_trop_eloigne_n_est_pas_ecrit(tmp_path, sphere_texturee, monkeypatch):
    monkeypatch.setattr(style_geometrique, "ECART_BLOCS_EN_CELLULES", 1e-6)
    sortie = tmp_path / "refuse.glb"
    r = style_geometrique.en_blocs(sphere_texturee, sortie, cellules=8)
    assert r["ecrit"] is False and "écart de forme" in r["motif"] and not sortie.exists()
    assert [p.name for p in tmp_path.iterdir()] == []                      # aucun provisoire laissé
