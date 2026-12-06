"""scripts/blender_distant.py sans réseau : empreinte publiée, archive refusée, cache réutilisé, version vérifiée."""
import hashlib
import importlib.util
import io
import tarfile
from pathlib import Path

import sys

import pytest

# Le script installe le Blender Linux officiel sur une machine distante Linux (Kaggle, Colab) : ldd, apt-get et
# l'exécutable de l'archive linux-x64 n'existent que là.
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="blender_distant installe le Blender Linux sur une machine Linux")

_S = Path(__file__).resolve().parents[1] / "scripts" / "blender_distant.py"
_spec = importlib.util.spec_from_file_location("blender_distant", _S)
bd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bd)


def _archive(tmp_path: Path, version: str) -> bytes:
    """Archive .tar.xz qui a la forme de l'officielle : blender-<v>-linux-x64/blender, exécutable qui dit sa version."""
    script = ("#!/bin/sh\necho 'Blender %s (hash 0 built 2026-04-14 01:31:31)'\necho 'Blender %s'\n" % (version, version)
              ).encode()
    tampon = io.BytesIO()
    with tarfile.open(fileobj=tampon, mode="w:xz") as t:
        info = tarfile.TarInfo("blender-%s-linux-x64/blender" % bd.VERSION)
        info.size, info.mode = len(script), 0o755
        t.addfile(info, io.BytesIO(script))
    return tampon.getvalue()


@pytest.fixture
def faux_reseau(tmp_path, monkeypatch):
    """Archive et fichier d'empreintes servis localement ; compte les téléchargements."""
    etat = {"archive": _archive(tmp_path, bd.VERSION), "telechargements": 0}
    etat["sha"] = hashlib.sha256(etat["archive"]).hexdigest()
    monkeypatch.setattr(bd, "SHA256_RELEVE", etat["sha"])
    monkeypatch.setattr(bd, "_lire", lambda url, delai=60.0: ("%s  %s\n%s  blender-%s-macos-arm64.dmg\n" % (
        etat["sha"], bd.ARCHIVE, "0" * 64, bd.VERSION)).encode())

    def telecharger(cible):
        etat["telechargements"] += 1
        Path(cible).write_bytes(etat["archive"])

    monkeypatch.setattr(bd, "_telecharger", telecharger)
    monkeypatch.delenv("AURORA_BLENDER", raising=False)
    return etat


def test_l_archive_est_telechargee_verifiee_puis_reutilisee(tmp_path, faux_reseau):
    r1 = bd.assurer(tmp_path / "cache")
    assert r1["archive_reutilisee"] is False and r1["sha256_verifie"] == faux_reseau["sha"]
    assert Path(r1["blender"]).is_file() and r1["version_lue"][0].startswith("Blender %s" % bd.VERSION)
    r2 = bd.assurer(tmp_path / "cache")
    assert r2["archive_reutilisee"] is True and faux_reseau["telechargements"] == 1


def test_assurer_exporte_aurora_blender(tmp_path, faux_reseau):
    import os

    r = bd.assurer(tmp_path / "cache")
    assert os.environ["AURORA_BLENDER"] == r["blender"]


def test_une_archive_dont_l_empreinte_differe_est_refusee_et_effacee(tmp_path, faux_reseau, monkeypatch):
    monkeypatch.setattr(bd, "_telecharger", lambda cible: Path(cible).write_bytes(b"pas l'archive officielle"))
    with pytest.raises(RuntimeError, match="SHA-256"):
        bd.assurer(tmp_path / "cache")
    assert not (tmp_path / "cache" / bd.ARCHIVE).exists()


def test_une_archive_en_cache_alteree_est_retelechargee(tmp_path, faux_reseau):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / bd.ARCHIVE).write_bytes(b"cache corrompu")
    r = bd.assurer(cache)
    assert r["archive_reutilisee"] is False and faux_reseau["telechargements"] == 1


def test_un_fichier_d_empreintes_publie_qui_ne_concorde_plus_avec_le_releve_arrete_tout(faux_reseau, monkeypatch):
    monkeypatch.setattr(bd, "SHA256_RELEVE", "1" * 64)
    with pytest.raises(RuntimeError, match="différente du relevé"):
        bd.empreinte_publiee()


def test_une_archive_absente_du_fichier_d_empreintes_arrete_tout(monkeypatch):
    monkeypatch.setattr(bd, "_lire", lambda url, delai=60.0: b"0000  autre-fichier.zip\n")
    with pytest.raises(RuntimeError, match="introuvable"):
        bd.empreinte_publiee()


def test_une_autre_version_de_blender_est_refusee(tmp_path, faux_reseau, monkeypatch):
    faux_reseau["archive"] = _archive(tmp_path, "5.0.0")
    faux_reseau["sha"] = hashlib.sha256(faux_reseau["archive"]).hexdigest()
    monkeypatch.setattr(bd, "SHA256_RELEVE", faux_reseau["sha"])
    with pytest.raises(RuntimeError, match="ne rend pas Blender"):
        bd.assurer(tmp_path / "cache")
