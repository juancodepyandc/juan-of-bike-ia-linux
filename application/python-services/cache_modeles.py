"""Ménage exact des caches de modèles : doublons de contenu et variantes qu'aucun code ne charge.

Mesuré le 28/11/2026 : le poste porte deux caches du Hub (`~/.cache/huggingface/hub` et `modele/huggingface/hub`)
qui gardent chacun leur copie des mêmes poids, et des dépôts dont trois variantes sont téléchargées en deux formats
alors que le code n'en charge qu'une.

Deux gestes, tous deux sans perte de capacité :

1. `dedoublonner(caches)` — dans un cache du Hub, un blob de poids porte pour nom son empreinte SHA-256 : deux blobs
   de même nom et de même taille sont le même contenu. Un seul est gardé ; les autres deviennent des liens vers lui.
   Chaque chemin continue d'exister : aucun chargeur n'est cassé, quel que soit le cache qu'il lit.
2. `retirer(caches, depot, motifs)` — retire d'un dépôt les fichiers dont le chemin (relatif à l'instantané)
   correspond à un motif donné par l'appelant, puis leurs blobs quand plus rien ne les désigne. Le motif dit ce
   qu'aucun code ne charge : ce module ne le devine pas.

Rien n'est modifié sans `appliquer=True` (ou `--appliquer`) : par défaut le module rend seulement ce qu'il ferait.
Un fichier retiré se retélécharge depuis le Hub ; un lien posé par le dédoublonnage ne retire aucune capacité.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

SCHEMA = "aurora.cache-modeles.v1"
# Un blob stocké par le protocole des gros fichiers du Hub porte pour nom son SHA-256 : 64 chiffres hexadécimaux.
EMPREINTE = re.compile(r"^[0-9a-f]{64}$")
# Sous cette taille le gain d'un lien est négligeable (fichiers de configuration) : 1 Mio.
TAILLE_MINIMALE = 1 << 20


def _blobs(cache: Path):
    """Blobs réels (pas les liens) d'un cache : (chemin, taille)."""
    for depot in sorted(cache.glob("*--*")):
        dossier = depot / "blobs"
        if not dossier.is_dir():
            continue
        for f in dossier.iterdir():
            if f.is_symlink() or not f.is_file():
                continue
            yield f, f.stat().st_size


def _liens_vers(caches: list[Path], cible: Path) -> list[Path]:
    """Liens des dossiers de blobs, de tous les caches, qui désignent `cible`."""
    reel = cible.resolve()
    trouves = []
    for cache in caches:
        for lien in cache.glob("*--*/blobs/*"):
            if lien.is_symlink() and lien.resolve() == reel:
                trouves.append(lien)
    return trouves


def dedoublonner(caches: list[str | Path], *, appliquer: bool = False) -> dict[str, Any]:
    """Remplace par un lien chaque blob dont un autre blob a la même empreinte SHA-256 et la même taille.

    Le blob gardé est celui du premier cache de la liste qui le porte. Rend les gestes et le gain en octets."""
    caches = [Path(c).expanduser() for c in caches]
    groupes: dict[tuple[str, int], list[Path]] = {}
    for cache in caches:
        if not cache.is_dir():
            continue
        for chemin, taille in _blobs(cache):
            if taille >= TAILLE_MINIMALE and EMPREINTE.match(chemin.name):
                groupes.setdefault((chemin.name, taille), []).append(chemin)
    gestes, gain, pannes = [], 0, []
    for (nom, taille), chemins in sorted(groupes.items(), key=lambda g: -g[0][1]):
        if len(chemins) < 2:
            continue
        garde = chemins[0]
        for autre in chemins[1:]:
            geste = {"empreinte": nom, "octets": taille, "garde": str(garde), "devient_un_lien": str(autre)}
            if appliquer:
                try:
                    provisoire = autre.with_name(autre.name + ".lien")
                    if provisoire.is_symlink() or provisoire.exists():
                        provisoire.unlink()
                    os.symlink(garde, provisoire)
                    os.replace(provisoire, autre)            # remplacement atomique : le chemin ne manque jamais
                except OSError as erreur:
                    pannes.append({**geste, "panne": "%s: %s" % (type(erreur).__name__, erreur)})
                    continue
            gestes.append(geste)
            gain += taille
    return {"geste": "dedoublonner", "applique": appliquer, "liens": len(gestes), "gain_octets": gain,
            "pannes": pannes, "detail": gestes}


