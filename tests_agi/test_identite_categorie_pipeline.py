"""Étape identité du pipeline : un « nom » qui désigne une catégorie rend le sujet générique, sans arrêter la demande.

Banc du 21/11/2026 : « une exploratrice polaire en parka fourrée » avait été lue comme un sujet nommé ; quinze
personnes différentes en parka formaient son « identité », puis chaque référence était refusée contre elles et la
demande échouait au bout de 34 minutes. Ici la chaîne d'identité est simulée : seul ce que le pipeline fait de son
résultat est vérifié.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "application" / "python-services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aurora_3d_pipeline as pipeline  # noqa: E402
import identite_visuelle  # noqa: E402
from test_reference_identite import contrat, dossier, entree, sujet  # noqa: E402


def _etablir(resultat, vu):
    def faux(contrat_recu, cache, journal, **options):
        vu.update(options=options)
        return resultat
    return faux


def _categorie(index, nom):
    e = entree(index, nom, "person", [], etabli=False, raison="des sources indépendantes montrent des individus différents")
    e.update({"categorie": True, "epreuve_des_ancres": "individus_differents"})
    return e


def test_un_nom_qui_est_une_categorie_rend_le_sujet_generique_et_la_demande_continue(tmp_path):
    c = contrat(sujet("randonneuse alpine", "personne", "person", ""))
    vu, audit = {}, []
    with patch.object(identite_visuelle, "etablir", _etablir(dossier(_categorie(0, "randonneuse alpine")), vu)):
        r = pipeline._reference_par_identite(c, "run", tmp_path, "off", audit)
    assert r["ok"] is True and r["generique"] is True and "front_ref" not in r
    # Le sujet ne porte plus de nom : aucune étape suivante ne cherchera une identité à vérifier.
    assert c["sujets"][0]["nomme"] is False and c["sujets"][0]["nom"] is None
    assert c["sujets"][0]["nom_generique"] == "randonneuse alpine"
    etape = next(e for e in audit if e["stage"] == "identite_visuelle")
    assert etape["ok"] is True and etape["sujets"][0]["categorie"] is True
    assert etape["sujets"][0]["epreuve_des_ancres"] == "individus_differents"
    # L'épreuve « même individu » est bien demandée à la chaîne d'identité.
    assert vu["options"].get("meme_individu") is identite_visuelle.meme_individu_par_defaut


def test_une_identite_introuvable_arrete_toujours_la_demande_et_le_dit(tmp_path):
    c = contrat(sujet("Tavik", "une hyène", "hyena", "qui court"))
    introuvable = entree(0, "Tavik", "hyena", [], etabli=False, raison="aucun groupe d'accord parmi 4 découpes")
    introuvable.update({"categorie": False, "epreuve_des_ancres": "non_evaluee"})
    audit = []
    with patch.object(identite_visuelle, "etablir", _etablir(dossier(introuvable), {})):
        r = pipeline._reference_par_identite(c, "run", tmp_path, "off", audit)
    assert r["ok"] is False and r["identite_non_etablie"] is True and "Tavik" in r["error"]
    assert c["sujets"][0]["nomme"] is True and c["sujets"][0]["nom"] == "Tavik"


def test_une_categorie_a_cote_d_une_identite_introuvable_n_excuse_pas_l_introuvable(tmp_path):
    c = contrat(sujet("Tavik", "une hyène", "hyena", "qui court"), sujet("randonneuse alpine", "personne", "person", ""))
    introuvable = entree(0, "Tavik", "hyena", [], etabli=False, raison="accord ambigu")
    introuvable["categorie"] = False
    with patch.object(identite_visuelle, "etablir", _etablir(dossier(introuvable, _categorie(1, "randonneuse alpine")), {})):
        r = pipeline._reference_par_identite(c, "run", tmp_path, "off", [])
    assert r["ok"] is False and r["identite_non_etablie"] is True
    assert "Tavik" in r["error"] and "randonneuse" not in r["error"]


def test_l_epreuve_des_ancres_se_coupe_par_l_environnement(tmp_path, monkeypatch):
    monkeypatch.setenv("AURORA_IDENTITE_EPREUVE", "0")
    c = contrat(sujet("randonneuse alpine", "personne", "person", ""))
    vu = {}
    with patch.object(identite_visuelle, "etablir", _etablir(dossier(_categorie(0, "randonneuse alpine")), vu)):
        pipeline._reference_par_identite(c, "run", tmp_path, "off", [])
    assert "meme_individu" not in vu["options"]
