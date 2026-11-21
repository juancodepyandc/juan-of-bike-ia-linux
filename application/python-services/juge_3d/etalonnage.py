"""Étalonnage : mesurer un lot de fichiers connus avec tous les instruments, pour donner une origine aux seuils.

Un seuil du verdict n'est pas choisi : il est posé entre ce que mesurent des fichiers dont on sait qu'ils sont
bons (références professionnelles ouvertes) et ce que mesurent des fichiers dont le défaut est connu. Cet outil
produit ces mesures, datées et rejouables. Il ne décide rien : il écrit un tableau.

Manifeste (JSON) : une liste d'entrées {"fichier": ..., "etiquette": texte libre pour le lecteur,
"reference": image détourée ou absente, "verite": maillage exact ou absent, "plus_grande_dimension_mm": ...}.
Les chemins relatifs le sont à la racine du dépôt. L'étiquette n'est lue par aucun code.

    python -m juge_3d.etalonnage --manifeste M.json --sortie S.json [--instruments solidite,texture] [--reprendre]
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from juge_3d import mesures

SCHEMA = "aurora.juge-3d.etalonnage.v1"
RACINE = Path(__file__).resolve().parents[3]


def _chemin(valeur: str | None) -> Path | None:
    if not valeur:
        return None
    p = Path(valeur)
    return p if p.is_absolute() else RACINE / p


def _ecrire(donnees: dict[str, Any], sortie: Path) -> None:
    sortie.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(sortie.parent), prefix=sortie.name, suffix=".tmp")
    with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
        json.dump(donnees, flux, ensure_ascii=False, indent=1)
    os.replace(provisoire, sortie)


def etalonner(manifeste: list[dict[str, Any]], sortie: Path, instruments: list[str] | None = None,
              reprendre: bool = False) -> dict[str, Any]:
    """Mesure chaque entrée et écrit le tableau après chacune : un lot interrompu garde ce qui est fait."""
    donnees: dict[str, Any] = {"schema": SCHEMA, "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "entrees": []}
    faits: dict[str, dict[str, Any]] = {}
    if reprendre and sortie.is_file():
        try:
            ancien = json.loads(sortie.read_text(encoding="utf-8"))
            faits = {e["fichier"]: e for e in ancien.get("entrees", [])}
        except (OSError, ValueError, KeyError):
            faits = {}
    for entree in manifeste:
        fichier = _chemin(entree.get("fichier"))
        cle = str(entree.get("fichier"))
        deja = faits.get(cle)
        voulus = [n for n in mesures.INSTRUMENTS if instruments is None or n in instruments]
        if deja and all(n in (deja.get("instruments") or {}) and not (deja["instruments"][n].get("absent"))
                        for n in voulus):
            donnees["entrees"].append(deja)
            continue
        print("ETALONNAGE:%s" % cle, flush=True)
        debut = time.monotonic()
        rapports = mesures.mesurer_tout(fichier, reference=_chemin(entree.get("reference")),
                                        verite=_chemin(entree.get("verite")),
                                        plus_grande_dimension_mm=entree.get("plus_grande_dimension_mm"),
                                        instruments=instruments)
        instruments_faits = dict((deja or {}).get("instruments") or {})
        instruments_faits.update(rapports["instruments"])
        donnees["entrees"].append({"fichier": cle, "etiquette": entree.get("etiquette"),
                                   "reference": entree.get("reference"), "verite": entree.get("verite"),
                                   "duree_s": round(time.monotonic() - debut, 1), "instruments": instruments_faits})
        _ecrire(donnees, sortie)
    _ecrire(donnees, sortie)
    return donnees


def tableau(donnees: dict[str, Any], chemins: list[str]) -> list[dict[str, Any]]:
    """Une ligne par fichier, une colonne par mesure demandée (chemins pointés, voir `mesures.lire`)."""
    lignes = []
    for entree in donnees.get("entrees", []):
        ligne: dict[str, Any] = {"fichier": entree["fichier"], "etiquette": entree.get("etiquette")}
        for chemin in chemins:
            ligne[chemin] = mesures.lire(entree, chemin)
        lignes.append(ligne)
    return lignes


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Mesurer un lot de fichiers connus avec les instruments du juge")
    a.add_argument("--manifeste", required=True)
    a.add_argument("--sortie", required=True)
    a.add_argument("--instruments", help="liste séparée par des virgules (tous par défaut)")
    a.add_argument("--reprendre", action="store_true", help="ne remesure pas ce que la sortie contient déjà")
    a.add_argument("--colonnes", help="mesures à afficher, chemins pointés séparés par des virgules")
    args = a.parse_args(arguments)
    manifeste = json.loads(Path(args.manifeste).read_text(encoding="utf-8"))
    entrees = manifeste["entrees"] if isinstance(manifeste, dict) else manifeste
    choisis = [n.strip() for n in args.instruments.split(",")] if args.instruments else None
    donnees = etalonner(entrees, Path(args.sortie), choisis, args.reprendre)
    if args.colonnes:
        for ligne in tableau(donnees, [c.strip() for c in args.colonnes.split(",")]):
            print(json.dumps(ligne, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
