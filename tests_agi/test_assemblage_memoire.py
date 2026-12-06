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
    etat = {"reponses": [], "appels": 0, "liberations": 0, "corps": []}

    def ouvrir(requete, timeout=None):
        etat["appels"] += 1
        etat["corps"].append(json.loads(requete.data.decode("utf-8")) if getattr(requete, "data", None) else None)
        suivante = etat["reponses"].pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return _Reponse(json.dumps({"message": {"content": suivante}}).encode("utf-8"))

    def faire_place(*a, **k):
        etat["liberations"] += 1
        return {"apres_mo": 15000.0, "suffisant": True}

    monkeypatch.setattr(exigences.urllib.request, "urlopen", ouvrir)
    monkeypatch.setattr(memoire_gpu, "faire_place", faire_place)
    monkeypatch.setattr(exigences, "_REPARTITION_RETENUE", {})
    return etat


def test_un_manque_de_memoire_fait_de_la_place_puis_reussit(serveur):
    serveur["reponses"] = [_erreur(500, MANQUE), '{"assemblage": false}']
    assert exigences._interroger("modele", [{"role": "user", "content": "x"}]) == '{"assemblage": false}'
    assert serveur["liberations"] == 1 and serveur["appels"] == 2


def test_un_second_manque_de_memoire_est_rapporte_tel_quel(serveur, monkeypatch):
    monkeypatch.setattr(exigences, "_couches_sur_carte", lambda modele, essai: None)   # carte ou modèle illisibles
    serveur["reponses"] = [_erreur(500, MANQUE), _erreur(500, MANQUE)]
    with pytest.raises(RuntimeError, match="out of memory"):
        exigences._interroger("modele", [{"role": "user", "content": "x"}])
    assert serveur["liberations"] == 1 and serveur["appels"] == 2      # une seule reprise, jamais une boucle


def test_repartition_trop_juste_reposee_couche_par_couche(serveur, monkeypatch):
    """Carte libérée et manque persistant : la répartition d'Ollama est trop juste. Les couches sont posées
    explicitement (num_gpu), de moins en moins, au plus trois fois."""
    monkeypatch.setattr(exigences, "_couches_sur_carte", lambda modele, essai: [31, 26, 22][essai])
    serveur["reponses"] = [_erreur(500, MANQUE), _erreur(500, MANQUE), _erreur(500, MANQUE), '{"assemblage": true}']
    assert exigences._interroger("modele", [{"role": "user", "content": "x"}]) == '{"assemblage": true}'
    assert [c["options"].get("num_gpu") for c in serveur["corps"]] == [None, None, 31, 26]


def test_repartition_qui_a_marche_reprise_au_tour_suivant(serveur, monkeypatch):
    """Le tour suivant reprend d'emblée les couches qui ont permis la réponse : aucun rechargement en répartition
    automatique, aucun manque de mémoire, aucune libération."""
    monkeypatch.setattr(exigences, "_couches_sur_carte", lambda modele, essai: [31, 26, 22][essai])
    serveur["reponses"] = [_erreur(500, MANQUE), _erreur(500, MANQUE), '{"tour": 1}', '{"tour": 2}']
    assert exigences._interroger("modele", [{"role": "user", "content": "x"}]) == '{"tour": 1}'
    liberations = serveur["liberations"]
    assert exigences._interroger("modele", [{"role": "user", "content": "y"}]) == '{"tour": 2}'
    assert [c["options"].get("num_gpu") for c in serveur["corps"]] == [None, None, 31, 31]
    assert serveur["liberations"] == liberations
    assert exigences._REPARTITION_RETENUE == {"modele": 31}


def test_repartition_bornee_a_trois_essais(serveur, monkeypatch):
    monkeypatch.setattr(exigences, "_couches_sur_carte", lambda modele, essai: 30 - 5 * essai)
    serveur["reponses"] = [_erreur(500, MANQUE) for _ in range(5)]
    with pytest.raises(RuntimeError, match="out of memory"):
        exigences._interroger("modele", [{"role": "user", "content": "x"}])
    assert serveur["appels"] == 5                                           # 1 + reprise + 3 répartitions


def test_couches_sur_carte_selon_la_memoire_libre(monkeypatch):
    monkeypatch.setattr(exigences, "_modeles", lambda: ({"m": 17.0}, set()))
    monkeypatch.setattr(memoire_gpu, "_lire_vram", lambda: {"libre_mo": 12000.0, "total_mo": 16000.0})

    def ouvrir(requete, timeout=None):
        return _Reponse(json.dumps({"model_info": {"qwen.block_count": 64}}).encode("utf-8"))
    monkeypatch.setattr(exigences.urllib.request, "urlopen", ouvrir)
    par_couche = 17.0 * 1024 / 65
    assert exigences._couches_sur_carte("m", 0) == int((12000 - exigences.MARGE_CALCUL_MO) / par_couche)
    assert exigences._couches_sur_carte("m", 1) < exigences._couches_sur_carte("m", 0)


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


def test_format_impose_omet_think_et_garde_le_contexte(serveur):
    """Bug d'Ollama (issues 14645 et 15260) : avec think=false, le schéma est ignoré par un modèle qui raisonne. L'appel
    au schéma imposé omet donc think, et garde le num_ctx de la lecture (sinon le modèle serait rechargé)."""
    serveur["reponses"] = ['{"assemblage": true}']
    exigences._interroger("modele", [{"role": "user", "content": "x"}], format_impose=exigences.SCHEMA_JSON)
    corps = serveur["corps"][0]
    assert corps["format"] == exigences.SCHEMA_JSON and "think" not in corps
    assert corps["options"]["num_ctx"] == 16384


def test_prose_convertie_par_un_appel_au_schema_impose():
    """Réponse en prose : un appel de conversion au schéma imposé la recopie en objet, le tour n'est ni perdu ni
    refait par le modèle de lecture."""
    objet = {"assemblage": False}
    appels, conversions = [], []

    def interroger(messages):
        appels.append(messages)
        return "Je pense que ce n'est pas un assemblage, voici mon explication…"

    def convertir(texte):
        conversions.append(texte)
        return json.dumps(objet)
    journal: list = []
    r = exigences.lire_exigences("un caillou", interroger=interroger, convertir=convertir, reparations=0, journal=journal)
    assert r["ok"] is True and r["assemblage"] is False
    assert len(appels) == 1 and len(conversions) == 1 and "explication" in conversions[0]
    assert journal[0].get("conversion_schema") is True


def test_conversion_ratee_retombe_sur_la_relance():
    reponses = iter(["de la prose", '{"assemblage": false}'])
    r = exigences.lire_exigences("x", interroger=lambda m: next(reponses), convertir=lambda t: "encore de la prose",
                                 reparations=0)
    assert r["ok"] is True and r["assemblage"] is False
