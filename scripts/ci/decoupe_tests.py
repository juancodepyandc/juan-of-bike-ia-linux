"""Répartit les fichiers de test de la CI en N parts de durée voisine.

Usage : python scripts/ci/decoupe_tests.py <part> <nombre_de_parts> [dossier ...] [-- options de pytest]
Sans « -- », affiche les fichiers de la part demandée (numérotée à partir de 1), un par ligne. Avec « -- », lance
pytest sur ces fichiers dans le même processus, avec les options qui suivent : aucune liste ne passe par le shell,
ce qui évite les fins de ligne et les chemins propres à Windows.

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
    options_pytest = None
    if "--" in argv:
        i = argv.index("--")
        argv, options_pytest = argv[:i], argv[i + 1:]
    part, nombre = int(argv[1]), int(argv[2])
    if not 1 <= part <= nombre:
        raise SystemExit(f"part {part} hors de 1..{nombre}")
    dossiers = argv[3:] or ["tests_agi", "tests_auto_rl"]
    fichiers = repartir(nombre, dossiers)[part - 1]
    if options_pytest is None:
        print("\n".join(fichiers))
        return 0
    import os
    import pytest
    os.chdir(RACINE)
    # Comme `python -m pytest` lancé depuis la racine : le dépôt est importable (`from application import …`).
    sys.path.insert(0, str(RACINE))
    print(f"part {part}/{nombre} : {len(fichiers)} fichiers de test", flush=True)
    code = int(pytest.main([*fichiers, *options_pytest]))
    _publier_durees(options_pytest)
    return code


def _publier_durees(options: list[str]) -> None:
    """Écrit dans le journal la durée mesurée de chaque fichier (lignes « DUREE <secondes> <fichier> ») à partir du
    rapport JUnit, pour tenir `durees_tests.json` à jour depuis les vraies exécutions de la CI."""
    import collections
    import xml.etree.ElementTree as ET

    chemin = next((o.split("=", 1)[1] for o in options if o.startswith("--junitxml=")), None)
    if not chemin or not Path(chemin).is_file():
        return
    durees: collections.Counter = collections.Counter()
    for cas in ET.parse(chemin).iter("testcase"):
        morceaux = (cas.get("classname") or "").split(".")
        for n in range(len(morceaux), 0, -1):
            candidat = "/".join(morceaux[:n]) + ".py"
            if (RACINE / candidat).is_file():
                durees[candidat] += float(cas.get("time") or 0)
                break
    for fichier, secondes in sorted(durees.items()):
        print(f"DUREE {secondes:.1f} {fichier}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
