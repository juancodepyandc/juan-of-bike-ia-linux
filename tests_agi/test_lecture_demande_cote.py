"""La cote réelle d'une demande : lue sur ses mots, jamais estimée."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from lecture_demande import lire_demande  # noqa: E402

DEMANDE = "une statuette de heron en laiton, 12 cm de haut"


def _lecture(**champs):
    base = {"sujet": "une statuette de heron en laiton", "sujet_en": "a brass heron statuette", "mouvement": "",
            "exemplaires": 1, "corps_articule": False, "conception": False,
            "sujets": [{"nom": None, "nomme": False, "nature": "une statuette", "nature_en": "a statuette",
                        "clause": "une statuette de heron en laiton", "mouvement": "", "mouvement_en": "",
                        "milieu": {"matiere": None, "relation": None, "justification": ""}}],
            "style": {"texte": "", "cible": None, "justification": ""}}
    base.update(champs)
    return base


def _lire(demande, **champs):
    lecture = _lecture(**champs)
    if "sujet" in champs:                       # une autre demande : la clause du sujet suit
        lecture["sujets"][0]["clause"] = champs["sujet"]
    return lire_demande(demande, interroger=lambda _texte: json.dumps(lecture, ensure_ascii=False))


@pytest.mark.parametrize("cote,attendu", [
    ({"valeur": 12, "unite": "cm", "axe": "hauteur", "justification": "12 cm de haut"}, {"hauteur": 0.12}),
    ({"valeur": "12", "unite": "CM", "axe": "hauteur", "justification": "12 cm de haut"}, {"hauteur": 0.12}),
    ({"valeur": 120, "unite": "mm", "axe": None, "justification": "12 cm"}, {"plus_grande": 0.12}),
])
def test_une_cote_donnee_par_la_demande_est_rendue_en_metres_sur_son_axe(cote, attendu):
    lecture = _lire(DEMANDE, cote=cote)
    assert lecture["source"] == "llm" and lecture["cote_m"] == pytest.approx(attendu)


@pytest.mark.parametrize("cote", [None, {}, {"valeur": None, "unite": None, "axe": None, "justification": ""}])
def test_sans_dimension_dans_la_demande_la_cote_est_absente(cote):
    assert _lire("une statuette de heron en laiton", cote=cote)["cote_m"] is None


@pytest.mark.parametrize("cote", [
    {"valeur": 30, "unite": "cm", "axe": "hauteur", "justification": "environ 30 cm"},     # mots absents de la demande
    {"valeur": 12, "unite": "cm", "axe": "hauteur", "justification": "de haut"},           # aucun chiffre
    {"valeur": 12, "unite": "pouces", "axe": "hauteur", "justification": "12 cm de haut"},
    {"valeur": -3, "unite": "cm", "axe": "hauteur", "justification": "12 cm de haut"},
    {"valeur": 12, "unite": "cm", "axe": "diagonale", "justification": "12 cm de haut"},
])
def test_une_cote_qui_ne_se_prouve_pas_par_les_mots_de_la_demande_est_refusee(cote):
    lecture = _lire(DEMANDE, cote=cote)
    assert lecture["source"] != "llm"          # lecture hors contrat : jamais une cote inventée


def test_les_usages_dits_par_la_demande_sont_lus_et_un_usage_devine_est_ecarte():
    demande = "un porte-cles en forme de hibou, a imprimer en 3D"
    lecture = _lire(demande, sujet="un porte-cles en forme de hibou", usages=[
        {"usage": "impression", "justification": "a imprimer en 3D"},
        {"usage": "jeu", "justification": "pour un jeu video"},          # mots absents de la demande
        {"usage": "sculpture", "justification": "a imprimer en 3D"},     # usage hors de la liste
        {"usage": "impression", "justification": "imprimer"}])           # doublon
    assert lecture["source"] == "llm"
    assert lecture["usages"] == [{"usage": "impression", "justification": "a imprimer en 3D"}]
    assert _lire("une statuette de heron en laiton")["usages"] == []
