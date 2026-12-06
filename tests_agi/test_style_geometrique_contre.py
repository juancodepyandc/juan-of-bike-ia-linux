"""Contre-épreuve de style_geometrique et juge_3d.style : valeurs calculables à la main, invariances, entrées
dégénérées. Aucun sujet ; formes écrites à la main (cube, sphères, tore, nappes)."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import style_geometrique  # noqa: E402
from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import solidite, style  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402

RAPIDE = 0.02      # erreur de forme grossière : grille 8 fois plus petite que celle par défaut


# --------------------------------------------------------------------------------------------- formes


def _pave(dx=1.0, dy=1.0, dz=1.0, decoupe=1):
    sommets, faces = [], []
    t = np.linspace(-0.5, 0.5, decoupe + 1)
    for axe in range(3):
        b, c = (axe + 1) % 3, (axe + 2) % 3
        for signe in (1.0, -1.0):
            depart = len(sommets)
            for i in range(decoupe + 1):
                for j in range(decoupe + 1):
                    p = np.zeros(3)
                    p[axe], p[b], p[c] = 0.5 * signe, t[i], t[j]
                    sommets.append(p)
            for i in range(decoupe):
                for j in range(decoupe):
                    a, bb = depart + i * (decoupe + 1) + j, depart + (i + 1) * (decoupe + 1) + j
                    q = [a, bb, bb + 1, a + 1]
                    if signe < 0:
                        q = q[::-1]
                    faces += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    return np.asarray(sommets) * np.array([dx, dy, dz]), np.asarray(faces)


def _sphere(paralleles=24, meridiens=48, rayon=1.0, centre=(0.0, 0.0, 0.0)):
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    s = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * meridiens + j, i * meridiens + (j + 1) % meridiens
            faces += [(a, b, b + meridiens), (a, b + meridiens, a + meridiens)]
    faces = np.asarray(faces)
    t3 = s[faces]
    garde = np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1) > 1e-12
    return s * rayon + np.asarray(centre), faces[garde]


def _fusionner(*formes):
    s, f, d = [], [], 0
    for sommets, faces in formes:
        s.append(sommets)
        f.append(faces + d)
        d += len(sommets)
    return np.concatenate(s), np.concatenate(f)


def _rotation(graine=3):
    q, _ = np.linalg.qr(np.random.default_rng(graine).normal(size=(3, 3)))
    return q * np.sign(np.linalg.det(q))


def _glb(chemin, sommets, faces, normales=None, couleurs=None, noeud=None, uv=None, image=None, materiau=None,
         mode=None):
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}], "accessors": [], "bufferViews": [], "buffers": [{}]}
    if noeud:
        gltf["nodes"][0].update(noeud)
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

    attrs = {"POSITION": acc(sommets, "VEC3")}
    if normales is not None:
        attrs["NORMAL"] = acc(normales, "VEC3")
    if couleurs is not None:
        attrs["COLOR_0"] = acc(couleurs, "VEC3")
    if uv is not None:
        attrs["TEXCOORD_0"] = acc(uv, "VEC2")
    prim = {"attributes": attrs, "indices": acc(np.asarray(faces).reshape(-1), "SCALAR", 5125)}
    if mode is not None:
        prim["mode"] = mode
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


def _mes(tmp_path, s, f, nom="m.glb", **kw):
    return style.mesurer(_glb(tmp_path / nom, s, f, **kw))


def _uv_sphere(s):
    return np.column_stack([np.arctan2(s[:, 2], s[:, 0]) / (2 * np.pi) % 1.0, np.arccos(np.clip(s[:, 1], -1, 1)) / np.pi])


def _image():
    im = np.zeros((32, 32, 3), np.uint8)
    im[:16] = (200, 40, 30)
    im[16:] = (30, 60, 190)
    return im


MAT = {"name": "m", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.3,
                                             "roughnessFactor": 0.7}}


# --------------------------------------------------------------------------------------------- instrument


def test_cube_valeurs_exactes(tmp_path):
    s, f = _pave()
    m = _mes(tmp_path, s, f)
    assert m["mesurable"] and m["faces"] == 12 and m["facettes"]["nombre"] == 6
    # côté de facette = 1, diagonale du cube = √3
    assert m["facettes"]["taille_mediane"] == pytest.approx(1 / np.sqrt(3), abs=1e-5)
    assert m["facettes"]["part_aire_grandes"] == 1.0
    assert m["facettes"]["angles"]["part_aretes_vives"] == 1.0
    assert m["facettes"]["angles"]["angle_median_deg"] == pytest.approx(90.0, abs=1e-3)
    assert m["facettes"]["angles"]["longueur_de_frontiere_sur_racine_aire"] == pytest.approx(12 / np.sqrt(6), abs=1e-4)
    g = m["blocs"]["grille"]
    assert m["blocs"]["part_aire_alignee_axes"] == 1.0 and g["cellules_plus_grande_dimension"] == 1.0
    assert g["residu_max"] == pytest.approx(0, abs=1e-6)


def test_soupe_de_triangles_et_indexation_donnent_les_memes_mesures(tmp_path):
    s, f = _sphere(30, 60)
    a = _mes(tmp_path, s, f, "a.glb")
    t = s[f]
    b = _mes(tmp_path, t.reshape(-1, 3), np.arange(len(t) * 3).reshape(-1, 3), "b.glb")
    for cle in ("nombre", "taille_mediane_ponderee_aire", "part_aire_grandes"):
        assert a["facettes"][cle] == pytest.approx(b["facettes"][cle], rel=1e-6), cle


def test_unite_rotation_translation_ne_changent_pas_les_facettes(tmp_path):
    s, f = _fusionner(_pave(1, 2, 3), _pave(0.5, 0.5, 0.5))
    s = s + np.array([[0.0, 0, 0]] * len(s))
    s2, f2 = _sphere(20, 40)
    s, f = _fusionner((s, f), (s2 * 0.4 + [3, 0, 0], f2))
    base = _mes(tmp_path, s, f, "base.glb")
    r = _rotation(5)
    for nom, t in (("mm", s * 1000.0), ("rot", s @ r.T + [10, -3, 7]), ("tr", s + [1e3, 2e3, -5e2])):
        m = _mes(tmp_path, t, f, nom + ".glb")
        for cle in ("nombre", "taille_mediane", "taille_mediane_ponderee_aire", "part_aire_grandes"):
            assert m["facettes"][cle] == pytest.approx(base["facettes"][cle], rel=0.02), (nom, cle)
        assert m["facettes"]["angles"]["part_aretes_vives"] == pytest.approx(
            base["facettes"]["angles"]["part_aretes_vives"], abs=0.02), nom


def test_noeud_a_l_echelle_non_uniforme_ou_en_miroir_vaut_le_maillage_cuit(tmp_path):
    s, f = _fusionner(_pave(1, 2, 3), _sphere(16, 32, 0.4, (2, 0, 0)))
    for nom, echelle in (("anis", [2.0, 1.0, 0.5]), ("miroir", [-1.0, 1.0, 1.0]), ("miroir3", [-2.0, -3.0, -1.0])):
        cuit = _mes(tmp_path, s * np.array(echelle), f if np.prod(echelle) > 0 else f[:, ::-1], nom + "_cuit.glb")
        noeud = _mes(tmp_path, s, f, nom + "_noeud.glb", noeud={"scale": echelle})
        assert noeud["mesurable"], nom
        for cle in ("nombre", "part_aire_grandes", "taille_mediane"):
            assert noeud["facettes"][cle] == pytest.approx(cuit["facettes"][cle], rel=0.01), (nom, cle)
        assert noeud["blocs"]["part_aire_alignee_axes"] == pytest.approx(cuit["blocs"]["part_aire_alignee_axes"],
                                                                          abs=0.01), nom


def test_raffiner_une_sphere_ne_la_fait_jamais_lire_comme_facettee(tmp_path):
    """Une boule lisse, à toute finesse de maillage, n'a aucune grande facette ; le nombre de facettes croît en
    CONVERGEANT (chaque raffinement ajoute moins que le précédent) et la taille médiane décroît en convergeant.

    Mesuré le 28/11/2026 (60x120, 120x240, 240x480, 360x720 : 4944, 7136, 8276, 9140 facettes ; médiane pondérée
    0,0256, 0,0217, 0,0197, 0,0188 de la diagonale) : le NOMBRE n'est pas intrinsèque à la forme tant que la maille
    (3° à 60x120) n'est pas très en deçà de la tolérance de 2° — l'attente « ≤ 5 % entre trois finesses » des
    prédécesseurs était fausse, pas l'instrument. Ce qui doit tenir à toute finesse, c'est qu'une boule lisse ne
    se lise jamais « à grandes facettes »."""
    mesures = []
    for k, (p, q) in enumerate(((60, 120), (120, 240), (240, 480))):
        s, f = _sphere(p, q)
        mesures.append(_mes(tmp_path, s, f, "r%d.glb" % k))
    for m in mesures:
        assert m["facettes"]["part_aire_grandes"] == 0.0, m["facettes"]
        assert m["facettes"]["taille_mediane_ponderee_aire"] < 0.05, m["facettes"]
    n = [m["facettes"]["nombre"] for m in mesures]
    t = [m["facettes"]["taille_mediane_ponderee_aire"] for m in mesures]
    assert n[0] < n[1] < n[2] and t[0] > t[1] > t[2], (n, t)
    assert n[2] - n[1] < n[1] - n[0] and t[1] - t[2] < t[0] - t[1], (n, t)     # convergence : pas d'emballement


def test_perturbation_infime_d_un_maillage_fin_ne_change_pas_les_facettes_de_plus_de_cinq_pour_cent(tmp_path):
    s, f = _sphere(100, 200)
    bruit = np.random.default_rng(1).normal(size=s.shape) * 1e-5
    a, b = _mes(tmp_path, s, f, "a.glb"), _mes(tmp_path, s + bruit, f, "b.glb")
    for cle in ("nombre", "taille_mediane", "part_aire_grandes"):
        assert b["facettes"][cle] == pytest.approx(a["facettes"][cle], rel=0.05), cle


def _rapport_sans_succes(m):
    assert isinstance(m, dict)
    assert m.get("mesurable") is False and m.get("motif"), m


def test_entrees_degenerees_de_l_instrument(tmp_path):
    _rapport_sans_succes(style.mesurer(tmp_path / "absent.glb"))
    vide = tmp_path / "vide.glb"
    vide.write_bytes(b"")
    _rapport_sans_succes(style.mesurer(vide))
    s, f = _pave()
    ok = _glb(tmp_path / "ok.glb", s, f)
    brut = ok.read_bytes()
    tronque = tmp_path / "tronque.glb"
    tronque.write_bytes(brut[: len(brut) // 2])
    _rapport_sans_succes(style.mesurer(tronque))
    # une seule face : valeur mesurée, jamais un succès fantaisiste
    m = _mes(tmp_path, np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]]), np.array([[0, 1, 2]]), "un.glb")
    assert m["mesurable"] and m["faces"] == 1 and m["facettes"]["nombre"] == 1
    # positions non finies partout
    nan = s.copy()
    nan[:] = np.nan
    _rapport_sans_succes(_mes(tmp_path, nan, f, "nan.glb"))
    # indices hors tableau
    _rapport_sans_succes(_mes(tmp_path, s, f + 100, "hors.glb"))
    # faces d'aire nulle
    _rapport_sans_succes(_mes(tmp_path, np.zeros((3, 3)), np.array([[0, 1, 2]]), "nulle.glb"))
    # aucun triangle (indices vides)
    _rapport_sans_succes(_mes(tmp_path, s, np.zeros((0, 3), np.int64), "sans.glb"))


def test_donnees_attendues_absentes_sont_nommees_sans_exception(tmp_path):
    s, f = _sphere(16, 32)
    # texture déclarée sans coordonnées de texture
    m = _mes(tmp_path, s, f, "sansuv.glb", image=_image(), materiau=MAT)
    assert m["mesurable"]
    assert m["couleur"].get("mesurable") is False and m["couleur"].get("motif"), m["couleur"]
    # normales non finies : ne pas les prendre pour des normales de face
    n = s.copy()
    n[5] = np.nan
    m = _mes(tmp_path, s, f, "nann.glb", normales=n)
    assert m["mesurable"]
    assert any("NORMAL" in x for x in m["limites"]), m["limites"]
    # matériau référençant une image inexistante
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 7}}}
    m = _mes(tmp_path, s, f, "img.glb", uv=_uv_sphere(s), materiau=mat)
    assert m["mesurable"] and m["couleur"].get("mesurable") is False, m["couleur"]


# --------------------------------------------------------------------------------------------- traitement


def _sans_succes(r, tmp_path, sortie):
    assert isinstance(r, dict)
    assert r["ecrit"] is False and r.get("motif"), r
    assert not Path(sortie).exists()


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_traitement_entrees_degenerees(tmp_path, construction):
    fn = style_geometrique.facetter if construction == "facettes" else style_geometrique.en_blocs
    sortie = tmp_path / "sortie.glb"
    _sans_succes(fn(tmp_path / "absent.glb", sortie), tmp_path, sortie)
    vide = tmp_path / "vide.glb"
    vide.write_bytes(b"")
    _sans_succes(fn(vide, sortie), tmp_path, sortie)
    s, f = _pave()
    ok = _glb(tmp_path / "ok.glb", s, f, image=_image(), uv=np.zeros((8 * 3, 2)) if False else None, materiau=None)
    brut = ok.read_bytes()
    tr = tmp_path / "tr.glb"
    tr.write_bytes(brut[: len(brut) // 3])
    _sans_succes(fn(tr, sortie), tmp_path, sortie)
    un = _glb(tmp_path / "un.glb", np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]]), np.array([[0, 1, 2]]))
    r = fn(un, tmp_path / "un_sortie.glb")
    assert r["ecrit"] is False or construction == "blocs"
    nan = _glb(tmp_path / "nan.glb", np.full((3, 3), np.nan), np.array([[0, 1, 2]]))
    _sans_succes(fn(nan, sortie), tmp_path, sortie)
    hors = _glb(tmp_path / "hors.glb", s, f + 99)
    _sans_succes(fn(hors, sortie), tmp_path, sortie)


def test_traitement_un_seul_triangle_n_ecrit_pas_un_volume(tmp_path):
    un = _glb(tmp_path / "un.glb", np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]]), np.array([[0, 1, 2]]))
    r = style_geometrique.en_blocs(un, tmp_path / "b.glb")
    # une couche de cubes ferme-t-elle un triangle ? Si oui, le rapport doit le dire ; l'important : surface fermée
    if r["ecrit"]:
        assert r["verification"]["solidite"]["volume_ferme"] is True


def test_cube_en_blocs_valeurs_exactes(tmp_path):
    """Cube de côté 1 : N cellules de bord à bord -> N³ cubes pleins exactement, 12 N² faces."""
    s, f = _pave()
    for n in (3, 4, 5, 7):
        r = style_geometrique.en_blocs(_glb(tmp_path / "c.glb", s, f), tmp_path / ("b%d.glb" % n), cellules=n)
        assert r["ecrit"], r.get("motif")
        assert r["critere"]["cubes"] == n ** 3, (n, r["critere"])
        assert r["faces_apres"] == 12 * n * n, (n, r["faces_apres"])


def test_blocs_unite_de_l_entree(tmp_path):
    """Changer d'unité (×1000, ×0,001, ×7) ne change pas les cubes. Mesuré le 28/11/2026 : 386 cubes en mètres, 306
    en millimètres. Cause lue : la boîte a des dimensions qui sont des multiples exacts du pas (10,0000001 cellules
    en float32 devient 11 par `ceil(étendue / pas - 1e-9)`) ; la tolérance de 1e-9 est sous la précision float32
    (6e-8) des coordonnées du GLB, la grille gagne une couche selon l'arrondi."""
    s, f = _fusionner(_pave(1, 2, 1), _sphere(16, 32, 0.4, (1.5, 0, 0)))
    cubes = {}
    for k in (1.0, 1000.0, 0.001, 7.0):
        r = style_geometrique.en_blocs(_glb(tmp_path / "a.glb", s * k, f), tmp_path / "ao.glb", cellules=12)
        assert r["ecrit"], (k, r.get("motif"))
        cubes[k] = r["critere"]["cubes"]
    assert max(cubes.values()) <= 1.05 * min(cubes.values()), cubes


