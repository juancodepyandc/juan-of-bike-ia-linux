# Chantier mouvements — état et reste à faire

Mis à jour le 06/12/2026, 19 h 30 (Paris), à chaque lot. Branche `mouvement-20261205`, worktree
`/home/juan/AuroraIA.worktrees/mouvement`. Ce fichier permet à une autre IA de reprendre sans l'historique.

## 1. État actuel (mesuré)

**Livraison** : `/home/juan/AuroraIA/application/output/3d/livraisons/mouvement_final_20261205/`.
- Cinq demandes, chacune avec `sans_physique.glb`, `avec_physique.glb`, des planches f3d et des rapports.
- Mode d'emploi : `LISEZMOI.md` du même dossier.

**Choix de la source.** L'évaluateur texte↔mouvement de HumanML3D (Guo 2022) sépare les 5 demandes sur 5. Le juge de vision ne les sépare pas (voir §3.3).

**Physique secondaire** : voie « nappe », `application/python-services/physique_nappe.py`.
- Les hypothèses (attache ou tronc) × (16 ou 4 projections) sont essayées partie par partie, et le juge garde la meilleure (commit 6a4309c).
- Bancs des lots 2 et 3 :

| partie | avant | 4 projections | 16 projections |
|---|---|---|---|
| cape, salut | — | 0,48 | 0,39 |
| cape, saut | — | 0,41 | 0,40 |
| cape, au revoir | — | 0,32 | 0,24 |
| cape, marche | 0,40 | refusée | 0,32 |
| cape, pompes | 0,83 | refusée | 0,71 |
| 2ᵉ pièce, salut | — | 0,79 | 0,98 (régresse) |
| pan, marche | — | 0,148 | 0,159 (régresse) |

Pour la cape des pompes à 16 projections, la pénétration tombe à 0 et la tenue contre la gravité passe de 53 % à 2,8 %.

**Juge secondaire** : `application/python-services/juge_3d/secondaire.py`. Deux mesures sont nouvelles le 06/12 :
- `tenue_contre_gravite` : un pan tenu au-dessus de son attache plus longtemps qu'un vol balistique 2·√(2H/g) ;
- suivi d'un membre éloigné mesuré **relativement à l'attache** (commit c9891c6). L'ancienne mesure absolue donnait un faux positif sur la marche ; elle reste rapportée sous `part_rigide_membre_eloigne_absolu`.

**Mouvement depuis une vidéo** : `application/python-services/video_mouvement.py`, GVHMR.
- Deux candidats :
  - « rotations » : les rotations SMPL-X de l'extracteur, recalées sur la pose de repos du gabarit MoMask ;
  - « ik » : l'ancienne voie, qui part des positions seules.
- Le juge de source (`juge_3d/source_mouvement.py`) choisit entre les deux.
- Résultats par vidéo :

| vidéo | état | saut max | glissement | distance à la phrase |
|---|---|---|---|---|
| macarena de face (o4ktGIJlLBg, 73 → 90 s) | utilisable | 29° | 0,0098 taille/s | 2,24 (suivante 4,28) |
| tennis | utilisable | 44,6° (avant 63°) | — | 2,96, en tête |
| saltos | refusé (§3.2) | 60,8° (avant 135°) | — | — |

- Transferts sur le personnage du banc (v1) : `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/transfert_video/{macarena,tennis}_personnage_banc/`. La cape y est restée sur la peau et part en pointe à 9,7 s.

**FlowHMR** : `application/python-services/flowhmr_espace.py`. Il est bloqué (voir §3.1).

## 2. Lot en cours (06/12, 21 h 50) — lot 6 adopté (demandes 2, 3, 4), livraison régénérée, banc de vision distant

