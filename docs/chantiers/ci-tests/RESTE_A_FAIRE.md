# Chantier « Tests de main verts » (CI Mission contracts) — reste à faire

Mis à jour : 06/12/2026 ~23 h 15 (heure de Paris). Branche `claude/project-thread-ncixxu`, PR 43 → `main`
(contient aussi la PR 35, répartiteur Kaggle/Colab).

## But
La CI `.github/workflows/mission-contracts.yml` (job `runtime`) doit être verte sur Ubuntu (Python 3.10 et 3.13),
Windows et macOS (3.13), sans masquer de vrai échec : on corrige le code quand c'est un vrai bug ; on n'ignore
(`skip` avec raison écrite) que ce qui exige une dépendance lourde absente, un GPU, ou une plateforme précise.

## Où on en est
- Suite ≈ 4 400 tests, ≈ 440 min de CPU (les juges de rendu tournent vraiment avec OpenCV). Découpée en 6 parts
  par OS × Python : `scripts/ci/decoupe_tests.py PART 6 -- <options pytest>` (répartition gloutonne selon
  `scripts/ci/durees_tests.json`). 24 jobs, 120 min chacun, 2700 s par test.
- Passage sur 2aa9a29 : 26/27 verts. Depuis, `main` (≈ 110 commits d'autres chantiers) a été fusionnée ; ses
  échecs ont été corrigés ici ou par le chantier simulation (PR 63, 68). main fusionnée jusqu'à la PR 119.
- Après fusion de la PR 43 : surveiller les exécutions sur `main` (déclenchées par les chemins listés en tête du
  workflow).

## Reste à faire (par priorité)
1. Lire la CI de la tête de la PR 43 :
   `gh api "repos/juancodepyandc/juan-of-bike-ia-linux/commits/<sha>/check-runs?per_page=100" --jq '.check_runs[] | select(.conclusion!="success") | "\(.id) \(.name)"'`
   puis le journal d'un job : `gh api repos/juancodepyandc/juan-of-bike-ia-linux/actions/jobs/<id>/logs | cut -c30- | grep -E "^(FAILED|ERROR) "`.
   (Les artefacts junit ne se téléchargent pas depuis le conteneur cloud : lire les journaux.)
2. Passage sur 33e6408 (06/12 soir) : 4 échecs, tous corrigés dans le lot poussé ensuite (ca15558) :
   - corpus drone (flèche 1/73) → PR 118 du fil simulation (référence physique corrigée, flèche jugée sous cas de
     service seulement), fusionnée ici ;
   - `test_engineering_pcb` sous Windows (UnicodeDecodeError) → tous les fichiers KiCad lus/écrits en UTF-8 (03cda3a) ;
   - `test_juge_3d_relief` (KeyError 'fidelite_reference') → pollution d'un autre test qui importe `juge_3d` sous
     `patch.dict(sys.modules)` : l'attribut `juge_3d.controles` restait périmé ; le test passe par
     `importlib.import_module` (1d61c43) ;
   - `test_engineering_conception::test_composants_reels_imposes_a_la_lecture_mecanique` (macOS) → coque du dessous
     du drone en 3 morceaux, corrigée par la PR 116 (fil « objets réalistes ») ; le message d'assertion montre
     désormais les contrôles en échec.
   - RESTE OUVERT : `test_engineering_style::test_radiocommande_*` → `trappe_coque_dessous` a 1,43 % de paroi
     < 1,2 mm (min 0,79 mm, seuil 1 %). CONFIÉ au fil « Rendre les objets générés réalistes » (clips/languettes à
     épaissir). Ne pas relâcher le seuil.
   - Corpus de fidélité et physique : domaine du fil « Simuler et valider le fonctionnement réel ».
   - Mémoire : un calcul FEM d'assemblage monte à ≈ 5,4 Go ; 3 tests en parallèle ont saturé 15 Go en local
     (OOM). Si un job CI meurt (« node down »), limiter `-n` pour ce fichier ou le marquer en série.
   - Une poussée annule la CI en cours : regrouper, mais pousser dès que tous les échecs connus sont corrigés.
3. Tout vert → fusionner la PR 43 (squash ou merge), puis vérifier la CI sur `main`.
4. Rafraîchir les durées après chaque passage complet : chaque part imprime `DUREE <s> <fichier>` ; prendre le
   maximum par fichier sur tous les jobs et réécrire `scripts/ci/durees_tests.json` (script en ligne dans
   l'historique du fil ; 10 lignes de Python).
5. Plus tard : `test_juge_3d_fidelite_perspective.py` coûte ≈ 100 CPU-min (Windows) : réduire la taille des cas
   sans réduire ce qui est vérifié.

## Pièges connus (tous déjà rencontrés)
- Windows : toujours `read_text/write_text/open(..., encoding="utf-8")` (cp1252 sinon) ; `os.kill(pid, 0)` y TUE
  le processus → utiliser `processus_vivant.pid_vivant` ; pas de `os.killpg`, `os.wait4`, `os.geteuid`,
  `resource`, `fcntl` ; chmod(0) n'empêche pas la lecture ; un exécutable doit finir en `.exe` ;
  `NamedTemporaryFile(delete=True)` ne se rouvre pas par son nom ; chemins en `\` (comparer avec `.as_posix()`).
  Unity Hub est installé sur les exécuteurs (sans éditeur) : ne jamais le prendre pour le moteur.
- macOS : pas de `/proc`, `RLIMIT_AS` refusé, `ru_maxrss` en octets (Ko sous Linux), pas de pypardiso
  (la FEM passe par pyamg).
- `trimesh` 5 change la tessellation : épinglé `>=4.3,<5` (CI et `application/python-services/requirements.txt`).
- Beaucoup de modules font `Image.MAX_IMAGE_PIXELS = None` à l'import : un test qui dépend de la garde PIL doit
  la remettre (monkeypatch).
- Tests chronométrés : meilleur de 3 ; budget de vitesse des matériaux vérifié sous Linux seulement.
- Une poussée sur la PR annule la CI en cours (`cancel-in-progress`) : regrouper les correctifs, mais les pousser
  dès que le passage est fini.
- `tests_agi/conftest.py` : ajoute `application/python-services` et la racine au `sys.path`, transforme en `skip`
  motivé les imports lourds absents (torch, numba…) et les modules Unix, isole le bilan avant/après.

## Lancer en local
```
pip install -e "aurora-remote-cli[test]" aiohttp flask flask-cors requests "trimesh>=4.3,<5" manifold3d pillow \
  scikit-image scikit-learn matplotlib opencv-python-headless pygltflib shapely rtree pytest-xdist pytest-timeout \
  mujoco pyamg pypardiso
python scripts/ci/decoupe_tests.py 1 6 -- -q -n auto -rfE --timeout=2700   # une part
python -m pytest -q -n 4 tests_agi/test_xxx.py                              # un fichier
```

## Règles du PC de Juan (si un test lourd y est lancé)
- 30,5 Go RAM, carte 16 Go ; toute tâche lourde passe par `scripts/verrou_lourd.sh` (file par tickets, jamais de
  flock direct). Les tests MCP « live stdio » ne tournent que sur le poste
  (`/home/juan/AuroraIA/application/.venv`).
- Disque presque plein : ne jamais supprimer les modèles Ollama utilisés ni SDXL ; les suppressions passent par
  une commande que Juan lance lui-même.
- Les places processeur Kaggle (`scripts/repartiteur.py`) peuvent rejouer la suite complète.
