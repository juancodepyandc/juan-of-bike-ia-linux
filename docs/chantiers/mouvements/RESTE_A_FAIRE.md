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

## 2. Lot en cours (lot 6, déposé le 06/12 à 20 h 53) — meilleure hypothèse, gain absolu

- **Lot 5 lu (demandes 1, 2, 4)** : comparaison partie par partie au lot 4 dans
  `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/lot5_meilleure_hypothese/comparaison_lot5.json`
  (outil `comparer.py` du même dossier). Demande 1 : identique. Demande 4 : identique. Demande 2 : **refusé** — la cape
  a pris « tronc, 4 » (étirement 0,481 contre 0,401 au lot 4) parce que le gain RELATIF comptait une pénétration
  0,01 → 0 pour 100 %. Mèche (partie 8) d2 meilleure : 0,471 → 0,457. Lot 5 non adopté.
- **Correctif** (commit 76c0585) : `_gain` somme des baisses ABSOLUES (toutes les grandeurs jugées sont des
  proportions sans unité), écarts sous la tolérance du juge ignorés. Rejoué sur les mesures du lot 5 : cape d2 →
  « tronc, 16 » 0,391 (< 0,401), mèche d4 → « attache, 4 » 0,097 (contre 0,222 au lot 4). Test :
  `test_une_grandeur_proche_de_zero_ne_l_emporte_pas_sur_l_etirement`.
- **Lot 6** (code 76c0585) : `repartiteur/faits/20261206-205310-mvt-lot6-d{2,3,4,5}` ; dossiers des jobs
  `/home/juan/AuroraIA/application/output/3d/juge/mouvement/20261206/lot6_gain_absolu/demande_{2..5}/`. La demande 1
  ne change pas de choix : son lot 4 reste. Les jobs lot 5 d3 et d5 (ancien score) peuvent finir : ne pas les adopter.
- À l'arrivée : `python3 …/lot5_meilleure_hypothese/comparer.py "*mvt-lot6-d*"` → `comparaison_mvt_lot6_d.json`.
  Adopter une demande si `adoptable` (aucune partie pire, aucune perdue) ET au moins une partie `meilleure` ; puis
  régénérer la livraison (`livraisons/mouvement_final_20261205/outils/tout_v2.sh`, en remplaçant le dossier de sorties
  physique de la demande par celui du lot 6), `bilan.json` et `LISEZMOI.md`.
- **Toujours en attente au verrou local** (depuis 18 h 18, derrière des travaux GPU d'autres chantiers ; il ne demande
  pas de carte) : retransfert natif macarena et tennis (`…/20261206/transfert_video/lancer_v2.sh` →
  `{macarena,tennis}_personnage_banc_v2/`). À l'arrivée : planches f3d (la cape ne doit plus partir en pointe à 9,7 s),
  puis demandes 6 et 7 de la livraison.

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

### 3.2 Saltos refusés par le palier de vitesse angulaire

Le saut du bassin vaut 60,8° par image à 20 images/s, soit 1216°/s. C'est la **vraie** vitesse d'un salto : GVHMR culmine lui-même à environ 1380°/s à 30 images/s.

Le palier `PALIER_VITESSE_ANGULAIRE = 1200` (`juge_3d/source_mouvement.py`, ligne 77) a été étalonné le 28/11 sur 49 BVH non acrobatiques. **Ne jamais le relâcher sans preuve.**

Piste :
1. Étalonner une seconde population acrobatique sur des fichiers réels, par exemple des saltos captés de qualité connue (AMASS/CMU, si un jeu est disponible sous licence).
2. Faire dépendre le palier de la population détectée par la phrase demandée. Un `if "salto"` est interdit : c'est la mesure qui doit décider, par exemple la rotation cumulée du bassin supérieure à 270° sur le clip.
3. Sinon, monter la cadence (30 images/s au lieu de 20) pour que le saut par image tombe sous la barrière de Tukey.

**Critère** : les saltos passent, et aucun des 49 BVH d'étalonnage ne change de verdict.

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

Cause mesurée : la capsule d'épaule (10 cm) avale la racine épinglée sur la tête. Les deux lois `CONTACTS_DANS_LA_BOUCLE` et `CAPSULE_SOUS_L_ATTACHE` (`physique_nappe.py`) corrigent la mèche mais dégradent la cape.

Piste : en faire des **hypothèses par partie**, comme les projections. Ajouter un troisième axe à `HYPOTHESES` et passer la valeur dans `construire_nappe` / `simuler_nappe` au lieu de la constante globale. **Critère** : la règle `_meilleur` de `physique_secondaire.py`.

### 3.5 Vignette t = 0 en pose de repos

Sur les planches f3d du transfert vidéo, la vignette à t = 0 montre la pose de repos, et c'est aussi le cas pour la dernière vignette du tennis. Il faut vérifier si la première image du clip transféré est la pose de repos : MIA insère peut-être une clé de repos.
- Fichiers : `rigify_autorig._retarget_bvh_on_mia` et `transfert_mouvement.py` (fidélité par le temps).
- **Critère** : la vignette t = 0 est identique à la première image du BVH, et la fidélité p95 de direction reste à 0° sur les os à un enfant.

### 3.6 Fidélité globale de direction à 19° au p95 sur le transfert vidéo

Les os à un enfant sont à 0°. L'écart vient des os à plusieurs enfants (bassin, colonne). C'est la limite connue de Kabsch sur trois directions de repos différentes. À examiner si un écart visible apparaît.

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
- **Noms de job du répartiteur coupés à 36 caractères** (`kaggle_lourd.slug`) : deux jobs dont les noms ne diffèrent qu'après le 36e caractère se REMPLACENT en file sans erreur (lot 5, 06/12 : 4 jobs sur 5 perdus). Donner des noms courts et uniques (`mvt-lot5-d1`). Cause signalée au fil calcul distant (`slug_borne` existe déjà, non branché dans `lire_job`).
- La somme des `du` surestime la place libérée : les livraisons partagent des liens durs.

## 7. Règles du PC

- Tâche lourde : `scripts/verrou_lourd.sh` (une à la fois, sur 30,5 Go de RAM et une carte de 16 Go). Tout ce qui est portable passe par le répartiteur : Kaggle 2×T4 ou processeur, Colab.
- Le disque est presque plein (16 Go libres le 06/12 au soir). Pas de gros téléchargements locaux.
- Ne jamais toucher aux modèles Ollama, à SDXL, aux modèles des autres chantiers (`application/src/config/models.ts`) ni aux processus des autres fils.
- Messages de commit en anglais ou en français, **sans ligne Co-Authored-By** (règle de Juan), et sans identifiant de modèle.
- Le juge ne se relâche jamais. On adopte seulement sur mesure, sans hardcode par sujet.
- Chaque fichier produit est annoncé avec son chemin absolu.
