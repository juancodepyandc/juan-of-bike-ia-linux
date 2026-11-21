"""Une primitive et un matériau par zone de matière — sur une sphère dont la réponse est connue.

La sphère est construite ici (grille UV à couture dédoublée, pôles dédoublés par colonne), texturée, et les
masques de zone sont peints dans l'espace de sa texture : un hémisphère, un secteur d'un tiers (les secteurs en
longitude d'une sphère ont des aires exactes), un triangle isolé. Aucune forme ne représente un sujet, aucun nom
de zone n'est lu par le code testé. Les GLB sont écrits octet par octet (JSON + tampon), sans moteur.
"""
from __future__ import annotations

import copy
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import glb_material_writer as gmw  # noqa: E402
import material_manifest  # noqa: E402
import pygltflib  # noqa: E402
import zones_en_primitives as zep  # noqa: E402
from juge_3d import rig, texture  # noqa: E402

LAT, LON = 24, 48           # 48 colonnes : un hémisphère = 24 colonnes, un tiers = 16 colonnes
COTE_MASQUE = 960           # multiple de 48 : les frontières de colonnes tombent entre deux pixels


# --------------------------------------------------------------------------- sphère et GLB

def _sphere():
    """Sphère UV : sommets (LAT+1) × (LON+1), couture u=0/u=1 et pôles dédoublés. v = 0 en haut (glTF)."""
    i, j = np.meshgrid(np.arange(LAT + 1), np.arange(LON + 1), indexing="ij")
    u, v = j / LON, i / LAT
    theta, phi = np.pi * v, 2 * np.pi * u
    pos = np.stack([np.sin(theta) * np.cos(phi), np.cos(theta), np.sin(theta) * np.sin(phi)], -1).reshape(-1, 3)
    uv = np.stack([u, v], -1).reshape(-1, 2)
    idx = lambda a, b: a * (LON + 1) + b  # noqa: E731
    faces, cellule = [], []
    for a in range(LAT):
        for b in range(LON):
            p, q, r, s = idx(a, b), idx(a, b + 1), idx(a + 1, b), idx(a + 1, b + 1)
            if a != 0:
                faces.append((p, q, r)); cellule.append((a, b, "haut"))
            if a != LAT - 1:
                faces.append((q, s, r)); cellule.append((a, b, "bas"))
    return pos.astype(np.float32), pos.astype(np.float32), uv.astype(np.float32), np.asarray(faces, np.uint32), cellule


def _png_texture():
    rng = np.random.default_rng(3)
    img = Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8))
    tampon = io.BytesIO()
    img.save(tampon, format="PNG")
    return tampon.getvalue()


