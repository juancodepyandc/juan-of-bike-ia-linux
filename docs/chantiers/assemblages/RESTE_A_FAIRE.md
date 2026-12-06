# Chantier « assemblages d'ingénierie » : état et reste à faire

Fichier de reprise : une autre IA, ou le modèle local de Juan, doit pouvoir continuer seule à partir d'ici.
Le mettre à jour à chaque lot (un lot = une passe mesurée, une loi fusionnée ou une décision prise).
La source documentaire reste [ARCHITECTURE_MAITRE.md](../../../ARCHITECTURE_MAITRE.md) (§ 1.41, puis § 1.51 à 1.58).
Ce fichier dit seulement où on en est et quoi faire ensuite.

Dernière mise à jour : 06/12/2026, 22 h 15 (main `efc8040`, passes A/B déposées).

## 1. Où on en est

**But.** Une demande en français (« un châssis de drone quadrirotor… ») produit un assemblage conforme dès le
**premier tour** de lecture du modèle local : pièces, matières, procédés, liaisons, usinages, contrôles mesurés, glTF
articulé, éclaté et rendus f3d. Objectif chiffré : **8 sujets sur 8 conformes au premier tour, sur 3 tirages**.

**Modèle de lecture.** `orcarouter/Qwen3.8-27B-Uncensored:latest` (Ollama, 17 Go en Q4), premier de `PREFERENCES` dans
`application/engineering_requirements.py`. Sur le poste (carte de 16 Go), il déborde sur le processeur, environ
1,5 min par tour sans réflexion.

### Dernières passes réelles (premier tour, par sujet)

Passe de référence : **main `6e0cdf0`**, Kaggle 2×T4, options de production, 3 tirages par sujet, 2 h 20 de calcul.
Sorties :
`/home/juan/AuroraIA/application/output/calcul_distant/repartiteur/faits/20261206-080123-corpus-assemblages-6e0cdf0/execution/20261206-081849-362378/sorties/`

| Sujet (`corpus_fidelite.json`) | 1er tour conforme |
|---|---|
| drone quadrirotor | 2/3 |
| boîte à charnière | 2/3 |
| table | 2/3 |
| étagère | 3/3 |
| voiture RC 1/10 | 0/3 |
| support mural | 0/3 |
| pince à charnière | 0/3 |
| boîtier vissé | 0/3 |
| **Total** | **9/24** |

Passes précédentes (un tirage par sujet, trop bruité pour décider seul) :
- main `305fa7b`, Colab G4, sans la consigne : 1er tour 1/8, en fin de boucle 2/8 ;
- `767da22`, Kaggle 2×T4, avec la consigne de cohérence géométrique : 1er tour 2/8, en fin de boucle 4/8.
  La consigne a été fusionnée parce qu'aucun sujet ne baissait.

Depuis `6e0cdf0`, main a reçu `b390a50` : la **loi du bras**, `_charge_au_rayon_ecrit`. Un décalage plan sur un bras
rayonnant se lit comme une distance au centre de rayonnement. Elle n'est pas encore mesurée sur le vrai modèle (passe
`asm-main-b390a50-g2` en file).

### Corpus de fidélité (rejeu sans modèle)

- Fixtures : `tests_agi/fixtures/corpus_fidelite.json`. Ce sont 53 lectures réelles (premiers tours de vrais runs) plus
  des lectures « écrites ».
- Références du cliquet : `tests_agi/fixtures/corpus_fidelite_reference.json` (géométrie) et
  `corpus_fidelite_reference_physique.json` (éléments finis, vol, imprimabilité, roulage).
- État rejoué le 06/12 à 19 h 32 sur main `9886a86` : **29/53 lectures réelles conformes en géométrie, 28/53 avec
  les règles physiques** (taux 0,472). La poussée/poids refuse le drone `colab_0612`. Aucune régression. Rapport :
  `application/output/3d/assemblages/corpus_fidelite/<horodatage>.json`, dans l'arbre où le script tourne.
