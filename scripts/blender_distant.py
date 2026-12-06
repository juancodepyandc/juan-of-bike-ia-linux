#!/usr/bin/env python3
"""Blender du poste (5.1.1) sur une machine distante (Kaggle, Colab) : archive officielle vérifiée, sans interface.

Le poste exécute Blender 5.1.1 (build 2026-04-14, hash b70da489d7f4). Un job distant qui cuit une texture
(`transfert_texture.py`) ou lance tout autre script Blender du pipeline doit employer la MÊME version, sinon un écart
de résultat ne se distingue plus d'un écart de version. Ce module, sans dépendance hors de la bibliothèque standard :

1. télécharge `blender-5.1.1-linux-x64.tar.xz` depuis download.blender.org (une seule fois par machine) ;
2. vérifie son SHA-256 contre le fichier `blender-5.1.1.sha256` que blender.org publie pour cette version, lu au
   même endroit à chaque fois, ET contre l'empreinte relevée le 06/12/2026 (les deux doivent concorder ; une archive
   ou un fichier d'empreintes changé arrête tout) ;
3. le range dans un cache de la machine (`AURORA_BLENDER_CACHE`, sinon `$AURORA_POIDS/blender`, le dossier des poids
   que kaggle_lourd.py crée sur chaque machine), réutilisé tel quel si l'archive présente a la bonne empreinte ;
4. lance `blender -b --factory-startup --version` ; si des bibliothèques système manquent (`ldd`), installe les
   paquets apt correspondants puis relance ; la version lue doit être 5.1.1 ;
5. exporte `AURORA_BLENDER` (la variable que `blender_locator.find_blender` lit en premier, donc
   `transfert_texture`, le pipeline et tous leurs sous-processus) vers l'exécutable.

Inclusion dans un job du répartiteur : copier ce fichier dans le dossier du job (le code du job est embarqué tel
quel par kaggle_lourd.paquet_code), puis dans main.py :

    import blender_distant
    rapport = blender_distant.assurer()          # exporte AURORA_BLENDER dans os.environ, rend un rapport JSON

ou en ligne de commande : `python3 blender_distant.py [--cache DOSSIER] [--rapport FICHIER.json]`, qui imprime
`AURORA_BLENDER=<chemin>`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

VERSION = "5.1.1"
SERIE = "5.1"
ARCHIVE = f"blender-{VERSION}-linux-x64.tar.xz"
URL_ARCHIVE = f"https://download.blender.org/release/Blender{SERIE}/{ARCHIVE}"
URL_EMPREINTES = f"https://download.blender.org/release/Blender{SERIE}/blender-{VERSION}.sha256"
# Relevée le 06/12/2026 dans URL_EMPREINTES (396 169 688 octets) : un fichier d'empreintes réécrit depuis ne passe pas.
SHA256_RELEVE = "6f9fff89fef154ef7974d1a1c4b916ab4bc1f5618bcb48d5befee1bd0a7c7f2a"
TAILLE_RELEVEE = 396169688
# Bibliothèques que l'exécutable lie dynamiquement sans les embarquer -> paquet Debian/Ubuntu qui les fournit.
PAQUETS_APT = {
    "libX11.so.6": "libx11-6", "libXi.so.6": "libxi6", "libXrender.so.1": "libxrender1",
    "libXxf86vm.so.1": "libxxf86vm1", "libXfixes.so.3": "libxfixes3", "libXext.so.6": "libxext6",
    "libXkbcommon.so.0": "libxkbcommon0", "libxkbcommon.so.0": "libxkbcommon0", "libSM.so.6": "libsm6",
    "libICE.so.6": "libice6", "libGL.so.1": "libgl1", "libEGL.so.1": "libegl1", "libGLX.so.0": "libglx0",
    "libOpenGL.so.0": "libopengl0", "libX11-xcb.so.1": "libx11-xcb1", "libxcb.so.1": "libxcb1",
    "libdbus-1.so.3": "libdbus-1-3", "libwayland-client.so.0": "libwayland-client0",
}


def _sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 22), b""):
            h.update(bloc)
    return h.hexdigest()


def _lire(url: str, delai: float = 60.0) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": "aurora-blender-distant"})
    with urllib.request.urlopen(requete, timeout=delai) as r:
        return r.read()


def empreinte_publiee() -> str:
    """L'empreinte de l'archive Linux dans le fichier publié par blender.org ; erreur si absente ou différente du
    relevé."""
    texte = _lire(URL_EMPREINTES).decode("utf-8", "replace")
    lignes = [l.split() for l in texte.splitlines() if l.strip().endswith(ARCHIVE)]
    if len(lignes) != 1 or not re.fullmatch(r"[0-9a-f]{64}", lignes[0][0]):
        raise RuntimeError(f"empreinte de {ARCHIVE} introuvable dans {URL_EMPREINTES}")
    if lignes[0][0] != SHA256_RELEVE:
        raise RuntimeError(f"empreinte publiée {lignes[0][0]} différente du relevé {SHA256_RELEVE} : arrêt")
    return lignes[0][0]


def _telecharger(cible: Path) -> None:
    partiel = cible.with_suffix(cible.suffix + ".partiel")
    requete = urllib.request.Request(URL_ARCHIVE, headers={"User-Agent": "aurora-blender-distant"})
    with urllib.request.urlopen(requete, timeout=120) as r, open(partiel, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 22)
    partiel.replace(cible)


def _manquantes(executable: Path) -> list[str]:
    sortie = subprocess.run(["ldd", str(executable)], capture_output=True, text=True).stdout
    return sorted({l.split()[0] for l in sortie.splitlines() if "not found" in l})


def _version(executable: Path) -> tuple[int, str]:
    p = subprocess.run([str(executable), "-b", "--factory-startup", "--version"], capture_output=True, text=True,
                       timeout=300)
    return p.returncode, (p.stdout + p.stderr)


def assurer(cache: str | Path | None = None, *, exporter: bool = True) -> dict:
    """Blender 5.1.1 prêt à `-b` dans le cache ; rend un rapport et exporte AURORA_BLENDER. Lève RuntimeError au
    moindre écart (empreinte, version, bibliothèques non installables)."""
    debut = time.time()
    cache = Path(cache or os.environ.get("AURORA_BLENDER_CACHE")
                 or Path(os.environ.get("AURORA_POIDS", Path.home() / ".cache" / "aurora")) / "blender")
    cache.mkdir(parents=True, exist_ok=True)
    rapport: dict = {"version_attendue": VERSION, "archive": ARCHIVE, "source": URL_ARCHIVE,
                     "empreintes_officielles": URL_EMPREINTES, "cache": str(cache)}
    attendue = empreinte_publiee()
    rapport["sha256_publie"] = attendue
    archive = cache / ARCHIVE
    if archive.is_file() and _sha256(archive) == attendue:
        rapport["archive_reutilisee"] = True
    else:
        archive.unlink(missing_ok=True)
        t = time.time()
        _telecharger(archive)
        rapport["telechargement_s"] = round(time.time() - t, 1)
        rapport["archive_reutilisee"] = False
        vue = _sha256(archive)
        if vue != attendue:
            archive.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 de l'archive {vue} différent de l'empreinte publiée {attendue}")
    rapport["octets"] = archive.stat().st_size
    rapport["sha256_verifie"] = attendue
    dossier = cache / f"blender-{VERSION}-linux-x64"
    executable = dossier / "blender"
    marque = dossier / ".aurora_sha256"
    if not (executable.is_file() and marque.is_file() and marque.read_text().strip() == attendue):
        shutil.rmtree(dossier, ignore_errors=True)
        with tarfile.open(archive) as t:
            t.extractall(cache, filter="tar")
        marque.write_text(attendue)
    manque = _manquantes(executable)
    rapport["bibliotheques_manquantes"] = manque
    if manque:
        paquets = sorted({PAQUETS_APT[m] for m in manque if m in PAQUETS_APT})
        inconnues = [m for m in manque if m not in PAQUETS_APT]
        rapport["paquets_apt"] = paquets
        if paquets:
            env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
            subprocess.run(["apt-get", "update", "-qq"], env=env, capture_output=True)
            p = subprocess.run(["apt-get", "install", "-y", "-qq", *paquets], env=env, capture_output=True, text=True)
            if p.returncode:
                raise RuntimeError(f"apt-get install {' '.join(paquets)} : {p.stderr[-500:]}")
        reste = _manquantes(executable)
        if reste:
            raise RuntimeError(f"bibliothèques toujours manquantes : {reste} (sans paquet connu : {inconnues})")
    code, texte = _version(executable)
    rapport["version_lue"] = texte.strip().splitlines()[:6]
    if code != 0 or not re.search(rf"^Blender {re.escape(VERSION)}\b", texte, re.M):
        raise RuntimeError(f"`blender -b --version` (code {code}) ne rend pas Blender {VERSION} : {texte[-500:]}")
    rapport.update({"blender": str(executable), "duree_s": round(time.time() - debut, 1)})
    if exporter:
        os.environ["AURORA_BLENDER"] = str(executable)
    return rapport


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", default=None)
    ap.add_argument("--rapport", default=None, help="écrit le rapport JSON ici")
    a = ap.parse_args()
    rapport = assurer(a.cache)
    if a.rapport:
        Path(a.rapport).write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    print(json.dumps(rapport, ensure_ascii=False))
    print(f"AURORA_BLENDER={rapport['blender']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