def test_blocs_translation_de_l_entree(tmp_path):
    """Translater le sujet de cent unités ne change pas les cubes (grille centrée sur la boîte englobante)."""
    s, f = _sphere(20, 40)
    base = style_geometrique.en_blocs(_glb(tmp_path / "a.glb", s, f), tmp_path / "ao.glb", cellules=12)
    cubes = [base["critere"]["cubes"]]
    for t in ([100.0, -200.0, 300.0], [1e3, 0, 0]):
        r = style_geometrique.en_blocs(_glb(tmp_path / "b.glb", s + t, f), tmp_path / "bo.glb", cellules=12)
        assert r["ecrit"], r.get("motif")
        cubes.append(r["critere"]["cubes"])
    assert max(cubes) <= 1.05 * min(cubes), cubes


def test_blocs_entree_en_miroir(tmp_path):
    s, f = _fusionner(_pave(1, 2, 1), _sphere(16, 32, 0.4, (1.5, 0, 0)))
    a = style_geometrique.en_blocs(_glb(tmp_path / "a.glb", s, f), tmp_path / "ao.glb", cellules=12)
    c = style_geometrique.en_blocs(_glb(tmp_path / "c.glb", s, f, noeud={"scale": [-1, 1, 1]}),
                                   tmp_path / "co.glb", cellules=12)
    for r in (a, c):
        assert r["ecrit"], r.get("motif")
    assert c["critere"]["cubes"] == a["critere"]["cubes"]


