"""La generation 3D est 100 % locale : la voie distante n'emet rien sans demande explicite.

Decision du proprietaire (20/11/2026). Avant elle, `AURORA_MESHY` valait 1 par
defaut : le pipeline confiait la reconstruction au service distant des qu'une
cle avait des credits, en silence, et la photo de l'utilisateur quittait la
machine. Ces tests n'emettent aucune requete et ne chargent aucun modele.
"""
from __future__ import annotations

import importlib
import re
import sys
import urllib.request
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"


class _Reponse:
    def __init__(self, corps: bytes = b"{}"):
        self._corps = corps

    def read(self) -> bytes:
        return self._corps

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


@pytest.fixture()
def client(monkeypatch):
    """Le client, avec une cle configuree (une cle ne doit pas suffire) et un reseau piege."""
    monkeypatch.syspath_prepend(str(SERVICES))
    monkeypatch.delenv("AURORA_MESHY", raising=False)
    monkeypatch.setenv("MESHY_API_KEY", "cle-de-test")
    sys.modules.pop("meshy_client", None)
    module = importlib.import_module("meshy_client")
    appels = []

    def faux_urlopen(requete, *args, **kwargs):
        appels.append(getattr(requete, "full_url", str(requete)))
        return _Reponse()

    monkeypatch.setattr(urllib.request, "urlopen", faux_urlopen)
    module.appels_reseau = appels
    yield module
    sys.modules.pop("meshy_client", None)


def test_la_voie_distante_est_coupee_par_defaut(client):
    assert client.voie_autorisee() is False
    assert client.joignable() == {"ok": False, "motif": client.MOTIF_COUPEE}
    assert client.appels_reseau == []


def test_aucune_entree_du_client_n_emet_de_requete(client, tmp_path):
    reference = tmp_path / "reference.png"
    reference.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    with pytest.raises(RuntimeError, match="100 % locale"):
        client._appel("/v2/text-to-3d")
    entrees = (
        lambda: client.depuis_image(str(reference), tmp_path / "image.glb"),
        lambda: client.depuis_texte("un objet", tmp_path / "texte.glb"),
        lambda: client.rigger(tmp_path / "rig.glb", tache_source="tache"),
        lambda: client.animer("tache", "attente", tmp_path / "anim.glb"),
        lambda: client.remailler(tmp_path / "remaille.glb", tache_source="tache"),
    )
    for entree in entrees:
        try:
            resultat = entree()
        except RuntimeError as exc:
            assert "100 % locale" in str(exc)
        else:
            assert resultat.get("ok") is False
    assert client.appels_reseau == [], "du contenu a quitte la machine"


def test_la_voie_se_rouvre_seulement_sur_demande_explicite(client, monkeypatch):
    monkeypatch.setenv("AURORA_MESHY", "1")
    assert client.voie_autorisee() is True
    assert client.joignable()["ok"] is True
    assert len(client.appels_reseau) == 1
    for valeur in ("0", "", "true", "oui"):
        monkeypatch.setenv("AURORA_MESHY", valeur)
        assert client.voie_autorisee() is False, valeur


def test_le_pipeline_et_les_scenes_ne_rouvrent_pas_la_voie_par_leur_defaut():
    """Aucun appelant ne lit `AURORA_MESHY` avec un defaut qui l'activerait."""
    defaut_actif = re.compile(r"""environ\.get\(\s*["']AURORA_MESHY["']\s*,\s*["']1["']""")
    fautifs = [chemin.name for chemin in sorted(SERVICES.glob("*.py"))
               if defaut_actif.search(chemin.read_text(encoding="utf-8", errors="ignore"))]
    assert fautifs == []
