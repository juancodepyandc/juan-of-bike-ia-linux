"""Verrou des calculs lourds (scripts/verrou_lourd.sh) : un seul calcul lourd à la fois, refus de l'impossible,
journal de qui tient le verrou. Sans carte graphique et sans systemd quand il manque."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verrou_lourd.sh"


def _env(tmp_path, **extra):
    env = dict(os.environ, AURORA_VERROU_LOURD=str(tmp_path / "verrou"),
               AURORA_VERROU_LOURD_JOURNAL=str(tmp_path / "journal.log"), AURORA_VERROU_LOURD_MARGE_MO="0",
               AURORA_VERROU_LOURD_SANS_SCOPE="1", AURORA_VERROU_LOURD_PAS_S="1")
    env.update(extra)
    return env


def test_la_commande_tourne_sous_le_verrou_et_le_journal_le_dit(tmp_path):
    r = subprocess.run([str(SCRIPT), "--ram", "64M", "--nom", "essai", "--", "sh", "-c", "exit 7"],
                       env=_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 7                                   # le code de la commande est rendu
    journal = (tmp_path / "journal.log").read_text()
    assert 'nom="essai"' in journal and "DEBUT" in journal and "FIN code=7" in journal
    assert "besoin_ram=64Mo" in journal


def test_un_second_calcul_lourd_attend_que_le_premier_finisse(tmp_path):
    env = _env(tmp_path)
    premier = subprocess.Popen([str(SCRIPT), "--ram", "64M", "--nom", "premier", "--", "sleep", "3"], env=env)
    time.sleep(1.0)
    t0 = time.monotonic()
    second = subprocess.run([str(SCRIPT), "--ram", "64M", "--nom", "second", "--", "true"], env=env, timeout=60)
    attendu = time.monotonic() - t0
    premier.wait(timeout=60)
    assert second.returncode == 0 and attendu >= 1.5
    lignes = (tmp_path / "journal.log").read_text().splitlines()
    fin_premier = next(i for i, l in enumerate(lignes) if 'nom="premier"' in l and "FIN" in l)
    debut_second = next(i for i, l in enumerate(lignes) if 'nom="second"' in l and "DEBUT" in l)
    assert fin_premier < debut_second


def test_un_verrou_tenu_au_dela_du_delai_fait_abandonner_et_le_dit(tmp_path):
    env = _env(tmp_path)
    tenu = subprocess.Popen(["flock", str(tmp_path / "verrou"), "sleep", "4"])
    time.sleep(0.5)
    r = subprocess.run([str(SCRIPT), "--ram", "64M", "--attente", "1", "--", "true"], env=env,
                       capture_output=True, text=True, timeout=60)
    tenu.wait(timeout=60)
    assert r.returncode == 4 and "ABANDON" in (tmp_path / "journal.log").read_text()


def test_un_besoin_plus_grand_que_le_poste_est_refuse_sans_attendre(tmp_path):
    t0 = time.monotonic()
    r = subprocess.run([str(SCRIPT), "--ram", "100000G", "--", "true"], env=_env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 3 and time.monotonic() - t0 < 5
    assert "REFUS" in (tmp_path / "journal.log").read_text()


def test_la_memoire_disponible_est_attendue_verrou_tenu(tmp_path):
    """Une marge plus grande que la mémoire du poste ne se libère jamais : le délai expire, rien n'est lancé."""
    total_mo = int(Path("/proc/meminfo").read_text().split("MemTotal:")[1].split()[0]) // 1024
    r = subprocess.run([str(SCRIPT), "--ram", "64M", "--attente", "2", "--", "touch", str(tmp_path / "lance")],
                       env=_env(tmp_path, AURORA_VERROU_LOURD_MARGE_MO=str(total_mo)), capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 4 and not (tmp_path / "lance").exists()
    assert "ATTENTE_MEMOIRE" in (tmp_path / "journal.log").read_text()


@pytest.mark.skipif(shutil.which("systemd-run") is None, reason="systemd-run absent")
def test_le_plafond_du_noyau_tue_la_commande_qui_depasse_son_besoin(tmp_path):
    env = _env(tmp_path, AURORA_VERROU_LOURD_SANS_SCOPE="0")
    sonde = subprocess.run(["systemd-run", "--user", "--scope", "-q", "true"], capture_output=True)
    if sonde.returncode != 0:
        pytest.skip("gestionnaire systemd utilisateur indisponible")
    r = subprocess.run([str(SCRIPT), "--ram", "64M", "--", "python3", "-c", "x = bytearray(400 * 2**20); print(len(x))"],
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "FIN code=" in (tmp_path / "journal.log").read_text()