- **Lot 6** (code 76c0585, meilleure hypothèse par partie au gain absolu) : comparaison
  `python3 /home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/lot5_meilleure_hypothese/comparer.py "*mvt-lot6-d*"`
  → `…/lot5_meilleure_hypothese/comparaison_mvt_lot6_d.json`.
  - Demande 2 ADOPTÉE : cape 0,401 → 0,391 (« tronc, 16 »), mèche 8 0,471 → 0,457 (« attache, 4 »), rien de pire.
  - Demande 4 ADOPTÉE : mèche 8 0,222 → 0,097 (« attache, 4 »), rien de pire.
  - Demande 3 ADOPTÉE : mèche 8 0,300 → 0,269 (« attache, 4 »), rien de pire.
  - Demande 5 : job `…/faits/20261206-205310-mvt-lot6-d5` pas encore fini. À l'arrivée : même
    comparaison, et si `adoptable` avec au moins une partie `meilleure`, remplacer leur dossier de sorties dans
    `livraisons/mouvement_final_20261205/outils/tout_v3.sh`, relancer `bash tout_v3.sh`.
  - Demande 1 : aucune hypothèse ne change (lot 5 identique au lot 4) : elle reste au lot 4.
  - Lot 5 (ancien score relatif) : NON adopté, voir `comparaison_lot5.json` ; ses jobs d3 et d5 sont à ignorer.
- **Livraison régénérée** (`livraisons/mouvement_final_20261205/outils/tout_v3.sh` ; lot 6 pour 2, 3, 4 ; lot 4 pour
  1 et 5) : planches f3d avec la vraie première pose, `bilan.json`, `LISEZMOI.md` à jour. Attention : `tout_v3.sh`
  attend `O` exporté s'il est rejoué ligne à ligne (`export O=$PWD` dans `outils/`).
- `outils/assembler.py` accepte maintenant une demande vidéo : `assembler.py 6 macarena - DOSSIER_TRANSFERT -`
  (`-` pour SANS_PHYSIQUE et pour DOSSIER_CHOIX ; la physique native du transfert et son rapport
  `personnage.glb.secondaire.json` sont repris).
- **Banc du juge de vision** (Kaggle 2 × T4, `…/faits/20261206-213543-mvt-vision-planches`, job
  `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/vision_planches_job/`) : planche d'avant contre
  planche nouvelle (commit e469f95 : cadrage sur le volume balayé, tête marquée), pour `qwen3-vl:8b-instruct` et
  `qwen3-vl:30b-a3b-instruct`. Résultat : `sorties/bilan.json` (exactitude par variante et modèle). Critère 10/10 ;
  si la nouvelle planche gagne sans l'atteindre, la garder et poursuivre (suite d'images, squelette seul de profil).
- **En attente au verrou local** (depuis 18 h 18, derrière des travaux GPU d'autres chantiers ; il ne demande pas de
  carte) : `…/20261206/transfert_video/lancer_v2.sh` → `{macarena,tennis,saltos}_personnage_banc_v2/`. À l'arrivée :
  planches f3d, puis demandes 6, 7 et 8 de la livraison (assembler.py avec le dossier du transfert comme
  `SANS_PHYSIQUE`/`DOSSIER_TRANSFERT` ; la physique y est déjà appliquée nativement par le transfert).

## 3. Reste à faire, par priorité

### 3.1 FlowHMR (comparaison avec GVHMR sur la macarena, le tennis et les saltos)

**Blocage.** Il faut trois accès gratuits que **seul Juan** peut obtenir :
- https://huggingface.co/facebook/sam-3d-body-dinov3 ;
- https://huggingface.co/facebook/VGGT-Omega (compte jd2304) ;
- SMPL-H sur https://mano.is.tue.mpg.de.

L'Espace public `fafsaf1/FlowHMR` (gradio 6.31) demande toujours 180 s de ZeroGPU. Le quota anonyme d'une adresse neuve est de 162 à 172 s : **l'appel anonyme ne passe jamais** (mesuré sur 4 sessions Kaggle). Avec le jeton du poste, le quota du compte est épuisé : une boucle horaire réessaie.

**Ce qui est prêt dans `flowhmr_espace.extraire_flowhmr`** (commits 6240a88 et f301ce5) :
- choix du sujet quand l'Espace détecte plusieurs personnes : la plus grande vignette ;
- galerie enveloppée `{visible, value}` ;
- vignettes rapatriées par `/gradio_api/file=`.

