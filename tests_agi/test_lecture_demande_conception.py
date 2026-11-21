"""La conception d'ingénierie ne s'aiguille que sur des mots de la demande, jamais sur une impression du modèle."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from lecture_demande import lire_demande  # noqa: E402

DEMANDE = "un coffret en bois avec un couvercle fixe par deux charnieres et un fermoir"


def _lecture(**champs):
    base = {"sujet": "un coffret en bois avec un couvercle", "sujet_en": "a wooden box with a lid", "mouvement": "",
            "exemplaires": 1, "corps_articule": False, "conception": False,
            "sujets": [{"nom": None, "nomme": False, "nature": "un coffret", "nature_en": "a box",
                        "clause": "un coffret en bois avec un couvercle", "mouvement": "", "mouvement_en": "",
                        "milieu": {"matiere": None, "relation": None, "justification": ""}}],
            "style": {"texte": "", "cible": None, "justification": ""}}
    base.update(champs)
    return base


def _repondre(*reponses):
    file = list(reponses)
    appels = []

    def interroger(texte):
        appels.append(texte)
        return json.dumps(file.pop(0) if len(file) > 1 else file[0], ensure_ascii=False)
    interroger.appels = appels
    return interroger


def test_une_conception_appuyee_sur_des_mots_de_la_demande_est_retenue():
    lecture = lire_demande(DEMANDE, interroger=_repondre(_lecture(
        conception=True, conception_justification="fixe par deux charnieres et un fermoir")))
    assert lecture["source"] == "llm" and lecture["conception"] is True
    assert lecture["conception_justification"] == "fixe par deux charnieres et un fermoir"


def test_une_conception_sans_justification_est_renvoyee_au_modele_avec_la_regle():
    interroger = _repondre(_lecture(conception=True),
                           _lecture(conception=True, conception_justification="fixe par deux charnieres"))
    lecture = lire_demande(DEMANDE, interroger=interroger)
    assert lecture["conception"] is True and len(interroger.appels) == 2
    assert "conception_justification" in interroger.appels[1]


def test_une_justification_absente_de_la_demande_ne_vaut_rien():
    interroger = _repondre(_lecture(conception=True, conception_justification="pieces usinees et vissees"))
    lecture = lire_demande(DEMANDE, interroger=interroger)
    assert len(interroger.appels) == 2
    # Deux réponses sans appui dans la demande : la conception est écartée, le reste de la lecture est gardé.
    assert lecture["source"] == "llm" and lecture["conception"] is False
    assert lecture["conception_justification"] == "" and "conception_ecartee" in lecture
    assert lecture["sujet"] == "un coffret en bois avec un couvercle"


def test_sans_conception_la_justification_est_vide():
    lecture = lire_demande(DEMANDE, interroger=_repondre(_lecture(conception_justification="un coffret en bois")))
    assert lecture["conception"] is False and lecture["conception_justification"] == ""
    assert "conception_ecartee" not in lecture
