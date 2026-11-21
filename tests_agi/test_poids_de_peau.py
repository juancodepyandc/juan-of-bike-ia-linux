"""Poids de peau recalculés par la distance le long de la surface — sur des membres dont la réponse est connue.

Des tubes construits ici portent chacun un défaut de poids que le juge (`juge_3d.rig`) mesure en posant le
squelette : marche d'escalier, voisin capté par distance euclidienne, sommets confondus aux poids divergents. Le
recalcul doit supprimer le défaut mesuré, ne jamais dégrader un fichier déjà bon, et ne toucher à rien d'autre que
JOINTS_0 et WEIGHTS_0. Les GLB sont écrits octet par octet (JSON + tampon), avec une texture et une animation pour
vérifier qu'elles restent intactes.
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

import poids_de_peau  # noqa: E402
from juge_3d import rig  # noqa: E402
from monde import glb_lecture  # noqa: E402


# --------------------------------------------------------------------------- écriture d'un GLB skinné

def _png() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (8, 8))
    image.putdata([(16 * (i % 8), 16 * (i // 8), 200) for i in range(64)])
    tampon = io.BytesIO()
    image.save(tampon, format="PNG")
    return tampon.getvalue()


def _ecrire_glb(chemin: Path, sommets, faces, joints, poids, articulations, *, poids_entiers=False) -> Path:
    """GLB skinné texturé et animé. `articulations` : (nom, parent, position monde au repos)."""
    sommets = np.asarray(sommets, np.float32)
    faces = np.asarray(faces, np.uint32)
    joints = np.asarray(joints, np.uint8)
    poids = np.asarray(poids, np.float64)
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(octets: bytes, **acc) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)})
        binaire.extend(octets)
        if not acc:
            return len(vues) - 1
        accesseurs.append({"bufferView": len(vues) - 1, **acc})
        return len(accesseurs) - 1

    uv = np.column_stack([sommets[:, 0] / max(1e-9, float(np.ptp(sommets[:, 0]))),
                          np.arctan2(sommets[:, 2], sommets[:, 1]) / (2 * np.pi) + 0.5]).astype(np.float32)
    if poids_entiers:
        quantifies = poids_de_peau._quantifier(poids / poids.sum(axis=1, keepdims=True), 255).astype(np.uint8)
        acc_poids = ajouter(quantifies.tobytes(), componentType=5121, normalized=True, count=len(sommets),
                            type="VEC4")
    else:
        acc_poids = ajouter(poids.astype(np.float32).tobytes(), componentType=5126, count=len(sommets), type="VEC4")
    attributs = {
        "POSITION": ajouter(sommets.tobytes(), componentType=5126, count=len(sommets), type="VEC3",
                            min=sommets.min(0).tolist(), max=sommets.max(0).tolist()),
        "TEXCOORD_0": ajouter(uv.tobytes(), componentType=5126, count=len(sommets), type="VEC2"),
        "JOINTS_0": ajouter(joints.tobytes(), componentType=5121, count=len(sommets), type="VEC4"),
        "WEIGHTS_0": acc_poids,
    }
    indices = ajouter(faces.reshape(-1).tobytes(), componentType=5125, count=int(faces.size), type="SCALAR")
    ibm = []
    for _, _, position in articulations:
        m = np.eye(4)
        m[:3, 3] = -np.asarray(position, dtype=np.float64)
        ibm.append(m.T.reshape(-1))
    acc_ibm = ajouter(np.asarray(ibm, np.float32).tobytes(), componentType=5126, count=len(articulations),
                      type="MAT4")
    temps = np.array([0.0, 1.0], np.float32)
    rotations = np.array([[0, 0, 0, 1], [0, 0, np.sin(0.3), np.cos(0.3)]], np.float32)
    acc_temps = ajouter(temps.tobytes(), componentType=5126, count=2, type="SCALAR", min=[0.0], max=[1.0])
    acc_rot = ajouter(rotations.tobytes(), componentType=5126, count=2, type="VEC4")
    vue_image = ajouter(_png())

    noeuds = [{"name": "racine", "children": [1]}, {"name": "maillage", "mesh": 0, "skin": 0}]
    for nom, parent, position in articulations:
        local = np.asarray(position, float) - (np.asarray(articulations[parent][2], float) if parent >= 0 else 0)
        noeuds.append({"name": nom, "translation": local.tolist()})
    for k, (_, parent, _) in enumerate(articulations):
        (noeuds[0] if parent < 0 else noeuds[2 + parent]).setdefault("children", []).append(2 + k)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": noeuds,
            "meshes": [{"primitives": [{"attributes": attributs, "indices": indices, "material": 0}]}],
            "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
            "textures": [{"source": 0}], "images": [{"bufferView": vue_image, "mimeType": "image/png"}],
            "skins": [{"joints": [2 + k for k in range(len(articulations))], "inverseBindMatrices": acc_ibm}],
            "animations": [{"samplers": [{"input": acc_temps, "output": acc_rot}],
                            "channels": [{"sampler": 0, "target": {"node": 2 + len(articulations) - 1,
                                                                   "path": "rotation"}}]}],
            "buffers": [{"byteLength": 0}], "bufferViews": vues, "accessors": accesseurs}
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"][0]["byteLength"] = len(binaire)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte + struct.pack("<II", len(binaire), 0x004E4942) + binaire
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    return chemin


def _tube(chemin_points, rayon, tours=24):
    """Tube fermé (bouchons en éventail) qui suit une polyligne."""
    p = np.asarray(chemin_points, float)
    tangente = np.gradient(p, axis=0)
    tangente /= np.linalg.norm(tangente, axis=1, keepdims=True)
    normale_ref = np.array([0.0, 0.0, 1.0])
    anneaux = []
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    for c, t in zip(p, tangente):
        u = normale_ref - (normale_ref @ t) * t
        u /= np.linalg.norm(u)
        v = np.cross(t, u)
        anneaux.append(c + rayon * (np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v))
    sommets = np.concatenate(anneaux + [p[:1], p[-1:]])
    n = len(p)
    faces = []
    for i in range(n - 1):
        for j in range(tours):
            a, b = i * tours + j, i * tours + (j + 1) % tours
            faces += [(a, b, b + tours), (a, b + tours, a + tours)]
    debut, fin = n * tours, n * tours + 1
    for j in range(tours):
        faces.append((debut, (j + 1) % tours, j))
        faces.append((fin, (n - 1) * tours + j, (n - 1) * tours + (j + 1) % tours))
    return sommets, np.asarray(faces)


def _lisse(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _deux_os(sommets, transition):
    w1 = transition(sommets[:, 0])
    joints = np.tile([0, 1, 0, 0], (len(sommets), 1))
    return joints, np.column_stack([1 - w1, w1, np.zeros(len(sommets)), np.zeros(len(sommets))])


TRANSITION = lambda x: _lisse((x - 0.6) / 0.8)   # coude : transition sur 0,8 du bras
BRAS = [("epaule", -1, (0.0, 0.0, 0.0)), ("coude", 0, (1.0, 0.0, 0.0))]


def _bras():
    return _tube(np.linspace((0.0, 0, 0), (2.0, 0, 0), 41), 0.2)


def _coude(r):
    return next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "coude")


def _poids_lus(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    attributs = gltf["meshes"][0]["primitives"][0]["attributes"]
    return (glb_lecture.accesseur(gltf, binaire, attributs["JOINTS_0"]).astype(int),
            glb_lecture.accesseur(gltf, binaire, attributs["WEIGHTS_0"]))


# --------------------------------------------------------------------------- défauts supprimés

def test_une_marche_d_escalier_devient_une_transition_lisse(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    source = _ecrire_glb(tmp_path / "escalier.glb", s, f, j, w, BRAS)
    avant = rig.mesurer(source)
    rapport = poids_de_peau.recalculer(source, tmp_path / "lisse.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    apres = rig.mesurer(tmp_path / "lisse.glb")
    assert avant["continuite"]["saut"]["max"] == pytest.approx(1 / 3, abs=1e-6)
    assert apres["continuite"]["saut"]["max"] < 0.2
    assert apres["continuite"]["gradient_relatif"]["max"] < avant["continuite"]["gradient_relatif"]["max"]
    assert _coude(apres)["etirement"]["max"] < _coude(avant)["etirement"]["max"]
    assert apres["epreuve_de_pose"]["agregat"]["etirement_p99"]["valeur"] < 1.0
    assert rapport["apres"]["etirement_p99"] < rapport["avant"]["etirement_p99"]
    # Au plus quatre influences, poids normalisés à 1, aucun sommet sans poids.
    joints, poids = _poids_lus(tmp_path / "lisse.glb")
    assert poids.shape[1] == 4 and np.allclose(poids.sum(axis=1), 1.0, atol=1e-6) and (poids >= 0).all()
    assert apres["structure"]["part_sommets_ponderes"] == 1.0


def test_un_voisin_capte_par_distance_euclidienne_n_est_plus_emporte(tmp_path):
    bras_s, bras_f = _bras()
    voisin_s, voisin_f = _tube(np.linspace((0.0, 0.55, 0), (2.0, 0.55, 0), 41), 0.2)
    sommets = np.concatenate([bras_s, voisin_s])
    faces = np.concatenate([bras_f, voisin_f + len(bras_s)])
    j, w = _deux_os(sommets, TRANSITION)          # le voisin reçoit les poids du bras à même abscisse
    source = _ecrire_glb(tmp_path / "capte.glb", sommets, faces, j, w, BRAS)
    assert _coude(rig.mesurer(source))["deplacement_parasite"]["part_aire"] > 0.15
    rapport = poids_de_peau.recalculer(source, tmp_path / "libre.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    apres = rig.mesurer(tmp_path / "libre.glb")
    for a in apres["epreuve_de_pose"]["par_articulation"]:
        assert a["deplacement_parasite"]["part_aire"] == 0.0, a["articulation"]
        assert a["deplacement_parasite"]["deplacement_max_relatif"] == 0.0, a["articulation"]
    # Le voisin, qu'aucune attache visible ne relie au squelette, est lié d'un seul tenant.
    pieces = rapport["calcul"]["pieces_liees_d_un_seul_tenant"]
    assert len(pieces) == 1 and pieces[0]["part_aire"] == pytest.approx(0.5, abs=0.01)
    joints, poids = _poids_lus(tmp_path / "libre.glb")
    voisin = slice(len(bras_s), None)
    dominant = joints[voisin][np.arange(len(voisin_s)), np.argmax(poids[voisin], axis=1)]
    assert len(np.unique(dominant)) == 1 and np.allclose(poids[voisin].max(axis=1), 1.0)
    # Le bras, lui, garde une transition lisse entre l'épaule et le coude.
    bras = poids[: len(bras_s)]
    assert ((bras > 0.05) & (bras < 0.95)).any(axis=1).sum() > len(bras_s) // 10


def test_des_sommets_confondus_recoivent_exactement_les_memes_poids(tmp_path):
    s, f = _bras()
    soupe = s[f].reshape(-1, 3)
    faces = np.arange(len(soupe)).reshape(-1, 3)
    w1 = TRANSITION(np.repeat(s[f].mean(axis=1)[:, 0], 3))      # chaque triangle reçoit les poids de son centre
    j = np.tile([0, 1, 0, 0], (len(soupe), 1))
    w = np.column_stack([1 - w1, w1, np.zeros(len(soupe)), np.zeros(len(soupe))])
    source = _ecrire_glb(tmp_path / "soupe.glb", soupe, faces, j, w, BRAS)
    avant = rig.mesurer(source)
    assert avant["continuite"]["saut_entre_sommets_confondus_max"] > 0.05
    rapport = poids_de_peau.recalculer(source, tmp_path / "soudee.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    apres = rig.mesurer(tmp_path / "soudee.glb")
    assert apres["continuite"]["saut_entre_sommets_confondus_max"] == 0.0
    assert apres["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] == 0.0
    # Égalité exacte, octet pour octet, des poids de chaque groupe de sommets confondus.
    joints, poids = _poids_lus(tmp_path / "soudee.glb")
    _, groupe = np.unique(np.round(soupe, 6), axis=0, return_inverse=True)
    groupe = groupe.reshape(-1)
    for g in np.unique(groupe)[:200]:
        membres = np.flatnonzero(groupe == g)
        cles = {(tuple(joints[m][poids[m] > 0]), tuple(poids[m][poids[m] > 0])) for m in membres}
        assert len(cles) == 1


def test_un_fichier_aux_poids_deja_bons_n_est_pas_degrade(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    source = _ecrire_glb(tmp_path / "bon.glb", s, f, j, w, BRAS)
    octets = source.read_bytes()
    rapport = poids_de_peau.recalculer(source, tmp_path / "sortie.glb")
    bilan = rapport["controles"]
    if rapport["modifie"]:
        assert poids_de_peau._meilleur(bilan["avant"], bilan["apres"])
    else:
        assert not (tmp_path / "sortie.glb").exists() and "gardé" in rapport["motif"]
    assert bilan["apres"]["echecs"] == 0
    assert source.read_bytes() == octets                         # l'entrée n'est jamais touchée
    # Sans sortie, l'entrée n'est remplacée que si le rig mesuré est meilleur.
    rapport = poids_de_peau.recalculer(source)
    assert rapport["modifie"] or source.read_bytes() == octets
    assert not list(tmp_path.glob("*.provisoire.glb"))


def test_seuls_joints_0_et_weights_0_changent(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, lambda x: (x >= 1.0).astype(float))
    source = _ecrire_glb(tmp_path / "marche.glb", s, f, j, w, BRAS, poids_entiers=True)
    rapport = poids_de_peau.recalculer(source, tmp_path / "reparee.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    g0, b0 = glb_lecture.lire(source)
    g1, b1 = glb_lecture.lire(tmp_path / "reparee.glb")
    attributs = g0["meshes"][0]["primitives"][0]["attributes"]
    changes = {attributs["JOINTS_0"], attributs["WEIGHTS_0"]}
    assert g1["meshes"] == g0["meshes"] and len(g1["accessors"]) == len(g0["accessors"])

    def octets(gltf, binaire, vue):
        v = gltf["bufferViews"][vue]
        return bytes(binaire[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]])

    for i, acc in enumerate(g0["accessors"]):
        if i in changes:
            continue
        assert g1["accessors"][i] == acc
        assert octets(g0, b0, acc["bufferView"]) == octets(g1, b1, g1["accessors"][i]["bufferView"]), i
    for image0, image1 in zip(g0["images"], g1["images"]):
        assert octets(g0, b0, image0["bufferView"]) == octets(g1, b1, image1["bufferView"])
    for cle in ("nodes", "skins", "animations", "materials", "textures", "scenes", "asset"):
        assert g1.get(cle) == g0.get(cle), cle
    # Poids entiers normalisés : le type d'origine est gardé, la somme vaut exactement 255.
    assert g1["accessors"][attributs["WEIGHTS_0"]]["componentType"] == 5121
    v = g1["bufferViews"][g1["accessors"][attributs["WEIGHTS_0"]]["bufferView"]]
    entiers = np.frombuffer(octets(g1, b1, g1["accessors"][attributs["WEIGHTS_0"]]["bufferView"]),
                            np.uint8)[: 4 * len(s)].reshape(-1, 4)
    assert v["byteLength"] >= entiers.nbytes and (entiers.astype(int).sum(axis=1) == 255).all()
    assert rapport["calcul"]["primitives"][0] == {"noeud": 1, "JOINTS_0": "sur place", "WEIGHTS_0": "sur place"}


# --------------------------------------------------------------------------- loi conforme et localisation

# Bras du test : tube de rayon 0,2 le long de x, épaule en 0, coude en 1, os du coude terminal prolongé jusqu'au
# bouchon en x = 2. Anneaux tous les 0,05.
RAYON = 0.2


def _parts_du_coude(chemin):
    """Poids du coude en fonction de x, lus sur les sommets des anneaux (bouchons exclus)."""
    gltf, binaire = glb_lecture.lire(chemin)
    attributs = gltf["meshes"][0]["primitives"][0]["attributes"]
    s = glb_lecture.accesseur(gltf, binaire, attributs["POSITION"])
    j, w = _poids_lus(chemin)
    coude = (w * (j == 1)).sum(axis=1)
    anneau = np.abs(np.linalg.norm(s[:, 1:], axis=1) - RAYON) < 1e-6
    return s[anneau, 0], coude[anneau]


def test_la_loi_conforme_suit_l_angle_vu_depuis_le_centre(tmp_path):
    """Réponse connue : sur le tube, la surface laissée libre autour du coude est la cellule du centre du coude
    (x entre 0,5 et 1,5) à moins de deux épaisseurs (2 × 0,2) de lui : |x − 1| ≤ 0,346 ; les anneaux contraints les
    plus proches sont en x = 0,65 (épaule, poids 0) et x = 1,35 (coude, poids 1). Le long d'une génératrice, la
    distance conforme ds/r, r = √((x − 1)² + 0,2²), vaut asinh((x − 1)/0,2) à une constante près : le poids du coude
    est donc σ(x) = (asinh((x − 1)/0,2) + asinh(1,75)) / (2 asinh(1,75)), et la pente |dσ/dx|·r est constante,
    égale à 1/(2 asinh(1,75)) = 0,377, la plus faible que ce chemin permette."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    source = _ecrire_glb(tmp_path / "escalier.glb", s, f, j, w, BRAS)
    rapport = poids_de_peau.recalculer(source, tmp_path / "conforme.glb", candidats=(("conforme", None),))
    assert rapport["modifie"] is True, rapport.get("motif")
    x, coude = _parts_du_coude(tmp_path / "conforme.glb")
    attendu = np.clip((np.arcsinh((x - 1.0) / RAYON) + np.arcsinh(1.75)) / (2 * np.arcsinh(1.75)), 0.0, 1.0)
    assert np.abs(coude - attendu).max() < 0.02
    assert (coude[x <= 0.65 + 1e-9] == 0.0).all() and (coude[x >= 1.35 - 1e-9] == 1.0).all()
    # Pente minimale atteinte : au plus quelques pour cent au-dessus de 1/Φ (discrétisation des anneaux).
    ordre = np.argsort(x, kind="stable")
    xs, cs = x[ordre], coude[ordre]
    milieux = 0.5 * (xs[1:] + xs[:-1])
    pente = np.abs(np.diff(cs)) / np.maximum(np.diff(xs), 1e-12) * np.sqrt((milieux - 1.0) ** 2 + RAYON ** 2)
    assert pente[np.diff(xs) > 1e-9].max() < 1.05 / (2 * np.arcsinh(1.75))