**Une fois les accès obtenus :**
- Installer FlowHMR localement (venv dédié sous `~/.local/share/auroraia/envs/flowhmr`) ou sur Colab G4.
- Brancher une voie locale (variable `AURORA_FLOWHMR_HOME`, déjà annoncée dans le docstring).
- Ajouter la voie « rotations » pour le npz SMPL-H, comme `rotations_extracteur` pour GVHMR.
- Comparer sur les 3 vidéos avec le même juge (`juge_3d/source_mouvement.py` et la distance texte↔mouvement).
- **Critère** : FlowHMR remplace GVHMR seulement s'il ne régresse sur aucune des trois mesures (francs, glissement, distance à la phrase).

### 3.2 Saltos — RÉSOLU au juge (commit d260246), transfert en file

Loi `juge_3d/source_mouvement._rotation_soutenue` : un pas rapide (au-dessus de la barrière de Tukey et du palier
1200 °/s, inchangé) n'est pas un saut si ses deux voisins valent au moins la moitié de lui (`SOUTIEN_VOISINS = 0,5`)
et si la composée des trois pas garde l'axe (`COHERENCE_ROTATION = 0,95`). Étalonnage sur les 1 264 BVH du disque
(`/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/saltos_palier/mesurer_sauts.py` → `sauts.json`) :
seuls `two_backflips_4s_rotations*.bvh` changent de verdict, sur toute la plage 0,9–0,98 × 0,4–0,5. Les saltos de la
voie « ik » restent refusés (genoux à 2 500 °/s en une image : vrais sauts). Le rapport liste les pas excusés
(`mesures.sauts.rotations_soutenues`). Reste : le transfert des saltos sur le personnage du banc, ajouté à
`transfert_video/lancer_v2.sh` → `saltos_personnage_banc_v2/` (en file au verrou), puis demande 8 de la livraison.

### 3.3 Juge de vision non fiable

Banc en choix forcé : une planche contre les 6 phrases, dans 2 ordres circulaires (`mouvement_source.py fiabilite_comparative`, `juge_3d/source_mouvement.choisir_phrase`).
- `qwen3-vl:8b-instruct` : 5 sur 10, hasard 2 sur 10.
- `qwen3-vl:30b` avec réflexion (`AURORA_VLM_REFLEXION=1`) : 5 sur 10.
- Résultats : `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/vision_comparative/*/fiabilite_comparative.json`.

Pistes :
- donner au modèle une vidéo ou une suite d'images plutôt qu'une planche ;
- essayer un VLM vidéo local (Qwen3-VL avec frames multiples, InternVL3) ;
- un rendu de squelette seul, plus lisible que le personnage.

**Critère** : 10 sur 10 sur le plan `20261205/choix/plan_fiabilite.json`. Sinon, le choix reste à la distance texte↔mouvement.

### 3.4 bis Garder la MEILLEURE hypothèse — codé (d0680af puis 76c0585), mesure en cours (lot 6)

Toutes les hypothèses sont essayées sur toutes les parties ; chaque partie garde l'acceptée au plus grand gain (somme
des baisses absolues des grandeurs jugées, écarts sous tolérance ignorés ; à égalité la première hypothèse) ; le mélange
est rejugé. Coût mesuré : 27 à 35 min par demande à distance (lot 4 : 22 à 60 min). Reste : lire le lot 6 (§ 2).

### 3.4 Mèches de l'escrimeuse (parties 2 à 5) toujours refusées

Cause mesurée : la capsule d'épaule (10 cm) avale la racine épinglée sur la tête. Les deux lois `CONTACTS_DANS_LA_BOUCLE`
et `CAPSULE_SOUS_L_ATTACHE` (`physique_nappe.py`) redressent la mèche (p99 0,33 à 0,97) mais pas assez : la peau
d'origine s'étire de 0,07 à 0,24 seulement, donc `_meilleur` les refuserait encore. En faire un troisième axe
d'hypothèses doublerait le coût (8 essais) sans faire adopter une mèche : NON fait (06/12). La vraie piste est
ailleurs : une mèche courte et fine se simule mal en nappe (trop peu de particules dans la largeur) ; essayer la voie
« chaines » par partie (une hypothèse de voie, pas un réglage global), ou une contrainte d'étirement plus raide pour
les formes « mèche ». Critère inchangé : `_meilleur`.

