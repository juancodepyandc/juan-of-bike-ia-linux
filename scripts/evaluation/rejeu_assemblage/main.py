"""Job distant (scripts/kaggle_lourd.py) : rejoue le corpus de fidélité et les tests d'assemblage sur le processeur
d'une machine distante, pour ne pas charger le poste pendant qu'il fait tourner un calcul lourd.

Le code vient de l'archive entrees/depot.tar, faite par preparer.sh depuis l'arbre de travail (modifications non
commitées comprises) : on teste exactement ce qu'on s'apprête à pousser. Sorties : corpus.log, corpus.json (rapport),
corpus_fidelite_reference.json (référence montée, sans régression), tests.log, et les codes de sortie dans codes.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

SORTIES = Path(os.environ.get("AURORA_SORTIES", "sorties"))
ENTREES = Path(os.environ.get("AURORA_ENTREES", "entrees"))
TEMP = Path(os.environ.get("AURORA_TEMP", "/tmp"))
SORTIES.mkdir(parents=True, exist_ok=True)


def main() -> int:
    depot = TEMP / "depot"
    depot.mkdir(parents=True, exist_ok=True)
    with tarfile.open(ENTREES / "depot.tar") as archive:
        archive.extractall(depot, filter="data")
    tests = (depot / "tests_assemblage.txt").read_text().split()
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", PYTHONPATH=str(depot), AURORA_ATTENTE_MEMOIRE_S="0")
    codes = {}
    with open(SORTIES / "corpus.log", "w") as log:
        codes["corpus"] = subprocess.run([sys.executable, "scripts/evaluation/corpus_fidelite_assemblage.py", "--enregistrer"], cwd=depot,
                                         env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    rapports = sorted((depot / "application/output/3d/assemblages/corpus_fidelite").glob("*.json"))
    if rapports:
        (SORTIES / "corpus.json").write_text(rapports[-1].read_text())
    # la référence ne fait que monter (--enregistrer refuse toute régression) : elle revient pour être commitée
    (SORTIES / "corpus_fidelite_reference.json").write_text(
        (depot / "tests_agi/fixtures/corpus_fidelite_reference.json").read_text())
    with open(SORTIES / "tests.log", "w") as log:
        codes["tests"] = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
                                        cwd=depot, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    (SORTIES / "codes.json").write_text(json.dumps(codes))
    print(json.dumps(codes), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
