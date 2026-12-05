"""Visage articulé : têtes construites à réponse connue (sphère texturée, orbites creusées, fente labiale, nez).

La tête est une sphère de rayon R dont le relief et la peinture sont donnés par des formules : on sait donc où
sont les yeux, la bouche, le nez et l'articulation temporo-mandibulaire attendue (milieu du nez et de l'arrière du
crâne à la hauteur du nez, dans le plan sagittal). Rien n'appelle le réseau ni la carte graphique.
"""
from __future__ import annotations

import io
import json
import struct
from pathlib import Path

import numpy as np
import pytest

import visage_articule as va

R = 0.1                                   # rayon de la tête (m)
CENTRE = np.array([0.0, 1.6, 0.0])
OEIL_EL, OEIL_AZ = 10.0, 17.0             # yeux : élévation, azimut (degrés)
NEZ_EL, BOSSE_NEZ = -5.0, 0.015
BOUCHE_EL, BOUCHE_AZ = -30.0, 14.0
CREUX_ORBITE, CREUX_LEVRES = 0.004, 0.0015
OEIL_DEMI_L, OEIL_DEMI_H, IRIS = 6.0, 3.5, 2.5


def _gauss(x, s):
    return np.exp(-0.5 * (x / s) ** 2)


def _rayon(el, az, visage=True):
    """Rayon de la surface en (élévation, azimut) en degrés ; az = 0 face à +Z."""
    if not visage:
        return np.full(np.shape(el), R)
    r = R + BOSSE_NEZ * _gauss(el - NEZ_EL, 4.0) * _gauss(az, 4.0)
    for signe in (-1, 1):
        r = r - CREUX_ORBITE * _gauss(el - OEIL_EL, 6.0) * _gauss(az - signe * OEIL_AZ, 7.0)
    attenue = np.clip(1.0 - (np.abs(az) / BOUCHE_AZ) ** 4, 0.0, 1.0)
    r = r - CREUX_LEVRES * _gauss(el - BOUCHE_EL, 1.0) * attenue
    return r


def _direction(el, az):
    e, a = np.radians(el), np.radians(az)
    return np.stack([np.cos(e) * np.sin(a), np.sin(e), np.cos(e) * np.cos(a)], axis=-1)


def point(el, az, visage=True):
    return CENTRE + _rayon(np.float64(el), np.float64(az), visage) * _direction(np.float64(el), np.float64(az))


def _texture(visage=True, largeur=1024, hauteur=512):
    """Peinture en coordonnées (u, v) : u = azimut (face au milieu), v = colatitude."""
    v, u = np.mgrid[0:hauteur, 0:largeur]
    az = ((u + 0.5) / largeur) * 360.0 - 180.0
    el = 90.0 - ((v + 0.5) / hauteur) * 180.0
    img = np.zeros((hauteur, largeur, 3))
    img[:] = (0.80, 0.60, 0.50)
    if visage:
        for signe in (-1, 1):
            dx, dy = (az - signe * OEIL_AZ) / OEIL_DEMI_L, (el - OEIL_EL) / OEIL_DEMI_H
            blanc = dx ** 2 + dy ** 2 < 1
            img[blanc] = (0.95, 0.95, 0.93)
            iris = (az - signe * OEIL_AZ) ** 2 + (el - OEIL_EL) ** 2 < IRIS ** 2
            img[iris] = (0.12, 0.25, 0.45)
        dans = np.abs(az) < BOUCHE_AZ
        img[dans & (np.abs(el - BOUCHE_EL) < 3.0)] = (0.75, 0.32, 0.32)
        img[dans & (np.abs(el - BOUCHE_EL) < 0.7)] = (0.25, 0.05, 0.05)
    from PIL import Image
    tampon = io.BytesIO()
    Image.fromarray(np.rint(img * 255).astype(np.uint8), "RGB").save(tampon, "PNG")
    return tampon.getvalue()