### 3.5 Vignette t = 0 en pose de repos — RÉSOLU (commit 3f0f04e)

Ce n'était pas le transfert : la clé 0 du GLB est bien le mouvement (écart moyen à la pose de repos 46 à 54°). f3d
2.5.0 rend la pose de repos à t = 0 (animation non appliquée) et à t = durée (instant « hors plage » par arrondi).
`milieu_scene.rendre_f3d` décale ces instants d'un millième de la durée (au plus 1 ms) vers l'intérieur
(`plage_animation`, `instant_dans_la_plage`) ; le rapport donne `instant_rendu_s`. Vérifié sur le tennis : vignette
t = 0 identique à t = 0,001 s. Toutes les planches (tous chantiers) en profitent ; les planches déjà livrées seront
refaites à la prochaine régénération de la livraison.

### 3.6 Fidélité globale de direction à 19° au p95 — CLOS (ce n'est pas une erreur de mouvement)

Les 19° viennent uniquement du bassin vers ses deux cuisses et sont CONSTANTS (p50 = p95 = max = 19,8° et 19,1° sur la
macarena) : c'est la différence de largeur de hanches au repos entre le squelette source et le personnage, pas un
écart de mouvement. La mesure `direction_os_a_plusieurs_enfants_hors_residu_deg` vaut 0° ; les os à un enfant 0°.
Piste éventuelle (cosmétique) : faire porter à la conclusion le p95 hors résidu plutôt que le global.

## 4. Chemins

