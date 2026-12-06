"""Corpus de fidélité : aucune correction ne fait baisser un sujet, et les lois qui l'ont fait monter.

- tailles_des_designations : une hélice « 10x4.5 » écrite à 100 mm prend 254 mm (la désignation fait foi) quand la
  demande ne fixe aucune taille ; une taille de la demande garde l'écart pour le modèle.
- _jeu_des_rotors : deux paires de bras écrites à part autour du même centre forment une couronne de quatre.
- quantites_lues : quatre pièces identiques écrites une à une sont quatre exemplaires.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
sys.path.insert(0, str(RACINE / "scripts" / "evaluation"))

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

import corpus_fidelite_assemblage as corpus_script  # noqa: E402
from application.engineering_assembly_pipeline import calculer, quantites_lues  # noqa: E402
from application.engineering_composants import jeu_rotor  # noqa: E402

CORPUS = json.loads(corpus_script.CORPUS.read_text())
REFERENCE = json.loads(corpus_script.REFERENCE.read_text())
REFERENCE_PHYSIQUE = (json.loads(corpus_script.REFERENCE_PHYSIQUE.read_text())
                      if corpus_script.REFERENCE_PHYSIQUE.exists() else {})


def _lecture(id_lecture: str) -> dict:
    return copy.deepcopy(next(l["lecture"] for s in CORPUS["sujets"] for l in s["lectures"] if l["id"] == id_lecture))


def test_corpus_varie_et_reference_complete():
    ids = {s["id"] for s in CORPUS["sujets"]}
    assert {"drone_quadrirotor", "boite_charniere", "voiture_rc_10", "table", "etagere", "support_mural",
            "pince_charniere", "boitier_electronique"} <= ids
    lectures = {corpus_script.cle(s, l) for s in CORPUS["sujets"] for l in s["lectures"]}
    assert lectures == set(REFERENCE)


def test_aucun_sujet_ne_baisse():
    """Le cliquet : chaque lecture conforme dans la référence l'est encore."""
    resultats = corpus_script.rejouer(CORPUS)
    b = corpus_script.bilan(resultats, REFERENCE, REFERENCE_PHYSIQUE)
    assert not b["regressions"], {k: resultats[k]["ecart"] for k in b["regressions"]}
    reelles = [k for k, r in resultats.items() if r["nature"] == "reelle"]
    assert sum(resultats[k]["conforme_geometrie"] for k in reelles) >= sum(REFERENCE.get(k) is True for k in reelles)
    assert sum(resultats[k]["conforme"] for k in reelles) >= sum(REFERENCE_PHYSIQUE.get(k) is True for k in reelles)


def test_bilan_distingue_defaut_physique_et_regression():
    """Réponse connue : refusée par la seule physique = défaut vu (pas une régression), sauf si la référence physique
    la donnait conforme ; refusée en géométrie alors que la référence la donnait conforme = régression."""
    r = {"a": {"sujet": "s", "nature": "reelle", "conforme": False, "conforme_geometrie": True, "refus_physique": True},
         "b": {"sujet": "s", "nature": "reelle", "conforme": False, "conforme_geometrie": False, "refus_physique": False}}
    assert corpus_script.bilan(r, {"a": True})["regressions"] == []
    assert corpus_script.bilan(r, {"a": True}, {"a": True})["regressions"] == ["a"]
    assert corpus_script.bilan(r, {"b": True})["regressions"] == ["b"]
    assert corpus_script.bilan(r, {})["refus_physiques"] == ["a"]


def test_designation_fait_foi_sans_taille_dans_la_demande():
    c = calculer(_lecture("run2_tour1"))
    helices = [p for p in c["pieces"].values() if p.categorie == "helice"]
    assert helices and {round(p.dims[0], 1) for p in helices} == {254.0}
    assert any(d.get("hypothese") and "pris de sa désignation" in d["decision"] for d in c["decisions"])


def test_taille_de_la_demande_garde_l_ecart():
    """La demande fixe 5 pouces, la lecture écrit 10x4.5 à 100 mm : rien n'est corrigé en silence."""
    from application.engineering_assembly_pipeline import ecarts_de_conception
    ex = dict(_lecture("run2_tour1"), _demande="un drone quadrirotor avec des hélices de 5 pouces")
    c = calculer(ex)
    assert not any("pris de sa désignation" in str(d.get("decision")) for d in c["decisions"])
    assert any("annonce un diamètre" in e for e in ecarts_de_conception(c))


def test_deux_paires_de_bras_forment_une_couronne_de_quatre():
    c = calculer(_lecture("run3_tour1"))
    helices = [p for p in c["pieces"].values() if p.categorie == "helice"]
    assert len(helices) == 4
    D = helices[0].dims[0]
    d_min = min(math.dist(a.centre[:2], b.centre[:2]) for a in helices for b in helices if a is not b)
    assert d_min >= D + jeu_rotor(D) - 1e-6
    assert any("allongées" in str(d.get("decision")) for d in c["decisions"])
    assert c["controles"]["volumes_balayes"]["ok"] and not c["controles"]["interferences"]["collisions"]


def test_pieces_identiques_ecrites_une_a_une_sont_des_exemplaires():
    roue = {"forme": "cylindre", "dimensions_mm": [100, 40], "categorie": "roue", "origine": "achete"}
    ex = {"pieces": [dict(roue, id=f"roue_{i}") for i in range(4)] + [{"id": "chassis", "forme": "plaque",
                                                                        "dimensions_mm": [300, 150, 4]}]}
    assert 4 in quantites_lues(ex)
    ex["pieces"][3]["dimensions_mm"] = [120, 40]
    assert 4 not in quantites_lues(ex) and 3 in quantites_lues(ex)


@pytest.mark.parametrize("demande,attendu", [
    ("un drone et des hélices de 10 pouces", set()),
    ("4 hélices 10\" et 2 batteries", {2, 4}),
    ("quatre moteurs 2306 2400 kv", {4}),
])
def test_taille_en_pouces_n_est_pas_une_quantite(demande, attendu):
    from application.engineering_assembly_pipeline import nombres_d_exemplaires
    assert nombres_d_exemplaires(demande) == attendu


def test_decalage_d_un_motif_polaire_est_son_rayon():
    """Run réel n° 5, tour 1 : « decalage_mm: [100, 100] » et 4 supports en motif polaire à 45°. Le décalage place le
    premier exemplaire, le motif le fait tourner : supports aux quatre coins (±100, ±100) du plateau de 250 mm, et non
    décalés tous du même vecteur (l'un à (208, 208), hors du plateau)."""
    from application.engineering_assembly import decomposer_contenants, developper_motifs, normaliser, placer
    d: list = []
    g = decomposer_contenants(developper_motifs(normaliser(_lecture("run5_tour1")), d), d)
    pieces = placer(g, d)
    coins = sorted((round(float(p.centre[0])), round(float(p.centre[1])))
                   for p in pieces.values() if p.base_id == "support_moteur")
    assert coins == [(-100, -100), (-100, 100), (100, -100), (100, 100)]
    assert any("rayon du motif" in x["decision"] for x in d)
