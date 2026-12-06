"""Garde commune des tests : aucun test ne charge un modèle par accident.

Plusieurs fonctions du moteur interrogent un serveur de modèles local au détour d'un appel anodin (un contrat de
fidélité qui demande à un modèle de 30 milliards de paramètres si la demande nomme un personnage ; un cadrage
qui charge un modèle de vision). Lancé pendant une génération, un tel test charge 13 à 18 Go à côté d'elle :
mesuré le 20/11/2026 (une étape de 270 s passée à 600 s, 40 Go d'échange) et de nouveau le 21/11/2026.

Par défaut, toute connexion aux serveurs de modèles locaux (Ollama, ComfyUI) est donc refusée pendant les tests :
le code prend alors le chemin qu'il prend quand le serveur est arrêté, ce qu'un test doit de toute façon
supporter. Un test d'intégration qui veut vraiment le modèle se lance avec `AURORA_TESTS_MODELES=1`.
"""
from __future__ import annotations

import os
import socket

import pytest

# Les modules du moteur s'importent par leur nom (`import raffinage_geometrie`, `from juge_3d import …`), comme
# quand il tourne depuis son dossier. Douze fichiers de test ne le déclaraient pas eux-mêmes et ne se chargeaient
# que si un fichier précédent l'avait fait : lancés seuls ou dans une autre part de la CI, ils échouaient à la
# collecte (constaté le 06/12/2026). Le dossier est donc posé ici, une fois pour toute la suite.
import sys as _sys
from pathlib import Path as _Path

_RACINE = _Path(__file__).resolve().parents[1]
for _dossier in (_RACINE / "application" / "python-services", _RACINE):
    if str(_dossier) not in _sys.path:
        _sys.path.append(str(_dossier))      # après la bibliothèque standard et les paquets : rien n'est masqué

PORTS_DES_MODELES = {11434, 8188}          # Ollama, ComfyUI
HOTES_LOCAUX = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def _vise_un_serveur_de_modeles(adresse) -> bool:
    try:
        hote, port = adresse[0], int(adresse[1])
    except (TypeError, ValueError, IndexError):
        return False
    return port in PORTS_DES_MODELES and str(hote) in HOTES_LOCAUX


@pytest.fixture(autouse=True, scope="session")
def aucun_modele_charge_par_accident():
    if os.environ.get("AURORA_TESTS_MODELES") == "1":
        yield
        return
    connecter = socket.socket.connect
    connecter_ex = socket.socket.connect_ex

    def connect(self, adresse):
        if _vise_un_serveur_de_modeles(adresse):
            raise ConnectionRefusedError("serveur de modèles coupé pendant les tests (AURORA_TESTS_MODELES=1 pour l'ouvrir)")
        return connecter(self, adresse)

    def connect_ex(self, adresse):
        if _vise_un_serveur_de_modeles(adresse):
            return 111                       # ECONNREFUSED
        return connecter_ex(self, adresse)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    try:
        yield
    finally:
        socket.socket.connect = connecter
        socket.socket.connect_ex = connecter_ex


# --------------------------------------------------------------------------------------------------------------------
# Dépendances lourdes absentes : module ignoré, pas une erreur de collecte
# --------------------------------------------------------------------------------------------------------------------
# Les tests 3D importent au chargement des bibliothèques lourdes (torch, cv2, shapely, numba…) installées sur le poste
# mais pas sur les machines de la CI. Le 06/12/2026, 31 fichiers refusés à la collecte interrompaient toute la suite,
# donc toutes les PR étaient rouges sans qu'aucun test n'ait tourné. Un module dont l'import échoue sur UNE DE CES
# bibliothèques, réellement absente, est marqué « ignoré » avec la raison ; toute autre erreur d'import reste une erreur.
import importlib.util as _iu
import re as _re

DEPENDANCES_LOURDES = {"torch", "torchvision", "cv2", "shapely", "numba", "pygltflib", "bpy", "open3d", "pymeshlab",
                       "xatlas", "kornia", "diffusers", "transformers", "rembg", "onnxruntime", "resource",
                       "fast_simplification", "rtree", "networkx", "skimage", "sklearn"}


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    resultat = yield
    rapport = resultat.get_result()
    if not rapport.failed:
        return
    m = _re.search(r"No module named '([A-Za-z0-9_]+)", str(rapport.longrepr))
    if m and m.group(1) in DEPENDANCES_LOURDES and _iu.find_spec(m.group(1)) is None:
        rapport.outcome = "skipped"
        rapport.longrepr = (str(getattr(collector, "path", collector.nodeid)), 0,
                            f"Skipped: dépendance lourde absente sur cette machine : {m.group(1)}")
        rapport.result = []


# Modules de la bibliothèque standard propres à Unix (verrou de carte par fcntl, plafonds par resource…) : sur Windows,
# un test qui les importe mesure le système, pas le code.
MODULES_UNIX = {"fcntl", "resource", "termios", "pwd", "grp"}


# Même règle à l'exécution : un test qui importe une bibliothèque lourde à la demande (torch dans un enveloppeur de
# moteur, numba dans une construction de tête…) et la trouve absente de cette machine est ignoré avec la raison.
# Une erreur d'import sur toute autre bibliothèque, ou sur une bibliothèque lourde pourtant installée, reste un échec.
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    resultat = yield
    rapport = resultat.get_result()
    if not rapport.failed or call.excinfo is None or not call.excinfo.errisinstance(ModuleNotFoundError):
        return
    nom = (getattr(call.excinfo.value, "name", None) or "").split(".")[0]
    if nom in DEPENDANCES_LOURDES and _iu.find_spec(nom) is None:
        raison = f"dépendance lourde absente sur cette machine : {nom}"
    elif nom in MODULES_UNIX and _iu.find_spec(nom) is None:
        raison = f"module propre à Unix, absent de ce système : {nom}"
    else:
        return
    rapport.outcome = "skipped"
    rapport.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: {raison}")


# Le bilan avant/après se régénère à chaque synchronisation du registre renforcé (lecture de l'aperçu comprise) et
# s'écrit à la racine du dépôt et sur le bureau. Lancée par un test de route, cette écriture remplaçait le
# BILAN_AVANT_APRES_ET_GAINS.md suivi par git (constaté le 06/12/2026). Pendant les tests, il va dans un dossier
# temporaire ; un test qui veut le lire pointe lui-même ROOT ailleurs, comme avant.
@pytest.fixture(autouse=True, scope="session")
def bilan_avant_apres_hors_du_depot(tmp_path_factory):
    try:
        from auto_rl import before_after_report as bilan
    except Exception:                       # Pillow absent, etc. : rien ne peut l'écrire
        yield
        return
    dossier = tmp_path_factory.mktemp("bilan_avant_apres")
    anciens = bilan.ROOT, bilan.BUREAU_STUDIO_DIR
    bilan.ROOT, bilan.BUREAU_STUDIO_DIR = dossier, dossier / "bureau"
    try:
        yield
    finally:
        bilan.ROOT, bilan.BUREAU_STUDIO_DIR = anciens
