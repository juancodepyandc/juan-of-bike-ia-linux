"""Vues dérivées MV-Adapter : chemins indépendants du dossier courant, cadrage fidèle à la référence.

Mesuré le 20/11/2026 : appelé avec un dossier de sortie relatif, le générateur calculait ses six vues puis ne
pouvait pas écrire la planche (le sous-processus tourne depuis le dossier du moteur) et rendait « i2mv sans
sortie ». Et son ancre écrivait « full body » devant un buste. Aucun modèle n'est chargé ici.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import mvadapter_multiview as mv  # noqa: E402


@pytest.fixture()
def moteur_simule(monkeypatch):
    """Remplace le sous-processus par un moteur qui écrit une planche de six vues là où on le lui demande."""
    appels = []

    def faux_run(commande, cwd=None, **_):
        appels.append({"commande": list(commande), "cwd": cwd})
        sortie = Path(commande[commande.index("--output") + 1])
        assert sortie.is_absolute(), "le moteur tourne depuis son propre dossier : la sortie doit être absolue"
        Image.new("RGB", (6 * 64, 64), (132, 133, 133)).save(sortie)
        return subprocess.CompletedProcess(commande, 0, "", "")

    monkeypatch.setattr(mv, "available", lambda: True)
    monkeypatch.setattr(mv.subprocess, "run", faux_run)
    return appels


def test_un_dossier_de_sortie_relatif_fonctionne(moteur_simule, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Image.new("RGBA", (64, 64), (200, 30, 30, 255)).save("face.png")
    resultat = mv.generate("face.png", "vues", "essai", pick=[2, 3])
    assert resultat["ok"] is True, resultat
    assert resultat["azimuths"] == [90, 180]
    assert all(Path(v).is_absolute() and Path(v).is_file() for v in resultat["views"])
    commande = moteur_simule[0]["commande"]
    assert Path(commande[commande.index("--image") + 1]) == tmp_path / "face.png"


@pytest.mark.parametrize("cadrage,corps_entier", [("", True), ("entier", True), ("buste", False), ("tete", False)])
def test_l_ancre_suit_le_cadrage_de_la_reference(moteur_simule, tmp_path, cadrage, corps_entier):
    Image.new("RGBA", (64, 64), (200, 30, 30, 255)).save(tmp_path / "face.png")
    mv.generate(str(tmp_path / "face.png"), str(tmp_path), "essai", cadrage=cadrage, photo_reelle=True)
    commande = moteur_simule[0]["commande"]
    texte = commande[commande.index("--text") + 1]
    assert ("full body" in texte) is corps_entier
    assert ("same framing as the reference" in texte) is (not corps_entier)
