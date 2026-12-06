"""Noms de jobs du calcul distant : deux noms distincts restent distincts une fois normalisés."""
import importlib.util
import json
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kaggle_lourd", RACINE / "scripts" / "kaggle_lourd.py")
kl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kl)


def _job(dossier, nom):
    dossier.mkdir()
    (dossier / "main.py").write_text("print('ok')\n")
    (dossier / "job.json").write_text(json.dumps({"nom": nom, "entree": "main.py"}))
    return kl.lire_job(dossier)[1]["nom"]


def test_noms_longs_qui_different_a_la_fin_restent_distincts(tmp_path):
    base = "aurora-mouvements-lot5-meilleure-demande_"
    noms = {_job(tmp_path / f"j{i}", f"{base}{i}") for i in range(1, 6)}
    assert len(noms) == 5
    assert all(len(n) <= 36 for n in noms)


def test_nom_court_inchange(tmp_path):
    assert _job(tmp_path / "j", "Porte Fauteuil Distant") == "porte-fauteuil-distant"


def test_nom_suffixe_ne_heurte_pas_son_prefixe(tmp_path):
    a = _job(tmp_path / "a", "corpus-assemblages-consigne-63b2bfb")
    b = _job(tmp_path / "b", "corpus-assemblages-consigne-63b2bfb-g4")
    assert a != b and len(b) <= 36


def test_titre_de_noyau_tient_dans_la_limite_kaggle(tmp_path):
    nom = _job(tmp_path / "j", "x" * 80)
    assert len("aurora-lourd-" + nom) <= 50
