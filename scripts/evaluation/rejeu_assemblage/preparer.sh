#!/usr/bin/env bash
# Archive l'arbre de travail courant (fichiers suivis + non suivis, sans les sorties) dans entrees/depot.tar.
set -euo pipefail
ICI=$(cd "$(dirname "$0")" && pwd); RACINE=$(git -C "$ICI" rev-parse --show-toplevel)
mkdir -p "$ICI/entrees"
cd "$RACINE"
ls tests_agi/test_assemblage_memoire.py tests_agi/test_assemblage_premier_passage.py tests_agi/test_engineering_*.py \
   tests_agi/test_lecture_libre_drone.py tests_agi/test_volumes_balayes.py tests_agi/test_poutres_porte_a_faux.py \
   tests_agi/test_boite_lecture_libre.py tests_agi/test_lecture_drone_run3.py tests_agi/test_pivot_sur_arbre.py \
   tests_agi/test_mecanisme_traversant.py tests_agi/test_lecture_drone_run4.py tests_agi/test_corpus_fidelite.py \
   tests_agi/test_liaisons_dans_les_pieces.py tests_agi/test_objets_portes.py 2>/dev/null > "$ICI/entrees/tests_assemblage.txt"
{ git ls-files application/*.py application/*.html application/engineering_viewer_assets application/python-services/memoire_gpu.py \
    'application/python-services/engineering_*.py' agi_core tests_agi scripts/evaluation; \
  git ls-files --others --exclude-standard tests_agi scripts/evaluation application/*.py \
    'application/python-services/engineering_*.py'; } | sort -u \
  | grep -v '^scripts/evaluation/rejeu_assemblage/entrees/' > "$ICI/entrees/fichiers.txt"
tar -cf "$ICI/entrees/depot.tar" -T "$ICI/entrees/fichiers.txt" -C "$ICI/entrees" tests_assemblage.txt
du -h "$ICI/entrees/depot.tar"