def _ecrire_glb(chemin, *, materiau=None, peau=False):
    pos, nrm, uv, faces, _ = _sphere()
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(octets, **acc):
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)})
        binaire.extend(octets)
        if acc:
            accesseurs.append({"bufferView": len(vues) - 1, **acc})
            return len(accesseurs) - 1
        return len(vues) - 1

    attributs = {
        "POSITION": ajouter(pos.tobytes(), componentType=5126, count=len(pos), type="VEC3",
                            min=pos.min(0).tolist(), max=pos.max(0).tolist()),
        "NORMAL": ajouter(nrm.tobytes(), componentType=5126, count=len(nrm), type="VEC3"),
        "TEXCOORD_0": ajouter(uv.tobytes(), componentType=5126, count=len(uv), type="VEC2"),
    }
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
            "nodes": [{"name": "sphere", "mesh": 0}], "samplers": [{}],
            "images": [{"bufferView": ajouter(_png_texture()), "mimeType": "image/png"}],
            "textures": [{"source": 0, "sampler": 0}],
            "materials": [materiau or {"name": "surface",
                                       "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                                "metallicFactor": 0.0, "roughnessFactor": 0.6}}]}
    if peau:
        # Deux os le long de y : le haut suit l'os 1, transition lisse sur l'équateur ; une piste anime l'os 1.
        w1 = np.clip((pos[:, 1] + 0.5), 0.0, 1.0)
        joints = np.tile(np.array([0, 1, 0, 0], np.uint16), (len(pos), 1))
        poids = np.column_stack([1 - w1, w1, np.zeros(len(pos)), np.zeros(len(pos))]).astype(np.float32)
        attributs["JOINTS_0"] = ajouter(joints.tobytes(), componentType=5123, count=len(pos), type="VEC4")
        attributs["WEIGHTS_0"] = ajouter(poids.tobytes(), componentType=5126, count=len(pos), type="VEC4")
        ibm = np.stack([np.eye(4), np.eye(4)]).astype(np.float32)
        ibm[1][3, 1] = -0.5                                   # colonne-major : translation de -0,5 en y
        acc_ibm = ajouter(ibm.tobytes(), componentType=5126, count=2, type="MAT4")
        temps = np.array([0.0, 1.0], np.float32)
        rot = np.array([[0, 0, 0, 1], [0, 0, np.sin(0.3), np.cos(0.3)]], np.float32)
        acc_t = ajouter(temps.tobytes(), componentType=5126, count=2, type="SCALAR", min=[0.0], max=[1.0])
        acc_r = ajouter(rot.tobytes(), componentType=5126, count=2, type="VEC4")
        gltf["nodes"] = [{"name": "racine", "children": [1, 2]}, {"name": "sphere", "mesh": 0, "skin": 0},
                         {"name": "bas", "children": [3]}, {"name": "haut", "translation": [0.0, 0.5, 0.0]}]
        gltf["skins"] = [{"joints": [2, 3], "inverseBindMatrices": acc_ibm}]
        gltf["animations"] = [{"samplers": [{"input": acc_t, "output": acc_r}],
                               "channels": [{"sampler": 0, "target": {"node": 3, "path": "rotation"}}]}]
    indices = ajouter(faces.reshape(-1).tobytes(), componentType=5125, count=faces.size, type="SCALAR")
    gltf["meshes"] = [{"primitives": [{"attributes": attributs, "indices": indices, "material": 0}]}]
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"] = [{"byteLength": len(binaire)}]
    gltf["bufferViews"], gltf["accessors"] = vues, accesseurs
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte + struct.pack("<II", len(binaire), 0x004E4942) + binaire
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    return chemin


# --------------------------------------------------------------------------- masques et manifestes

def _masque(chemin, u_min, u_max, *, ajouter=(), retirer=()):
    """Masque des colonnes u ∈ [u_min, u_max[ ; `ajouter`/`retirer` : polygones UV peints en plus ou en moins."""
    x = (np.arange(COTE_MASQUE) + 0.5) / COTE_MASQUE
    ligne = ((x >= u_min) & (x < u_max)).astype(np.uint8) * 255
    img = Image.fromarray(np.tile(ligne, (COTE_MASQUE, 1)))
    dessin = ImageDraw.Draw(img)
    for poly in retirer:
        dessin.polygon([(float(a) * COTE_MASQUE, float(b) * COTE_MASQUE) for a, b in poly], fill=0)
    for poly in ajouter:
        dessin.polygon([(float(a) * COTE_MASQUE, float(b) * COTE_MASQUE) for a, b in poly], fill=255)
    img.save(chemin)
    return str(chemin)


def _zone(zone_id, label, channels, masque=None, materiau=0):
    cible = {"material_index": materiau}
    if masque:
        cible["mask_png"] = masque
    return {"zone_id": zone_id, "label": label, "target": cible, "channels": channels,
            "confidence": 0.9, "source": "test"}


def _manifeste(*zones):
    return {"schema": material_manifest.SCHEMA_ID, "zones": list(zones)}


VERRE = {"transmission": 1.0, "ior": 1.5, "thickness": 0.2, "attenuationColor": "#e0f0ff"}
METAL = {"metallic": 1.0, "roughness": 0.2}


def _faces_par_materiau(g):
    """{indice de matériau: triangles (triés par ligne)} lus dans le fichier écrit."""
    sortie = {}
    for prim in g.meshes[0].primitives:
        f = zep.lire_accesseur(g, prim.indices).astype(np.int64).reshape(-1, 3)
        sortie.setdefault(prim.material, []).append(f)
    return {m: np.concatenate(v) for m, v in sortie.items()}


def _materiau_du_triangle(g, triangle):
    for m, f in _faces_par_materiau(g).items():
        if (f == np.asarray(triangle)).all(1).any():
            return m
    return None


def _ext(mat):
    return mat.extensions or {}


# --------------------------------------------------------------------------- cas connus

def test_deux_hemispheres_deux_primitives_deux_materiaux_chacun_ses_canaux(tmp_path):
    glb = _ecrire_glb(tmp_path / "sphere.glb")
    m = _manifeste(_zone("a", "glass", VERRE, _masque(tmp_path / "a.png", 0.0, 0.5)),
                   _zone("b", "metal", METAL, _masque(tmp_path / "b.png", 0.5, 1.0)))
    sortie = tmp_path / "decoupe.glb"
    r = gmw.apply_manifest(glb, m, sortie)
    assert r["ok"], r
    g = pygltflib.GLTF2().load(str(sortie))
    assert len(g.meshes[0].primitives) == 2
    za, zb = r["zones"]
    assert za["decoupee"] and zb["decoupee"]
    assert za["materiau_cree"] is not None and zb["materiau_cree"] is not None
    assert za["materiau_cree"] != zb["materiau_cree"]
    assert za["part_surface"] == pytest.approx(0.5, abs=1e-6) and zb["part_surface"] == pytest.approx(0.5, abs=1e-6)
    assert za["triangles"] == zb["triangles"]
    d = r["decoupes"][0]
    assert d["decoupe"] and d["residuel"]["triangles"] == 0 and d["residuel"]["materiau"] is None
    assert sorted(r["materials_touched"]) == sorted([za["materiau_cree"], zb["materiau_cree"]])

    verre, metal = g.materials[za["materiau_cree"]], g.materials[zb["materiau_cree"]]
    ev, em = _ext(verre), _ext(metal)
    assert ev["KHR_materials_transmission"] == {"transmissionFactor": 1.0}          # pas de texture : la primitive est le masque
    assert ev["KHR_materials_ior"]["ior"] == 1.5
    assert ev["KHR_materials_volume"]["thicknessFactor"] == pytest.approx(0.2)
    assert "KHR_materials_transmission" not in em and "KHR_materials_ior" not in em
    assert metal.pbrMetallicRoughness.metallicFactor == 1.0
    assert metal.pbrMetallicRoughness.roughnessFactor == pytest.approx(0.2)
    # Les deux matériaux gardent la texture de couleur de l'origine.
    assert verre.pbrMetallicRoughness.baseColorTexture.index == 0
    assert metal.pbrMetallicRoughness.baseColorTexture.index == 0
    assert verre.extras["aurora_zone"]["zone_id"] == "a"

    mesure = texture.mesurer(sortie, points_de_surface=20000)["materiaux"]
    assert mesure["primitives"] == 2 and mesure["materiaux_utilises"] == 2
    assert mesure["part_aire_transmissive"] == pytest.approx(0.5, abs=0.01)
    assert mesure["part_aire_opaque"] == pytest.approx(0.5, abs=0.01)
    assert mesure["part_aire_transmissive_avec_volume"] == pytest.approx(0.5, abs=0.01)

    # Avant la découpe, la même demande donnait un seul matériau transmissif sur toute la surface.
    unique = gmw.apply_manifest(glb, _manifeste(m["zones"][0]), tmp_path / "unique.glb")
    avant = texture.mesurer(tmp_path / "unique.glb", points_de_surface=20000)["materiaux"]
    assert unique["decoupes"] == [] and avant["part_aire_transmissive"] == pytest.approx(1.0)


def test_un_masque_d_un_tiers_un_tiers_transmissif_le_reste_au_materiau_d_origine_opaque(tmp_path):
    # Matériau d'origine déjà transparent (transmission + repli alpha) : le reste doit redevenir opaque.
    origine = {"name": "surface", "alphaMode": "BLEND",
               "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "baseColorFactor": [1, 1, 1, 0.6],
                                        "metallicFactor": 0.0, "roughnessFactor": 0.5},
               "extensions": {"KHR_materials_transmission": {"transmissionFactor": 0.9},
                              "KHR_materials_clearcoat": {"clearcoatFactor": 0.5}}}
    glb = _ecrire_glb(tmp_path / "sphere.glb", materiau=origine)
    vide = Image.new("L", (64, 64), 0)
    vide.save(tmp_path / "vide.png")
    m = _manifeste(_zone("tiers", "glass", VERRE, _masque(tmp_path / "t.png", 0.0, 1.0 / 3.0)),
                   _zone("absente", "metal", METAL, str(tmp_path / "vide.png")))
    sortie = tmp_path / "tiers.glb"
    r = gmw.apply_manifest(glb, m, sortie)
    assert r["ok"], r
    g = pygltflib.GLTF2().load(str(sortie))
    tiers, absente = r["zones"]
    assert tiers["part_surface"] == pytest.approx(1 / 3, abs=1e-6)
    # Une zone qui ne reçoit aucun triangle : ni primitive, ni matériau, et le rapport le dit.
    assert absente["triangles"] == 0 and absente["materiau_cree"] is None and "aucun triangle" in absente["motif"]
    assert len(g.materials) == 2 and all("absente" not in (mat.name or "") for mat in g.materials)
    assert len(g.meshes[0].primitives) == 2
    d = r["decoupes"][0]
    assert d["residuel"]["materiau"] == 0 and d["residuel"]["part_surface"] == pytest.approx(2 / 3, abs=1e-6)
    assert d["residuel"]["transmission_retiree"] is True
    reste = g.materials[0]
    assert "KHR_materials_transmission" not in _ext(reste) and "KHR_materials_volume" not in _ext(reste)
    assert reste.alphaMode == "OPAQUE" and reste.pbrMetallicRoughness.baseColorFactor[3] == 1.0
    assert _ext(reste)["KHR_materials_clearcoat"]["clearcoatFactor"] == 0.5         # le reste de l'origine demeure
    verre = g.materials[tiers["materiau_cree"]]
    assert _ext(verre)["KHR_materials_transmission"]["transmissionFactor"] == 1.0
    assert _ext(verre)["KHR_materials_clearcoat"]["clearcoatFactor"] == 0.5         # clone de l'origine

    mesure = texture.mesurer(sortie, points_de_surface=20000)["materiaux"]
    assert mesure["part_aire_transmissive"] == pytest.approx(1 / 3, abs=0.01)
    assert mesure["part_aire_opaque"] == pytest.approx(2 / 3, abs=0.01)
    assert "KHR_materials_transmission" in mesure["extensions_du_fichier"]


def test_un_triangle_isole_d_une_zone_au_milieu_de_l_autre_est_rattache_a_son_voisinage(tmp_path):
    pos, _, uv, faces, cellule = _sphere()
    # Un triangle au milieu de l'hémisphère A, hors de l'équateur (v ≈ 0,3) : il distingue aussi v de 1 − v.
    cible = next(k for k, c in enumerate(cellule) if c == (7, 6, "bas"))
    poly = uv[faces[cible]].tolist()
    glb = _ecrire_glb(tmp_path / "sphere.glb")
    ma = _masque(tmp_path / "a.png", 0.0, 0.5, retirer=[poly])
    mb = _masque(tmp_path / "b.png", 0.5, 1.0, ajouter=[poly])

    g = pygltflib.GLTF2().load(str(glb))
    et = zep.etiqueter(g, 0, [zep.lire_masque(ma), zep.lire_masque(mb)])
    assert et["ok"]
    p = et["primitives"][0]
    assert p["initiales"][cible] == 2                 # le masque B le couvre : attribution initiale à B
    assert p["etiquettes"][cible] == 1                # le vote le rend à A, son voisinage
    assert p["vote"]["converge"] and p["vote"]["triangles_rattaches"] >= 1
    # Et le triangle en miroir (v ↔ 1 − v) n'a jamais été attribué à B : la convention glTF est tenue.
    miroir = next(k for k, c in enumerate(cellule) if c == (LAT - 1 - 7, 6, "haut"))
    assert p["initiales"][miroir] == 1
    # Aucun autre triangle ne change de zone : les frontières droites sont des points fixes du vote.
    assert (p["etiquettes"] == np.where(uv[faces].mean(1)[:, 0] < 0.5, 1, 2)).all()

    sortie = tmp_path / "isole.glb"
    r = gmw.apply_manifest(glb, _manifeste(_zone("a", "glass", VERRE, ma), _zone("b", "metal", METAL, mb)), sortie)
    assert r["ok"], r
    assert r["decoupes"][0]["vote"]["triangles_rattaches"] == 1
    assert r["zones"][0]["triangles_avant_vote"] + 1 == r["zones"][0]["triangles"]
    go = pygltflib.GLTF2().load(str(sortie))
    assert _materiau_du_triangle(go, faces[cible]) == r["zones"][0]["materiau_cree"]


def test_sommets_uv_et_image_inchanges_octet_pour_octet_et_triangles_conserves(tmp_path):
    glb = _ecrire_glb(tmp_path / "sphere.glb")
    m = _manifeste(_zone("a", "glass", VERRE, _masque(tmp_path / "a.png", 0.0, 0.4)),
                   _zone("b", "metal", METAL, _masque(tmp_path / "b.png", 0.6, 1.0)))
    sortie = tmp_path / "octets.glb"
    r = gmw.apply_manifest(glb, m, sortie)
    assert r["ok"], r
    g0, g1 = pygltflib.GLTF2().load(str(glb)), pygltflib.GLTF2().load(str(sortie))
    attributs0 = g0.meshes[0].primitives[0].attributes
    prims = g1.meshes[0].primitives
    assert len(prims) == 3                                     # A, B et le reste au matériau d'origine
    for nom in ("POSITION", "NORMAL", "TEXCOORD_0"):
        i0 = getattr(attributs0, nom)
        assert all(getattr(p.attributes, nom) == i0 for p in prims)          # mêmes accesseurs partagés
        assert zep.lire_accesseur(g1, i0).tobytes() == zep.lire_accesseur(g0, i0).tobytes()

    def image(g):
        vue = g.bufferViews[g.images[0].bufferView]
        return g.binary_blob()[vue.byteOffset or 0:(vue.byteOffset or 0) + vue.byteLength]
    assert image(g1) == image(g0)
    f0 = zep.lire_accesseur(g0, g0.meshes[0].primitives[0].indices).astype(np.int64).reshape(-1, 3)
    f1 = np.concatenate(list(_faces_par_materiau(g1).values()))
    assert len(f1) == len(f0) == r["decoupes"][0]["triangles"]
    assert sum(z["triangles"] for z in r["zones"]) + r["decoupes"][0]["residuel"]["triangles"] == len(f0)
    trie = lambda f: f[np.lexsort(f.T[::-1])]  # noqa: E731
    assert (trie(f1) == trie(f0)).all()                        # les mêmes triangles, chacun une seule fois


def test_un_glb_skinne_et_anime_reste_lisible_par_le_juge_du_rig(tmp_path):
    glb = _ecrire_glb(tmp_path / "peau.glb", peau=True)
    m = _manifeste(_zone("a", "glass", VERRE, _masque(tmp_path / "a.png", 0.0, 0.5)),
                   _zone("b", "metal", METAL, _masque(tmp_path / "b.png", 0.5, 1.0)))
    sortie = tmp_path / "peau_decoupee.glb"
    r = gmw.apply_manifest(glb, m, sortie)
    assert r["ok"] and r["decoupes"][0]["decoupe"], r
    g0, g1 = pygltflib.GLTF2().load(str(glb)), pygltflib.GLTF2().load(str(sortie))
    assert len(g1.meshes[0].primitives) == 2
    for p in g1.meshes[0].primitives:
        assert p.attributes.JOINTS_0 == g0.meshes[0].primitives[0].attributes.JOINTS_0
        assert p.attributes.WEIGHTS_0 == g0.meshes[0].primitives[0].attributes.WEIGHTS_0
    assert json.loads(g1.skins[0].to_json()) == json.loads(g0.skins[0].to_json())
    assert json.loads(g1.animations[0].to_json()) == json.loads(g0.animations[0].to_json())
    avant, apres = rig.mesurer(glb), rig.mesurer(sortie)
    assert avant["mesurable"] is True, avant.get("motif")
    assert apres["mesurable"] is True, apres.get("motif")
    assert apres["structure"]["articulations"] == avant["structure"]["articulations"] == 2
    assert apres["structure"]["part_sommets_ponderes"] == avant["structure"]["part_sommets_ponderes"]


def test_une_seule_zone_ou_sans_masque_comportement_d_origine(tmp_path):
    glb = _ecrire_glb(tmp_path / "sphere.glb")
    ma = _masque(tmp_path / "a.png", 0.0, 0.5)
    # Une seule zone masquée : un matériau, une primitive, transmission masquée par la texture du masque.
    r = gmw.apply_manifest(glb, _manifeste(_zone("a", "glass", VERRE, ma)), tmp_path / "une.glb")
    assert r["ok"] and r["decoupes"] == [] and r["materials_touched"] == [0] and r["materials_created"] == []
    g = pygltflib.GLTF2().load(str(tmp_path / "une.glb"))
    assert len(g.meshes[0].primitives) == 1 and len(g.materials) == 1
    t = _ext(g.materials[0])["KHR_materials_transmission"]
    assert t["transmissionFactor"] == 1.0 and "transmissionTexture" in t
    assert r["zones"][0]["decoupee"] is False and "seule zone masquee" in r["zones"][0]["motif"]
    assert r["zones"][0]["triangles"] == len(_sphere()[3])
    # Deux zones sans masque : aucune découpe, les canaux de surface sont réservés aux zones masquées.
    r2 = gmw.apply_manifest(glb, _manifeste(_zone("a", "glass", VERRE), _zone("b", "led", {"emissiveFactor": "#ff2000",
                                                                                         "emissiveStrength": 3.0})),
                            tmp_path / "sans.glb")
    g2 = pygltflib.GLTF2().load(str(tmp_path / "sans.glb"))
    assert r2["ok"] and r2["decoupes"] == [] and len(g2.meshes[0].primitives) == 1 and len(g2.materials) == 1
    assert "KHR_materials_transmission" not in _ext(g2.materials[0])
    assert _ext(g2.materials[0])["KHR_materials_emissive_strength"]["emissiveStrength"] == 3.0
    assert r2["zones"][0]["appliquee"] is False
    # Deux zones sur le même matériau dont une seule a un masque : comportement d'origine.
    r3 = gmw.apply_manifest(glb, _manifeste(_zone("a", "glass", VERRE, ma), _zone("b", "led", {"emissiveStrength": 2.0})),
                            tmp_path / "mixte.glb")
    g3 = pygltflib.GLTF2().load(str(tmp_path / "mixte.glb"))
    assert r3["ok"] and r3["decoupes"] == [] and len(g3.meshes[0].primitives) == 1
    # Les clés d'aujourd'hui restent toutes là.
    for cle in ("ok", "output", "zones_applied", "materials_touched", "extensions_used", "images_added",
                "ao_packed_in_mr", "size_bytes"):
        assert cle in r and cle in r2 and cle in r3


def test_des_masques_qui_se_chevauchent_la_zone_la_plus_specifique_l_emporte(tmp_path):
    # Le contenant couvre tout l'objet, le contenu une partie : à couverture égale, le plus petit masque gagne,
    # quel que soit l'ordre du manifeste.
    glb = _ecrire_glb(tmp_path / "sphere.glb")
    tout = _masque(tmp_path / "tout.png", 0.0, 1.0)
    part = _masque(tmp_path / "part.png", 0.25, 0.75)
    for ordre in ((0, 1), (1, 0)):
        zones = [_zone("contenant", "glass", VERRE, tout), _zone("contenu", "metal", METAL, part)]
        zones = [zones[i] for i in ordre]
        r = gmw.apply_manifest(glb, _manifeste(*zones), tmp_path / ("chevauche_%d.glb" % ordre[0]))
        par_id = {z["zone_id"]: z for z in r["zones"]}
        assert par_id["contenu"]["part_surface"] == pytest.approx(0.5, abs=1e-6)
        assert par_id["contenant"]["part_surface"] == pytest.approx(0.5, abs=1e-6)


def test_un_maillage_en_soupe_se_soude_avant_le_vote(tmp_path):
    # Chaque triangle a ses propres sommets (couture partout) : sans soudure, aucun voisin, aucun vote.
    pos, _, uv, faces, cellule = _sphere()
    soupe_p, soupe_uv = pos[faces].reshape(-1, 3), uv[faces].reshape(-1, 2)
    soupe_f = np.arange(len(soupe_p)).reshape(-1, 3)
    adj = zep.adjacence_soudee(soupe_p, soupe_f)
    assert adj.nnz > 0 and adj.sum(1).max() == 3
    cible = next(k for k, c in enumerate(cellule) if c == (10, 30, "haut"))
    init = np.where(soupe_uv.reshape(-1, 3, 2).mean(1)[:, 0] < 0.5, 1, 2)
    init[cible] = 1
    lab, vote = zep.voter(init, adj, 3)
    assert lab[cible] == 2 and vote["converge"]


def test_le_vote_atteint_son_point_fixe_sur_un_bruit_fort_et_ne_fait_que_reduire_les_frontieres():
    # Un vote synchrone oscille sur un tel bruit ; le vote par ensembles indépendants converge, et chaque
    # bascule réduit le nombre d'arêtes entre étiquettes différentes.
    pos, _, uv, faces, _ = _sphere()
    adj = zep.adjacence_soudee(pos, faces)
    rng = np.random.default_rng(11)
    init = rng.integers(0, 3, len(faces))
    lab, vote = zep.voter(init, adj, 3)
    assert vote["converge"] and vote["tours"] < 1000
    a, b = sp_triu(adj)
    assert int((lab[a] != lab[b]).sum()) < int((init[a] != init[b]).sum())
    # Point fixe : un second vote ne change plus rien.
    lab2, vote2 = zep.voter(lab, adj, 3)
    assert (lab2 == lab).all() and vote2["bascules"] == 0


def sp_triu(adj):
    import scipy.sparse as sp
    t = sp.triu(adj, k=1).tocoo()
    return t.row, t.col


def test_avec_une_carte_orm_le_metal_declare_par_la_zone_est_tenu(tmp_path):
    # Carte métal-rugosité présente : la zone dielectrique garde un facteur de métal nul, la zone métallique 1.
    materiau = {"name": "surface",
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicRoughnessTexture": {"index": 0},
                                         "metallicFactor": 0.0, "roughnessFactor": 0.7}}
    glb = _ecrire_glb(tmp_path / "orm.glb", materiau=materiau)
    m = _manifeste(_zone("a", "glass", {**VERRE, "metallic": 0.0}, _masque(tmp_path / "a.png", 0.0, 0.5)),
                   _zone("b", "metal", METAL, _masque(tmp_path / "b.png", 0.5, 1.0)))
    r = gmw.apply_manifest(glb, m, tmp_path / "orm_decoupe.glb")
    g = pygltflib.GLTF2().load(str(tmp_path / "orm_decoupe.glb"))
    verre, metal = (g.materials[z["materiau_cree"]] for z in r["zones"])
    assert verre.pbrMetallicRoughness.metallicFactor == 0.0
    assert metal.pbrMetallicRoughness.metallicFactor == 1.0
    assert verre.pbrMetallicRoughness.roughnessFactor == pytest.approx(0.7)       # dynamique de la carte gardée
    assert verre.pbrMetallicRoughness.metallicRoughnessTexture.index == 0


