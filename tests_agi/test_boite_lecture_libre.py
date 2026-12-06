"""Boîte à charnière et loquet, lue dans le style libre du modèle local, sans modèle (rejeu de lectures écrites).

Lois générales exercées, sans valeur propre à la boîte :
- vocabulaire des fermetures : loquet, fermoir, verrou, moraillon, grenouillère, crochet = fermeture VISIBLE ;
  aimants seulement pour une fermeture invisible ou cachée ;
- loquet posé en façade à cheval sur le joint, à l'opposé de la charnière, libre une fois défait ;
- composant plat du commerce posé contre un flanc : appliqué contre la face ;
- pièce reliée à deux pièces qui se touchent : posée à cheval sur leur joint.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import (boite_englobante, decomposer_contenants, developper_motifs,  # noqa: E402
                                              normaliser, placer)
from application.engineering_assembly_pipeline import concevoir, verifier_fidele  # noqa: E402

DONNEES = json.loads((Path(__file__).parent / "fixtures" / "lecture_libre_boite_variantes.json").read_text(encoding="utf-8"))
DEMANDE, LECTURES = DONNEES["demande"], DONNEES["lectures"]


@pytest.mark.parametrize("nom", ["libre", "panneaux"])
def test_lecture_libre_acceptee(nom):
    assert verifier_fidele(DEMANDE)(copy.deepcopy(LECTURES[nom])) is None


def test_loquet_lu_comme_fermeture_visible():
    g = normaliser(copy.deepcopy(LECTURES["libre"]))
    assert [l["type"] for l in g["liaisons"]] == ["charniere", "loquet"]
    assert all(l["demontable"] for l in g["liaisons"] if l["type"] == "loquet")


@pytest.mark.parametrize("mot, attendu", [
    ("moraillon", ("loquet", "moraillon")), ("grenouillère", ("loquet", "grenouillere")),
    ("crochet", ("loquet", "crochet")), ("fermoir", ("loquet", None)), ("verrou", ("loquet", None)),
    ("fermeture invisible", ("aimant", None)), ("fermeture cachée", ("aimant", None)), ("agrafe", ("clip", None))])
def test_vocabulaire_des_fermetures(mot, attendu):
    """Un loquet nommé est visible ; seule une fermeture dite invisible ou cachée devient des aimants."""
    lecture = copy.deepcopy(LECTURES["libre"])
    lecture["liaisons"][1]["type"] = mot
    l = normaliser(lecture)["liaisons"][1]
    assert (l["type"], l.get("variante")) == attendu


def test_loquet_pose_a_l_oppose_de_la_charniere():
    from application.engineering_assembly_pipeline import fermetures_sans_outil
    lecture = copy.deepcopy(LECTURES["libre"])
    lecture["liaisons"][0]["bord"] = "gauche"
    lecture["liaisons"][1].pop("bord", None)
    decisions: list = []
    g = fermetures_sans_outil(normaliser(lecture), decisions)
    assert g["liaisons"][1]["bord"] == "droite"
    assert "loquet posé côté droite" in json.dumps(decisions, ensure_ascii=False)


def _boite_placee():
    from application.engineering_assembly_pipeline import fermetures_sans_outil
    decisions: list = []
    g = fermetures_sans_outil(decomposer_contenants(developper_motifs(normaliser(copy.deepcopy(LECTURES["libre"])),
                                                                      decisions), decisions), decisions)
    return g, placer(g, decisions)


@pytest.mark.parametrize("variante", ["moraillon", "grenouillere", "crochet"])
def test_loquet_visible_a_cheval_et_libre_une_fois_defait(variante):
    """Chaque variante : pièces d'un seul tenant, posées en façade avant à cheval sur le joint caisse/couvercle,
    vis du commerce, organe pivotant libre sur sa course et défait VERS L'EXTÉRIEUR (hors du volume de la boîte)."""
    from application import engineering_standards as normes
    from application.engineering_mates import generer
    g, pieces = _boite_placee()
    liaison = dict(next(l for l in g["liaisons"] if l["type"] == "loquet"), variante=variante)
    [r] = generer(liaison, pieces)
    assert r.type == "loquet" and r.calculs["variante"] == variante and r.calculs["course_libre"]
    assert r.calculs["taille_mm"] in normes.LOQUETS[variante]
    joint = boite_englobante(pieces["couvercle"].solide)[0][2]
    avant = boite_englobante(pieces["caisse_avant"].solide)[0][1]
    organes = [q for q in r.quincaillerie if (q.article or {}).get("norme") == "loquet"]
    vis = [q for q in r.quincaillerie if (q.article or {}).get("norme") in ("DIN 7997", "ISO 10642")]
    assert len(organes) == 4 and len(vis) == 4
    for q in organes + vis:
        assert len(q.solide.decompose()) == 1, q.id
        assert normes.verifier_quincaillerie(q.article) == [], q.article
    zmin = min(boite_englobante(q.solide)[0][2] for q in organes)
    zmax = max(boite_englobante(q.solide)[1][2] for q in organes)
    assert zmin < joint < zmax                                        # à cheval sur le joint
    assert all(boite_englobante(q.solide)[1][1] <= avant + 1e-6 for q in organes)   # en façade avant
    [pivot] = [q for q in organes if q.pose_defaite is not None]
    ferme, defait = boite_englobante(pivot.solide), boite_englobante(pivot.pose_defaite)
    assert defait[0][1] < ferme[0][1] - 5.0                           # défait, il s'écarte de la façade