def test_la_loi_conforme_etire_moins_que_la_largeur_relative(tmp_path):
    """Même escalier, deux lois : la transition angulaire étire moins le coude, sous les mêmes épreuves du juge,
    que la transition de largeur κ·d (κ = 1), dont la pente au centre vaut 1,5·r/d ≈ 1,5."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    source = _ecrire_glb(tmp_path / "escalier.glb", s, f, j, w, BRAS)
    for loi in ("relative", "conforme"):
        r = poids_de_peau.recalculer(source, tmp_path / ("%s.glb" % loi), candidats=((loi, None),))
        assert r["modifie"] is True, r.get("motif")
    p_rel = _coude(rig.mesurer(tmp_path / "relative.glb"))["etirement"]["p99"]
    p_conf = _coude(rig.mesurer(tmp_path / "conforme.glb"))["etirement"]["p99"]
    assert p_conf < 0.75 * p_rel, (p_conf, p_rel)


def test_les_lois_candidates_sont_departagees_par_la_mesure(tmp_path):
    s, f = _bras()
    j, w = _deux_os(s, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    source = _ecrire_glb(tmp_path / "escalier.glb", s, f, j, w, BRAS)
    rapport = poids_de_peau.recalculer(source, tmp_path / "sortie.glb", dossier_candidats=tmp_path / "candidats")
    candidats = rapport["candidats"]
    assert [c["loi"] for c in candidats] == [loi for loi, _ in poids_de_peau.CANDIDATS]
    assert all(c["echecs"] is not None for c in candidats)
    # Le gagnant est le premier dans l'ordre (échecs, dépassement total, somme des rapports au seuil) parmi les
    # candidats qui peuvent remplacer l'origine ; il ne la remplace que s'il le peut.
    cle = lambda c: (c["echecs"], c["depassement_total"], c["somme_des_rapports"])
    gagnant = next(c for c in candidats if c["loi"] == rapport["loi_retenue"]["loi"])
    bilan = rapport["controles"]
    assert rapport["modifie"] == poids_de_peau._meilleur(bilan["avant"], bilan["apres"])
    if rapport["modifie"]:
        assert cle(gagnant) == min(cle(c) for c in candidats if c["echecs"] <= gagnant["echecs"])
    else:
        assert cle(gagnant) == min(map(cle, candidats))
    assert sorted(p.name for p in (tmp_path / "candidats").glob("*.glb")) == sorted(
        "escalier.%s.glb" % loi for loi, _ in poids_de_peau.CANDIDATS)
    assert not list(tmp_path.glob("*.provisoire.glb"))
    r = poids_de_peau.recalculer(source, tmp_path / "x.glb", candidats=(("inconnue", None),))
    assert r["modifie"] is False and "inconnue" in r["motif"]


def test_la_localisation_dit_la_borne_et_la_cause(tmp_path):
    """Réponse connue : les appuis de l'épaule et du coude sont les anneaux x = 0,75 et x = 1,25 ; la longueur
    conforme du chemin qui les joint vaut Φ = 2 asinh(0,25/0,2) = 2,095, d'où une pente minimale 1/Φ = 0,477 que
    nulle pondération ne peut abaisser. L'escalier, lui, est bien plus raide : la cause est dans les poids."""
    s, f = _bras()
    j, w = _deux_os(s, lambda x: (x >= 1.0).astype(float))
    source = _ecrire_glb(tmp_path / "marche.glb", s, f, j, w, BRAS)
    loc = poids_de_peau.localiser(source)
    coude = next(l for l in loc["epreuve"] if l["articulation"] == "coude")
    assert coude["borne"]["phi_min"] == pytest.approx(2 * np.arcsinh(0.25 / RAYON), rel=0.03)
    assert coude["causes"]["poids"] > 0.9 and coude["causes"]["geometrie"] == 0.0
    assert coude["p99"] == pytest.approx(_coude(rig.mesurer(source))["etirement"]["p99"], rel=1e-6)


