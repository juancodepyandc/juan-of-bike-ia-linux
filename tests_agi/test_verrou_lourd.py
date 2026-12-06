"""Verrou des calculs lourds (scripts/verrou_lourd.sh) : un seul calcul lourd à la fois, refus de l'impossible,
journal de qui tient le verrou. Sans carte graphique et sans systemd quand il manque."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verrou_lourd.sh"

# Le verrou du poste est un script Linux : flock(1), /proc/meminfo, systemd-run. Ailleurs, il n'a rien à garder.
pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("flock") is None or not Path("/proc/meminfo").is_file(),
    reason="verrou du poste propre à Linux (flock, /proc/meminfo) : absent de ce système")


def _env(tmp_path, **extra):
    env = dict(os.environ, AURORA_VERROU_LOURD=str(tmp_path / "verrou"),
               AURORA_VERROU_LOURD_JOURNAL=str(tmp_path / "journal.log"), AURORA_VERROU_LOURD_MARGE_MO="0",
               AURORA_VERROU_LOURD_SANS_SCOPE="1", AURORA_VERROU_LOURD_PAS_S="1",
               AURORA_VERROU_LOURD_PAS_TOUR_S="0.2",
               AURORA_VERROU_LOURD_GARDE_CARTE_MO=str(10**9))     # sans exigence de carte dans les tests
    env.update(extra)
    return env


def _dispo_mo() -> int:
    return int(Path("/proc/meminfo").read_text(encoding="utf-8").split("MemAvailable:")[1].split()[0]) // 1024


def test_la_commande_tourne_sous_le_verrou_et_le_journal_le_dit(tmp_path):
    r = subprocess.run([str(SCRIPT), "--ram", "64M", "--nom", "essai", "--", "sh", "-c", "exit 7"],
                       env=_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 7                                   # le code de la commande est rendu
    journal = (tmp_path / "journal.log").read_text(encoding="utf-8")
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
    lignes = (tmp_path / "journal.log").read_text(encoding="utf-8").splitlines()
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
    assert r.returncode == 4 and "ABANDON" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_un_besoin_plus_grand_que_le_poste_est_refuse_sans_attendre(tmp_path):
    t0 = time.monotonic()
    r = subprocess.run([str(SCRIPT), "--ram", "100000G", "--", "true"], env=_env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 3 and time.monotonic() - t0 < 5
    assert "REFUS" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_la_memoire_disponible_est_attendue_verrou_relache(tmp_path):
    """Un minimum égal à toute la mémoire du poste ne se libère jamais : le délai expire, rien n'est lancé."""
    total_mo = int(Path("/proc/meminfo").read_text(encoding="utf-8").split("MemTotal:")[1].split()[0]) // 1024
    r = subprocess.run([str(SCRIPT), "--ram", f"{total_mo - 1}M", "--attente", "2", "--", "touch", str(tmp_path / "lance")],
                       env=_env(tmp_path), capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 4 and not (tmp_path / "lance").exists()
    assert "ATTENTE_MEMOIRE" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_un_calcul_qui_attend_de_la_memoire_ne_bloque_pas_un_plus_petit(tmp_path):
    """Contre le blocage du 05/12 : un besoin que le poste ne couvre pas encore attend SANS tenir le verrou ; un calcul
    qui tient dans ce qui reste passe pendant ce temps, puis le grand abandonne à son délai."""
    total_mo = int(Path("/proc/meminfo").read_text(encoding="utf-8").split("MemTotal:")[1].split()[0]) // 1024
    env = _env(tmp_path)
    grand = subprocess.Popen([str(SCRIPT), "--ram", f"{total_mo - 1}M", "--attente", "6", "--nom", "grand", "--",
                              "touch", str(tmp_path / "grand")], env=env)
    time.sleep(1.5)
    petit = subprocess.run([str(SCRIPT), "--ram", "64M", "--attente", "3", "--nom", "petit", "--", "true"],
                           env=env, timeout=60)
    assert petit.returncode == 0
    assert grand.wait(timeout=60) == 4 and not (tmp_path / "grand").exists()
    journal = (tmp_path / "journal.log").read_text(encoding="utf-8")
    assert 'nom="petit" DEBUT' in journal and "verrou relâché" in journal


@pytest.mark.skipif(shutil.which("systemd-run") is None, reason="systemd-run absent")
def test_le_plafond_du_noyau_tue_la_commande_qui_depasse_tout_le_disponible(tmp_path):
    """Le plafond est tout le disponible moins la garde : une garde qui ne laisse que ~200 Mo au calcul le fait tuer
    à 2 Go au lieu de laisser le poste échanger."""
    env = _env(tmp_path, AURORA_VERROU_LOURD_SANS_SCOPE="0", AURORA_VERROU_LOURD_MARGE_MO=str(_dispo_mo() - 200))
    sonde = subprocess.run(["systemd-run", "--user", "--scope", "-q", "true"], capture_output=True)
    if sonde.returncode != 0:
        pytest.skip("gestionnaire systemd utilisateur indisponible")
    r = subprocess.run([str(SCRIPT), "--", "python3", "-c", "x = bytearray(2 * 2**30); x[::4096] = b'1' * len(x[::4096])"],
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "FIN code=" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_sans_besoin_declare_le_calcul_recoit_toute_la_memoire_disponible(tmp_path):
    """Appel par défaut : aucun minimum, le plafond du noyau vaut le disponible au lancement moins la garde."""
    r = subprocess.run([str(SCRIPT), "--nom", "defaut", "--", "true"], env=_env(tmp_path, AURORA_VERROU_LOURD_MARGE_MO="3072"),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    debut = next(l for l in (tmp_path / "journal.log").read_text(encoding="utf-8").splitlines() if "DEBUT" in l)
    dispo = int(debut.split("dispo=")[1].split("Mo")[0])
    plafond = int(debut.split("plafond=")[1].split("Mo")[0])
    assert plafond == dispo - 3072 and plafond > 0 and "besoin_ram=0Mo" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_sans_carte_declaree_toute_la_carte_est_exigee(tmp_path):
    """Défaut : toute la carte moins sa garde. Une garde nulle exige la carte entière, que le bureau occupe toujours
    un peu : le calcul attend sans rien lancer (sauté sans carte)."""
    if shutil.which("nvidia-smi") is None:
        pytest.skip("pas de carte")
    r = subprocess.run([str(SCRIPT), "--attente", "2", "--", "touch", str(tmp_path / "lance")],
                       env=_env(tmp_path, AURORA_VERROU_LOURD_GARDE_CARTE_MO="0"), capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 4 and not (tmp_path / "lance").exists()


def _ordre(tmp_path):
    return (tmp_path / "ordre").read_text(encoding="utf-8").split()


def _demande(env, tmp_path, nom, duree="0"):
    return subprocess.Popen([str(SCRIPT), "--carte", "0", "--nom", nom, "--", "sh", "-c",
                             f"echo {nom} >> {tmp_path / 'ordre'}; sleep {duree}"], env=env)


def test_les_demandes_sont_servies_dans_leur_ordre_d_arrivee(tmp_path):
    """Contre l'attente du 05/12 (une demande de 22 h 32 dépassée par chaque nouvelle) : trois demandes concurrentes
    passent dans l'ordre où elles sont arrivées, quel que soit le moment où le verrou se libère."""
    env = _env(tmp_path)
    tenant = _demande(env, tmp_path, "tenant", "2")
    time.sleep(0.6)
    attente = []
    for nom in ("a", "b", "c"):
        attente.append(_demande(env, tmp_path, nom, "0.3"))
        time.sleep(0.4)
    assert tenant.wait(timeout=60) == 0 and all(p.wait(timeout=60) == 0 for p in attente)
    assert _ordre(tmp_path) == ["tenant", "a", "b", "c"]
    assert (tmp_path / "verrou.file").read_text(encoding="utf-8").strip() == ""          # chaque ticket est rendu


def test_un_ticket_dont_le_processus_est_mort_est_saute(tmp_path):
    mort = subprocess.Popen(["true"])
    mort.wait()
    (tmp_path / "verrou.file").write_text(f"{mort.pid} 1 prete\n{os.getpid()} 0 prete\n")   # mort, et PID réutilisé
    r = subprocess.run([str(SCRIPT), "--carte", "0", "--attente", "10", "--", "true"], env=_env(tmp_path), timeout=60)
    assert r.returncode == 0


def test_une_demande_sans_ticket_deja_en_attente_passe_avant_les_nouvelles(tmp_path):
    """Compatibilité : un appel historique `flock carte.verrou …` (ou l'ancienne version du script) qui attend déjà le
    verrou passe avant une demande à ticket arrivée après lui."""
    env = _env(tmp_path)
    verrou = str(tmp_path / "verrou")
    tenant = subprocess.Popen(["flock", verrou, "sleep", "1.5"])
    time.sleep(0.3)
    ancien = subprocess.Popen(["flock", verrou, "sh", "-c", f"echo ancien >> {tmp_path / 'ordre'}; sleep 0.5"])
    time.sleep(0.3)
    nouveau = _demande(env, tmp_path, "nouveau")
    assert tenant.wait(timeout=60) == 0 and ancien.wait(timeout=60) == 0 and nouveau.wait(timeout=60) == 0
    assert _ordre(tmp_path) == ["ancien", "nouveau"]


def test_reecrire_le_script_pendant_qu_une_demande_attend_ne_la_casse_pas(tmp_path):
    """Contre le blocage du 05/12 (version réécrite en place pendant des attentes) : une copie du script est
    réécrite EN PLACE, avec du texte qui casserait toute relecture, pendant qu'une demande attend son tour ; la demande
    passe quand même, car bash a lu toute la fonction `main` avant de l'exécuter."""
    copie = tmp_path / "verrou_lourd.sh"
    copie.write_bytes(SCRIPT.read_bytes())
    copie.chmod(0o755)
    env = _env(tmp_path)
    tenant = subprocess.Popen([str(copie), "--carte", "0", "--nom", "tenant", "--", "sleep", "2"], env=env)
    time.sleep(0.5)
    attente = subprocess.Popen([str(copie), "--carte", "0", "--nom", "attente", "--", "sh", "-c",
                                f"echo passe >> {tmp_path / 'ordre'}"], env=env)
    time.sleep(0.5)
    with open(copie, "r+b") as f:                       # réécriture en place, même inode
        f.write(b"echo CASSE; exit 99\n" * 400)
    assert tenant.wait(timeout=60) == 0 and attente.wait(timeout=60) == 0
    assert (tmp_path / "ordre").read_text(encoding="utf-8").split() == ["passe"]


def test_le_script_se_termine_par_l_appel_de_main():
    lignes = [l for l in SCRIPT.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert lignes[-1] == 'main "$@"; exit $?' and "main() {" in SCRIPT.read_text(encoding="utf-8")


def test_un_ticket_perdu_est_repris_a_sa_place_d_origine(tmp_path):
    """Contre le gel du 06/12 (17 h 08) : la file réécrite vide par un disque plein faisait perdre leur ticket à deux
    demandes vivantes, et plus personne n'était servi. Une demande qui ne retrouve plus son ticket le reprend, à la
    place que lui donne son démarrage : l'ordre d'arrivée est conservé."""
    env = _env(tmp_path)
    tenant = _demande(env, tmp_path, "tenant", "2")
    time.sleep(0.6)
    a = _demande(env, tmp_path, "a", "0.3")
    time.sleep(0.4)
    b = _demande(env, tmp_path, "b", "0.3")
    time.sleep(0.4)
    (tmp_path / "verrou.file").write_text("")          # ce que laissait la réécriture sur disque plein
    assert tenant.wait(timeout=60) == 0 and a.wait(timeout=60) == 0 and b.wait(timeout=60) == 0
    assert _ordre(tmp_path) == ["tenant", "a", "b"]
    assert "TICKET_PRIS place d'origine" in (tmp_path / "journal.log").read_text(encoding="utf-8")


def test_une_file_qu_on_ne_peut_pas_reecrire_garde_ses_tickets_et_sert_quand_meme(tmp_path):
    """Disque plein simulé : aucun nouveau fichier ne peut être créé dans le dossier de la file. La réécriture échoue,
    l'ancien fichier est gardé tel quel (jamais remplacé par un fichier vide) et la demande est servie."""
    dossier = tmp_path / "file"
    dossier.mkdir()
    fichier = dossier / "verrou.file"
    fichier.write_text("")
    (dossier / "verrou.file.verrou").write_text("")
    dossier.chmod(0o555)
    try:
        env = _env(tmp_path, AURORA_VERROU_LOURD_FILE=str(fichier))
        r = subprocess.run([str(SCRIPT), "--carte", "0", "--attente", "20", "--", "true"], env=env, timeout=60)
        assert r.returncode == 0
        assert "TICKET_PRIS en fin de file" in (tmp_path / "journal.log").read_text(encoding="utf-8")
        assert not list(dossier.glob("verrou.file.tmp.*"))
    finally:
        dossier.chmod(0o755)
