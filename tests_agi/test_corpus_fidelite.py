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

CORPUS = json.loads(corpus_script.CORPUS.read_text(encoding="utf-8"))
REFERENCE = json.loads(corpus_script.REFERENCE.read_text(encoding="utf-8"))
REFERENCE_PHYSIQUE = (json.loads(corpus_script.REFERENCE_PHYSIQUE.read_text(encoding="utf-8"))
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


def _sujet(id_sujet: str) -> dict:
    return next(s for s in CORPUS["sujets"] if s["id"] == id_sujet)


def _placer(id_sujet: str, id_lecture: str):
    from application.engineering_assembly import decomposer_contenants, developper_motifs, normaliser, placer
    lecture = copy.deepcopy(next(l["lecture"] for l in _sujet(id_sujet)["lectures"] if l["id"] == id_lecture))
    d: list = []
    return placer(decomposer_contenants(developper_motifs(normaliser(lecture), d), d), d), d


def test_motif_qui_sort_de_sa_reference_devient_les_quatre_coins():
    """Passe réelle 27B du 06/12 (consigne), tour 1 : 4 pieds en motif linéaire dont le premier est aligné sur un coin de
    la ceinture ; le pas écrit sortait de la pièce. Les images symétriques du premier exemplaire, toutes dedans, sont
    retenues (décision tracée comme hypothèse) : quatre pieds aux quatre coins, et la lecture est conforme."""
    pieces, d = _placer("table", "consigne_0612_tour1")
    pieds = sorted((round(float(p.centre[0])), round(float(p.centre[1]))) for p in pieces.values() if p.base_id == "pied")
    assert len(pieds) == 4 and len({x for x, _ in pieds}) == 2 and len({y for _, y in pieds}) == 2
    assert any("aux coins de" in x["decision"] and x.get("hypothese") for x in d)
    from application.engineering_assembly_pipeline import verifier_fidele
    lecture = copy.deepcopy(next(l["lecture"] for l in _sujet("table")["lectures"] if l["id"] == "consigne_0612_tour1"))
    assert verifier_fidele(_sujet("table")["demande"])(lecture) is None


@pytest.mark.parametrize("id_lecture", ["ref_0612_tour1", "consigne_0612_tour1"])
def test_chaine_de_cotes_retire_l_epaisseur_du_voisin(id_lecture):
    """Passes réelles 27B du 06/12 : la tablette posée « à droite » d'un montant de 15 mm avec un écart égal à sa
    distance au montant voisin compte l'épaisseur traversée une seule fois : tablettes entre les montants, conforme."""
    from application.engineering_assembly_pipeline import verifier_fidele
    lecture = copy.deepcopy(next(l["lecture"] for l in _sujet("etagere")["lectures"] if l["id"] == id_lecture))
    assert verifier_fidele(_sujet("etagere")["demande"])(lecture) is None


def test_chaine_ne_passe_pas_par_un_exemplaire_repete():
    """Passe réelle 27B du 06/12 (main) : la ceinture, sans motif, ne se chaîne pas sur pied_1 (exemplaire d'un motif) ;
    elle reste sous le plateau au lieu de descendre au sol."""
    pieces, _ = _placer("table", "ref_0612_tour1")
    plateau, ceinture = pieces["plateau"], pieces["ceinture"]
    bas_plateau = float(plateau.centre[2] - plateau.dims[2] / 2)
    assert abs(float(ceinture.centre[2] + ceinture.dims[2] / 2) - bas_plateau) <= 0.5


@pytest.mark.parametrize("id_lecture", ["ref_0612_tour1", "consigne_0612_tour1", "colab_0612_tour1"])
def test_sangle_autour_du_bac_serre_traverse_la_piece_porteuse(id_lecture):
    """Passes réelles 27B du 06/12 : batterie logée dans un bac à 2 à 5 mm de ses parois, sanglée au bac. Le fond du
    bac n'offre aucune face libre pour les fentes : la boucle embrasse la batterie et le bac, et traverse la pièce sur
    laquelle le bac repose (le châssis). Aucune réalisation de la sangle n'est plus impossible (la lecture colab reste
    refusée pour une autre raison : une tête de vis bombée sous la batterie, dans un fond de 3 mm trop mince pour
    une tête fraisée, l'empêche d'entrer, et la sangle n'est alors jamais posée)."""
    from application.engineering_assembly_pipeline import verifier_fidele
    sujet = _sujet("voiture_rc_10")
    lecture = copy.deepcopy(next(l["lecture"] for l in sujet["lectures"] if l["id"] == id_lecture))
    ecart = verifier_fidele(sujet["demande"])(lecture) or ""
    import re
    assert not re.search(r"liaison sangle entre [^;]*impossible", ecart)


@pytest.mark.parametrize("id_lecture", ["p6e0_t2_tour1", "p6e0_t3_tour1"])
def test_carte_decalee_depuis_le_coin_sur_plots_colles(id_lecture):
    """Passe réelle 27B à 3 tirages (06/12) : carte de 80 × 50 « dedans » un bac de 100 × 70 avec un décalage
    [10, 10] et collée au fond, « sur entretoises » non déclarées, à 10 mm de hauteur.
    - Lu depuis le centre, le décalage la mettait dans la paroi ; lu depuis le coin du bac, elle y tient entière et
      centrée (hypothèse tracée).
    - Le collage à 10 mm d'écart se fait sur des plots venus du bac imprimé (hypothèse tracée).
    Les bossages d'angle des vis du couvercle trouvent alors leur place : lecture conforme."""
    from application.engineering_assembly_pipeline import calculer, verifier_fidele
    sujet = _sujet("boitier_electronique")
    lecture = copy.deepcopy(next(l["lecture"] for l in sujet["lectures"] if l["id"] == id_lecture))
    assert verifier_fidele(sujet["demande"])(copy.deepcopy(lecture)) is None
    calcul = calculer(lecture, sujet["demande"])
    carte = calcul["pieces"]["carte_electronique"]
    assert abs(float(carte.centre[0])) < 0.5 and abs(float(carte.centre[1])) < 0.5
    hyp = [d["decision"] for d in calcul["decisions"] if d.get("hypothese")]
    assert any("lu depuis le coin" in h for h in hyp) and any("plot(s)" in h for h in hyp)


def test_decalage_sur_un_bras_compte_depuis_le_centre_de_rayonnement():
    """Passe réelle 27B à 3 tirages (06/12), tirage 2 : supports moteur « dessus » chaque bras avec un décalage
    [145, 0], bras au bout à 150 mm du centre du châssis. Ajouté au centre du bras, le décalage posait le support à
    238 mm du centre, hors du bras ; c'est la distance au centre de rayonnement (même mesure que le rayon d'extrémité).
    Supports lus à 145 mm du centre, puis repoussés ensemble par le jeu des hélices Ø254 (189 mm) avec leurs
    bras allongés d'autant : chaque support reste sur son bras, jamais plus près que la cote écrite ; lecture
    conforme."""
    from application.engineering_assembly_pipeline import verifier_fidele
    pieces, d = _placer("drone_quadrirotor", "p6e0_t2_tour1")
    bras = [p for k, p in pieces.items() if (p.base_id or k).startswith("bras_")]
    supports = [p for p in pieces.values() if p.base_id == "support_moteur"]
    assert len(supports) == 4 and len(bras) == 4
    for s in supports:
        rs = math.hypot(float(s.centre[0]), float(s.centre[1]))
        assert rs >= 145 - 0.5
        porteur = [b for b in bras
                   if abs(math.atan2(float(b.centre[1]), float(b.centre[0]))
                          - math.atan2(float(s.centre[1]), float(s.centre[0]))) < 1e-3]
        assert len(porteur) == 1
        rb, lb = math.hypot(float(porteur[0].centre[0]), float(porteur[0].centre[1])), float(max(porteur[0].dims))
        assert rb - lb / 2 <= rs <= rb + lb / 2
    assert any("distance au centre" in x["decision"] and x.get("hypothese") for x in d)
    sujet = _sujet("drone_quadrirotor")
    lecture = copy.deepcopy(next(l["lecture"] for l in sujet["lectures"] if l["id"] == "p6e0_t2_tour1"))
    assert verifier_fidele(sujet["demande"])(lecture) is None
