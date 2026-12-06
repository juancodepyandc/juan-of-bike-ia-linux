"""File du répartiteur : un job de priorité normale qui attend trop longtemps n'est plus doublé sans fin."""
import datetime as dt
import importlib.util
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("repartiteur", RACINE / "scripts" / "repartiteur.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)

T = dt.datetime(2026, 12, 6, 20, 35)


def _d(nom, priorite, il_y_a_h):
    return (nom, {"priorite": priorite, "depose": (T - dt.timedelta(hours=il_y_a_h)).isoformat(timespec="seconds")})


def ordre(*file):
    return [n for n, _ in rp.ordre_de_service(list(file), instant=T)]


def test_priorite_puis_anciennete_sans_famine():
    assert ordre(_d("bas", 50, 1), _d("haut", 90, 0.5)) == ["haut", "bas"]


def test_job_affame_passe_devant_priorite_haute_recente():
    assert ordre(_d("haut", 90, 2.5), _d("affame", 50, 5.3)) == ["affame", "haut"]


def test_affames_servis_du_plus_ancien_au_plus_recent():
    assert ordre(_d("b", 50, 5), _d("a", 90, 6), _d("c", 50, 7)) == ["c", "a", "b"]


def test_priorite_volontairement_basse_reste_derriere():
    assert ordre(_d("reserve", 0, 18), _d("retrait", 3, 6), _d("normal", 50, 1)) == ["normal", "retrait", "reserve"]
