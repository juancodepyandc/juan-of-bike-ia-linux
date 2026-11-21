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