def _orientation(chemin):
    """Pour chaque triangle : sa normale d'enroulement s'accorde-t-elle avec l'attribut NORMAL ? Volume signé."""
    gltf, binaire = glb_lecture.lire(chemin)
    accord, vol = [], 0.0
    for p in gltf["meshes"][0]["primitives"]:
        pos = glb_lecture.accesseur(gltf, binaire, p["attributes"]["POSITION"])
        nor = glb_lecture.accesseur(gltf, binaire, p["attributes"]["NORMAL"])
        idx = glb_lecture.accesseur(gltf, binaire, p["indices"]).astype(int).reshape(-1, 3)
        t = pos[idx]
        c = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        accord.append((c * nor[idx[:, 0]]).sum(axis=1) > 0)
        vol += np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0
    return np.concatenate(accord), vol


def test_orientation_des_sorties_entree_en_miroir(tmp_path):
    s, f = _fusionner(_pave(1, 2, 1), _sphere(16, 32, 0.4, (1.5, 0, 0)))
    src = _glb(tmp_path / "m.glb", s, f, noeud={"scale": [-1, 1, 1]})
    r = style_geometrique.en_blocs(src, tmp_path / "bo.glb", cellules=12)
    assert r["ecrit"]
    accord, vol = _orientation(tmp_path / "bo.glb")
    assert accord.all() and vol > 0
    r = style_geometrique.facetter(src, tmp_path / "fo.glb", RAPIDE)
    assert r["ecrit"], r.get("motif")
    accord, vol = _orientation(tmp_path / "fo.glb")
    assert accord.all() and vol > 0


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_une_sortie_existante_n_est_pas_laissee_en_place_quand_la_construction_echoue(tmp_path, construction):
    """Le rapport dit « fichier non écrit » ; un ancien fichier de même nom ne doit pas rester pour un appelant
    qui ne lit pas `ecrit` — ou alors le rapport doit dire qu'il est resté (`motif`, `limites`). Loi : pas d'échec
    muet. Le choix d'effacer ou de nommer est celui du module ; se taire est la faute."""
    fn = style_geometrique.facetter if construction == "facettes" else style_geometrique.en_blocs
    sortie = tmp_path / "sortie.glb"
    sortie.write_bytes(b"ANCIEN")
    r = fn(tmp_path / "absent.glb", sortie)
    assert r["ecrit"] is False
    texte = json.dumps(r, ensure_ascii=False).lower()
    nomme = "ancien" in texte or "conserv" in texte or "laiss" in texte or "reste en place" in texte
    assert not sortie.exists() or sortie.read_bytes() != b"ANCIEN" or nomme, r


def _morceaux(chemin):
    return solidite.mesurer(chemin)["morceaux"]["nombre"]


def test_une_petite_piece_separee_ne_disparait_pas_en_silence(tmp_path):
    """Une bille (0,6 % de l'aire) à côté d'une grosse sphère, plus petite qu'un pas : le 99e centile de l'écart
    ne la voit pas (le code retire « les bulles sous la résolution » en comptant sur l'écart de forme pour le
    montrer). Une pièce perdue doit être NOMMÉE : refus, ou `limites`, ou une pièce de moins dans `verification`.
    Mesuré le 28/11/2026 : écart max 0,34 de la diagonale, ecrit True, `limites` muet."""
    grosse = _sphere(40, 80, 1.0)
    bille = _sphere(12, 24, 0.045, (2.0, 0, 0))
    s, f = _fusionner(grosse, bille)
    src = _glb(tmp_path / "p.glb", s, f)
    r = style_geometrique.facetter(src, tmp_path / "o.glb", RAPIDE)
    if not r["ecrit"]:
        assert r.get("motif")
        return
    perdue = _morceaux(tmp_path / "o.glb") < 2
    if perdue:
        dit = any(("pièce" in x or "piece" in x or "disparu" in x or "retir" in x or "perdu" in x)
                  for x in r["limites"])
        assert dit, ("pièce perdue sans un mot dans `limites`", r["verification"]["ecart_de_forme"]["origine_vers_nouvelle"],
                     r["limites"])


def test_une_piece_de_quelques_pas_survit_au_critere_par_defaut(tmp_path):
    """Au critère par défaut (pas = 0,005 de la diagonale), une bille de diamètre ~6 pas, au-dessus de la boule de
    deux pas de rayon retirée comme bulle, doit rester une pièce du résultat."""
    diagonale = float(np.linalg.norm([3.12, 2.0, 2.0]))
    rayon = 3.0 * style_geometrique.ERREUR_DE_FORME * diagonale
    s, f = _fusionner(_sphere(40, 80, 1.0), _sphere(14, 28, rayon, (2.0, 0, 0)))
    r = style_geometrique.facetter(_glb(tmp_path / "p.glb", s, f), tmp_path / "o.glb")
    assert r["ecrit"], r.get("motif")
    assert _morceaux(tmp_path / "o.glb") == 2, r["fait"]


def test_determinisme_des_blocs_et_des_facettes(tmp_path):
    s, f = _sphere(30, 60)
    src = _glb(tmp_path / "s.glb", s, f, image=_image(), uv=_uv_sphere(s), materiau=MAT)
    a = style_geometrique.en_blocs(src, tmp_path / "a.glb", cellules=10)
    b = style_geometrique.en_blocs(src, tmp_path / "b.glb", cellules=10)
    assert (tmp_path / "a.glb").read_bytes() == (tmp_path / "b.glb").read_bytes()
    assert a["faces_apres"] == b["faces_apres"]


def test_couleur_portee_par_les_sommets_est_la_moyenne_lineaire(tmp_path):
    """Sphère texturée en deux couleurs : un cube du haut porte la couleur haute en LINÉAIRE."""
    s, f = _sphere(30, 60)
    src = _glb(tmp_path / "s.glb", s, f, image=_image(), uv=_uv_sphere(s), materiau=MAT)
    r = style_geometrique.en_blocs(src, tmp_path / "o.glb", cellules=16)
    assert r["ecrit"], r.get("motif")
    gltf, binaire = glb_lecture.lire(tmp_path / "o.glb")
    prim = gltf["meshes"][0]["primitives"][0]
    col = glb_lecture.accesseur(gltf, binaire, prim["attributes"]["COLOR_0"])
    lin = lambda c: np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)   # noqa: E731
    haut, bas = lin(np.array([200, 40, 30]) / 255.0), lin(np.array([30, 60, 190]) / 255.0)
    # chaque couleur de sommet est entre les deux couleurs (mélange à la jonction) ; les deux extrêmes existent
    assert np.abs(col - haut).sum(axis=1).min() < 0.02
    assert np.abs(col - bas).sum(axis=1).min() < 0.02
    assert np.isfinite(col).all() and (col >= 0).all()


def test_matiere_non_finie_jamais_ecrite_dans_le_glb(tmp_path):
    """Carte métal-rugosité dont les coordonnées de texture sont non finies : la matière écrite doit rester finie."""
    s, f = _sphere(16, 32)
    uv = _uv_sphere(s)
    uv[3] = np.nan
    mat = {"pbrMetallicRoughness": {"metallicRoughnessTexture": {"index": 0}, "baseColorFactor": [0.5, 0.5, 0.5, 1]}}
    src = _glb(tmp_path / "s.glb", s, f, image=_image(), uv=uv, materiau=mat)
    r = style_geometrique.en_blocs(src, tmp_path / "o.glb", cellules=8)
    if r["ecrit"]:
        # constat du 28/11/2026 : `"metallicFactor":NaN` dans le JSON du GLB (JSON invalide pour JSON.parse), ecrit True
        _json_strict(tmp_path / "o.glb")
        gltf, _ = glb_lecture.lire(tmp_path / "o.glb")
        for m in gltf["materials"]:
            for v in m["pbrMetallicRoughness"].values():
                vals = v if isinstance(v, list) else [v]
                assert all(np.isfinite(x) for x in vals), m