def _sphere(paralleles, meridiens, visage):
    th = np.linspace(0, 180, paralleles + 1)[1:-1]                      # colatitude, pôles exclus
    ph = np.linspace(-180, 180, meridiens + 1)                         # couture à l'arrière (colonne dédoublée)
    T, P = np.meshgrid(th, ph, indexing="ij")
    el = 90.0 - T
    pos = (CENTRE + _rayon(el, P, visage)[..., None] * _direction(el, P)).reshape(-1, 3)
    uv = np.stack([(P + 180) / 360.0, T / 180.0], axis=-1).reshape(-1, 2)
    m = meridiens + 1
    faces = []
    for i in range(paralleles - 2):
        for j in range(meridiens):
            a, b = i * m + j, i * m + j + 1
            c, d = a + m, b + m
            faces += [[a, c, d], [a, d, b]]
    n0 = len(pos)
    pos = np.concatenate([pos, [CENTRE + [0, R, 0], CENTRE - [0, R, 0]]])
    uv = np.concatenate([uv, [[0.5, 0.0], [0.5, 1.0]]])
    bas = (paralleles - 2) * m
    for j in range(meridiens):
        faces.append([n0, j, j + 1])
        faces.append([n0 + 1, bas + j + 1, bas + j])
    faces = np.array(faces, dtype=np.int64)
    t = pos[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    retourne = (n * (t.mean(axis=1) - CENTRE)).sum(axis=1) < 0
    faces[retourne] = faces[retourne][:, ::-1]
    # Normales soudées (la couture ne casse pas l'ombrage).
    cle = np.unique(np.round(pos / 1e-7).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)
    acc = np.zeros((cle.max() + 1, 3))
    n = np.cross(pos[faces[:, 1]] - pos[faces[:, 0]], pos[faces[:, 2]] - pos[faces[:, 0]])
    for k in range(3):
        np.add.at(acc, cle[faces[:, k]], n)
    normales = acc[cle] / np.maximum(np.linalg.norm(acc[cle], axis=1, keepdims=True), 1e-300)
    return pos, faces, normales, uv


def construire_tete(chemin: Path, visage: bool = True, paralleles: int = 160, meridiens: int = 320) -> Path:
    """GLB skinné : une racine, une tête ; la sphère est liée à la tête au-dessus du cou, à la racine dessous."""
    pos, faces, normales, uv = _sphere(paralleles, meridiens, visage)
    y_cou = CENTRE[1] - R
    w_tete = va._raccord((pos[:, 1] - (y_cou - 0.02)) / 0.06)
    joints = np.zeros((len(pos), 4), np.uint16)
    joints[:, 0], joints[:, 1] = 1, 0
    poids = np.zeros((len(pos), 4), np.float32)
    poids[:, 0], poids[:, 1] = w_tete, 1 - w_tete
    racine, tete = np.array([0.0, 1.0, 0.0]), np.array([0.0, y_cou, 0.0])
    ibm = np.stack([np.eye(4), np.eye(4)])
    ibm[0, :3, 3], ibm[1, :3, 3] = -racine, -tete
    png = _texture(visage)
    binaire = bytearray()
    vues, accs = [], []

    def ajoute(valeurs, type_, code, cible=None, bornes=False):
        while len(binaire) % 4:
            binaire.append(0)
        a = np.ascontiguousarray(valeurs)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": a.nbytes, **({"target": cible} if cible
                                                                                          else {})})
        binaire.extend(a.tobytes())
        acc = {"bufferView": len(vues) - 1, "componentType": code, "count": int(len(a)), "type": type_}
        if bornes:
            acc["min"], acc["max"] = a.min(axis=0).tolist(), a.max(axis=0).tolist()
        accs.append(acc)
        return len(accs) - 1

    attributs = {"POSITION": ajoute(pos.astype(np.float32), "VEC3", 5126, 34962, True),
                 "NORMAL": ajoute(normales.astype(np.float32), "VEC3", 5126, 34962),
                 "TEXCOORD_0": ajoute(uv.astype(np.float32), "VEC2", 5126, 34962),
                 "JOINTS_0": ajoute(joints, "VEC4", 5123, 34962),
                 "WEIGHTS_0": ajoute(poids, "VEC4", 5126, 34962)}
    indices = ajoute(faces.reshape(-1).astype(np.uint32), "SCALAR", 5125, 34963)
    i_ibm = ajoute(ibm.transpose(0, 2, 1).reshape(-1, 16).astype(np.float32), "MAT4", 5126)
    while len(binaire) % 4:
        binaire.append(0)
    vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(png)})
    binaire.extend(png)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 2]}],
            "nodes": [{"name": "racine", "translation": racine.tolist(), "children": [1]},
                      {"name": "articulation_1", "translation": (tete - racine).tolist()},
                      {"name": "corps", "mesh": 0, "skin": 0}],
            "skins": [{"joints": [0, 1], "inverseBindMatrices": i_ibm, "skeleton": 0}],
            "meshes": [{"primitives": [{"attributes": attributs, "indices": indices, "material": 0, "mode": 4}]}],
            "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "roughnessFactor": 0.6,
                                                    "metallicFactor": 0.0}}],
            "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9729, "minFilter": 9729}],
            "images": [{"bufferView": len(vues) - 1, "mimeType": "image/png"}],
            "accessors": accs, "bufferViews": vues, "buffers": [{"byteLength": len(binaire)}]}
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"][0]["byteLength"] = len(binaire)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin = Path(chemin)
    chemin.write_bytes(struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(texte), b"JSON") + texte
                       + struct.pack("<I4s", len(binaire), b"BIN\x00") + bytes(binaire))
    return chemin