def test_la_localisation_lit_la_pose_livree(tmp_path):
    """Un coude rangé tourné de 90° dans les nœuds : la pose livrée le dit (angle au parent), sans luxation."""
    from monde import animation_gltf

    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    source = _ecrire_glb(tmp_path / "pose.glb", s, f, j, w, BRAS)
    gltf, binaire = glb_lecture.lire(source)
    gltf["nodes"][3]["rotation"] = [0.0, 0.0, float(np.sin(np.pi / 4)), float(np.cos(np.pi / 4))]
    animation_gltf._ecrire(source, gltf, binaire)
    loc = poids_de_peau.localiser(source)
    coude = next(l for l in loc["pose_livree"]["luxations"] if l["articulation"] == "coude")
    assert coude["angle_par_rapport_au_parent_deg"] == pytest.approx(90.0, abs=1e-3)
    assert coude["luxation_relative"] == pytest.approx(0.0, abs=1e-9)


def test_un_rig_qui_tient_ses_controles_n_est_remplace_que_si_aucun_ne_recule():
    """Réponse connue, sur des bilans écrits à la main : la marge gagnée sur un contrôle ne paie pas celle perdue
    sur un autre quand l'origine tient tout ; quand elle échoue, l'ordre lexicographique décide."""
    def bilan(rapports):
        lignes = [{"controle": c, "rapport_au_seuil": r, "respecte": r <= 1.0} for c, r in rapports.items()]
        return {"echecs": sum(not l["respecte"] for l in lignes),
                "depassement_total": sum(max(0.0, l["rapport_au_seuil"] - 1.0) for l in lignes),
                "somme_des_rapports": sum(l["rapport_au_seuil"] for l in lignes), "controles": lignes}

    bon = bilan({"a": 0.5, "b": 0.5})
    assert not poids_de_peau._meilleur(bon, bilan({"a": 0.1, "b": 0.6}))       # somme plus basse, mais b recule
    assert poids_de_peau._meilleur(bon, bilan({"a": 0.4, "b": 0.5}))           # rien ne recule, a progresse
    assert not poids_de_peau._meilleur(bon, bilan({"a": 0.5, "b": 0.5}))       # égalité : on garde l'origine
    mauvais = bilan({"a": 2.0, "b": 0.5})
    assert poids_de_peau._meilleur(mauvais, bilan({"a": 0.9, "b": 0.95}))      # un échec de moins, b recule
    # Entre candidats : celui qui peut remplacer l'origine passe devant un autre à la somme plus basse.
    assert poids_de_peau._prefere(bon, bilan({"a": 0.1, "b": 0.6}), bilan({"a": 0.45, "b": 0.5}))