- Cliquet : une lecture conforme qui devient refusée est une **régression**. Le script sort alors en code 1 et la
  correction est refusée. `--enregistrer` ne fait que monter la référence. Le test `tests_agi/test_corpus_fidelite.py`
  tient ce cliquet.

### Branches et PR

- `main` : tout ce qui est mesuré et accepté.
- **PR #48 fusionnée dans main le 06/12 à 21 h** (`6d43f54`), à la demande de Juan, sans attendre la vraie passe.
  Elle apporte la réparation déterministe, active par défaut : un écart qui n'a qu'un seul remède, celui d'agrandir une
  cote non écrite, est appliqué comme une hypothèse tracée. Elle apporte aussi la consigne `63b2bfb` : épaisseur de
  tablette selon Z, « dedans » seulement dans un bac, sortie d'une tige traversante le long de son axe, pièces nommées
  déclarées. Avant la fusion, sur le processeur : corpus à 28/53 (ni régression, ni progrès) et 120 tests du chantier
  verts ; rejoué après fusion sur `6d43f54` : toujours 28/53, aucune régression. **Engagement** : si la vraie passe (3 tirages, machine égale) montre une baisse du premier tour sur un sujet,
  revenir en arrière sur la partie fautive (`git revert` de `63b2bfb` ou de `db70285`).
  https://github.com/juancodepyandc/juan-of-bike-ia-linux/pull/48