- **Code** : `application/python-services/` → `video_mouvement.py`, `flowhmr_espace.py`, `physique_secondaire.py`, `physique_nappe.py`, `juge_3d/{secondaire,source_mouvement,mouvement}.py`, `mouvement_source.py`, `appuis_mouvement.py`, `rigify_autorig.py`, `transfert_mouvement.py`.
- **Tests** : `tests_agi/test_video_mouvement.py`, `test_juge_3d_secondaire.py`, `test_physique_nappe.py`, `test_physique_secondaire*.py`.
- **Environnements** (`/home/juan/.local/share/auroraia/`) :
  - `envs/gvhmr`, et `external/GVHMR` (poids et `hmr4d/utils/body_model/smpl_neutral_J_regressor.pt`) ;
  - `external/momask-codes` (gabarit `visualization/data/template.bvh`) ;
  - `external/MotionStreamer`, `external/HY-Motion`, `external/StableMotion` ;
  - `envs/ytdlp` (yt-dlp 2026.12.06 : l'ancien prenait des erreurs 403).
- **Vidéos de référence** : `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/videos_reference/macarena/` (o4ktGIJlLBg retenue). Tennis et saltos : dans `…/20261206/flowhmr/job_anonyme/entrees/`.
- **Extractions GVHMR** : `…/20261206/macarena_face/gvhmr/` et `…/20261206/flowhmr/gvhmr_rotations/{tennis,saltos}/`.
- **Mesures** : `…/20261206/tenue_gravite/d5_*.json`.
- **Personnage du banc** : `/home/juan/AuroraIA/application/output/3d/banc/20261128_nuit/personnage_anime_mouvement_t0/mouvement/mouvement_couleurs.glb`.
- **Transfert d'un BVH sur un personnage** :
  ```bash
  bash /home/juan/AuroraIA/application/output/3d/juge/mouvement/20261205/transfert/transferer.sh BVH PERSONNAGE.glb DOSSIER "nom du clip"
  ```
  Il fait le retarget, la fidélité, le juge, la planche f3d et la physique native.

## 5. Commandes

```bash
# tests (pytest n'est dans aucun venv : surcouche)
cd /home/juan/AuroraIA.worktrees/mouvement
AURORA_ATTENTE_MEMOIRE_S=0 PYTHONPATH=<surcouche_pytest>:application/python-services /home/juan/AuroraIA/.venv/bin/python -m pytest -p no:cacheprovider -q tests_agi/test_video_mouvement.py tests_agi/test_juge_3d_secondaire.py tests_agi/test_physique_nappe.py tests_agi/test_physique_secondaire.py tests_agi/test_physique_secondaire_branchement.py

# mouvement depuis une vidéo (carte graphique, sous verrou)
/home/juan/AuroraIA/scripts/verrou_lourd.sh --nom "…" --ram 8G --carte 8000 -- /home/juan/AuroraIA/.venv/bin/python video_mouvement.py VIDEO.mp4 --dossier SORTIE --appareil cuda --debut S --duree S [--recadrage X Y L H] --phrase "a person …" --temoin "…"

# physique secondaire seule
python3 physique_secondaire.py ENTREE.glb --sortie AVEC.glb --rapport RAPPORT.json --controle-complet

# juge secondaire seul
python3 -m juge_3d.secondaire FICHIER.glb > MESURE.json

# calcul distant : un dossier avec job.json, main.py et entrees/ (variables AURORA_ENTREES / AURORA_SORTIES / AURORA_TEMP)
python3 scripts/repartiteur.py deposer DOSSIER --fil mouvements --cibles kaggle,colab --priorite 2
python3 scripts/repartiteur.py etat
```

## 6. Pièges connus

- **Ne jamais lancer `recuperer` ni `kaggle_lourd.py attendre` / `recuperer` soi-même** sur un job du répartiteur. Un second rapatriement en parallèle a effacé le résultat de lot2-cape le 06/12. Lire seulement `repartiteur/faits/`.
- Un job distant doit embarquer **tout** `python-services` (`rsync --exclude=__pycache__`). Il manquait le paquet `monde/` et le job a échoué en 1 s. Vérifier les imports localement avec `python -I` avant de déposer.
- Le statut « ECHEC aucun reçu » du répartiteur peut cacher des sorties complètes : regarder `sorties/`.
- `qwen3-vl:8b` réfléchit sans fin. Utiliser `qwen3-vl:8b-instruct`, ou `AURORA_VLM_REFLEXION=1` pour le 30b, dont le gabarit n'a pas `.Think`.
- FlowHMR anonyme : 180 s demandées pour 162 à 172 s de quota. C'est une impasse : ne pas y redéposer de jobs.
- Faux positif « suit un bras » sur un clip qui voyage : déjà corrigé (mesure relative). Ne pas revenir à l'absolue.
- Conventions BVH : MoMask écrit en Y vers le haut, avec l'avant en −Z. Les BVH transposés et le sol à −0,22 m ont déjà piégé ce chantier : `appuis_mouvement.nettoyer_appuis` remet le sol à niveau. Vérifier `rapport["appuis"]["sol_m"]`.
- Les conversions positions → rotations (Joint2BVH) inventent des sauts de torsion. Préférer les rotations de l'extracteur (voie « rotations »).
- `physique_secondaire.animer` refuse un fichier qui porte déjà des os de physique secondaire : le transfert natif l'applique déjà.
- **Noms de job du répartiteur coupés à 36 caractères** : deux jobs aux noms longs se REMPLAÇAIENT en file (lot 5, 06/12 : 4 sur 5 perdus). Corrigé le 06/12 au soir par le fil calcul distant (`lire_job` → `slug_borne`) ; garder quand même des noms courts (`mvt-lot6-d2`).
- La somme des `du` surestime la place libérée : les livraisons partagent des liens durs.

## 7. Règles du PC

- Tâche lourde : `scripts/verrou_lourd.sh` (une à la fois, sur 30,5 Go de RAM et une carte de 16 Go). Tout ce qui est portable passe par le répartiteur : Kaggle 2×T4 ou processeur, Colab.
- Le disque est presque plein (16 Go libres le 06/12 au soir). Pas de gros téléchargements locaux.
- Ne jamais toucher aux modèles Ollama, à SDXL, aux modèles des autres chantiers (`application/src/config/models.ts`) ni aux processus des autres fils.
- Messages de commit en anglais ou en français, **sans ligne Co-Authored-By** (règle de Juan), et sans identifiant de modèle.
- Le juge ne se relâche jamais. On adopte seulement sur mesure, sans hardcode par sujet.
- Chaque fichier produit est annoncé avec son chemin absolu.