@pytest.mark.parametrize("erreur", [RAPIDE, 0.01, style_geometrique.ERREUR_DE_FORME])
def test_facettes_unite_et_rotation_ne_changent_pas_le_nombre_de_faces(tmp_path, erreur):
    """Un pavé : le résultat ne doit dépendre ni de l'unité ni de l'orientation de l'entrée dans le repère (le
    module annonce « le PLUS PETIT nombre de faces qui tient le critère » : une forme et un critère, pas une
    grille). Mesuré le 28/11/2026 : 12 / 12 / 20 faces à 0,02 ; 12 / 12 / 58 à 0,01 ; 56 / — / 132 à 0,005."""
    s, f = _pave(1.0, 1.6, 0.7)
    nombres = {}
    for nom, t in (("base", s), ("mm", s * 1000.0), ("rot", s @ _rotation(9).T)):
        r = style_geometrique.facetter(_glb(tmp_path / (nom + ".glb"), t, f), tmp_path / (nom + "_o.glb"), erreur)
        assert r["ecrit"], (nom, r.get("motif"))
        nombres[nom] = r["faces_apres"]
    assert max(nombres.values()) <= 1.25 * min(nombres.values()), nombres


def test_un_pave_aligne_tient_en_moins_de_deux_fois_le_minimum_au_critere_par_defaut(tmp_path):
    """Douze triangles décrivent un pavé sans écart : le module annonce le plus petit nombre de faces qui tient
    le critère. Deux fois le minimum est une marge large ; mesuré le 28/11/2026 : 56 faces."""
    s, f = _pave(1.0, 1.6, 0.7)
    r = style_geometrique.facetter(_glb(tmp_path / "p.glb", s, f), tmp_path / "o.glb")
    assert r["ecrit"], r.get("motif")
    assert r["faces_apres"] <= 24, (r["faces_apres"], r["critere"]["arret"])


# --------------------------------------------------------------------------------------------- formes variées