- Worktrees de ce chantier sur le PC : `/home/juan/AuroraIA.worktrees/assemblages-dev` (détaché),
  `assemblages-integration` (branche de la PR #48), `assemblages-run` (ancien run),
  `assemblages-run-sorties` (rendus f3d et GLB des runs du drone, de la boîte et de la voiture).

### Passes en file au répartiteur

**A/B à machine égale** (déposées le 06/12 à 22 h 13, cibles `colab-g4,kaggle`). Chaque job compare, dans la même
session et sur la même machine, `8e7c294` (main sans la consigne de la PR #48) et `efc8040` (main avec la consigne et
les lois du soir), 3 tirages entrelacés par commit :

| Id | Sujets |
|---|---|
| `20261206-221340-asm-ab-8e7c294-efc8040-g1` | voiture, pince |
| `20261206-221340-asm-ab-8e7c294-efc8040-g2` | support mural, boîtier |
| `20261206-221340-asm-ab-8e7c294-efc8040-g3` | drone, boîte |
| `20261206-221340-asm-ab-8e7c294-efc8040-g4` | table, étagère |

Lire `sorties/comparaison.json` : `par_sujet` de chaque commit (tirages, premier tour, final). Le détail est dans
`sorties/<commit>/t<k>/resultats.json` et `lectures/`. Règle : si un sujet baisse au premier tour avec `efc8040`,
revenir en arrière sur la partie fautive de la consigne.

Les 8 anciennes passes (ae13e3b, 63b2bfb, b390a50, sans garantie de machine égale) ont été retirées sans tourner.
Elles sont rangées dans `application/output/calcul_distant/repartiteur/retires/`, avec une ligne RETIRE au journal.
Seule `20261206-151539-corpus-assemblages-consigne-63b2bfb` reste en cours sur Kaggle : un noyau Kaggle en file ne
s'annule pas. Son résultat vaudra pour la consigne seule, sans comparaison.

**Demi-passe locale** (déposée le 06/12 à 20 h 20) : commit `8e7c294`, PC (RTX 5070 Ti 16 Go, modèle complété par le
processeur), sujets voiture, pince, support et boîtier × 3 tirages. Ticket sous `verrou_lourd.sh` (attente jusqu'à
12 h, derrière les autres fils). Unité `aurora-asm-passe-locale-8e7c294` (`systemctl --user status …`). Sorties et
`machine.json` : `/home/juan/AuroraIA.worktrees/assemblages-run-sorties/passe-locale-8e7c294/` (`resultats.json`,
`passe.log`). Elle s'arrête proprement si une passe distante du même commit et d'un sujet commun part avant elle. Le
code tourne depuis le worktree `/home/juan/AuroraIA.worktrees/assemblages-run`, figé à `8e7c294` : ne pas le
déplacer tant que l'unité tourne. Machine différente de Kaggle : à comparer à une passe locale, pas à `6e0cdf0`.

Vérifier leur état avec `python3 scripts/repartiteur.py etat`. Les sorties arrivent sous
`/home/juan/AuroraIA/application/output/calcul_distant/repartiteur/faits/<id>/execution/<horodatage>/sorties/`.

### Tests

Tests du chantier : `tests_agi/test_engineering_*.py`, `test_assemblage_*.py`, `test_corpus_fidelite.py`,
`test_lecture_*.py` et `test_boite_lecture_libre.py`. Pour l'état mesuré à la dernière mise à jour, voir
« Tests rouges connus » en fin de fichier.

## 2. Reste à faire, par priorité

Lot du 06/12 au soir, fait : motif polaire « dedans » un bac, quatre exemplaires hors diagonale aux coins, pose par
gravité d'un objet porté (liaison « appui » retirée, ni « sans liaison » ni « flottant »). Corpus 28/53 inchangé, 109
tests verts (ARCHITECTURE_MAITRE, § 1.53, « Lot du 06/12, soir »). Ces lois agissent sur les prochaines lectures, pas
sur les anciennes : le boîtier p6e0_t1 bute ensuite sur des entretoises Ø4 trop fines pour une vis, et le support
p6e0_t3 sur un bras en lame verticale.

1. **Lire les passes en file** dès qu'elles sont faites (section 3.4). Comparer le premier tour par sujet **à
   machine égale** (Kaggle 2×T4) avec la passe `6e0cdf0`. Faire entrer chaque premier tour réel au corpus (sujet,
   commit, machine, tirage), puis rejouer le corpus. Monter la référence seulement sans régression.
2. **Confirmer la fusion de la PR #48 par la mesure.** Les passes en file `asm-main-ae13e3b-*` (sans consigne) et
   `asm-consigne-63b2bfb-*` (avec) forment la comparaison A/B. Comparer par sujet, tirages de même machine seulement
   (machine écrite dans `resultat.json`). Si un sujet baisse : revert de la partie fautive, puis nouvelle passe.
3. **Refus récurrents par sujet.** Chacun se corrige par une loi générale du moteur ou par la consigne, jamais par une
   règle propre au sujet :
   - **voiture** (0/3) : tête bombée sous la batterie, dans un fond de 3 mm trop mince pour une tête fraisée ; carte
     posée sur le bac ; charnière de roue sur un bord hors de l'interface. Piste : choisir la fixation selon
     l'épaisseur réelle sous la tête, et poser une pièce qui porte sur sa face d'appui, pas sur la boîte englobante.
   - **support mural** (0/3) : « appui » est maintenant accepté comme pose par gravité ; reste le bras écrit en lame
     verticale (150 × 4 × 100) au lieu d'une tablette horizontale. Piste : dans la consigne, une pièce qui porte un
     objet a sa plus petite cote selon z ; boulon qui traverse l'enceinte portée ; tablette de 150 × 4 pour une enceinte de
     140 × 140. Pistes : un passage de fixation ne traverse jamais un objet porté (`engineering_objets_portes.py`) ;
     dimensionner la tablette d'après l'enveloppe de l'objet porté, plus une marge, comme une hypothèse tracée.
   - **pince** (0/3) : sortie d'axe écrite « gauche » ou « droite » pour un axe y (le moteur exige « avant » ou
     « arrière ») ; ressort « dedans » une pièce pleine ; ressort lié à une mâchoire qu'il ne touche pas (3 mm) ; ligament de 3,5 mm autour de l'axe. Pistes : nommer la sortie d'une
     tige par son axe (déjà dans la consigne `63b2bfb`) ; un remède chiffré qui donne l'épaisseur de bossage exigée.
   - **boîtier** (0/3, mais 2 lectures `p6e0` passent maintenant au rejeu) : emmanchement carte/entretoise sans
     réalisation possible ; entretoises Ø4 trop fines pour une vis M2 ou M3 (les positions sont corrigées). Pistes :
     remède chiffré « entretoise Ø ≥ 2 × (r_passage + ligament) » ; réparation déterministe si c'est le seul remède ;
     trous usuels d'une carte (essayés, à reprendre avec des entretoises au droit des trous) ; entretoises chant contre chant ; carte à 36 mm de son entretoise. Pistes : collage sur plots
     (`_plots_de_collage`) ou vis sur bossage, et un remède de contact qui donne la position à écrire.
