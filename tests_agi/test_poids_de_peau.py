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


def _bilan_ecrit(rapports):
    """Bilan de `poids_de_peau._bilan` écrit à la main : `None` = contrôle non mesurable (rapport infini)."""
    lignes = [{"controle": c, "rapport_au_seuil": r, "respecte": r is not None and r <= 1.0}
              for c, r in rapports.items()]
    finis = [l["rapport_au_seuil"] if l["rapport_au_seuil"] is not None else 1e12 for l in lignes]
    return {"echecs": sum(not l["respecte"] for l in lignes),
            "depassement_total": sum(max(0.0, r - 1.0) for r in finis),
            "somme_des_rapports": sum(finis), "controles": lignes}


# Rapports au seuil des contrôles du rig avant / après le remplacement des poids, lus dans l'audit de trois
# livraisons réelles du banc de nuit du 28/11/2026 (`application/output/3d/banc/20261128_nuit/<créneau>_t0/journal/
# audit.json`, étape `poids_de_peau`) et rapportés aux seuils en vigueur par la vraie `_bilan` :
# `application/output/3d/juge/rig_chaine/20261128/<créneau>_t0_meilleur_rejoue.json`. Seuls les contrôles qui
# diffèrent d'un côté à l'autre sont gardés (les autres valent 0 ou 1 des deux côtés et ne décident de rien).
_LIVRAISONS = {
    # personnage animé : le nombre d'échecs passe de 4 à 1, mais le p99 de l'épreuve passe de 21,28 à 66,77
    "personnage_anime_mouvement": (
        {"etirement": 4.256933, "etirement_median": 1.617904, "retournes": 0.54351, "effondres": 0.07275,
         "parasite": 0.9153, "deplacement_parasite": 7.411533, "captation": 1.7977},
        {"etirement": 13.354808, "etirement_median": 0.748824, "retournes": 0.98698, "effondres": 0.45395,
         "parasite": 0.0, "deplacement_parasite": 0.0, "captation": 0.3134}),
    "quadrupede_locomotion": (
        {"etirement": 1.766663, "etirement_median": 2.901177, "retournes": 0.42014, "effondres": 0.0876,
         "parasite": 0.758133, "deplacement_parasite": 1.315833, "captation": 0.0441},
        {"etirement": 0.903726, "etirement_median": 1.693899, "retournes": 0.95901, "effondres": 0.27145,
         "parasite": 0.0, "deplacement_parasite": 0.0, "captation": 0.00755}),
    "personnage_invente_rig": (
        {"etirement": 2.251357, "etirement_median": 9.277664, "retournes": 0.50195, "effondres": 0.0374,
         "parasite": 0.334233, "deplacement_parasite": 3.0577, "captation": 6.02565},
        {"etirement": 1.916161, "etirement_median": 1.579351, "retournes": 0.89812, "effondres": 0.2598,
         "parasite": 0.0, "deplacement_parasite": 0.0, "captation": 0.7375}),
}


@pytest.mark.parametrize("creneau, remplace", [("personnage_anime_mouvement", False),
                                                ("quadrupede_locomotion", True),
                                                ("personnage_invente_rig", True)])
def test_un_remplacement_qui_aggrave_le_pire_controle_en_echec_est_refuse(creneau, remplace):
    """Moins d'échecs ne paie jamais un recul du pire : le personnage animé du banc a reçu des poids dont le pire
    contrôle en échec passe de 7,41 à 13,35 fois son seuil (épreuve de pose : le bras coule dans la cape), parce
    que le nombre d'échecs passait de 4 à 1. Les deux autres livraisons, où le pire recule, restent remplacées."""
    avant, apres = (_bilan_ecrit(r) for r in _LIVRAISONS[creneau])
    assert poids_de_peau._meilleur(avant, apres) is remplace


def test_le_pire_controle_en_echec_decide_avant_le_nombre_d_echecs():
    """Réponse connue, bilans écrits à la main, origine en échec (pire rapport 3)."""
    origine = _bilan_ecrit({"a": 3.0, "b": 2.0, "c": 1.5})
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 3.5, "b": 0.5, "c": 0.5}))  # 1 échec, pire 3,5
    assert poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 2.9, "b": 2.0, "c": 1.5}))      # pire 3 → 2,9
    # le pire recule mais le dépassement total grandit (3,5 → 3,9) : le minimax est un veto, pas une décision
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 2.9, "b": 2.5, "c": 1.5}))
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 0.5, "b": None, "c": 0.5}))  # b non mesurable
    # pire égal : l'ordre lexicographique départage (un échec de moins)
    assert poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 3.0, "b": 0.9, "c": 1.5}))
    # Entre deux candidats admis, le plus petit pire en échec l'emporte, même avec un échec de plus.
    un_echec = _bilan_ecrit({"a": 2.8, "b": 0.5, "c": 0.5})
    deux_echecs = _bilan_ecrit({"a": 1.2, "b": 1.1, "c": 0.5})
    assert poids_de_peau._prefere(origine, un_echec, deux_echecs)
    assert not poids_de_peau._prefere(origine, deux_echecs, un_echec)
    # Sans échec, le pire en échec vaut 0 : un candidat qui tient tout passe devant tous les autres.
    assert poids_de_peau._prefere(origine, deux_echecs, _bilan_ecrit({"a": 0.99, "b": 0.99, "c": 0.99}))


