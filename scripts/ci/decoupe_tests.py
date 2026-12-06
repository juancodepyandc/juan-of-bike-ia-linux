"""Répartit les fichiers de test de la CI en N parts de durée voisine.

Usage : python scripts/ci/decoupe_tests.py <part> <nombre_de_parts> [dossier ...]
Affiche les fichiers de la part demandée (numérotée à partir de 1), un par ligne.

Les durées viennent de `durees_tests.json` (secondes par fichier, mesurées sur un passage complet de la suite) ;
un fichier absent de la table pèse selon sa taille, à raison de 1 s par Ko. La répartition est gloutonne : du plus
long au plus court, chaque fichier va à la part la moins chargée. Elle est déterministe, donc chaque part d'une même
révision voit les mêmes fichiers sur Linux, Windows et macOS, et la réunion des parts couvre toute la suite.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
DUREES = Path(__file__).with_name("durees_tests.json")


def repartir(nombre: int, dossiers: list[str]) -> list[list[str]]:
    connues = json.loads(DUREES.read_text(encoding="utf-8")) if DUREES.is_file() else {}
    fichiers = sorted({f.relative_to(RACINE).as_posix()
                       for d in dossiers for f in (RACINE / d).rglob("test_*.py")})
    poids = {f: float(connues.get(f, (RACINE / f).stat().st_size / 1024)) for f in fichiers}
    parts: list[list[str]] = [[] for _ in range(nombre)]
    charges = [0.0] * nombre
    for f in sorted(fichiers, key=lambda f: (-poids[f], f)):
        i = min(range(nombre), key=lambda i: (charges[i], i))
        parts[i].append(f)
        charges[i] += poids[f]
    return [sorted(p) for p in parts]


def main(argv: list[str]) -> int:
    part, nombre = int(argv[1]), int(argv[2])
    if not 1 <= part <= nombre:
        raise SystemExit(f"part {part} hors de 1..{nombre}")
    dossiers = argv[3:] or ["tests_agi", "tests_auto_rl"]
    print("\n".join(repartir(nombre, dossiers)[part - 1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
