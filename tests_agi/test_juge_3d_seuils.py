"""Cliquet du juge général : il ne monte que sur une mesure prouvée et ne redescend jamais."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import seuils  # noqa: E402


@pytest.fixture()
def registre(monkeypatch, tmp_path):
    """Un registre propre au test : deux seuils, un plafond et un plancher."""
    monkeypatch.setattr(seuils, "BASE", {})
    monkeypatch.setattr(seuils, "FIXES", set())
    seuils.declarer("defaut_max", "max", 0.10, "plafond d'essai")
    seuils.declarer("qualite_min", "min", 0.50, "plancher d'essai")
    return tmp_path / "cliquet.json"


def test_sans_etat_la_base_s_applique(registre):
    assert seuils.valeur("defaut_max", seuils.lire(registre)) == 0.10
    assert seuils.respecte("defaut_max", 0.10, seuils.lire(registre)) and not seuils.respecte("defaut_max", 0.11, seuils.lire(registre))
    assert seuils.respecte("qualite_min", 0.50, seuils.lire(registre)) and not seuils.respecte("qualite_min", 0.49, seuils.lire(registre))


def test_monter_le_niveau_sans_mesure_est_impossible(registre):
    for _ in range(50):
        assert seuils.resserrer(registre) == []
    assert seuils.lire(registre)["ratchet_level"] == 0


def test_trop_peu_de_livraisons_ne_resserrent_rien(registre):
    for _ in range(seuils.LIVRAISONS_MINIMALES - 1):
        seuils.consigner({"defaut_max": 0.01}, registre)
    assert seuils.resserrer(registre) == []


def test_un_seuil_se_rapproche_du_niveau_prouve_sans_le_depasser(registre):
    mesures = [0.010, 0.012, 0.011, 0.013, 0.009, 0.010, 0.014, 0.012, 0.011, 0.040]
    for m in mesures:
        seuils.consigner({"defaut_max": m, "qualite_min": 0.9}, registre)
    mouvements = seuils.resserrer(registre, maintenant=0)
    par_cle = {m["cle"]: m for m in mouvements}
    plafond = par_cle["defaut_max"]
    assert plafond["avant"] == 0.10 and plafond["niveau_prouve"] < plafond["apres"] < 0.10
    assert plafond["apres"] == pytest.approx(0.10 + 0.5 * (plafond["niveau_prouve"] - 0.10))
    assert all(seuils.respecte("defaut_max", m, seuils.lire(registre)) for m in mesures if m <= plafond["niveau_prouve"])
    plancher = par_cle["qualite_min"]
    assert plancher["avant"] == 0.50 and plancher["apres"] == pytest.approx(0.70)
    etat = seuils.lire(registre)
    assert etat["ratchet_level"] == 2 and len(etat["historique"]) == 2
    assert etat["historique"][0]["livraisons"] == 10


def test_le_cliquet_ne_redescend_jamais(registre):
    for _ in range(10):
        seuils.consigner({"defaut_max": 0.02}, registre)
    seuils.resserrer(registre)
    serre = seuils.valeur("defaut_max", seuils.lire(registre))
    assert serre == pytest.approx(0.06)
    # Des livraisons moins bonnes, mais encore acceptées, ne desserrent rien.
    for _ in range(40):
        seuils.consigner({"defaut_max": serre}, registre)
    seuils.resserrer(registre)
    assert seuils.valeur("defaut_max", seuils.lire(registre)) <= serre
    # Une altération de la copie principale n'affaiblit pas les seuils prouvés.
    attendu = seuils.valeur("defaut_max", seuils.lire(registre))
    etat = json.loads(registre.read_text(encoding="utf-8"))
    etat["seuils"]["defaut_max"] = 5.0
    registre.write_text(json.dumps(etat), encoding="utf-8")
    assert seuils.valeur("defaut_max", seuils.lire(registre)) == attendu


def test_une_mesure_hors_seuil_n_est_jamais_une_preuve(registre):
    for _ in range(20):
        seuils.consigner({"defaut_max": 0.5, "qualite_min": 0.1, "inconnue": 1.0, "defaut_max_nan": float("nan")}, registre)
    etat = seuils.lire(registre)
    assert etat["echantillons"] == {} or all(not v for v in etat["echantillons"].values())
    assert seuils.resserrer(registre) == []


def test_un_fichier_d_etat_illisible_ne_relache_rien(registre):
    registre.write_text("{pas du json", encoding="utf-8")
    with pytest.raises(ValueError, match="seuils non réinitialisés"):
        seuils.consigner({"defaut_max": 0.01}, registre)
    assert registre.read_text(encoding="utf-8") == "{pas du json"


def test_ecrivains_concurrents_et_reprise_apres_ecriture_interrompue(registre, monkeypatch):
    def consigner(_):
        seuils.consigner({"defaut_max": 0.02}, registre)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(consigner, range(16)))
    assert len(seuils.lire(registre)["echantillons"]["defaut_max"]) == 16
    ecrire = seuils._ecrire

    def interrompre_apres_copie(etat, chemin):
        if chemin == registre:
            raise OSError("écriture principale interrompue")
        ecrire(etat, chemin)

    with monkeypatch.context() as m:
        m.setattr(seuils, "_ecrire", interrompre_apres_copie)
        with pytest.raises(OSError, match="interrompue"):
            seuils.resserrer(registre)
    assert seuils.lire(registre)["ratchet_level"] == 1
    assert seuils.valeur("defaut_max", seuils.lire(registre)) == pytest.approx(0.06)
    seuils.consigner({"defaut_max": 0.02}, registre)
    assert seuils.lire(registre)["ratchet_level"] == 1


def test_une_livraison_de_deux_fichiers_ne_compte_qu_une_fois(registre):
    from juge_3d.verdict import consigner_livraison_acceptee

    statique, anime = registre.parent / "statique.glb", registre.parent / "anime.glb"
    statique.write_bytes(b"statique")
    anime.write_bytes(b"anime")
    fichiers = {
        "statique": {"fichier": str(statique), "mesures_retenues": {"defaut_max": 0.03, "qualite_min": 0.75}},
        "anime": {"fichier": str(anime), "mesures_retenues": {"defaut_max": 0.04, "qualite_min": 0.9}},
    }
    assert not consigner_livraison_acceptee({"verdict": "refuse", "fichiers": fichiers}, registre)
    assert consigner_livraison_acceptee({"verdict": "accepte", "fichiers": fichiers}, registre)
    copie = anime.with_name("copie.glb")
    copie.write_bytes(anime.read_bytes())
    fichiers["anime"]["fichier"] = str(copie)
    assert consigner_livraison_acceptee({"verdict": "accepte", "fichiers": fichiers}, registre)
    assert seuils.lire(registre)["echantillons"] == {"defaut_max": [0.04], "qualite_min": [0.75]}


def test_declarer_deux_fois_un_seuil_avec_une_autre_valeur_est_refuse(registre):
    seuils.declarer("defaut_max", "max", 0.10, "même déclaration : admise")
    with pytest.raises(ValueError):
        seuils.declarer("defaut_max", "max", 0.20, "tentative d'assouplissement")
    with pytest.raises(ValueError):
        seuils.declarer("autre", "plus_ou_moins", 1.0, "sens inconnu")


def test_un_seuil_de_definition_ne_bouge_jamais(registre):
    seuils.declarer("fragments_max", "max", 0.0, "définition : aucun fragment", resserrable=False)
    seuils.declarer("contenu_min", "min", 0.33, "dépend du contenu du sujet", resserrable=False)
    for _ in range(30):
        seuils.consigner({"fragments_max": 0.0, "contenu_min": 0.95, "defaut_max": 0.01}, registre)
    mouvements = seuils.resserrer(registre)
    assert [m["cle"] for m in mouvements] == ["defaut_max"]
    etat = seuils.lire(registre)
    assert seuils.valeur("contenu_min", etat) == 0.33 and seuils.valeur("fragments_max", etat) == 0.0
    assert seuils.tableau(etat)["seuils"]["contenu_min"]["resserrable"] is False
    assert seuils.tableau(etat)["seuils"]["defaut_max"]["resserrable"] is True


def test_les_preuves_identifiees_preservent_tous_leurs_echantillons_sans_rejeu(registre):
    for _ in range(8):
        seuils.consigner({"defaut_max": 0.01}, registre)
    seuils.resserrer(registre)
    precedent = seuils.valeur("defaut_max", seuils.lire(registre))

    mesures = [0.01] * 7 + [0.05]
    for i, mesure in enumerate(mesures):
        seuils.consigner({"defaut_max": mesure}, registre, livraison=str(i))
        if i < 7:
            assert seuils.resserrer(registre) == []
    mouvements = seuils.resserrer(registre)
    assert len(mouvements) == 1
    assert mouvements[0]["avant"] == precedent
    assert mouvements[0]["niveau_prouve"] == 0.05
    etat = seuils.lire(registre)
    assert all(seuils.respecte("defaut_max", mesure, etat) for mesure in mesures)

    seuils.consigner({"defaut_max": 0.02}, registre, livraison="0")
    seuils.consigner({"qualite_min": 0.9}, registre, livraison="autre-controle")
    assert seuils.resserrer(registre) == []
    assert seuils.lire(registre)["ratchet_level"] == etat["ratchet_level"]
