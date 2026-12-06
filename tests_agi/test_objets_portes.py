"""Objets portés (« support pour une enceinte de 4 kg ») et lois du corpus réel du 06/12/2026.

Run réel (Qwen3.8-27B, Colab A100) : le support mural sortait « conforme » avec deux plaques vissées et rien pour porter
l'enceinte. Loi : l'objet porté nommé par la demande doit être déclaré (pièce ou charge) et réellement porté (appui
mesuré sur la matière, ou liaison), sinon l'écart revient avec une enveloppe chiffrée.
Autres lois du même run vérifiées ici sur les lectures réelles : position sans référence prise de la liaison, décalage
écrit en nombre ou en objet, tablettes « dedans » un montant posées entre les deux montants, liaison portée par un
tiers retirée, entretoises d'un motif polaire réparties, nombre de vis de la demande porté par la liaison ou les trous.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import (decomposer_contenants, developper_motifs, normaliser,  # noqa: E402
                                              placer)
from application.engineering_assembly_pipeline import verifier_fidele  # noqa: E402
from application.engineering_objets_portes import enveloppe_hypothese, objets_portes  # noqa: E402

CORPUS = json.loads((RACINE / "tests_agi" / "fixtures" / "corpus_fidelite.json").read_text(encoding="utf-8"))
DEMANDE_SUPPORT = "un support mural en acier pour une enceinte de 4 kg, fixé au mur par deux vis"


def _sujet(sid):
    return next(s for s in CORPUS["sujets"] if s["id"] == sid)


def _lecture(sid, lid="colab_0612_tour1"):
    return copy.deepcopy(next(l["lecture"] for l in _sujet(sid)["lectures"] if l["id"] == lid))


@pytest.mark.parametrize("demande,objet,masse", [
    (DEMANDE_SUPPORT, "enceinte", 4.0),
    ("un étui pour téléphone en PLA", "telephone", None),
    ("un socle de lampe en bois", "lampe", None),
    ("une voiture avec un support de batterie", "batterie", None),
])
def test_objet_porte_lu_dans_la_demande(demande, objet, masse):
    o = objets_portes(demande)
    assert o and o[0]["objet"] == objet and o[0]["masse_kg"] == masse


def test_rien_a_porter_sans_role():
    assert objets_portes("une table en bois de 120 × 70 cm avec quatre pieds vissés sous le plateau") == []
    assert objets_portes("une boîte en bois avec un couvercle à charnière et un loquet") == []


def test_support_reel_sans_enceinte_est_refuse_avec_enveloppe_chiffree():
    ecart = verifier_fidele(DEMANDE_SUPPORT)(_lecture("support_mural"))
    env = enveloppe_hypothese(4.0)
    assert ecart and "« enceinte »" in ecart and f"{env[0]} × {env[1]}" in ecart


def test_support_qui_porte_l_enceinte_est_conforme():
    lec = {"titre": "support", "pieces": [
        {"id": "plaque_murale", "forme": "plaque", "dimensions_mm": [200, 4, 120], "matiere": "acier",
         "trous_existants": {"vis": "M6", "entraxe_mm": 80, "nombre": 2}},
        {"id": "tablette", "forme": "plaque", "dimensions_mm": [200, 190, 4], "matiere": "acier",
         "position": {"par_rapport_a": "plaque_murale", "cote": "avant", "alignement": {"z": "max"}}},
        {"id": "enceinte", "forme": "bloc", "dimensions_mm": [179, 179, 250], "origine": "achete", "masse_kg": 4,
         "position": {"par_rapport_a": "tablette", "cote": "dessus"}}],
        "liaisons": [{"entre": ["plaque_murale", "tablette"], "type": "soudure"},
                     {"entre": ["tablette", "enceinte"], "type": "sangle"}]}
    assert verifier_fidele(DEMANDE_SUPPORT)(lec) is None
    sans_tablette = copy.deepcopy(lec)
    sans_tablette["pieces"][2]["position"] = {"par_rapport_a": "plaque_murale", "cote": "avant"}
    sans_tablette["pieces"].pop(1)
    sans_tablette["liaisons"] = []        # posée devant la plaque, rien ne la porte ni ne la tient
    ecart = verifier_fidele(DEMANDE_SUPPORT)(sans_tablette) or ""
    assert "enceinte" in ecart


def test_position_sans_reference_prise_de_la_liaison():
    g = normaliser(_lecture("boite_charniere"))
    pos = {p["id"]: p.get("position") or {} for p in g["pieces"]}
    assert pos["couvercle"]["par_rapport_a"] == "coffre"


def test_etagere_reelle_conforme_au_premier_tour():
    assert verifier_fidele(_sujet("etagere")["demande"])(_lecture("etagere")) is None


def test_entretoises_d_un_motif_polaire_reparties():
    d: list = []
    g = decomposer_contenants(developper_motifs(normaliser(_lecture("boitier_electronique")), d), d)
    pieces = placer(g, d)
    centres = {(round(float(p.centre[0])), round(float(p.centre[1])))
               for p in pieces.values() if (p.base_id or p.id) == "entretoise_1"}
    assert len(centres) == 4


def test_nombre_de_vis_porte_par_les_trous_de_fixation():
    ecart = verifier_fidele(DEMANDE_SUPPORT)(_lecture("support_mural")) or ""
    assert "exemplaire(s) identique(s)" not in ecart
