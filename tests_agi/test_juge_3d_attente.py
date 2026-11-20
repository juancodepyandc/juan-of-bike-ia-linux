"""Forme attendue : jamais supposée, jamais lue dans une liste de mots — la nature du sujet ou une question de géométrie."""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import attente  # noqa: E402


@pytest.fixture()
def reference(tmp_path):
    chemin = tmp_path / "reference.png"
    chemin.write_bytes(b"\x89PNG\r\n\x1a\n")
    return chemin


def test_un_etre_vivant_est_un_volume_sans_interroger_personne(reference):
    def interdit(*_):
        raise AssertionError("la vision n'a pas à être consultée pour un être vivant")

    r = attente.forme_attendue(etre_vivant=True, reference=reference, interroger=interdit)
    assert r["forme"] == "volume" and r["source"] == "nature du sujet"


@pytest.mark.parametrize("reponse,attendu", [
    ({"forme": "coque", "justification": "paroi mince"}, "coque"),
    ({"forme": " Plaque ", "justification": ""}, "plaque"),
    ({"forme": "volume"}, "volume"),
    ({"forme": "sphere"}, "inconnue"),
    ({}, "inconnue"),
    (None, "inconnue"),
])
def test_la_reponse_de_la_vision_est_validee(reference, reponse, attendu):
    r = attente.forme_attendue(etre_vivant=False, reference=reference, interroger=lambda *_: reponse)
    assert r["forme"] == attendu


def test_une_vision_en_panne_ou_une_reference_absente_ne_fabrique_pas_d_attente(reference, tmp_path):
    def en_panne(*_):
        raise ConnectionError("service de vision arrêté")

    assert attente.forme_attendue(etre_vivant=None, reference=reference, interroger=en_panne)["forme"] == "inconnue"
    assert attente.forme_attendue(etre_vivant=None, reference=tmp_path / "absente.png")["forme"] == "inconnue"
    assert attente.forme_attendue(etre_vivant=None, reference=None)["forme"] == "inconnue"


@pytest.mark.parametrize("mesuree,attendue,reconstruire", [
    ("coque", "volume", True), ("plaque", "volume", True), ("coque", "inconnue", True),
    ("coque", "coque", False), ("plaque", "plaque", False), ("coque", "plaque", False),
    ("volume", "volume", False), ("volume", "inconnue", False), (None, "volume", False),
])
def test_table_de_decision(mesuree, attendue, reconstruire):
    assert attente.a_reconstruire_en_volume(mesuree, {"forme": attendue}) is reconstruire


def test_la_question_ne_nomme_aucun_sujet():
    """La question posée à la vision parle de géométrie : aucun exemple d'objet ne vient orienter la réponse."""
    texte = attente.QUESTION.lower()
    for mot in ("masque", "bol", "feuille", "visage", "personne", "statue", "assiette"):
        assert mot not in texte
    assert "sujets" not in inspect.getsource(attente.forme_attendue)
