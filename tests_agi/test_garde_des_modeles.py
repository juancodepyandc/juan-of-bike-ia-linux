"""La garde commune des tests refuse toute connexion aux serveurs de modèles locaux."""
from __future__ import annotations

import socket
import urllib.error
import urllib.request

import pytest


@pytest.mark.parametrize("port", [11434, 8188])
def test_un_serveur_de_modeles_local_est_injoignable_pendant_les_tests(port):
    with pytest.raises((urllib.error.URLError, ConnectionRefusedError, OSError)):
        urllib.request.urlopen("http://127.0.0.1:%d/api/ps" % port, timeout=2).read()
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", port)) != 0


def test_les_autres_connexions_locales_ne_sont_pas_touchees():
    with socket.socket() as serveur:
        serveur.bind(("127.0.0.1", 0))
        serveur.listen(1)
        with socket.socket() as client:
            client.settimeout(2)
            client.connect(serveur.getsockname())