def test_une_zone_complete_le_volume_herite_de_l_origine_au_lieu_de_le_remplacer(tmp_path):
    # Une couleur d'atténuation sans distance ni épaisseur n'a aucun effet : la zone garde celles de l'origine.
    materiau = {"name": "surface", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "extensions": {"KHR_materials_transmission": {"transmissionFactor": 0.8},
                               "KHR_materials_volume": {"thicknessFactor": 0.3, "attenuationDistance": 0.5}}}
    glb = _ecrire_glb(tmp_path / "vol.glb", materiau=materiau)
    m = _manifeste(_zone("liquide", "water", {"transmission": 1.0, "attenuationColor": "#ffcc00"},
                         _masque(tmp_path / "a.png", 0.0, 0.5)),
                   _zone("autre", "metal", METAL, _masque(tmp_path / "b.png", 0.5, 1.0)))
    r = gmw.apply_manifest(glb, m, tmp_path / "vol_decoupe.glb")
    g = pygltflib.GLTF2().load(str(tmp_path / "vol_decoupe.glb"))
    v = _ext(g.materials[r["zones"][0]["materiau_cree"]])["KHR_materials_volume"]
    assert v["thicknessFactor"] == 0.3 and v["attenuationDistance"] == 0.5
    assert v["attenuationColor"] == pytest.approx([1.0, 0.8, 0.0], abs=1e-3)
    assert "KHR_materials_volume" not in _ext(g.materials[r["zones"][1]["materiau_cree"]])