# --------------------------------------------------------------------------- refus motivés

def test_un_fichier_sans_peau_absent_ou_compresse_rend_un_motif(tmp_path):
    import trimesh

    s, f = _bras()
    statique = tmp_path / "statique.glb"
    statique.write_bytes(trimesh.Trimesh(s, f, process=False).export(file_type="glb"))
    r = poids_de_peau.recalculer(statique, tmp_path / "x.glb")
    assert r["modifie"] is False and "aucune peau" in r["motif"]
    r = poids_de_peau.recalculer(tmp_path / "absent.glb")
    assert r["modifie"] is False and r["motif"]
    illisible = tmp_path / "illisible.glb"
    illisible.write_bytes(b"pas un glb")
    r = poids_de_peau.recalculer(illisible)
    assert r["modifie"] is False and "non lu" in r["motif"]
    # Une géométrie compressée n'est pas réécrite : l'extension déclarée suffit à refuser.
    j, w = _deux_os(s, TRANSITION)
    compresse = _ecrire_glb(tmp_path / "draco.glb", s, f, j, w, BRAS)
    gltf, binaire = glb_lecture.lire(compresse)
    gltf["extensionsUsed"] = ["KHR_draco_mesh_compression"]
    from monde import animation_gltf

    animation_gltf._ecrire(compresse, gltf, binaire)
    r = poids_de_peau.recalculer(compresse)
    assert r["modifie"] is False and "compressée" in r["motif"]
    assert not (tmp_path / "x.glb").exists()
