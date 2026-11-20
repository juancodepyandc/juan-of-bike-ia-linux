#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""poids_doublons — retrouve les fichiers de poids présents plusieurs fois et les réunit sans rien retirer.

Deux copies d'un même fichier (même empreinte SHA-256) dans deux caches occupent deux fois la place. Les réunir
par un lien physique rend cette place sans supprimer aucun chemin : chaque dossier garde son fichier, les deux
noms désignent les mêmes octets. Aucun service n'a donc à être reconfiguré.

Garanties :
  1. Sans `--executer`, rien n'est modifié : la commande liste ce qu'elle ferait.
  2. Deux fichiers ne sont réunis que si leur taille ET leur empreinte complète sont identiques, relues au
     moment d'agir, et s'ils sont sur le même disque (un lien physique ne traverse pas les disques).
  3. Le remplacement est atomique : le lien est créé sous un nom provisoire puis renommé par-dessus la copie.
     Une interruption laisse soit l'ancienne copie, soit le lien, jamais un fichier manquant.
  4. Les liens symboliques ne sont jamais suivis ni remplacés.

Usage :
    python poids_doublons.py --racine DOSSIER [--racine DOSSIER ...] [--taille-min-mo 200] [--executer]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
from typing import Any

SCHEMA = "aurora.poids-doublons.v1"


def empreinte(chemin: str | Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as flux:
        for bloc in iter(lambda: flux.read(8 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def recenser(racines: list[str | Path], taille_min: int = 200 << 20) -> dict[str, Any]:
    """Groupes de fichiers identiques (empreinte complète) occupant des emplacements distincts du disque."""
    par_taille: dict[int, list[tuple[int, int, str]]] = collections.defaultdict(list)
    vus: set[tuple[int, int, str]] = set()
    for racine in racines:
        for dossier, _, fichiers in os.walk(racine, followlinks=False):
            for nom in fichiers:
                chemin = os.path.join(dossier, nom)
                if os.path.islink(chemin):
                    continue
                try:
                    etat = os.stat(chemin)
                except OSError:
                    continue
                cle = (etat.st_dev, etat.st_ino, chemin)
                if etat.st_size >= taille_min and cle not in vus:
                    vus.add(cle)
                    par_taille[etat.st_size].append(cle)
    groupes = []
    for taille, membres in par_taille.items():
        if len({(d, i) for d, i, _ in membres}) < 2:
            continue
        par_empreinte: dict[str, list[tuple[int, int, str]]] = collections.defaultdict(list)
        for membre in membres:
            par_empreinte[empreinte(membre[2])].append(membre)
        for somme, identiques in par_empreinte.items():
            emplacements = {(d, i) for d, i, _ in identiques}
            if len(emplacements) < 2:
                continue
            groupes.append({"sha256": somme, "octets": taille,
                            "meme_disque": len({d for d, _, _ in identiques}) == 1,
                            "recuperable_octets": taille * (len(emplacements) - 1),
                            "chemins": sorted(c for _, _, c in identiques)})
    groupes.sort(key=lambda g: -g["recuperable_octets"])
    return {"schema": SCHEMA, "fichiers_examines": len(vus), "groupes": groupes,
            "recuperable_octets": sum(g["recuperable_octets"] for g in groupes if g["meme_disque"])}


def relier(groupe: dict[str, Any], executer: bool = False) -> dict[str, Any]:
    """Réunit les copies d'un groupe sur la première. Rend ce qui a été fait, ou ce qui le serait."""
    rapport: dict[str, Any] = {"sha256": groupe["sha256"], "reference": None, "relies": [], "ignores": []}
    chemins = [c for c in groupe["chemins"] if os.path.isfile(c) and not os.path.islink(c)]
    if len(chemins) < 2:
        rapport["ignores"].append({"motif": "moins de deux copies présentes"})
        return rapport
    reference = chemins[0]
    etat_reference = os.stat(reference)
    rapport["reference"] = reference
    if executer and empreinte(reference) != groupe["sha256"]:
        rapport["ignores"].append({"chemin": reference, "motif": "empreinte de la référence changée depuis le recensement"})
        return rapport
    for copie in chemins[1:]:
        etat = os.stat(copie)
        if (etat.st_dev, etat.st_ino) == (etat_reference.st_dev, etat_reference.st_ino):
            continue                                   # déjà le même fichier
        if etat.st_dev != etat_reference.st_dev:
            rapport["ignores"].append({"chemin": copie, "motif": "autre disque"})
            continue
        if etat.st_size != etat_reference.st_size:
            rapport["ignores"].append({"chemin": copie, "motif": "taille différente"})
            continue
        if not executer:
            rapport["relies"].append({"chemin": copie, "octets": etat.st_size, "fait": False})
            continue
        if empreinte(copie) != groupe["sha256"]:
            rapport["ignores"].append({"chemin": copie, "motif": "empreinte changée depuis le recensement"})
            continue
        provisoire = copie + ".lien-en-cours"
        try:
            if os.path.lexists(provisoire):
                os.unlink(provisoire)
            os.link(reference, provisoire)
            os.replace(provisoire, copie)
        except OSError as erreur:
            if os.path.lexists(provisoire):
                os.unlink(provisoire)
            rapport["ignores"].append({"chemin": copie, "motif": "lien impossible : %s" % erreur})
            continue
        rapport["relies"].append({"chemin": copie, "octets": etat.st_size, "fait": True})
    return rapport


def main() -> int:
    analyse = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    analyse.add_argument("--racine", action="append", required=True, help="dossier à parcourir (répétable)")
    analyse.add_argument("--taille-min-mo", type=int, default=200)
    analyse.add_argument("--executer", action="store_true", help="réunit réellement les copies")
    arguments = analyse.parse_args()
    recensement = recenser(arguments.racine, arguments.taille_min_mo << 20)
    actions = [relier(groupe, executer=arguments.executer) for groupe in recensement["groupes"]]
    libere = sum(r["octets"] for a in actions for r in a["relies"] if r["fait"])
    print(json.dumps({**recensement, "execute": arguments.executer, "actions": actions,
                      "libere_octets": libere}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