def test_aucun_controle_ne_grandit_au_dela_du_plus_grand_de_un_et_de_son_rapport_d_origine():
    """Garde par contrôle (28/11/2026, tour 2) : le veto sur le seul pire laissait grandir un contrôle déjà en échec
    tant qu'un plus grand reculait (jupe et cheveux sur un trapu : retournés 2,79 → 6,23 fois le seuil), et rien
    n'empêchait un contrôle qui tenait de se mettre à échouer. Réponse connue, bilans écrits à la main."""
    origine = _bilan_ecrit({"a": 3.0, "b": 0.5, "c": 2.0})
    # le pire recule (3 → 1,5), le dépassement total aussi (3 → 0,7), mais b, qui tenait, passe à 1,2 : refusé
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 1.5, "b": 1.2, "c": 0.5}))
    # c, déjà en échec, grandit (2 → 2,5) pendant que le pire recule : refusé
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 1.0, "b": 0.1, "c": 2.5}))
    # b peut monter jusqu'au seuil (max(1, 0,5) = 1), c jusqu'à son origine : admis, et meilleur
    assert poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 2.0, "b": 1.0, "c": 2.0}))
    # un contrôle non mesurable alors qu'il l'était : refusé ; non mesurable à l'origine : plafond infini
    assert not poids_de_peau._meilleur(origine, _bilan_ecrit({"a": 0.5, "b": None, "c": 0.5}))
    assert poids_de_peau._meilleur(_bilan_ecrit({"a": None, "b": 0.5}), _bilan_ecrit({"a": 4.0, "b": 0.5}))
    # le motif nomme le contrôle qui grandit, avec ses deux rapports
    motif = poids_de_peau._motif_de_refus(origine, _bilan_ecrit({"a": 1.0, "b": 0.1, "c": 2.5}))
    assert "c" in motif and "2 → 2.5" in motif


def test_entre_candidats_admis_le_vecteur_des_rapports_trie_decide_et_non_le_nombre_d_echecs():
    """Parmi les remplacements admis, l'ordre se lit sur le vecteur des rapports au seuil trié du plus grand au plus
    petit (comparaison lexicographique) : deux contrôles à 1,01 fois leur seuil valent mieux qu'un à 1,9, même avec un
    échec de plus. Réponse connue, bilans écrits à la main."""
    origine = _bilan_ecrit({"a": 2.5, "b": 2.0, "c": 2.0})
    pres_du_seuil = _bilan_ecrit({"a": 2.0, "b": 1.01, "c": 1.01})        # 3 échecs, vecteur (2 ; 1,01 ; 1,01)
    un_grand_ecart = _bilan_ecrit({"a": 2.0, "b": 1.9, "c": 0.1})         # 2 échecs, vecteur (2 ; 1,9 ; 0,1)
    assert poids_de_peau._meilleur(origine, pres_du_seuil) and poids_de_peau._meilleur(origine, un_grand_ecart)
    assert poids_de_peau._prefere(origine, un_grand_ecart, pres_du_seuil)
    assert not poids_de_peau._prefere(origine, pres_du_seuil, un_grand_ecart)
    # à vecteur égal à la tolérance près, le tenant reste
    assert not poids_de_peau._prefere(origine, pres_du_seuil, _bilan_ecrit({"a": 1.01, "b": 2.0, "c": 1.01}))
    # un candidat admis passe toujours devant un candidat refusé, quel que soit son vecteur
    refuse = _bilan_ecrit({"a": 0.1, "b": 0.1, "c": 2.1})
    assert poids_de_peau._prefere(origine, refuse, pres_du_seuil)


# --------------------------------------------------------------------------- pièces séparées

def _anneau(x0, x1, rayon, pas=0.05, tours=24):
    """Bracelet : tube creux ouvert (un seul feuillet) coaxial à l'axe x, de x0 à x1."""
    n = int(round((x1 - x0) / pas)) + 1
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    sommets = np.array([(x, rayon * np.cos(p), rayon * np.sin(p)) for x in np.linspace(x0, x1, n) for p in phi])
    faces = []
    for i in range(n - 1):
        for j in range(tours):
            a, b = i * tours + j, i * tours + (j + 1) % tours
            faces += [(a, b, b + tours), (a, b + tours, a + tours)]
    return sommets, np.asarray(faces)