def _tore(grand=1.0, petit=0.35, n=40, m=20):
    u = np.linspace(0, 2 * np.pi, n, endpoint=False)
    v = np.linspace(0, 2 * np.pi, m, endpoint=False)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    r = grand + petit * np.cos(vv)
    s = np.stack([r * np.cos(uu), petit * np.sin(vv), r * np.sin(uu)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(n):
        for j in range(m):
            a, b = i * m + j, ((i + 1) % n) * m + j
            c, d = ((i + 1) % n) * m + (j + 1) % m, i * m + (j + 1) % m
            faces += [(a, b, c), (a, c, d)]
    return s, np.asarray(faces)


def _nappe(n=10):
    """Carré plan sans épaisseur : aucun volume."""
    t = np.linspace(-0.5, 0.5, n + 1)
    s = np.array([(x, 0.0, z) for x in t for z in t])
    faces = []
    for i in range(n):
        for j in range(n):
            a, b = i * (n + 1) + j, (i + 1) * (n + 1) + j
            faces += [(a, b, b + 1), (a, b + 1, a + 1)]
    return s, np.asarray(faces)


def _calotte():
    """Demi-sphère ouverte (une entrée non fermée, refermée par son volume)."""
    s, f = _sphere(24, 48)
    centre = s[f].mean(axis=1)
    return s, f[centre[:, 1] >= -1e-9]


def _doublee():
    s, f = _sphere(20, 40)
    return s, np.concatenate([f, f])


def _decale(forme, delta):
    s, f = forme
    return s + np.asarray(delta, dtype=float), f


FORMES = {
    "pave": lambda: _pave(1.0, 1.6, 0.7),
    "sphere": lambda: _sphere(24, 48),
    "tore": _tore,
    "deux_spheres_disjointes": lambda: _fusionner(_sphere(16, 32, 1.0), _sphere(16, 32, 0.6, (2.5, 0, 0))),
    "deux_paves_par_une_arete": lambda: _fusionner(_pave(), _decale(_pave(), (1, 1, 0))),
    "deux_paves_par_un_coin": lambda: _fusionner(_pave(), _decale(_pave(), (1, 1, 1))),
    "deux_paves_par_une_face": lambda: _fusionner(_pave(), _decale(_pave(), (1, 0, 0))),
    "calotte_ouverte": _calotte,
    "nappe_plane": _nappe,
    "sphere_doublee": _doublee,
}


def _sortie(chemin):
    """Positions, normales, couleurs, triangles (indices globaux) de toutes les primitives du fichier écrit."""
    gltf, binaire = glb_lecture.lire(chemin)
    pos, nor, col, idx, d = [], [], [], [], 0
    for p in gltf["meshes"][0]["primitives"]:
        a = p["attributes"]
        pos.append(glb_lecture.accesseur(gltf, binaire, a["POSITION"]))
        nor.append(glb_lecture.accesseur(gltf, binaire, a["NORMAL"]))
        col.append(glb_lecture.accesseur(gltf, binaire, a["COLOR_0"]))
        idx.append(glb_lecture.accesseur(gltf, binaire, p["indices"]).astype(np.int64).reshape(-1, 3) + d)
        d += len(pos[-1])
    return np.concatenate(pos), np.concatenate(nor), np.concatenate(col), np.concatenate(idx)


def _json_strict(chemin):
    """Le JSON du GLB sans NaN ni Infinity : seul le JSON standard est lu par les chargeurs (three.js, Blender)."""
    brut = Path(chemin).read_bytes()
    n = int.from_bytes(brut[12:16], "little")

    def refuse(constante):
        raise ValueError("constante JSON non standard : " + constante)

    return json.loads(brut[20:20 + n].decode("utf-8"), parse_constant=refuse)


def _sommets_non_varietes(faces):
    """Nombre de sommets dont les faces ne forment pas UN seul éventail (contacts par un coin : variété rompue
    sans qu'aucune arête ne soit libre ni multiple)."""
    incidentes = {}
    for k, f in enumerate(faces):
        for v in f:
            incidentes.setdefault(int(v), []).append(k)
    mauvais = 0
    for v, liste in incidentes.items():
        parent = {k: k for k in liste}

        def racine(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k

        par_arete = {}
        for k in liste:
            for w in faces[k]:
                if int(w) == v:
                    continue
                if int(w) in par_arete:
                    parent[racine(k)] = racine(par_arete[int(w)])
                else:
                    par_arete[int(w)] = k
        if len({racine(k) for k in liste}) != 1:
            mauvais += 1
    return mauvais


def _verifier_sortie(chemin):
    """Contrôle INDÉPENDANT du fichier écrit (pas le rapport du module) : volume fermé, variété aux sommets,
    valeurs finies, indices valides, JSON standard, enroulement d'accord avec les normales, volume positif."""
    _json_strict(chemin)
    solide = solidite.mesurer(chemin)
    assert solide["bords"]["aretes_libres"] == 0 and solide["bords"]["aretes_multiples"] == 0, solide["bords"]
    pos, nor, col, idx = _sortie(chemin)
    assert np.isfinite(pos).all() and np.isfinite(nor).all() and np.isfinite(col).all()
    assert idx.min() >= 0 and idx.max() < len(pos)
    t = pos[idx]
    croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    cos = (croix * nor[idx[:, 0]]).sum(axis=1) / np.maximum(np.linalg.norm(croix, axis=1), 1e-300)
    assert (cos > 0.99).all(), "normales en désaccord avec l'enroulement sur %d faces" % int((cos <= 0.99).sum())
    assert np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() > 0, "volume signé négatif"
    m = lecture.souder(lecture.lire(chemin))
    assert _sommets_non_varietes(m.faces) == 0, "sommets non variétés"
    return solide


@pytest.mark.parametrize("nom", sorted(FORMES))
@pytest.mark.parametrize("cellules", [7, 10])
def test_blocs_sortie_fermee_variete_orientee_sur_formes_variees(tmp_path, nom, cellules):
    s, f = FORMES[nom]()
    sortie = tmp_path / "o.glb"
    r = style_geometrique.en_blocs(_glb(tmp_path / "s.glb", s, f), sortie, cellules=cellules)
    if not r["ecrit"]:
        assert r.get("motif") and not sortie.exists(), r
        return
    _verifier_sortie(sortie)


@pytest.mark.parametrize("nom", ["pave", "sphere", "tore", "deux_paves_par_une_arete", "deux_paves_par_un_coin",
                                 "calotte_ouverte", "nappe_plane", "sphere_doublee"])
def test_facettes_sortie_fermee_variete_orientee_sur_formes_variees(tmp_path, nom):
    s, f = FORMES[nom]()
    sortie = tmp_path / "o.glb"
    r = style_geometrique.facetter(_glb(tmp_path / "s.glb", s, f), sortie, RAPIDE)
    if not r["ecrit"]:
        assert r.get("motif") and not sortie.exists(), r
        return
    _verifier_sortie(sortie)


def test_plaque_mince_ne_disparait_pas_en_blocs(tmp_path):
    """Plaque (0,001 d'épaisseur pour 10 de côté) : aucune partie plus mince qu'un cube ne disparaît (docstring
    du module) — une couche de 16×16 cubes."""
    s, f = _pave(10, 10, 0.001)
    r = style_geometrique.en_blocs(_glb(tmp_path / "plaque.glb", s, f), tmp_path / "plaque_o.glb", cellules=16)
    assert r["ecrit"], r.get("motif")
    assert r["critere"]["cubes"] == 256, r["critere"]
    _verifier_sortie(tmp_path / "plaque_o.glb")


def test_aiguille_fine_se_termine_en_temps_borne_en_blocs(tmp_path):
    """Aiguille 0,01 × 0,01 × 10 à 16 cellules : une colonne de 16 cubes, en quelques secondes comme la plaque
    (1,1 s). Constat du 28/11/2026 : le calcul ne se termine pas (plus de 45 s de processeur, bloqué dans
    `_verifier` : le plus proche voisin de chacun des 2,5 millions de points d'origine, tous sur l'axe, parmi les
    points de la colonne qui les entoure à égale distance). Borné ici à 60 s de processeur, processus séparé."""
    s, f = _pave(0.01, 0.01, 10)
    src, sortie = tmp_path / "aiguille.glb", tmp_path / "aiguille_o.glb"
    _glb(src, s, f)
    code = ("import json,time,style_geometrique as G\n"
            "t=time.process_time()\n"
            "r=G.en_blocs(%r,%r,cellules=16)\n"
            "print(json.dumps({'ecrit':r['ecrit'],'motif':r.get('motif'),'cubes':r.get('critere',{}).get('cubes'),"
            "'cpu_s':time.process_time()-t}))\n" % (str(src), str(sortie)))
    p, rapport = _lancer_borne(code, cpu_s=60, memoire_mo=6144, delai_s=200)
    assert p is not None and rapport is not None, ("temps non borné : plus de 60 s de processeur pour une aiguille "
                                                   "de 16 cubes (%s)" % (p.stderr[-200:] if p else "délai"))
    assert rapport["ecrit"] and rapport["cubes"] == 16, rapport
    _verifier_sortie(sortie)


def test_plaque_mince_ne_disparait_pas_en_facettes(tmp_path):
    """Une plaque plus mince qu'un pas garde un volume (coque de 0,6 pas) : rapportée écrite et fermée, ou refusée
    avec un motif, jamais une sortie vide."""
    s, f = _pave(10, 10, 0.01)
    sortie = tmp_path / "o.glb"
    r = style_geometrique.facetter(_glb(tmp_path / "p.glb", s, f), sortie, RAPIDE)
    if r["ecrit"]:
        _verifier_sortie(sortie)
        assert r["faces_apres"] >= 12
    else:
        assert r.get("motif") and not sortie.exists()


# --------------------------------------------------------------------------------------------- arguments extrêmes


@pytest.mark.parametrize("cellules", [0, 1, -3, 2.5, "10", None, True, float("nan")])
def test_blocs_cellules_invalides_sont_refusees_sans_exception(tmp_path, cellules):
    s, f = _pave()
    sortie = tmp_path / "o.glb"
    r = style_geometrique.en_blocs(_glb(tmp_path / "s.glb", s, f), sortie, cellules=cellules)
    assert r["ecrit"] is False and r.get("motif") and not sortie.exists(), r


@pytest.mark.parametrize("erreur", [0, -1, float("nan"), float("inf"), 1, 2.0, "a", None])
def test_facettes_erreur_invalide_est_refusee_sans_exception(tmp_path, erreur):
    s, f = _pave()
    sortie = tmp_path / "o.glb"
    r = style_geometrique.facetter(_glb(tmp_path / "s.glb", s, f), sortie, erreur)
    assert r["ecrit"] is False and r.get("motif") and not sortie.exists(), r


def test_blocs_deux_cellules_et_une_demande_au_dela_de_la_resolution(tmp_path):
    """Deux cellules (le minimum) ; et plus de cellules qu'une surface de 12 triangles n'a de sens : une réponse
    fermée ou un refus nommé."""
    s, f = _pave(1.0, 1.6, 0.7)
    for n in (2, 3, 40):
        sortie = tmp_path / ("o%d.glb" % n)
        r = style_geometrique.en_blocs(_glb(tmp_path / "s.glb", s, f), sortie, cellules=n)
        if r["ecrit"]:
            _verifier_sortie(sortie)
            assert r["critere"]["atteint"] == n
        else:
            assert r.get("motif") and not sortie.exists()


# --------------------------------------------------------------------------------------------- maillages sales


def test_blocs_triangle_nul_ne_change_pas_les_cubes(tmp_path):
    """Un cube bien formé plus un triangle d'aire nul : 4³ cubes, comme sans lui."""
    s, f = _pave()
    n = len(s)
    ss = np.concatenate([s, [[0, 0, 0], [0.1, 0.1, 0.1], [0.2, 0.2, 0.2]]])
    ff = np.concatenate([f, [[n, n + 1, n + 2]]])
    sortie = tmp_path / "o.glb"
    r = style_geometrique.en_blocs(_glb(tmp_path / "nul.glb", ss, ff), sortie, cellules=4)
    assert r["ecrit"], (r.get("motif"), r["limites"])
    assert r["critere"]["cubes"] == 64, r["critere"]
    _verifier_sortie(sortie)


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_un_sommet_orphelin_lointain_n_agrandit_pas_la_grille(tmp_path, construction):
    """Un sommet que AUCUN triangle ne référence, à 50 unités d'un cube de côté 1 : seule la surface dessine le
    sujet, la grille ne doit pas l'englober. Constat du 28/11/2026 : « aucun cube plein : la surface est plus
    petite qu'une cellule » (la boîte et la diagonale sont lues sur tous les sommets, référencés ou non)."""
    fn = style_geometrique.facetter if construction == "facettes" else style_geometrique.en_blocs
    s, f = _pave()
    kw = {"erreur_de_forme": RAPIDE} if construction == "facettes" else {"cellules": 4}
    propre = fn(_glb(tmp_path / "p.glb", s, f), tmp_path / "po.glb", **kw)
    assert propre["ecrit"], propre.get("motif")
    sortie = tmp_path / "o.glb"
    r = fn(_glb(tmp_path / "orphelin.glb", np.concatenate([s, [[50.0, 50.0, 50.0]]]), f), sortie, **kw)
    assert r["ecrit"], (r.get("motif"), r["limites"])
    if construction == "blocs":
        assert r["critere"]["cubes"] == propre["critere"]["cubes"] == 64, r["critere"]
    else:
        assert r["faces_apres"] <= 1.25 * propre["faces_apres"], (r["faces_apres"], propre["faces_apres"])
    _verifier_sortie(sortie)


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_un_triangle_a_sommets_non_finis_est_ecarte_ou_le_fichier_refuse_en_le_disant(tmp_path, construction):
    """Un cube plus UN triangle à positions NaN : soit le triangle est écarté et le cube sort intact, soit le
    refus est nommé (`motif` parle de valeurs non finies). Constat du 28/11/2026 : refus de tout le fichier,
    nommé (« primitive 0 ignorée : des positions de ses triangles ne sont pas finies »)."""
    fn = style_geometrique.facetter if construction == "facettes" else style_geometrique.en_blocs
    s, f = _pave()
    n = len(s)
    ss = np.concatenate([s, [[np.nan] * 3] * 3])
    ff = np.concatenate([f, [[n, n + 1, n + 2]]])
    sortie = tmp_path / "o.glb"
    r = fn(_glb(tmp_path / "nan.glb", ss, ff), sortie)
    if r["ecrit"]:
        _verifier_sortie(sortie)
    else:
        assert any("fini" in x for x in r["limites"] + [r.get("motif", "")]), r


def test_primitive_de_points_ou_de_lignes_n_est_pas_un_triangle(tmp_path):
    """Un GLB dont l'unique primitive est de mode 0 (points) ou 1 (lignes) n'a aucune surface : refus nommé."""
    s, f = _pave()
    for mode in (0, 1):
        for fn in (style_geometrique.en_blocs, style_geometrique.facetter):
            sortie = tmp_path / ("o%d.glb" % mode)
            r = fn(_glb(tmp_path / ("m%d.glb" % mode), s, f, mode=mode), sortie)
            assert r["ecrit"] is False and r.get("motif") and not sortie.exists(), (mode, fn.__name__, r)


def test_glb_sans_maillage_ni_primitive(tmp_path):
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}], "buffers": [{}]}
    chemin = tmp_path / "vide.glb"
    animation_gltf._ecrire(chemin, gltf, bytearray(4))
    for fn in (style_geometrique.en_blocs, style_geometrique.facetter):
        sortie = tmp_path / "o.glb"
        r = fn(chemin, sortie)
        assert r["ecrit"] is False and r.get("motif") and not sortie.exists(), (fn.__name__, r)
        gltf2 = {"asset": {"version": "2.0"}}
        c2 = tmp_path / "rien.glb"
        animation_gltf._ecrire(c2, gltf2, bytearray(4))
        r = fn(c2, sortie)
        assert r["ecrit"] is False and r.get("motif"), (fn.__name__, r)