def retirer(caches: list[str | Path], depot: str, motifs: list[str], *, appliquer: bool = False) -> dict[str, Any]:
    """Retire du dépôt `depot` (nom de dossier du cache, « models--org--nom ») les fichiers d'instantané dont le
    chemin relatif correspond à l'un des `motifs`, puis les blobs que plus rien ne désigne."""
    caches = [Path(c).expanduser() for c in caches]
    retires, gardes_car_designes, gain, pannes = [], [], 0, []
    for cache in caches:
        racine = cache / depot
        if not (racine / "snapshots").is_dir():
            continue
        entrees = [e for e in (racine / "snapshots").rglob("*") if e.is_symlink() or e.is_file()]
        vises = [e for e in entrees if any(fnmatch.fnmatch(str(e.relative_to(racine / "snapshots")).split("/", 1)[-1], m)
                                          for m in motifs)]
        restants = {e.resolve() for e in entrees if e not in vises}
        for entree in vises:
            blob = entree.resolve()
            relatif = str(entree.relative_to(racine))
            try:
                taille = blob.stat().st_size if blob.is_file() else 0
                if appliquer:
                    entree.unlink()
                retires.append({"cache": str(cache), "fichier": relatif, "octets": taille})
                if not blob.is_file() or blob in restants:
                    continue
                ailleurs = [l for l in _liens_vers(caches, blob)]
                if ailleurs:
                    gardes_car_designes.append({"blob": str(blob), "designe_par": [str(l) for l in ailleurs]})
                    continue
                if appliquer:
                    # le chemin du blob dans le dépôt peut lui-même être un lien posé par un dédoublonnage
                    chemin_du_depot = racine / "blobs" / blob.name
                    if chemin_du_depot.is_symlink():
                        chemin_du_depot.unlink()
                    else:
                        blob.unlink()
                        gain += taille
                else:
                    gain += taille
                restants.discard(blob)
            except OSError as erreur:
                pannes.append({"fichier": relatif, "panne": "%s: %s" % (type(erreur).__name__, erreur)})
        if appliquer:
            for dossier in sorted((racine / "snapshots").rglob("*"), key=lambda d: -len(d.parts)):
                if dossier.is_dir() and not dossier.is_symlink() and not any(dossier.iterdir()):
                    dossier.rmdir()
    return {"geste": "retirer", "depot": depot, "motifs": motifs, "applique": appliquer, "fichiers": len(retires),
            "gain_octets": gain, "blobs_gardes_car_designes_ailleurs": gardes_car_designes, "pannes": pannes,
            "detail": retires}


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description="Ménage exact des caches de modèles (à blanc par défaut)")
    analyseur.add_argument("--cache", action="append", required=True, help="dossier « hub » d'un cache ; le premier garde")
    analyseur.add_argument("--retirer", action="append", nargs="+", default=[], metavar=("DEPOT", "MOTIF"),
                           help="dépôt du cache puis motifs de chemins à retirer (relatifs à l'instantané)")
    analyseur.add_argument("--dedoublonner", action="store_true")
    analyseur.add_argument("--journal", default=None)
    analyseur.add_argument("--appliquer", action="store_true")
    a = analyseur.parse_args(arguments)
    libre_avant = shutil.disk_usage(Path(a.cache[0]).expanduser()).free
    bilan: dict[str, Any] = {"schema": SCHEMA, "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "caches": a.cache,
                             "applique": a.appliquer, "gestes": []}
    for demande in a.retirer:
        bilan["gestes"].append(retirer(a.cache, demande[0], demande[1:], appliquer=a.appliquer))
    if a.dedoublonner:
        bilan["gestes"].append(dedoublonner(a.cache, appliquer=a.appliquer))
    bilan["gain_octets"] = sum(g["gain_octets"] for g in bilan["gestes"])
    bilan["libre_avant_octets"] = libre_avant
    bilan["libre_apres_octets"] = shutil.disk_usage(Path(a.cache[0]).expanduser()).free
    if a.journal:
        Path(a.journal).parent.mkdir(parents=True, exist_ok=True)
        Path(a.journal).write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    for g in bilan["gestes"]:
        print("%s %s : %d fichier(s), %.1f Go%s" % (g["geste"], g.get("depot", ""), g.get("fichiers", g.get("liens", 0)),
                                                    g["gain_octets"] / 2 ** 30, " — pannes : %d" % len(g["pannes"]) if g["pannes"] else ""))
    print("%s : %.1f Go ; libre %.1f → %.1f Go" % ("appliqué" if a.appliquer else "à blanc", bilan["gain_octets"] / 2 ** 30,
                                                  libre_avant / 2 ** 30, bilan["libre_apres_octets"] / 2 ** 30))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
