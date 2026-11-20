"""Doublons de poids : réunis par lien physique, aucun chemin retiré, rien de modifié sans demande explicite."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import poids_doublons  # noqa: E402


def _ecrire(chemin: Path, contenu: bytes) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(contenu)
    return chemin


def _arbre(tmp_path: Path):
    poids = b"A" * 4096
    a = _ecrire(tmp_path / "cache_a" / "blobs" / "modele.safetensors", poids)
    b = _ecrire(tmp_path / "cache_b" / "unet" / "modele.safetensors", poids)
    autre = _ecrire(tmp_path / "cache_b" / "unet" / "autre.safetensors", b"B" * 4096)   # même taille, autre contenu
    petit = _ecrire(tmp_path / "cache_a" / "config.json", b"{}")
    (tmp_path / "cache_b" / "lien.safetensors").symlink_to(a)
    return a, b, autre, petit


def test_le_recensement_ne_retient_que_les_contenus_identiques(tmp_path):
    a, b, autre, _ = _arbre(tmp_path)
    r = poids_doublons.recenser([tmp_path], taille_min=1024)
    assert len(r["groupes"]) == 1
    groupe = r["groupes"][0]
    assert groupe["chemins"] == sorted([str(a), str(b)])      # ni le contenu différent, ni le lien symbolique
    assert groupe["recuperable_octets"] == 4096 and r["recuperable_octets"] == 4096


def test_sans_executer_rien_ne_change(tmp_path):
    a, b, *_ = _arbre(tmp_path)
    groupe = poids_doublons.recenser([tmp_path], taille_min=1024)["groupes"][0]
    rapport = poids_doublons.relier(groupe, executer=False)
    assert [x["fait"] for x in rapport["relies"]] == [False]
    assert os.stat(a).st_ino != os.stat(b).st_ino


def test_executer_reunit_les_copies_sans_retirer_aucun_chemin(tmp_path):
    a, b, autre, _ = _arbre(tmp_path)
    groupe = poids_doublons.recenser([tmp_path], taille_min=1024)["groupes"][0]
    rapport = poids_doublons.relier(groupe, executer=True)
    assert [x["fait"] for x in rapport["relies"]] == [True]
    assert a.is_file() and b.is_file() and a.read_bytes() == b.read_bytes() == b"A" * 4096
    assert os.stat(a).st_ino == os.stat(b).st_ino and os.stat(a).st_nlink == 2
    assert autre.read_bytes() == b"B" * 4096
    assert not list(tmp_path.rglob("*.lien-en-cours"))
    assert poids_doublons.recenser([tmp_path], taille_min=1024)["groupes"] == []   # plus rien à réunir


def test_une_copie_modifiee_depuis_le_recensement_n_est_pas_remplacee(tmp_path):
    a, b, *_ = _arbre(tmp_path)
    groupe = poids_doublons.recenser([tmp_path], taille_min=1024)["groupes"][0]
    b.write_bytes(b"C" * 4096)                                  # même taille, contenu changé entre-temps
    rapport = poids_doublons.relier(groupe, executer=True)
    assert rapport["relies"] == []
    assert b.read_bytes() == b"C" * 4096
    assert any("empreinte" in x["motif"] for x in rapport["ignores"])