def test_boite_libre_concue_conforme(tmp_path):
    rapport = concevoir(copy.deepcopy(LECTURES["libre"]), tmp_path, demande=DEMANDE, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    decisions = json.dumps(rapport["decisions"], ensure_ascii=False)
    assert "charnière(s)" in decisions and "moraillon" in decisions
    # le balayage d'ouverture a tourné avec la patte défaite et n'a rien heurté
    assert rapport["controles"]["volumes_balayes"]["ok"] and rapport["controles"]["cinematique"]["ok"]
    assert "moraillon" in json.dumps(rapport["nomenclature"], ensure_ascii=False)
    # l'animation défait la patte (rotation autour de sa broche) AVANT d'ouvrir le couvercle, et la referme après
    chrono = rapport["chronologie_animation"]
    assert chrono["loquets_defaits_a_s"] < min(chrono["ouvert_a_s"].values())
    doc, binaire = _lire_glb(Path(rapport["fichiers"]["assemblage"]))
    [i_patte] = [i for i, n in enumerate(doc["nodes"]) if n.get("name", "").endswith("_patte") and "broche" not in n["name"]]
    [canal] = [c for c in doc["animations"][0]["channels"]
               if c["target"] == {"node": i_patte, "path": "rotation"}]
    ech = doc["animations"][0]["samplers"][canal["sampler"]]
    temps = _accesseur(doc, binaire, ech["input"])
    quats = _accesseur(doc, binaire, ech["output"])
    angles = 2.0 * np.degrees(np.arccos(np.clip(np.abs(quats[:, 3]), 0.0, 1.0)))
    k_ouvert = int(np.argmin(np.abs(temps - min(chrono["ouvert_a_s"].values()))))
    assert angles[0] == pytest.approx(0.0, abs=1e-3) and angles[-1] == pytest.approx(0.0, abs=1e-3)
    assert angles.max() == pytest.approx(110.0, abs=0.1) and angles[k_ouvert] == pytest.approx(110.0, abs=0.1)
    assert np.any(np.abs(doc["nodes"][i_patte].get("translation", [0, 0, 0])) > 1e-4)   # origine sur la broche


def _lire_glb(chemin: Path):
    import struct
    raw = chemin.read_bytes()
    n_js = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + n_js])
    return doc, raw[20 + n_js + 8:]


def _accesseur(doc, binaire, i):
    acc = doc["accessors"][i]
    vue = doc["bufferViews"][acc["bufferView"]]
    n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    debut = vue.get("byteOffset", 0) + acc.get("byteOffset", 0)
    v = np.frombuffer(binaire, dtype=np.float32, count=acc["count"] * n, offset=debut)
    return v.reshape(-1, n) if n > 1 else v


def test_composants_achetes_a_cheval_sur_le_joint():
    """Charnières plates et loquet achetés, posés contre un flanc de la caisse : appliqués contre la face et
    centrés sur le joint caisse/couvercle, ils touchent les deux pièces qu'ils relient."""
    decisions: list = []
    g = decomposer_contenants(developper_motifs(normaliser(copy.deepcopy(LECTURES["achats"])), decisions), decisions)
    pieces = placer(g, decisions)
    joint = boite_englobante(pieces["couvercle"].solide)[0][2]
    for pid in ("charniere_1", "charniere_2", "loquet"):
        b = boite_englobante(pieces[pid].solide)
        assert b[0][2] < joint < b[1][2], pid
    for pid in ("charniere_1", "charniere_2"):
        b = boite_englobante(pieces[pid].solide)
        assert b[1][1] - b[0][1] == pytest.approx(2.0)          # épaisseur selon la normale de la face arrière
    texte = json.dumps(decisions, ensure_ascii=False)
    assert texte.count("à cheval sur le joint") == 3 and texte.count("appliquée contre la face") == 2
