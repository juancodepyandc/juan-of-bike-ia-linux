"""La conception d'assemblage survit à une carte graphique pleine : elle fait de la place et recommence une fois."""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
sys.path.insert(0, str(RACINE / "application" / "python-services"))

from application import engineering_requirements as exigences  # noqa: E402
import memoire_gpu  # noqa: E402

MANQUE = b'{"error":"an error was encountered while running the model: CUDA error: out of memory\\nCUDA error"}'


class _Reponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _erreur(code: int, corps: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://ollama/api/chat", code, "erreur", {}, io.BytesIO(corps))


@pytest.fixture()
def serveur(monkeypatch):
    """Un faux serveur de modèles : une file de réponses, et le compte des libérations de mémoire."""
    etat = {"reponses": [], "appels": 0, "liberations": 0}

    def ouvrir(requete, timeout=None):
        etat["appels"] += 1
        suivante = etat["reponses"].pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return _Reponse(json.dumps({"message": {"content": suivante}}).encode("utf-8"))

    def faire_place(*a, **k):
        etat["liberations"] += 1
        return {"apres_mo": 15000.0, "suffisant": True}

    monkeypatch.setattr(exigences.urllib.request, "urlopen", ouvrir)
    monkeypatch.setattr(memoire_gpu, "faire_place", faire_place)
    return etat


def test_un_manque_de_memoire_fait_de_la_place_puis_reussit(serveur):
    serveur["reponses"] = [_erreur(500, MANQUE), '{"assemblage": false}']
    assert exigences._interroger("modele", [{"role": "user", "content": "x"}]) == '{"assemblage": false}'
    assert serveur["liberations"] == 1 and serveur["appels"] == 2


def test_un_second_manque_de_memoire_est_rapporte_tel_quel(serveur):
    serveur["reponses"] = [_erreur(500, MANQUE), _erreur(500, MANQUE)]
    with pytest.raises(RuntimeError, match="out of memory"):
        exigences._interroger("modele", [{"role": "user", "content": "x"}])
    assert serveur["liberations"] == 1 and serveur["appels"] == 2      # une seule reprise, jamais une boucle


def test_une_autre_erreur_ne_declenche_aucune_liberation(serveur):
    serveur["reponses"] = [_erreur(404, b'{"error":"model not found"}')]
    with pytest.raises(RuntimeError, match="404"):
        exigences._interroger("modele", [{"role": "user", "content": "x"}])
    assert serveur["liberations"] == 0


def test_la_place_est_faite_pour_le_modele_vise_sans_le_decharger_s_il_est_deja_la(monkeypatch):
    vu = {}
    monkeypatch.setattr(exigences, "_modeles", lambda: ({"grand": 17.0, "petit": 5.0}, {"grand"}))
    monkeypatch.setattr(exigences, "PREFERENCES", ("grand", "petit"))
    monkeypatch.setattr(memoire_gpu, "faire_place", lambda besoin, garder=(), dire=None: vu.update(besoin=besoin, garder=list(garder)) or {})
    exigences.faire_place_pour()
    assert vu == {"besoin": 17.0 * 1024, "garder": ["grand"]}
    monkeypatch.setattr(exigences, "_modeles", lambda: ({"petit": 5.0}, set()))
    exigences.faire_place_pour("grand")                                   # le modèle préféré n'est pas installé
    assert vu == {"besoin": 5.0 * 1024, "garder": []}
    monkeypatch.setattr(exigences, "_modeles", lambda: ({}, set()))
    assert exigences.faire_place_pour() is None                           # rien d'installé : rien à faire