4. **Réparation déterministe** (dans main depuis `6d43f54`). Neutre sur le corpus (28/53 avec et sans). L'étendre
   seulement à des remèdes uniques mesurés : compter, sur le corpus, les écarts qui n'ont qu'un seul remède, et ce
   qu'elle débloque réellement.
5. **Contrôle visuel par un modèle de vision.** Proposé, non implémenté. Un modèle de vision local regarde les rendus
   f3d (bras en X, hélices dégagées, loquet visible, rien qui flotte) et ses écarts reviennent au modèle comme les
   autres. Il tourne sous le verrou lourd et après libération de ComfyUI. Le juger sur le corpus : il ne doit refuser
   aucune lecture conforme.
6. **Objectif 8/8 au premier tour sur 3 tirages.** Ne déclarer un gain que sur 3 tirages par sujet, à machine égale.
7. **Mesurer `AURORA_ASSEMBLAGE_REFLEXION=1`** (lecture entière au schéma imposé, avec réflexion) contre le mode rapide
   actuel, sur une demande réelle, et garder le plus fiable (§ 1.53).

## 3. Commandes exactes

Toutes les commandes se lancent depuis la racine d'un arbre du dépôt (`/home/juan/AuroraIA` ou un worktree). Le
Python du projet est `/home/juan/AuroraIA/application/.venv/bin/python`, abrégé `PY` ci-dessous.

### 3.1 Corpus local (sans modèle, environ 11 min sur le processeur du poste)

```bash
PY=/home/juan/AuroraIA/application/.venv/bin/python
$PY scripts/evaluation/corpus_fidelite_assemblage.py                    # taux + comparaison aux références (code 1 = régression)
$PY scripts/evaluation/corpus_fidelite_assemblage.py --sujets drone_quadrirotor,boite_charniere
$PY scripts/evaluation/corpus_fidelite_assemblage.py --enregistrer      # monter la référence (seulement sans régression)
```

Pour ajouter une lecture réelle avec le modèle **local** (carte du poste), toujours sous le verrou lourd :

```bash
scripts/verrou_lourd.sh --nom "corpus assemblages" -- $PY scripts/evaluation/corpus_fidelite_assemblage.py --lire orcarouter/Qwen3.8-27B-Uncensored:latest --sujets support_mural
```

Avant de charger le 27B : si la file de ComfyUI est vide, le libérer avec
`curl -s -X POST localhost:8188/free -H 'Content-Type: application/json' -d '{"unload_models":true,"free_memory":true}'`.

### 3.2 Une demande de bout en bout

```bash
$PY -c "import sys; sys.path.insert(0,'application'); from pathlib import Path; import engineering_assembly_pipeline as p; print(p.depuis_demande('un châssis de drone quadrirotor en fibre de carbone', dossier=Path('application/output/3d/assemblages/essai')))"
```

