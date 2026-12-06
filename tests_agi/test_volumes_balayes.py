"""Pièces tournantes : le volume balayé (cylindre de révolution, jeu radial compris) reste libre.

Règle générale, sans valeur propre à un objet : jeu radial = max(3 mm, R/10). Une couronne de bras s'allonge
jusqu'à ce que ses n disques tiennent ; un écartement fixé par la lecture fait choisir le plus grand diamètre du
commerce qui laisse le jeu ; ce qui reste impossible revient au modèle avec un écart chiffré.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

sys.path.insert(0, str(Path(__file__).parent))
from test_assemblage_premier_passage import _drone  # noqa: E402

from application.engineering_assembly import conflits_de_rotors  # noqa: E402
from application.engineering_assembly_pipeline import calculer, verifier_constructible  # noqa: E402
from application.engineering_composants import jeu_rotor, taille_imposee  # noqa: E402

TOURS = json.loads((Path(__file__).parent / "fixtures" / "lecture_libre_drone_qwen27b.json").read_text(encoding="utf-8"))["tours"]


def _avec_helices(ex: dict, diametre: float) -> dict:
    ex = copy.deepcopy(ex)
    ex["pieces"].append({"id": "helice", "nom": "Hélice", "fonction": "poussée", "quantite": 4, "forme": "cylindre",
                         "dimensions_mm": [diametre, 8], "origine": "achete", "categorie": "helice",
                         "position": {"par_rapport_a": "moteur", "cote": "dessus"}})
    return ex


def test_jeu_est_une_regle_de_conception():
    assert jeu_rotor(20) == 3.0 and jeu_rotor(254) == pytest.approx(12.7)


def test_couronne_de_bras_allongee_pour_que_les_disques_tiennent():
    """Hélices 10 pouces sur une croix de bras trop courts : bras allongés, aucun recouvrement, contrôle vert."""
    c = calculer(_avec_helices(_drone(batterie=None), 254.0))
    assert any("allongées" in d["decision"] for d in c["decisions"])
    assert not conflits_de_rotors(c["pieces"])
    assert c["controles"]["volumes_balayes"]["ok"], c["controles"]["volumes_balayes"]
    helices = [p for p in c["pieces"].values() if p.categorie == "helice"]
    assert len(helices) == 4 and all(p.dims[0] == 254.0 for p in helices)      # diamètre gardé
    d_min = min(math.dist(a.centre[:2], b.centre[:2]) for a in helices for b in helices if a is not b)
    assert d_min >= 254.0 + jeu_rotor(254.0) - 1e-6


def _cadre_en_h(ex: dict) -> dict:
    """Le cadre en H du run réel n° 2, écartement imposé : chaque bras garde l'orientation de la normale de son flanc
    (« orientation_deg » écrite). Sans orientation, des bras rayonnants contre les flancs forment une couronne
    régulière en X (couronnes_rayonnantes) et la loi des rotors les allonge : il n'y aurait plus d'écartement fixé."""
    ex = copy.deepcopy(ex)
    for p in ex["pieces"]:
        pos = p.get("position") or {}
        if isinstance(pos.get("radial"), dict) and pos.get("cote") in ("gauche", "droite"):
            pos["orientation_deg"] = 180 if pos["cote"] == "gauche" else 0
    return ex


def _sans_taille(ex: dict) -> dict:
    ex = copy.deepcopy(ex)
    for p in ex["pieces"]:
        p.pop("reference", None)
    return ex


def test_ecartement_fixe_par_la_lecture_donne_le_diametre_du_commerce():
    """Cadre en H du run réel n° 2, sans taille fixée : axes à 100 mm, hélices de 100 mm → 3,5 pouces, et la
    réduction est écrite comme une hypothèse (décision et hypothèses du graphe)."""
    c = calculer(_sans_taille(_cadre_en_h(TOURS[4])))
    assert any(d.get("hypothese") and "hypothèse : diamètre ramené" in d["decision"] for d in c["decisions"])
    assert any("diamètre ramené" in h for h in c["graphe"]["hypotheses"])
    assert c["controles"]["volumes_balayes"]["ok"]
    assert {round(p.dims[0], 1) for p in c["pieces"].values() if p.categorie == "helice"} == {88.9}


@pytest.mark.parametrize("texte,attendu", [
    ("un drone avec quatre hélices 5045", "5045"),
    ("un drone, quatre hélices de 5 pouces et une batterie", "5 pouces"),
    ("quatre hélices Ø127 sur les moteurs", "o127"),
    ("quatre moteurs 2306 et leurs hélices", None),
    ("quatre hélices tripales et une batterie de 1500 mAh", None),
])
def test_taille_fixee_lue_dans_la_demande(texte, attendu):
    assert taille_imposee("helice", texte) == attendu


@pytest.mark.parametrize("ex,demande", [
    (_cadre_en_h(TOURS[4]), ""),                                           # désignation lue : « 10x4.5 »
    (_sans_taille(_cadre_en_h(TOURS[4])), "un quadrirotor avec des hélices de 4 pouces"),  # chiffre dans la demande
])
def test_taille_fixee_gardee_et_ecart_renvoye(ex, demande):
    """Une taille fixée (désignation lue ou chiffre de la demande) n'est jamais réduite par le moteur : le
    diamètre reste, et l'écart chiffré revient au modèle pour qu'il écarte les supports."""
    ex = dict(copy.deepcopy(ex), _demande=demande) if demande else copy.deepcopy(ex)
    c = calculer(copy.deepcopy(ex))
    assert not any("diamètre ramené" in d["decision"] for d in c["decisions"])
    assert any("diamètre gardé" in d["decision"] for d in c["decisions"])
    # désignation seule : elle fait foi (254 mm, tailles_des_designations) ; chiffre de la demande : 100 mm lus gardés
    attendu = {100.0} if demande else {254.0}
    assert {round(p.dims[0], 1) for p in c["pieces"].values() if p.categorie == "helice"} == attendu
    assert not c["controles"]["volumes_balayes"]["ok"]
    message = verifier_constructible(ex)
    assert message and "est gardée : écarte leurs supports" in message and "réduis le diamètre" not in message


def test_recouvrement_impossible_revient_au_modele_avec_un_ecart_chiffre():
    """Deux hélices distinctes sur deux moteurs collés : ni couronne ni taille du commerce, l'écart est renvoyé."""
    ex = {"titre": "Banc", "procede": "usinage_cnc", "matiere": "aluminium",
          "pieces": [{"id": "plaque", "nom": "Plaque", "fonction": "porter", "quantite": 1, "forme": "plaque",
                      "dimensions_mm": [200, 80, 6], "origine": "fabrique"},
                     {"id": "moteur_a", "nom": "Moteur A", "fonction": "propulsion", "forme": "cylindre",
                      "dimensions_mm": [28, 25], "origine": "achete", "categorie": "moteur_brushless",
                      "position": {"par_rapport_a": "plaque", "cote": "dessus", "decalage_mm": [-20, 0, 0]}},
                     {"id": "moteur_b", "nom": "Moteur B", "fonction": "propulsion", "forme": "cylindre",
                      "dimensions_mm": [28, 25], "origine": "achete", "categorie": "moteur_brushless",
                      "position": {"par_rapport_a": "plaque", "cote": "dessus", "decalage_mm": [20, 0, 0]}},
                     {"id": "helice_a", "nom": "Hélice A", "fonction": "poussée", "forme": "cylindre",
                      "dimensions_mm": [127, 8], "origine": "achete", "categorie": "helice",
                      "position": {"par_rapport_a": "moteur_a", "cote": "dessus"}},
                     {"id": "helice_b", "nom": "Hélice B", "fonction": "poussée", "forme": "cylindre",
                      "dimensions_mm": [127, 8], "origine": "achete", "categorie": "helice",
                      "position": {"par_rapport_a": "moteur_b", "cote": "dessus"}}],
          "liaisons": [{"entre": ["moteur_a", "plaque"], "type": "vis"}, {"entre": ["moteur_b", "plaque"], "type": "vis"}],
          "fonctions": [], "hypotheses": []}
    message = verifier_constructible(ex)
    assert message and "volumes balayés de helice_a et helice_b" in message and "réduis le diamètre" in message