def test_une_piece_flottante_emportee_par_un_coude_remonte_a_son_porteur(tmp_path):
    """Réponse connue : un petit tube séparé, à 0,35 de la surface du bras (bien au-delà de la distance de contact
    du juge, max(0,5 % × diagonale, 2 × arête médiane) ≈ 0,1), lié entièrement au coude. L'épreuve du coude plie le
    bras et emporte le tube entier loin de tout : déplacement parasite. Le tube ne touche rien de ce que le coude
    plie ; lié à l'épaule (le porteur du coude, racine dont l'épreuve emporte tout d'un bloc), il n'en a plus."""
    bras_s, bras_f = _bras()
    piece_s, piece_f = _tube(np.linspace((1.5, 0.6, 0), (1.7, 0.6, 0), 5), 0.05, tours=8)
    sommets = np.concatenate([bras_s, piece_s])
    faces = np.concatenate([bras_f, piece_f + len(bras_s)])
    j, w = _deux_os(sommets, TRANSITION)
    w[len(bras_s):] = [0.0, 1.0, 0.0, 0.0]
    source = _ecrire_glb(tmp_path / "flottante.glb", sommets, faces, j, w, BRAS)
    assert _coude(rig.mesurer(source))["deplacement_parasite"]["part_aire_piece_separee_entiere_a_distance"] > 0
    rapport = poids_de_peau.recalculer(source, tmp_path / "portee.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    apres = rig.mesurer(tmp_path / "portee.glb")
    for a in apres["epreuve_de_pose"]["par_articulation"]:
        assert a["deplacement_parasite"]["deplacement_max_relatif"] == 0.0, a["articulation"]
    pieces = rapport["calcul"]["pieces_liees_d_un_seul_tenant"]
    assert [p["os"] for p in pieces] == ["epaule"] and "porteur" in pieces[0]["motif"]
    joints, poids = _poids_lus(tmp_path / "portee.glb")
    assert np.allclose(poids[len(bras_s):].max(axis=1), 1.0)
    assert (joints[len(bras_s):][np.arange(len(piece_s)), np.argmax(poids[len(bras_s):], axis=1)] == 0).all()


BRAS3 = [("epaule", -1, (0.0, 0.0, 0.0)), ("coude", 0, (1.0, 0.0, 0.0)), ("poignet", 1, (2.0, 0.0, 0.0))]


def test_la_region_le_long_de_la_surface_coupe_le_bras_au_coude():
    """Réponse connue : sur le tube, les colliers de l'épaule (x = 0,25 ; 0,5 ; 0,75, sur son segment vers le coude)
    et du coude (os terminal : un seul collier, à sa tête x = 1) partent de leur distance au plan de coupe : la
    frontière tombe à mi-chemin des colliers les plus proches, x = 0,875."""
    s, f = _bras()
    centres = np.array([[0.0, 0, 0], [1.0, 0, 0]])
    parent = np.array([-1, 0])
    aretes, _, _ = rig._aretes_et_incidence(f, len(s))
    longueur = np.linalg.norm(s[aretes[:, 0]] - s[aretes[:, 1]], axis=1)
    diag = float(np.linalg.norm(np.ptp(s, axis=0)))
    region, atteinte = poids_de_peau._region_le_long_de_la_surface(s, aretes, longueur, centres, parent,
                                                                    np.array([0, 1]), np.array([0, 1]), diag)
    assert atteinte.all()
    assert (region[s[:, 0] < 0.875 - 1e-6] == 0).all() and (region[s[:, 0] > 0.875 + 1e-6] == 1).all()


def test_une_piece_liee_d_un_seul_tenant_l_est_a_l_os_dont_elle_est_la_region(tmp_path):
    """Réponse connue : un bracelet séparé (rayon 0,22, à 0,02 de la peau) de x = 1,9 à 2,3 autour d'un bras à trois
    os. Aucun de ses sommets n'est le plus proche d'un point d'os (la peau est plus près) : il n'a pas d'attache.
    Les os les plus proches de ses sommets sont le coude (x < 2) et le poignet : leur ancêtre commun est le coude,
    dont aucun collier (x ≤ 1,85) ne touche le bracelet ; seul le collier du poignet (tête en x = 2, rayon
    1,2 × 0,2 = 0,24) l'atteint. Lié au coude, le bracelet est dominé par un os dont la région est ailleurs : le juge
    le compte en captation. Lié au poignet, dont il est la région, il n'y en a plus."""
    bras_s, bras_f = _tube(np.linspace((0.0, 0, 0), (3.0, 0, 0), 61), 0.2)
    anneau_s, anneau_f = _anneau(1.9, 2.3, 0.22)
    sommets = np.concatenate([bras_s, anneau_s])
    faces = np.concatenate([bras_f, anneau_f + len(bras_s)])
    x = sommets[:, 0]
    w_coude, w_poignet = _lisse((x - 0.6) / 0.8), _lisse((x - 1.6) / 0.8)
    joints = np.tile([0, 1, 2, 0], (len(sommets), 1))
    poids = np.column_stack([1 - w_coude, w_coude - w_poignet, w_poignet, np.zeros(len(sommets))])
    poids[len(bras_s):] = [0.0, 1.0, 0.0, 0.0]                  # bracelet lié au coude
    source = _ecrire_glb(tmp_path / "bracelet.glb", sommets, faces, joints, poids, BRAS3)
    captation = lambda r: r["captation_au_repos"]["geodesique"][
        "part_aire_dominee_par_un_os_non_contigu_au_plus_proche"]
    avant = rig.mesurer(source)
    aire_bracelet = 2 * np.pi * 0.22 * 0.4
    assert captation(avant) > 0.5 * aire_bracelet / (2 * np.pi * 0.2 * 3.0 + aire_bracelet)
    rapport = poids_de_peau.recalculer(source, tmp_path / "region.glb")
    assert rapport["modifie"] is True, rapport.get("motif")
    pieces = rapport["calcul"]["pieces_liees_d_un_seul_tenant"]
    assert [p["os"] for p in pieces] == ["poignet"] and "région" in pieces[0]["motif"]
    apres = rig.mesurer(tmp_path / "region.glb")
    assert captation(apres) == 0.0
    for a in apres["epreuve_de_pose"]["par_articulation"]:
        assert a["deplacement_parasite"]["deplacement_max_relatif"] == 0.0, a["articulation"]


def test_la_captation_d_une_piece_qu_aucun_os_n_atteint_ne_depend_pas_des_poids(tmp_path):
    """Réponse connue : un second tube, identique au bras, à 0,15 de lui. Les colliers du juge partent des sommets à
    moins de 1,2 fois la distance du point d'os au plus proche sommet (0,2 × 1,2 = 0,24) ; le second tube est à 0,35
    au moins de l'axe : aucun os ne l'atteint le long de la surface, quel que soit le poids. Sa part d'aire, 1/2,
    minore la captation de tout poids : celle d'origine comme celle du recalcul."""
    bras_s, bras_f = _bras()
    voisin_s, voisin_f = _tube(np.linspace((0.0, 0.55, 0), (2.0, 0.55, 0), 41), 0.2)
    sommets = np.concatenate([bras_s, voisin_s])
    faces = np.concatenate([bras_f, voisin_f + len(bras_s)])
    j, w = _deux_os(sommets, TRANSITION)
    source = _ecrire_glb(tmp_path / "isole.glb", sommets, faces, j, w, BRAS)
    loc = poids_de_peau.localiser(source)
    borne = loc["captation"]["borne_inferieure_quels_que_soient_les_poids"]
    assert borne == pytest.approx(0.5, abs=1e-6) and loc["captation"]["pieces_hors_d_atteinte_de_tout_os"] == 1
    captation = lambda r: r["captation_au_repos"]["geodesique"][
        "part_aire_dominee_par_un_os_non_contigu_au_plus_proche"]
    assert captation(rig.mesurer(source)) >= borne - 1e-6
    poids_de_peau.recalculer(source, tmp_path / "recalcule.glb")
    assert captation(rig.mesurer(tmp_path / "recalcule.glb")) >= borne - 1e-6


def test_un_ilot_emporte_sur_la_meme_piece_est_rattache_a_ce_qui_l_entoure():
    """Réponse connue : sur le bras, le coude porte une transition lisse vers l'avant-bras, plus un îlot de poids
    0,5 sur l'anneau x = 0,25, séparé de l'avant-bras par de la surface où il ne porte rien. Sous l'épreuve du coude,
    cet îlot bougerait loin de ce qui se plie. Il est rattaché : poids du coude 0 et de l'épaule 1 sur l'îlot, rien
    d'autre ne change."""
    s, f = _bras()
    prep = poids_de_peau._preparer(s, f, np.array([[0.0, 0, 0], [1.0, 0, 0]]), np.array([-1, 0]),
                                   np.array([True, True]), np.array([0, 1]))
    w_coude = TRANSITION(s[:, 0])
    ilot = np.abs(s[:, 0] - 0.25) < 1e-6
    w_coude[ilot] = 0.5
    os_sommet = np.tile([0, 1, 0, 0], (len(s), 1))
    poids = np.column_stack([1 - w_coude, w_coude, np.zeros(len(s)), np.zeros(len(s))])
    os2, poids2, retires = poids_de_peau._ilots_emportes(prep, os_sommet, poids)
    assert retires == int(ilot.sum())
    coude2 = (poids2 * (os2 == 1)).sum(axis=1)
    assert (coude2[ilot] == 0.0).all() and np.allclose(poids2[ilot].sum(axis=1), 1.0)
    assert np.array_equal(coude2[~ilot], w_coude[~ilot])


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


# --------------------------------------------------------------------------- morceaux captés, rattachés d'un tenant

def test_un_morceau_capte_est_rattache_au_moins_profond_des_os_dont_il_touche_la_region():
    """Réponse connue : bras de 0 à 3, trois os (épaule en 0, coude en 1, poignet en 2, terminal). Régions le long de
    la surface (colliers de l'épaule en x = 0,25 ; 0,5 ; 0,75, du coude en 1,25 ; 1,5 ; 1,75, du poignet à sa tête
    x = 2) : épaule x < 1, coude 1 < x < 1,875, poignet au-delà. Les poids posés : épaule jusqu'à 0,9, coude jusqu'à
    1,7, épaule de nouveau de 1,7 à 2,1, poignet au-delà. Le morceau [1,7 ; 2,1] est dominé par l'épaule, dont la
    région est ailleurs : capté. Il touche les régions du coude et du poignet ; le coude est le moins profond des
    deux : tout le morceau, et lui seul, lui est rattaché."""
    s, f = _tube(np.linspace((0.0, 0, 0), (3.0, 0, 0), 61), 0.2)
    prep = poids_de_peau._preparer(s, f, np.array([[0.0, 0, 0], [1.0, 0, 0], [2.0, 0, 0]]), np.array([-1, 0, 1]),
                                   np.array([True, True, True]), np.array([0, 1, 2]))
    x = s[:, 0]
    dominant = np.where(x < 0.9 - 1e-9, 0, np.where(x < 1.7 - 1e-9, 1, np.where(x <= 2.1 + 1e-9, 0, 2)))
    os_sommet = np.tile([0, 1, 2, 0], (len(s), 1))
    poids = np.zeros((len(s), 4))
    poids[np.arange(len(s)), dominant] = 1.0
    region = prep["region"]
    assert (region[x < 1.0 - 1e-6] == 0).all() and (region[(x > 1.0 + 1e-6) & (x < 1.875 - 1e-6)] == 1).all()
    assert (region[x > 1.875 + 1e-6] == 2).all()
    masque, etiquette = poids_de_peau._rattachement_des_morceaux_captes(prep, os_sommet, poids)
    capte = (x >= 1.7 - 1e-9) & (x <= 2.1 + 1e-9)
    assert np.array_equal(masque, capte)
    assert (etiquette[masque] == 1).all()
    # Un morceau qui ne touche que la région du poignet lui est rattaché : seul candidat.
    dominant2 = np.where(x < 0.9 - 1e-9, 0, np.where(x < 2.3 - 1e-9, 1, np.where(x <= 2.6 + 1e-9, 0, 2)))
    poids2 = np.zeros((len(s), 4))
    poids2[np.arange(len(s)), dominant2] = 1.0
    masque2, etiquette2 = poids_de_peau._rattachement_des_morceaux_captes(prep, os_sommet, poids2)
    assert np.array_equal(masque2, (x >= 2.3 - 1e-9) & (x <= 2.6 + 1e-9)) and (etiquette2[masque2] == 2).all()


def test_sans_morceau_capte_la_loi_rattachee_rend_la_loi_conforme():
    """Réponse connue : sur le bras droit à deux os, la loi conforme ne laisse aucun morceau capté ; la seconde
    passe n'a rien à rattacher et la loi rattachée rend exactement les mêmes poids."""
    s, f = _bras()
    prep = poids_de_peau._preparer(s, f, np.array([[0.0, 0, 0], [1.0, 0, 0]]), np.array([-1, 0]),
                                   np.array([True, True]), np.array([0, 1]))
    os_c, poids_c = poids_de_peau._transition_conforme(prep)
    assert not poids_de_peau._morceaux_captes(prep, os_c, poids_c).any()
    os_r, poids_r = poids_de_peau._transition_conforme_rattachee(prep)
    assert np.array_equal(os_r, os_c) and np.array_equal(poids_r, poids_c)


# --------------------------------------------------------------------------- ce qui ne dépend pas des poids

def test_la_parente_de_deux_os_est_lue_dans_la_hierarchie():
    parent = np.array([-1, 0, 1, 0])                  # 0 racine ; 1 et 3 enfants de 0 ; 2 enfant de 1
    assert poids_de_peau._parente(parent, 1, 0) == "parent"
    assert poids_de_peau._parente(parent, 0, 1) == "enfant"
    assert poids_de_peau._parente(parent, 2, 0) == "ancêtre"
    assert poids_de_peau._parente(parent, 0, 2) == "descendant"
    assert poids_de_peau._parente(parent, 2, 3) == "sans lien"
    assert poids_de_peau._parente(parent, 3, 3) == "même"


def test_les_retournes_de_la_pose_livree_que_la_pose_impose_seule(tmp_path):
    """Réponse connue : le coude rangé tourné de 170° autour de z dans les nœuds. Le juge compte une face retournée
    quand n₀·n₁ < 0, sans retirer la rotation de l'os : une face de normale n portée rigidement par le coude l'est
    dès que cos 170° + (1 − cos 170°)·n_z² < 0, soit |n_z| < 0,704. Les facettes du tube (24, centrées à 7,5° + k·15°)
    le sont pour la moitié d'entre elles, et le bouchon du coude (normale selon x) en entier. Dominées par le coude :
    les bandes qui partent des anneaux x ≥ 1 (x = 1 : égalité des poids) et le bouchon en x = 2, d'où une part de
    l'aire entre 0,261 et 0,273. Dans la région du coude le long de la surface (x > 0,875 : bandes depuis
    x = 0,9), toute attribution rigide au coude la retourne : 0,295. L'épaule, immobile, n'en retourne aucune."""
    from monde import animation_gltf

    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    source = _ecrire_glb(tmp_path / "pose.glb", s, f, j, w, BRAS)
    gltf, binaire = glb_lecture.lire(source)
    gltf["nodes"][3]["rotation"] = [0.0, 0.0, float(np.sin(np.radians(85.0))), float(np.cos(np.radians(85.0)))]
    animation_gltf._ecrire(source, gltf, binaire)
    impose = poids_de_peau.localiser(source)["pose_livree"]["ce_que_la_pose_impose"]
    assert 0.258 <= impose["part_retournee_si_chaque_face_suivait_rigidement_son_os_dominant"] <= 0.275
    assert impose["part_retournee_pour_tout_os_de_son_membre"] == pytest.approx(0.2953, abs=0.004)
    assert impose["part_retournee_pour_tout_os"] == 0.0
    assert [o["os"] for o in impose["par_os_dominant"]] == ["coude"]


def test_la_loi_de_la_chaleur_resout_l_equation_de_baran_et_popovic_sur_le_tube():
    """Réponse connue : sur le tube de rayon r = 0,2, chaque sommet du flanc est à d = r de l'os le plus proche, qu'il
    voit ; H = 1/r². L'attache du coude commence à l'anneau x = 1,05 (l'anneau x = 1, à égale distance des deux os,
    va au premier) : la frontière des sources tombe en x₀ = 1,025. Le long du tube, −w'' + w/r² = p/r² (p = 1 au-delà
    de x₀) a pour solution w = ½·e^((x − x₀)/r) avant x₀ et 1 − ½·e^(−(x − x₀)/r) après : une transition dont la
    largeur est l'épaisseur du membre, centrée sur la frontière des attaches."""
    s, f = _bras()
    prep = poids_de_peau._preparer(s, f, np.array([[0.0, 0, 0], [1.0, 0, 0]]), np.array([-1, 0]),
                                   np.array([True, True]), np.array([0, 1]))
    os_sommet, poids = poids_de_peau._transition_chaleur(prep)
    coude = (poids * (os_sommet == 1)).sum(axis=1)
    x = s[:, 0]
    flanc = (np.abs(np.linalg.norm(s[:, 1:], axis=1) - RAYON) < 1e-6) & (x > 0.39) & (x < 1.61)
    x0 = 1.025
    attendu = np.where(x < x0, 0.5 * np.exp((x - x0) / RAYON), 1.0 - 0.5 * np.exp(-(x - x0) / RAYON))
    assert np.abs(coude[flanc] - attendu[flanc]).max() < 0.02
    assert np.allclose(poids.sum(axis=1), 1.0, atol=1e-6)


def test_la_rotation_d_un_os_se_decompose_en_flexion_et_torsion():
    """Réponse connue : pour l'axe a = x, une rotation de 170° autour de x est une torsion pure (170°, 0°) ; de 90°
    autour de z, une flexion pure (0°, 90°) ; leur composée R = Rz(90°)·Rx(40°) garde chaque part (40°, 90°)."""
    from scipy.spatial.transform import Rotation

    x = np.array([1.0, 0.0, 0.0])
    assert poids_de_peau._torsion_flexion(Rotation.from_euler("x", 170, degrees=True).as_matrix(), x) == \
        pytest.approx((170.0, 0.0), abs=1e-6)
    assert poids_de_peau._torsion_flexion(Rotation.from_euler("z", 90, degrees=True).as_matrix(), x) == \
        pytest.approx((0.0, 90.0), abs=1e-6)
    composee = (Rotation.from_euler("z", 90, degrees=True) * Rotation.from_euler("x", 40, degrees=True)).as_matrix()
    assert poids_de_peau._torsion_flexion(composee, x) == pytest.approx((40.0, 90.0), abs=1e-6)
    assert poids_de_peau._torsion_flexion(np.eye(3), None) == (None, None)


def test_la_pose_livree_tordue_retourne_la_zone_rigide_quels_que_soient_les_poids(tmp_path):
    """Réponse connue : le coude rangé TORDU de 170° autour de son axe (x) dans les nœuds. La localisation lit une
    torsion de 170° et aucune flexion. Les faces du coude portées rigidement (poids 1 du coude, x ≥ 1,4 avec la
    transition sur [0,6 ; 1,4]) sont retournées dès que cos 170° + (1 − cos 170°)·n_x² < 0 : les facettes du flanc
    (n_x = 0) toutes, le bouchon (n = x) jamais. Aire rigide du flanc : 2π·0,2·0,6 = 0,754 sur une aire totale
    2π·0,2·2 + 2π·0,2² = 2,765 (bouchon de x = 2 compris), soit 0,273 retournés parmi les faces portées
    rigidement, et 0,273 + 0,045 = 0,318 portés rigidement par le coude. L'épaule (poids 1 sur x ≤ 0,6, bouchon de
    x = 0 compris : 0,318 aussi) n'est pas tournée : sa zone rigide ne retourne rien ; 0,636 en tout est rigide."""
    from monde import animation_gltf

    s, f = _bras()
    j, w = _deux_os(s, TRANSITION)
    source = _ecrire_glb(tmp_path / "torsion.glb", s, f, j, w, BRAS)
    gltf, binaire = glb_lecture.lire(source)
    gltf["nodes"][3]["rotation"] = [float(np.sin(np.radians(85.0))), 0.0, 0.0, float(np.cos(np.radians(85.0)))]
    animation_gltf._ecrire(source, gltf, binaire)
    loc = poids_de_peau.localiser(source)
    coude = next(l for l in loc["pose_livree"]["luxations"] if l["articulation"] == "coude")
    assert coude["torsion_deg"] == pytest.approx(170.0, abs=1e-3)
    assert coude["flexion_deg"] == pytest.approx(0.0, abs=1e-3)
    impose = loc["pose_livree"]["ce_que_la_pose_impose"]
    assert impose["part_retournee_parmi_les_faces_portees_rigidement"] == pytest.approx(0.273, abs=0.012)
    assert impose["part_aire_portee_rigidement_par_un_seul_os"] == pytest.approx(0.273 + 0.045 + 0.318, abs=0.02)


# --------------------------------------------------------------------------- pan fondu hors de la capsule d'un os

CAPE_ARTICULATIONS = [("racine", -1, (0.0, 0.0, 0.0)), ("torse", 0, (0.0, 0.5, 0.0)),
                      ("bras", 1, (0.15, 0.9, 0.0)), ("coude", 2, (0.55, 0.9, 0.0))]


def _torse_bras_cape():
    """Torse (tube vertical, rayon 0,15), bras (tube horizontal, rayon 0,06) et une cape d'un seul feuillet dont le
    bord haut est COUSU (sommets partagés) au dos du torse et à l'arrière du bras, pendue jusqu'à 0,1 du sol : la
    situation mesurée sur le personnage animé du banc (cape fondue au corps et au bras)."""
    tours = 24
    torse, f_torse = _tube(np.linspace((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 41), 0.15, tours)
    bras, f_bras = _tube(np.linspace((0.1, 0.9, 0.0), (0.9, 0.9, 0.0), 33), 0.06, tours)
    n_t = len(torse)
    # Dos (φ = π) : anneau j = 12. Torse : anneau 36 (y = 0,9) ; bras : anneaux 4 à 20 (x = 0,2 à 0,6) : la couture
    # au bras est plus longue que celle du dos, comme la frontière bras|torse du personnage du banc.
    haut_torse = 36 * tours + 12
    haut_bras = [n_t + i * tours + 12 for i in range(4, 21)]
    sommets = [torse, bras]
    p_torse = torse[haut_torse]
    p_bras = bras[[i - n_t for i in haut_bras]]
    entre = [p_torse + (p_bras[0] - p_torse) * t for t in np.linspace(0, 1, 9)[1:-1]]
    n0 = n_t + len(bras)
    haut = [haut_torse] + list(range(n0, n0 + len(entre))) + haut_bras
    sommets.append(np.asarray(entre))
    position_haut = np.concatenate([p_torse[None], np.asarray(entre), p_bras])
    rangs = [haut]
    suivant = n0 + len(entre)
    for y in np.linspace(0.875, 0.1, 32):
        ligne = position_haut.copy()
        ligne[:, 1] = y
        ligne[:, 2] -= 0.02 + 0.1 * (0.9 - y)          # la cape s'écarte du corps en descendant
        sommets.append(ligne)
        rangs.append(list(range(suivant, suivant + len(ligne))))
        suivant += len(ligne)
    f_cape = []
    for r0, r1 in zip(rangs[:-1], rangs[1:]):
        for a, b, c, d in zip(r0[:-1], r0[1:], r1[:-1], r1[1:]):
            f_cape += [(a, c, b), (b, c, d)]
    sommets = np.concatenate(sommets)
    faces = np.concatenate([f_torse, f_bras + n_t, np.asarray(f_cape)])
    cape = np.zeros(len(sommets), dtype=bool)
    cape[sorted({i for r in rangs[1:] for i in r} | set(haut[1:1 + len(entre)]))] = True
    return sommets, faces, cape


def _poids_les_plus_proches(sommets, articulations):
    """Poids de départ : l'os le plus proche (segment tête → tête de l'enfant), un seul par sommet."""
    centres = np.asarray([p for _, _, p in articulations], float)
    distances = []
    for k, (_, _, p) in enumerate(articulations):
        enfants = [i for i, (_, par, _) in enumerate(articulations) if par == k]
        b = centres[enfants[0]] if enfants else centres[k] + (centres[k] - centres[articulations[k][1]]) * 0.5
        distances.append(poids_de_peau._distance_segment(sommets, centres[k], b))
    proche = np.argmin(np.asarray(distances), axis=0)
    joints = np.column_stack([proche, np.zeros((len(sommets), 3), int)])
    poids = np.column_stack([np.ones(len(sommets)), np.zeros((len(sommets), 3))])
    return joints, poids


def _bras_de(r):
    return next(a for a in r["epreuve_de_pose"]["par_articulation"] if a["articulation"] == "bras")


def test_un_pan_fondu_au_bras_hors_de_sa_capsule_suit_le_moins_profond_de_ce_qu_il_touche(tmp_path):
    """Loi des capsules : un pan cousu au dos et au bras, qui pend loin de la capsule du bras (ETENDUE fois son
    rayon intérieur), ne doit plus être dominé par le bras ; il suit d'un seul tenant le moins profond des os qu'il
    touche (le torse), et l'étirement sous la rotation du bras baisse par rapport à la loi « conforme_rattachee »."""
    sommets, faces, cape = _torse_bras_cape()
    joints, poids = _poids_les_plus_proches(sommets, CAPE_ARTICULATIONS)
    source = _ecrire_glb(tmp_path / "cape.glb", sommets, faces, joints, poids, CAPE_ARTICULATIONS)
    mesures = {}
    for loi in ("conforme_rattachee", "conforme_capsules"):
        # Les poids de la LOI sont lus dans le dossier des candidats, que le remplacement soit accepté ou non : la
        # garde par contrôle (tour 2) refuse la rattachée ici (effondrés 0,02 → 3,07 fois le seuil), et ce test
        # porte sur ce que chaque loi calcule, pas sur l'acceptation.
        dossier = tmp_path / ("candidats_" + loi)
        rapport = poids_de_peau.recalculer(source, tmp_path / ("cape.%s.glb" % loi), candidats=((loi, None),),
                                           dossier_candidats=dossier)
        sortie = dossier / ("cape.%s.glb" % loi)
        assert sortie.exists(), rapport.get("motif")
        j, w = _poids_lus(sortie)
        dominant = j[np.arange(len(j)), np.argmax(w, axis=1)]
        bras = _bras_de(rig.mesurer(sortie))
        mesures[loi] = {"p99": bras["etirement"]["p99"], "retournes": bras["part_triangles_retournes"],
                        "dominant": dominant}
    a_distance = cape & (poids_de_peau._distance_segment(sommets, np.array(CAPE_ARTICULATIONS[2][2]),
                                                         np.array(CAPE_ARTICULATIONS[3][2])) > 0.3)
    # Avant : la loi rattachée laisse une part du pan lointain au bras (ou à son enfant), loin de sa capsule.
    assert np.isin(mesures["conforme_rattachee"]["dominant"][a_distance], [2, 3]).mean() > 0.1
    # Après : tout le pan lointain suit le torse, le moins profond des os qu'il touche.
    assert (mesures["conforme_capsules"]["dominant"][a_distance] == 1).all()
    assert mesures["conforme_capsules"]["p99"] < mesures["conforme_rattachee"]["p99"]
    assert mesures["conforme_capsules"]["retournes"] < 0.5 * mesures["conforme_rattachee"]["retournes"]


def test_la_bande_harmonique_adoucit_un_saut_entre_os_non_contigus_et_ne_touche_rien_d_autre():
    """Réponse connue sur le tube : deux os frères (ni le même, ni parent-enfant) se partagent le tube en marche
    franche à x = 1. La bande de demi-largeur ETENDUE_DE_LA_TRANSITION × distance au squelette (≈ 2 × 0,2) autour de
    la frontière reçoit la solution harmonique qui raccorde ses deux bords : plus de marche, des poids positifs de
    somme 1, et rien ne bouge hors de la bande (x < 0,5 et x > 1,5). Un saut entre un os et son enfant (contigus)
    n'est pas une frontière : la loi ne fait rien."""
    s, f = _bras()
    s = np.asarray(s, float)
    centres = np.array([(0.0, 0.0, 0.0), (0.5, 0.0, 0.0), (1.5, 0.0, 0.0)])
    parent = np.array([-1, 0, 0])
    prep = poids_de_peau._preparer(s, np.asarray(f), centres, parent, np.ones(3, bool), np.arange(3))
    ordre = list(prep["os"])
    x = s[:, 0]
    marche = np.zeros((len(s), len(ordre)))
    marche[x < 1.0, ordre.index(1)] = 1.0
    marche[x >= 1.0, ordre.index(2)] = 1.0
    nouveau, info = poids_de_peau._bande_harmonique(prep, marche)
    assert nouveau is not None and info["aretes_non_contigues"] > 0
    assert (nouveau >= 0).all() and np.allclose(nouveau.sum(axis=1), 1.0)
    loin = (x < 0.5) | (x > 1.5)
    assert np.array_equal(nouveau[loin], marche[loin])
    a, b = prep["aretes"][:, 0], prep["aretes"][:, 1]
    assert np.abs(marche[a] - marche[b]).max() == 1.0
    assert np.abs(nouveau[a] - nouveau[b]).max() < 0.25
    # Le long du tube, le poids du second frère croît avec x (la solution harmonique est monotone entre ses bords).
    anneau = np.abs(np.linalg.norm(s[:, 1:], axis=1) - RAYON) < 1e-6
    xs, w2 = x[anneau], nouveau[anneau, ordre.index(2)]
    rang = np.argsort(xs, kind="stable")
    assert (np.diff(w2[rang]) >= -1e-9).all()
    # Os et enfant (contigus) : aucune frontière, rien à faire.
    contigu = np.zeros_like(marche)
    contigu[x < 1.0, ordre.index(0)] = 1.0
    contigu[x >= 1.0, ordre.index(1)] = 1.0
    rien, info = poids_de_peau._bande_harmonique(prep, contigu)
    assert rien is None and info["aretes_non_contigues"] == 0
