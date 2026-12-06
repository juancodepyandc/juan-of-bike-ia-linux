#!/usr/bin/env python3
"""Télécharge les cartes d'environnement HDR (photos de studio réelles, licence CC0, Poly Haven) du rendu studio des
assemblages dans application/assets/rendu/. Le rendu (`engineering_assembly_export.rendre_studio`) les prend s'ils
sont présents, sinon il garde son dégradé et ses sources surfaciques. Rien n'est publié ; les fichiers restent hors
de git (.gitignore).

Usage : python3 scripts/assets_rendu.py [--resolution 4k]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

DOSSIER = Path(__file__).resolve().parents[1] / "application" / "assets" / "rendu"
# Studios de prise de vue produit : boîtes à lumière douces, fond neutre (le premier par ordre alphabétique sert)
HDRI = ("a_studio_small_09", "b_studio_small_03", "c_photo_studio_loft_hall")


def telecharger(nom: str, resolution: str) -> Path:
    ident = nom.split("_", 1)[1]
    with urllib.request.urlopen(f"https://api.polyhaven.com/files/{ident}", timeout=60) as r:
        fichiers = json.load(r)
    url = fichiers["hdri"][resolution]["hdr"]["url"]
    cible = DOSSIER / f"{nom}_{resolution}.hdr"
    if cible.is_file() and cible.stat().st_size > 0:
        return cible
    temporaire = cible.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=600) as r, open(temporaire, "wb") as f:
        while bloc := r.read(1 << 20):
            f.write(bloc)
    temporaire.replace(cible)
    return cible


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--resolution", default="4k", choices=("1k", "2k", "4k", "8k"))
    a = ap.parse_args()
    DOSSIER.mkdir(parents=True, exist_ok=True)
    for nom in HDRI:
        try:
            print(telecharger(nom, a.resolution))
        except Exception as exc:  # noqa: BLE001 — un studio indisponible n'empêche pas les autres
            print(f"{nom} : {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