À lancer sous `scripts/verrou_lourd.sh` si le modèle tourne sur le poste. Les sorties vont sous
`application/output/3d/assemblages/<dossier>/` : GLB articulé, éclaté, `apercus/` f3d et rapport des contrôles.

### 3.3 Déposer une passe au répartiteur (Kaggle 2×T4)

Le job modèle est `scripts/evaluation/kaggle_corpus_assemblage/` (`job.json` + `main.py`). Pour une passe d'environ
1 h, copier ce dossier dans le scratchpad, puis régler `job.json` :
- `arguments` : `["--commit", "<sha poussé sur GitHub>", "--tirages", "3", "--sujets", "<2 sujets>"]` ;
- `accelerateur` : `"t4x2"` ;
- `duree_max_min` : `90`.

Le job clone le dépôt public au commit donné, donc **le commit doit être poussé**. Ensuite :

```bash
python3 scripts/repartiteur.py deposer <dossier_du_job> --fil assemblages --cibles kaggle
python3 scripts/repartiteur.py etat
```

- **Garde VRAM** : `main.py` refuse de tourner sous 24 Go de VRAM totale. Le 27B en Q4 (17 Go) ne tient pas sur un
  seul T4, et un modèle réduit fausserait la mesure. Donc ni Colab T4 ni Kaggle P100 : seulement `kaggle` (2×T4) ou
  `colab-g4` (A100/L4), et dans ce cas la machine diffère et la comparaison doit le dire.
- Un sujet × 3 tirages prend environ 18 min ; 8 sujets × 3 tirages font environ 2 h 20. Il faut donc découper par
  paires de sujets pour tenir en 1 h. Identifiants des sujets : champ `id` de `tests_agi/fixtures/corpus_fidelite.json`.
- Le répartiteur refuse un doublon (même empreinte de code) et répond le dossier du résultat existant.

Comparaison A/B sur la même machine : `"arguments": ["--commits", "<A>,<B>", "--tirages", "3", "--sujets", "<2 sujets>"]`.
Deux commits × 2 sujets × 3 tirages prennent environ 70 min sur 2×T4, moins sur G4 ; `duree_max_min` 110.