def reperes_connus() -> dict:
    return {"oeil_g": point(OEIL_EL, OEIL_AZ), "oeil_d": point(OEIL_EL, -OEIL_AZ), "nez": point(NEZ_EL, 0.0),
            "bouche_g": point(BOUCHE_EL, BOUCHE_AZ), "bouche_d": point(BOUCHE_EL, -BOUCHE_AZ),
            "avant": np.array([0.0, 0.0, 1.0])}


@pytest.fixture(scope="module")
def tete_articulee(tmp_path_factory):
    dossier = tmp_path_factory.mktemp("visage")
    source = construire_tete(dossier / "tete.glb")
    sortie = dossier / "tete_visage.glb"
    rapport = va.articuler(source, sortie, points=reperes_connus())
    return source, sortie, rapport


def test_la_tete_construite_est_articulee(tete_articulee):
    _, sortie, rapport = tete_articulee
    assert rapport["ecrit"], rapport.get("motif")
    assert sortie.is_file()
    from monde import glb_lecture
    gltf, _ = glb_lecture.lire(sortie)
    noms = {n.get("name") for n in gltf["nodes"]}
    assert {"Jaw", "LeftEye", "RightEye"} <= noms
    cibles = gltf["meshes"][0]["extras"]["targetNames"]
    for nom in ("jawOpen", "eyeBlinkLeft", "eyeBlinkRight", "mouthSmileLeft", "mouthSmileRight", "browInnerUp",
                "eyeLookUpLeft", "eyeLookInRight"):
        assert nom in cibles
    # Toutes les primitives du maillage portent le même nombre de cibles (exigence glTF 2.0).
    assert len({len(p.get("targets", [])) for p in gltf["meshes"][0]["primitives"]}) == 1


def test_le_pivot_de_la_machoire_est_a_mi_profondeur_a_la_hauteur_du_nez(tete_articulee):
    _, _, rapport = tete_articulee
    nez = point(NEZ_EL, 0.0)
    arriere = np.array([0.0, nez[1], CENTRE[2] - np.sqrt(R ** 2 - (nez[1] - CENTRE[1]) ** 2)])
    attendu = 0.5 * (nez + arriere)
    pivot = np.array(rapport["machoire"]["pivot_m"])
    # La hauteur suit le repère du visage (légèrement incliné par la surface) : tolérance de 3 mm sur 20 cm de tête.
    assert np.linalg.norm(pivot - attendu) < 3e-3, (pivot, attendu)
    assert abs(pivot[0]) < 1e-4                       # dans le plan sagittal


def test_les_globes_sont_dans_les_orbites(tete_articulee):
    _, _, rapport = tete_articulee
    for cote in ("gauche", "droite"):
        oeil = rapport["yeux"][cote]
        largeur_peinte = 2 * R * np.sin(np.radians(OEIL_DEMI_L))
        assert 0.6 * largeur_peinte < oeil["largeur_ouverture_m"] < 1.1 * largeur_peinte
        assert oeil["faces_detachees"] > 8


def test_la_bouche_a_une_cavite_texturee(tete_articulee):
    _, _, rapport = tete_articulee
    assert rapport["coupe"]["sommets_ouverts"] >= 10
    assert rapport["cavite"]["profondeur_m"] > 0.01
    # La cavité ouverte est plus sombre au fond qu'à l'entrée : l'occultation cuite le dit.
    assert rapport["cavite"]["occultation_fond"] < rapport["cavite"]["occultation_mediane"]


def test_une_tete_sans_visage_est_dite_et_rien_n_est_ecrit(tmp_path):
    source = construire_tete(tmp_path / "boule.glb", visage=False, paralleles=60, meridiens=120)
    sortie = tmp_path / "boule_visage.glb"
    rapport = va.articuler(source, sortie)
    if "détecteur de visage absent" in str(rapport.get("motif")):
        pytest.skip("YuNet absent de ce poste")
    assert not rapport["ecrit"]
    assert "aucun visage" in rapport["motif"]
    assert not sortie.exists()


def test_quatre_influences_sans_marche():
    j = np.array([[0, 1, 2, 3, 4]])
    w = np.array([[0.4, 0.3, 0.15, 0.1, 0.05]])
    ji, wi = va._quatre(j, w)
    assert wi.shape == (1, 4) and abs(wi.sum() - 1) < 1e-12
    assert 4 not in ji[0][wi[0] > 0]
    # Doublons d'une articulation fusionnés.
    ji, wi = va._quatre(np.array([[2, 2, 0, 0]]), np.array([[0.25, 0.25, 0.5, 0.0]]))
    assert sorted(zip(ji[0][wi[0] > 0].tolist(), np.round(wi[0][wi[0] > 0], 6).tolist())) == [(0, 0.5), (2, 0.5)]


def test_raccord_c1():
    x = np.linspace(0, 1, 101)
    s = va._raccord(x)
    assert s[0] == 0 and s[-1] == 1 and np.all(np.diff(s) >= 0)
    assert abs((s[1] - s[0]) / 0.01) < 0.05 and abs((s[-1] - s[-2]) / 0.01) < 0.05