# --------------------------------------------------------------------------------------------- couleur


def _tous_les_elements_ont(col, attendu, tolerance):
    return np.abs(col - np.asarray(attendu)).max(axis=1).max() < tolerance


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_couleur_de_sommets_sans_texture_est_conservee(tmp_path, construction):
    """Pas de texture : la couleur vient des couleurs de sommets (COLOR_0, linéaires). Moitié haute rouge,
    moitié basse bleue : les deux couleurs doivent exister en sortie, et la source dite « facteur et couleurs de
    sommets »."""
    s, f = _sphere(30, 60)
    rouge, bleu = np.array([0.8, 0.05, 0.02]), np.array([0.03, 0.1, 0.7])
    couleurs = np.where((s[:, 1] > 0)[:, None], rouge, bleu)
    src = _glb(tmp_path / "s.glb", s, f, couleurs=couleurs)
    sortie = tmp_path / "o.glb"
    r = (style_geometrique.en_blocs(src, sortie, cellules=14) if construction == "blocs"
         else style_geometrique.facetter(src, sortie, RAPIDE))
    assert r["ecrit"], r.get("motif")
    assert r["couleur"]["source"] == "facteur et couleurs de sommets"
    _, _, col, _ = _sortie(sortie)
    assert np.abs(col - rouge).sum(axis=1).min() < 0.02 and np.abs(col - bleu).sum(axis=1).min() < 0.02
    assert (col.max(axis=1) <= 1.0 + 1e-6).all() and (col >= 0).all()


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_couleur_facteur_fois_texture_fois_sommet(tmp_path, construction):
    """glTF : couleur = facteur × texture (sRGB→linéaire) × COLOR_0. Tout uni : chaque élément porte le produit.
    Si le facteur du matériau de sortie est à 1, le facteur d'origine doit avoir été cuit dans COLOR_0."""
    s, f = _sphere(30, 60)
    gris = np.full((32, 32, 3), 128, np.uint8)
    facteur, sommet = np.array([0.5, 1.0, 0.25]), np.array([0.5, 0.5, 0.5])
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "baseColorFactor": [*facteur, 1.0]}}
    src = _glb(tmp_path / "s.glb", s, f, couleurs=np.tile(sommet, (len(s), 1)), uv=_uv_sphere(s), image=gris,
               materiau=mat)
    sortie = tmp_path / "o.glb"
    r = (style_geometrique.en_blocs(src, sortie, cellules=12) if construction == "blocs"
         else style_geometrique.facetter(src, sortie, RAPIDE))
    assert r["ecrit"], r.get("motif")
    lineaire = ((128 / 255.0 + 0.055) / 1.055) ** 2.4
    attendu = facteur * lineaire * sommet
    gltf, _ = glb_lecture.lire(sortie)
    base = np.array(gltf["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][:3])
    _, _, col, _ = _sortie(sortie)
    assert _tous_les_elements_ont(col * base, attendu, 0.01), (col[:2], base, attendu)


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_texture_et_couleurs_de_sommets_donnent_la_meme_sortie_pour_la_meme_couleur(tmp_path, construction):
    """Même couleur écrite en texture (deux bandes) ou en couleurs de sommets : mêmes moyennes de sortie."""
    s, f = _sphere(30, 60)
    haut, bas = (200, 40, 30), (30, 60, 190)
    lin = lambda c: np.where(np.asarray(c) / 255.0 <= 0.04045, np.asarray(c) / 255.0 / 12.92,   # noqa: E731
                             ((np.asarray(c) / 255.0 + 0.055) / 1.055) ** 2.4)
    couleurs = np.where((s[:, 1] > 0)[:, None], lin(haut), lin(bas))
    texture = _glb(tmp_path / "t.glb", s, f, image=_image(), uv=_uv_sphere(s), materiau=MAT)
    sommets = _glb(tmp_path / "v.glb", s, f, couleurs=couleurs)
    moyennes = []
    for nom, src in (("t", texture), ("v", sommets)):
        sortie = tmp_path / (nom + "_o.glb")
        r = (style_geometrique.en_blocs(src, sortie, cellules=14) if construction == "blocs"
             else style_geometrique.facetter(src, sortie, RAPIDE))
        assert r["ecrit"], (nom, r.get("motif"))
        _, _, col, _ = _sortie(sortie)
        moyennes.append(col.mean(axis=0))
    assert np.abs(moyennes[0] - moyennes[1]).max() < 0.05, moyennes


# --------------------------------------------------------------------------------------------- orientation


@pytest.mark.parametrize("construction", ["facettes", "blocs"])
@pytest.mark.parametrize("inverse", [False, True])
def test_orientation_vers_l_exterieur_quel_que_soit_l_enroulement_d_entree(tmp_path, construction, inverse):
    """Une entrée dont les faces sont à l'envers (dedans-dehors) donne la même sortie tournée vers l'extérieur :
    chaque normale de face d'une boule centrée pointe loin du centre, et NORMAL s'accorde avec l'enroulement."""
    s, f = _sphere(24, 48)
    src = _glb(tmp_path / "s.glb", s, f[:, ::-1] if inverse else f)
    sortie = tmp_path / "o.glb"
    r = (style_geometrique.en_blocs(src, sortie, cellules=12) if construction == "blocs"
         else style_geometrique.facetter(src, sortie, RAPIDE))
    assert r["ecrit"], r.get("motif")
    pos, nor, _, idx = _sortie(sortie)
    t = pos[idx]
    croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    dehors = (croix * t.mean(axis=1)).sum(axis=1)
    assert (dehors > 0).all(), "%d faces tournées vers le centre" % int((dehors <= 0).sum())
    assert (np.einsum("ij,ij->i", nor[idx[:, 0]], t.mean(axis=1)) > 0).all()


# --------------------------------------------------------------------------------------------- contacts critiques


def _configurations_critiques(plein):
    """Nombre de configurations critiques restantes (arêtes diagonales et coins opposés, pour le plein et le vide)."""
    n = 0
    for a in range(3):
        b, c = [k for k in range(3) if k != a]

        def carre(x, y):
            coupe = [slice(None)] * 3
            coupe[b] = slice(x, plein.shape[b] - 1 + x)
            coupe[c] = slice(y, plein.shape[c] - 1 + y)
            return plein[tuple(coupe)]

        v00, v11, v10, v01 = carre(0, 0), carre(1, 1), carre(1, 0), carre(0, 1)
        n += int((v00 & v11 & ~v10 & ~v01).sum())
        n += int((v10 & v01 & ~v00 & ~v11).sum())
    X, Y, Z = plein.shape
    blocs = {o: plein[o[0]:X - 1 + o[0], o[1]:Y - 1 + o[1], o[2]:Z - 1 + o[2]] for o in np.ndindex(2, 2, 2)}
    for o in blocs:
        oppose = tuple(1 - k for k in o)
        if o > oppose:
            continue
        for etat in (True, False):
            ok = (blocs[o] == etat) & (blocs[oppose] == etat)
            for p in blocs:
                if p not in (o, oppose):
                    ok &= blocs[p] != etat
            n += int(ok.sum())
    return n


@pytest.mark.parametrize("graine", range(6))
def test_sans_contact_critique_rend_une_variete_et_ne_retire_rien(graine):
    rng = np.random.default_rng(graine)
    plein = rng.random((9, 9, 9)) < 0.5
    avant = plein.copy()
    priorite = rng.random(plein.shape)
    assert _configurations_critiques(avant) > 0          # le contrôle a de quoi trouver quelque chose
    style_geometrique._sans_contact_critique(plein, priorite)
    assert _configurations_critiques(plein) == 0
    assert (plein | ~avant).all(), "un cube plein a été retiré"
    deuxieme = plein.copy()
    assert style_geometrique._sans_contact_critique(deuxieme, priorite) == 0 and (deuxieme == plein).all()


def test_detecteur_de_configurations_critiques_voit_les_cas_d_ecole():
    """Le contrôle lui-même : deux cubes diagonaux, deux cubes en coins opposés."""
    arete = np.zeros((2, 2, 2), bool)
    arete[0, 0, 0] = arete[0, 1, 1] = True
    coin = np.zeros((2, 2, 2), bool)
    coin[0, 0, 0] = coin[1, 1, 1] = True
    assert _configurations_critiques(arete) >= 1 and _configurations_critiques(coin) >= 1
    assert _configurations_critiques(np.ones((3, 3, 3), bool)) == 0 and _configurations_critiques(np.zeros((3, 3, 3), bool)) == 0


# --------------------------------------------------------------------------------------------- coût


def _lancer_borne(code, cpu_s, memoire_mo, delai_s):
    """Lance `code` dans un processus séparé borné en temps de calcul et en mémoire : un dépassement est un rapport
    de test, pas une machine figée. Rend (processus, dernière ligne JSON de la sortie, ou None)."""
    import subprocess

    # La borne mémoire qui fait de ce test une mesure sûre passe par setrlimit : Windows n'a pas de module
    # `resource`, et macOS refuse de plafonner l'espace d'adressage (« current limit exceeds maximum limit »).
    if sys.platform == "darwin":
        pytest.skip("macOS n'applique pas RLIMIT_AS : borne mémoire impossible à poser")
    pytest.importorskip("resource", reason="pas de setrlimit sur ce système : borne mémoire impossible à poser")

    prologue = ("import resource,sys,json\n"
                "resource.setrlimit(resource.RLIMIT_CPU,(%d,%d))\n"
                "resource.setrlimit(resource.RLIMIT_AS,(%d,%d))\n" % (cpu_s, cpu_s + 5, memoire_mo << 20, memoire_mo << 20))
    env = dict(__import__("os").environ, PYTHONPATH=":".join(sys.path), OMP_NUM_THREADS="4")
    try:
        p = subprocess.run([sys.executable, "-c", prologue + code], capture_output=True, text=True, env=env,
                           timeout=delai_s)
    except subprocess.TimeoutExpired:
        return None, None
    lignes = [x for x in p.stdout.splitlines() if x.startswith("{")]
    return p, (json.loads(lignes[-1]) if lignes else None)


def test_grande_valeur_de_cellules_est_refusee_ou_bornee_en_temps_et_en_memoire(tmp_path):
    """Aucun plafond sur `cellules` : 260 cellules = 18 millions de cubes. Le rapport doit refuser, ou finir dans un
    temps et une mémoire bornés. Constat du 28/11/2026 : l'ancienne version de ce test ne se terminait pas (77 min
    à 211 % de processeur, arrêtée à la main ; pile : `_colorer`, requête du plus proche voisin pour chaque cube
    intérieur sans point de surface). Ici : 120 s de processeur et 6 Gio de mémoire virtuelle au plus, dans un
    processus séparé ; un dépassement ÉCHOUE le test en 2 minutes au plus."""
    s, f = _sphere(20, 40)
    src = _glb(tmp_path / "s.glb", s, f)
    code = ("import time,json,resource,style_geometrique as G\n"
            "t=time.process_time()\n"
            "r=G.en_blocs(%r,%r,cellules=260)\n"
            "print(json.dumps({'ecrit':r['ecrit'],'motif':r.get('motif'),'cpu_s':time.process_time()-t,"
            # VmHWM : pic de CE processus. ru_maxrss garde, sous Linux, le pic du processus qui l'a lancé (6,8 Go
            # relevés en CI le 06/12/2026 sous un ouvrier pytest chargé, au-dessus même du plafond de 6 Gio).
            "'pic_mo':[int(l.split()[1])/1024.0 for l in open('/proc/self/status') if l.startswith('VmHWM')][0]}))\n"
            % (str(src), str(tmp_path / "o.glb")))
    p, rapport = _lancer_borne(code, cpu_s=120, memoire_mo=6144, delai_s=280)
    assert p is not None, "temps non borné : plus de 280 s de délai à 260 cellules"
    cause = {-24: "temps de calcul au-delà de 120 s de processeur (SIGXCPU)", -9: "tué (mémoire ?)",
             -11: "plantage mémoire"}.get(p.returncode, "code %s" % p.returncode)
    assert rapport is not None, "aucun rapport rendu : %s ; %s" % (cause, p.stderr[-300:])
    assert rapport["ecrit"] is False or rapport["pic_mo"] < 4000, rapport


# --------------------------------------------------------------------------------------------- vérification du 28/11/2026
# Ajoutés par la VÉRIFICATION de la réparation (preuves : application/output/3d/juge/style_geometrique_reparation/
# 20261128/verification/). Un oracle refait SANS le code du module, des entrées déjà facettées, et une entrée ouverte
# dont deux nappes pendantes font lire un volume là où l'original n'a aucune surface.


def _points_de_la_sphere_exacte(n):
    """Points quasi uniformes d'une sphère de rayon 1 (spirale de Fibonacci), indépendants du maillage testé."""
    k = np.arange(n) + 0.5
    y = 1.0 - 2.0 * k / n
    phi = np.pi * (1.0 + 5 ** 0.5) * k
    r = np.sqrt(1.0 - y * y)
    return np.column_stack([r * np.cos(phi), y, r * np.sin(phi)])


def _semis_de_triangles(t, espacement, graine=0):
    """Points tirés dans les triangles `t` (n, 3, 3), un par `espacement`² d'aire, et la facette de chacun."""
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    rng = np.random.default_rng(graine)
    m = int(aire.sum() / espacement ** 2)
    face = rng.choice(len(t), m, p=aire / aire.sum())
    a, b = rng.random((2, m))
    retourne = a + b > 1.0
    a[retourne], b[retourne] = 1.0 - a[retourne], 1.0 - b[retourne]
    return t[face, 0] + a[:, None] * (t[face, 1] - t[face, 0]) + b[:, None] * (t[face, 2] - t[face, 0]), face


def _lineaire_srgb(c):
    c = np.asarray(c, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def test_facettes_d_une_sphere_texturee_contre_un_oracle_independant(tmp_path):
    """Sphère de rayon 1 (diagonale = diamètre 2), moitiés de texture connues. Tout est refait ici, sans le code du
    module : (1) l'écart p99 de la sphère EXACTE aux facettes, qui doit être celui que le module annonce ; (2) la
    borne basse du nombre de faces d'un polyèdre qui tient cet écart — une facette de cercle circonscrit r s'écarte
    d'une boule de rayon R d'au moins r²/(4R) (approximation de Tchebychev du paraboloïde par un plan, extrêmale
    pour le triangle équilatéral, d'aire (3√3/4)r²), d'où N ≥ 4πR/(3√3·ε) — et une borne haute à deux fois cette
    borne (mesuré le 28/11/2026 : 226 faces pour ε = 0,0166, plancher 146, rapport 1,55 ; les 580 faces d'avant la
    réparation du 28/11 font 4) ; (3) la couleur de CHAQUE facette, y compris celles à cheval sur la limite des
    deux moitiés, égale à la moyenne linéaire des points de la sphère dont elle est la facette la plus proche ;
    (4) l'enroulement de chaque facette vers l'extérieur."""
    from scipy.spatial import cKDTree

    s, f = _sphere(48, 96)
    src = _glb(tmp_path / "s.glb", s, f, normales=s, image=_image(), uv=_uv_sphere(s), materiau=MAT)
    r = style_geometrique.facetter(src, tmp_path / "o.glb")
    assert r["ecrit"], r.get("motif")
    pos, nor, col, idx = _sortie(tmp_path / "o.glb")
    t = pos[idx]
    n = len(idx)
    points = _points_de_la_sphere_exacte(300_000)
    semis, face_du_semis = _semis_de_triangles(t, 2e-3)
    d, j = cKDTree(semis).query(points)
    eps99 = float(np.quantile(d, 0.99))
    assert eps99 == pytest.approx(2.0 * r["critere"]["ecart_des_facettes"], rel=0.10), \
        "l'écart annoncé n'est pas celui de la sphère exacte"
    assert eps99 <= 2.0 * r["verification"]["ecart_de_forme"]["borne_p99"]
    plancher = 4 * np.pi / (3 * np.sqrt(3) * eps99)
    assert 0.95 * plancher <= n <= 2.0 * plancher, (n, plancher)
    haut, bas = _lineaire_srgb(_image()[0, 0]), _lineaire_srgb(_image()[-1, 0])
    couleur_du_point = np.where((points[:, 1] > 0)[:, None], haut, bas)
    facette_du_point = face_du_semis[j]
    somme = np.zeros((n, 3))
    np.add.at(somme, facette_du_point, couleur_du_point)
    nombre = np.bincount(facette_du_point, minlength=n)
    vue = nombre > 0
    assert vue.mean() > 0.99
    attendu = somme[vue] / nombre[vue][:, None]
    ecart = np.abs(col[idx[:, 0]][vue] - attendu).max(axis=1)
    assert ecart.max() < 0.02, ("couleur de facette hors de la moyenne des points qui la reçoivent", float(ecart.max()))
    assert (np.einsum("ij,ij->i", np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), t.mean(axis=1)) > 0).all()


def _caillou(n, graine):
    """Enveloppe convexe de n points quasi sphériques : un polyèdre déjà facetté, aux faces orientées vers l'extérieur."""
    from scipy.spatial import ConvexHull

    rng = np.random.default_rng(graine)
    v = rng.normal(size=(n, 3))
    v = v / np.linalg.norm(v, axis=1)[:, None] * rng.uniform(0.7, 1.0, (n, 1))
    f = ConvexHull(v).simplices.copy()
    for i, tri in enumerate(f):
        if np.cross(v[tri[1]] - v[tri[0]], v[tri[2]] - v[tri[0]]) @ (v[tri].mean(axis=0) - v.mean(axis=0)) < 0:
            f[i] = tri[::-1]
    return v, f


def _volume_signe(s, f):
    t = s[f]
    return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0)


@pytest.mark.parametrize("graine", [5, 2])
def test_une_entree_deja_facettee_est_rendue_sans_degat_et_se_refacette_a_l_identique(tmp_path, graine):
    """Un polyèdre convexe de peu de faces (déjà facetté) ressort avec à peu près autant de faces, le même volume
    (à la coque de lecture près) et sous la borne d'écart ; le refacetter ne change plus son nombre de faces
    (idempotence des faces ; le volume grossit de la coque de lecture à chaque passe)."""
    s, f = _caillou(30 if graine == 5 else 12, graine)
    r = style_geometrique.facetter(_glb(tmp_path / "s.glb", s, f), tmp_path / "o.glb", 0.01)
    assert r["ecrit"], r.get("motif")
    pos, _, _, idx = _sortie(tmp_path / "o.glb")
    assert r["faces_apres"] <= 1.2 * len(f) + 2, (len(f), r["faces_apres"])
    volume = _volume_signe(pos, idx)
    assert 0.95 < volume / _volume_signe(s, f) < 1.05
    ecart = r["verification"]["ecart_de_forme"]
    assert ecart["origine_vers_nouvelle"]["p99"] <= ecart["borne_p99"]
    r2 = style_geometrique.facetter(tmp_path / "o.glb", tmp_path / "o2.glb", 0.01)
    assert r2["ecrit"], r2.get("motif")
    pos2, _, _, idx2 = _sortie(tmp_path / "o2.glb")
    assert r2["faces_apres"] <= r["faces_apres"] + 2
    # Le volume lu est l'union du solide et d'une coque de 0,6 pas : chaque passe grossit la forme de moins d'un pas
    # (mesuré le 28/11/2026 à l'erreur 0,01 : +4,0 % et +3,1 % ; à 0,005 : +1,2 % et +0,7 %), sous la borne d'écart.
    assert 0.97 < _volume_signe(pos2, idx2) / volume < 1.08


def _carre_plan(axe, position, a0, a1, b0, b1):
    """Carré plan (deux triangles) perpendiculaire à `axe`, à `position`, de [a0, a1] × [b0, b1] sur les deux autres axes."""
    b, c = (axe + 1) % 3, (axe + 2) % 3
    s = np.zeros((4, 3))
    s[:, axe] = position
    s[:, b] = [a0, a1, a1, a0]
    s[:, c] = [b0, b0, b1, b1]
    return s, np.array([(0, 1, 2), (0, 2, 3)])


@pytest.mark.xfail(strict=True, reason="défaut prouvé le 28/11/2026 et pas encore réparé : au croisement des ombres de "
                                       "deux nappes ouvertes, le vote de parité invente un volume ; les deux "
                                       "constructions refusent alors le fichier (refus nommé, rien de silencieux)")
@pytest.mark.parametrize("construction", ["facettes", "blocs"])
def test_des_nappes_pendantes_ne_font_pas_lire_un_volume_sans_surface_d_origine(tmp_path, construction):
    """Un cube fermé, huit petits cubes fermés aux coins de la boîte, et DEUX nappes ouvertes qui n'enferment rien :
    l'une (plan z = 1, x dans [1, 2,5]) donne à tout nœud au-dessus d'elle une parité impaire sur l'axe z, l'autre
    (plan x = 0,2, z dans [2,5, 2,8]) sur l'axe x. Là où les deux « ombres de rayons » se croisent (x dans [1, 2,5],
    z dans [2,5, 2,8]), deux axes sur trois votent « intérieur » alors que l'original n'a AUCUNE surface à moins de
    quatre pas : le vote de parité y invente un volume. Loi : une construction ne garde jamais une composante qui ne
    porte aucune surface d'origine ; une nappe qui n'enferme aucun volume ne donne rien et ne gêne pas le reste.
    Constat du 28/11/2026 (vérification) : les deux constructions REFUSENT le fichier (« 11 fragments flottants »,
    l'entrée en a 10), alors que le cube et les coins sont sains ; sur la livraison réelle du banc de nuit (une
    lanterne de 560 280 triangles aux nappes doublées), les blocs à 160 cellules et les facettes à une erreur de
    0,0025 sont refusés pour la même raison, et les blocs à 96 cellules portent une vingtaine de cubes isolés sans
    surface d'origine à moins d'un pas (fragments_blocs_96.json). Le refus est franc (rien de silencieux) mais la
    construction par défaut d'une entrée aussi courante doit aboutir."""
    from scipy.spatial import cKDTree

    coins = [_decale(_pave(0.05, 0.05, 0.05), (sx * 3, sy * 3, sz * 3)) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    s, f = _fusionner(_pave(), *coins, _carre_plan(2, 1.0, 1.0, 2.5, -0.5, 0.5), _carre_plan(0, 0.2, -0.5, 0.5, 2.5, 2.8))
    src = _glb(tmp_path / "s.glb", s, f)
    sortie = tmp_path / "o.glb"
    if construction == "blocs":
        r = style_geometrique.en_blocs(src, sortie, cellules=24)
    else:
        r = style_geometrique.facetter(src, sortie, 0.02)
    assert r["ecrit"], ("refusée : " + str(r.get("motif")), "les nappes pendantes ne doivent pas empêcher la construction")
    origine = lecture.souder(lecture.lire(src))
    face, bary = style.tirer(lecture.aires(origine), 400_000)
    arbre = cKDTree(np.einsum("nk,nkd->nd", bary, origine.triangles[face]))
    m = lecture.souder(lecture.lire(sortie))
    composante = style_geometrique._composantes(m.faces, len(m.sommets))
    diagonale = float(np.linalg.norm(origine.sommets.max(axis=0) - origine.sommets.min(axis=0)))
    pas = r["critere"]["pas"] if construction == "blocs" else r["critere"]["pas_du_volume_sur_diagonale"] * diagonale
    for k in range(int(composante.max()) + 1):
        sommets = m.sommets[np.unique(m.faces[composante == k])]
        d, _ = arbre.query(sommets)
        assert d.min() < 1.5 * pas, ("composante sans surface d'origine à moins de 1,5 pas", sommets.mean(axis=0).round(2),
                                     float(d.min() / pas))