Sur le poste, le même job tourne en local (Ollama du poste, code de l'arbre au commit voulu), détaché de la session :

```bash
W=<worktree figé au commit>; O=/home/juan/AuroraIA.worktrees/assemblages-run-sorties/passe-locale-<commit>
systemd-run --user --unit=aurora-asm-passe-locale-<commit> --collect -p WorkingDirectory=$W -E AURORA_SORTIES=$O -E AURORA_TEMP=$O/_travail -E AURORA_DISTANT=local /bin/bash -c "exec $W/scripts/verrou_lourd.sh --nom 'assemblages passe locale' --ram 20G --attente 43200 -- /home/juan/AuroraIA/application/.venv/bin/python $W/scripts/evaluation/kaggle_corpus_assemblage/main.py --local --commit <commit> --tirages 3 --machine 'PC RTX 5070 Ti 16 Go' --sujets <ids> --annuler-si-distant /home/juan/AuroraIA/application/output/calcul_distant/repartiteur > $O/passe.log 2>&1"
```

### 3.4 Récupérer un résultat

```bash
python3 scripts/repartiteur.py etat
ls /home/juan/AuroraIA/application/output/calcul_distant/repartiteur/faits/<id>/
cat /home/juan/AuroraIA/application/output/calcul_distant/repartiteur/faits/<id>/resultat.json   # ok, durée, matériel, chemin des sorties
```

Chaque sujet et tirage donne son verdict, ses tours, l'écart renvoyé à chaque tour, les contrôles en échec, le journal
de lecture et le dossier de conception, dans `sorties/`. Les GLB distants se rendent ensuite avec f3d sur le poste
(section 3.6). Si une boucle a été suspendue (disque plein), la reprise se fait avec
`python3 scripts/kaggle_lourd.py attendre <dossier en_cours>`. Ne jamais tuer un lanceur.

### 3.5 Tests ciblés

pytest n'est dans aucun venv du dépôt. On le met en surcouche, sans toucher au venv :

```bash
pip install --target /tmp/pytest_overlay pytest
PYTHONPATH=/tmp/pytest_overlay $PY -m pytest -q -p no:cacheprovider tests_agi/test_corpus_fidelite.py tests_agi/test_engineering_assembly.py tests_agi/test_assemblage_premier_passage.py tests_agi/test_lecture_drone_run4.py
```

Lancer des tests isolés plutôt que toute la suite pendant une génération : le banc voisin charge Ollama et peut faire
tuer ComfyUI par manque de mémoire.

### 3.6 Rendu f3d

```bash
/home/juan/.local/bin/f3d <fichier.glb> --output=<dossier>/face.png --resolution=1600,1200 --up=+Z --bg-color=1,1,1 -q
```

f3d 2.5.0 utilise `--bg-color`. Le pipeline écrit déjà les planches multi-vues dans `apercus/`. Regarder les rendus
Face, Dos et Profils avant de déclarer un résultat. Une conformité mesurée sans rendu regardé ne suffit pas.

## 4. Chemins

| Quoi | Où |
|---|---|
| Lecture de la demande, consigne, schéma JSON, `_interroger` | `application/engineering_requirements.py` |
| Placement des pièces (`placer`, `poser`, motifs, couronne, désignations) | `application/engineering_assembly.py` |
| Boucle de lecture, `verifier_fidele`, `verifier_constructible`, `concevoir`, `depuis_demande`, remèdes | `application/engineering_assembly_pipeline.py` |
| Liaisons (vis, sangle, charnière, loquet, collage, plots) | `application/engineering_mates.py` |
| Objets portés | `application/engineering_objets_portes.py` |
| Normes, composants du commerce | `application/engineering_standards.py`, `engineering_composants*.py` |
| Export glTF, éclaté | `application/engineering_assembly_export.py` |
| Validation physique (éléments finis, vol, imprimabilité, roulage) | `application/engineering_physique*.py` (§ 1.57) |
| Conception amont (cahier des charges) | `application/engineering_conception.py` (§ 1.56, 1.58) |
| Corpus et références | `tests_agi/fixtures/corpus_fidelite*.json` |
| Rejeu du corpus | `scripts/evaluation/corpus_fidelite_assemblage.py` |
| Job Kaggle de lecture réelle | `scripts/evaluation/kaggle_corpus_assemblage/` |
| Rejeu distant sur processeur | `scripts/evaluation/rejeu_assemblage/` (`preparer.sh`) |
| Répartiteur, exécuteur distant, verrou | `scripts/repartiteur.py`, `scripts/kaggle_lourd.py`, `scripts/verrou_lourd.sh` |
| Sorties locales | `application/output/3d/assemblages/` |
| Sorties distantes | `application/output/calcul_distant/repartiteur/faits/<id>/execution/…/sorties/` |
| Documentation | `ARCHITECTURE_MAITRE.md` § 1.41, § 1.51 à 1.58 |

## 5. Règles et pièges

- **Zéro hardcode.** Pas de `if "drone" in demande`, pas de coordonnées ni de cotes figées pour un sujet. Un défaut
  observé devient une **loi générale** du moteur (géométrie, procédé, matière) ou un point de la consigne. Toute
  décision que le moteur prend à la place du modèle est **écrite comme une hypothèse** dans le rapport. Si la demande
  fixe une cote, la contradiction reste un écart renvoyé au modèle : le moteur ne la corrige jamais en silence.
- **Une loi ne se garde que mesurée** : sur le corpus sans régression, et sur le vrai modèle à 3 tirages, à machine
  égale. Un seul tirage est trop bruité.
- **Cliquet monotone** : la référence du corpus ne descend jamais. Le juge 3D a son propre cliquet,
  `modele/renforce/juge_3d_cliquet.json`, qui ne se resserre que sur une mesure prouvée.
- **Verrou lourd** (`scripts/verrou_lourd.sh`, à tickets, servis par ordre d'arrivée) : un seul calcul lourd à la fois
  sur le poste (30,5 Go de mémoire vive, carte de 16 Go). Le poste a déjà gelé à plusieurs. Ne jamais modifier ce
  script en place pendant que des demandes attendent : passer par un fichier temporaire et un renommage.
- **Ne jamais tuer un lanceur** du répartiteur ou de `kaggle_lourd.py` : le noyau distant continue et le résultat se
  perd. Ne pas tuer non plus une génération en cours : l'arrêt efface le dossier du run.
- **Disque** : le PC était plein le 06/12 (14 à 15 Go libres sur 915). Pas de gros téléchargement local, et les
  sorties distantes se rapatrient seulement quand il y a de la place. Vérifier avec `df -h /` avant de rapatrier.
- **Un T4 seul ne tient pas le 27B.** Colab T4 et Kaggle P100 ne servent pas à la lecture.
- **Ollama ignore `format` quand `think: false`** (bug connu, issues 14645 et 15260). La lecture garde l'appel
  rapide. Si la réponse revient en prose, un appel court de conversion la recopie dans le schéma imposé, avec le même
  `num_ctx`.
- **ComfyUI au repos garde environ 22 Go** de modèles en mémoire vive : le libérer (section 3.1) avant le 27B.
- **Ne pas finir son tour en attendant un job distant** : déposer, noter l'id ici, et repartir. Le résultat se lit au
  tour suivant.
- **Plusieurs IA écrivent dans ce dépôt** (Claude, Codex, Antigravity). Faire `git fetch` et comparer avant tout.
  Travailler dans un worktree propre, jamais dans l'arbre sale de `/home/juan/AuroraIA`. Petits commits, poussés.
- **Donner à Juan le chemin absolu de chaque sortie** sur le PC, sorties distantes rapatriées comprises.
- **Messages de commit** : pas d'identifiant de modèle d'IA.

## 6. Tests rouges connus

Voir la ligne datée ci-dessous ; la mettre à jour à chaque lot.

- 06/12, main `9886a86` : **104 passés, 0 échec en 26 min** sur `test_engineering_assembly.py`,
  `test_assemblage_premier_passage.py`, `test_lecture_drone_run3.py`, `test_lecture_drone_run4.py`,
  `test_lecture_libre_drone.py`, `test_boite_lecture_libre.py`, `test_engineering_connections.py` et
  `test_corpus_fidelite.py`.
- 06/12, fusion de la PR #48 sur main : 120 passés, **4 échecs dans `test_engineering_physique.py`**
  (`test_etagere_trop_mince_puis_corrigee_par_son_remede`, `test_drone_bras_en_pla_trop_fin_casse_avec_remede`,
  `test_drone_de_reference_conforme_et_bilan_de_vol_plausible`,
  `test_liaison_vissee_semi_rigide_entre_encastrement_et_appui_simple`, ce dernier en `KeyError: 'pieces'`). Ils
  échouent **aussi sur main sans la PR** (vérifié). Propriétaire : chantier validation physique (§ 1.57,
  `engineering_physique*.py`).
- **Instable** : `test_engineering_assembly.py::test_verdict_et_controles_du_boitier_et_du_chassis` a échoué une fois
  (avec `-x`, sur une partie des fichiers), puis il est passé seul et dans la série entière. Si on le revoit rouge,
  chercher un état partagé entre tests (cache de module, dossier de sortie). Pas de propriétaire désigné : ce chantier.
- Non relancés ici : `test_engineering_physique.py`, `test_engineering_dynamique.py`, `test_engineering_conception.py`
  et `test_engineering_formats.py` (chantiers validation physique et conception, § 1.56 à 1.58).
