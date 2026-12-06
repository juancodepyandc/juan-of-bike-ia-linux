"""Banc de non-régression 3D (scripts/banc_non_regression_3d.py) : la comparaison de deux passages ne déclare une
régression que pour une mesure qui recule SUR LA MÊME CARTE ; entre cartes différentes l'écart n'est qu'indicatif."""
import importlib.util
from pathlib import Path

_S = Path(__file__).resolve().parents[1] / "scripts" / "banc_non_regression_3d.py"
_spec = importlib.util.spec_from_file_location("banc_nr3d", _S)
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)


def _passage(carte, relief, recouvrement, geo="g1", statut="tenu"):
    return {"tete": "t-" + carte, "carte": carte, "verdict": "accepte", "empreinte": {"geometrie_sha256": geo},
            "controles": {"fidelite.relief": {"mesure": relief, "sens": "max", "statut": "avis"},
                          "fidelite.recouvrement": {"mesure": recouvrement, "sens": "min", "statut": statut}}}


def test_une_mesure_qui_recule_sur_la_meme_carte_est_une_regression():
    c = b.comparer_deux(_passage("G4", 9.9, 0.93), _passage("G4", 19.1, 0.95, geo="g2"))
    assert [r["cle"] for r in c["regressions"]] == ["fidelite.relief"]
    assert [p["cle"] for p in c["progres"]] == ["fidelite.recouvrement"]
    assert c["meme_carte"] and not c["geometrie_identique"]


def test_contre_entre_deux_cartes_l_ecart_reste_indicatif():
    c = b.comparer_deux(_passage("G4", 9.9, 0.93), _passage("T4", 19.1, 0.93))
    assert c["regressions"] == [] and [r["cle"] for r in c["ecarts_indicatifs"]] == ["fidelite.relief"]


def test_un_controle_tenu_qui_ne_l_est_plus_est_une_regression_meme_sans_mesure():
    a = _passage("G4", 9.9, None)
    p = _passage("G4", 9.9, None, statut="manque")
    assert [r["cle"] for r in b.comparer_deux(a, p)["regressions"]] == ["fidelite.recouvrement"]


def test_contre_deux_passages_identiques_ne_signalent_rien():
    c = b.comparer_deux(_passage("G4", 9.9, 0.93), _passage("G4", 9.9, 0.93))
    assert c["regressions"] == [] and c["progres"] == [] and c["geometrie_identique"]


def _file_isolee(monkeypatch, tmp_path):
    monkeypatch.setattr(b, "FILE_REPARTITEUR", tmp_path / "file")
    monkeypatch.setattr(b, "EN_COURS_REPARTITEUR", tmp_path / "en_cours")
    monkeypatch.setattr(b, "ETAT", tmp_path / "etat")
    deposes = []
    monkeypatch.setattr(b, "_deposer_au_repartiteur", lambda tete: deposes.append(tete) or {"ok": True})
    return deposes


def test_un_passage_en_file_n_est_jamais_remplace_la_tete_recente_attend(monkeypatch, tmp_path):
    deposes = _file_isolee(monkeypatch, tmp_path)
    (tmp_path / "file" / f"20261206-100128-{b.NOM}").mkdir(parents=True)
    r1, r2 = b.deposer("a" * 40), b.deposer("b" * 40)
    assert deposes == [] and r1["en_attente"] and r2["en_attente"]
    assert b.lire_etat()["tete_en_attente"] == "b" * 40  # une seule tête attend : la plus récente


def test_contre_un_passage_en_cours_bloque_aussi_la_relance(monkeypatch, tmp_path):
    deposes = _file_isolee(monkeypatch, tmp_path)
    (tmp_path / "en_cours" / f"20261206-100128-{b.NOM}").mkdir(parents=True)
    b.deposer("c" * 40)
    assert b.relancer() is None and deposes == []


def test_la_tete_en_attente_part_quand_le_passage_courant_est_revenu(monkeypatch, tmp_path):
    deposes = _file_isolee(monkeypatch, tmp_path)
    actif = tmp_path / "en_cours" / f"20261206-100128-{b.NOM}"
    actif.mkdir(parents=True)
    b.deposer("d" * 40)
    actif.rmdir()  # le passage est revenu (rapatrié dans faits/)
    b.relancer()
    etat = b.lire_etat()
    assert deposes == ["d" * 40] and "tete_en_attente" not in etat and etat["derniere_tete_deposee"] == "d" * 40


def test_le_banc_passe_devant_le_travail_ordinaire():
    assert b.PRIORITE > 50  # 50 : priorité par défaut du répartiteur
