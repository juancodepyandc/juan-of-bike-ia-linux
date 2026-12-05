# Suite du module 3D d'AuroraIA — consigne pour une session Claude

Tu reprends un chantier en cours. Ce fichier dit où il en est au 28/11/2026, ce qui reste, dans quel ordre, et
comment le prouver. Il ne remplace ni le code ni `ARCHITECTURE_MAITRE.md` : vérifie chaque affirmation datée par
`git log`, les tests et les fichiers de preuve avant de t'appuyer dessus.

## 1. But

Faire du module 3D d'AuroraIA un générateur qui sait tout livrer — sujet riggé ou non, connu ou inventé, objet seul
ou scène, réaliste ou stylisé — pour quatre usages (visualiseur web, moteurs de jeu, impression 3D, film sous
Blender), 100 % en local, et le prouver par la mesure. Demande de Juan : installer et brancher tout modèle ou outil
qui améliore vraiment, et que tout soit directement utilisable par toutes les voies (application, web, ligne de commande).

## 1 bis. La demande, sans la réduire

Mot pour mot : « pose toute question, organise les sous-agents et toi-même avec l'effort et le modèle qu'il te faut et
surtout fais tout au maximum, et si tu découvres de nouveaux chantiers entre-temps ajoute-les, tant que mon IA peut
aller à la perfection et atteindre et dépasser des modèles frontières ; fais tout, installation de nouveaux modèles ;
le 3D doit pouvoir tout faire. »

Ce que cela t'impose :

- La liste du § 5 est un plancher, pas un plafond. Après chaque chantier, cherche le manque suivant par la mesure
  (banc, juge, rendus f3d regardés) et ouvre-le toi-même, sans attendre qu'on te le demande.
- « Tout faire » se vérifie capacité par capacité, et chacune doit avoir sa mesure : forme fidèle sous toutes les
  vues ; pièces séparées et fermées (vêtements, accessoires, objets tenus) ; texture nette à 360° et matières PBR
  vraies (albédo sans éclairage cuit, rugosité, métal, normales cuites depuis la géométrie, transparence) ; rig de
  toute morphologie avec doigts, visage et os nommés ; mouvement qui suit la phrase, humanoïde ou non ; physique
  secondaire ; matières animées (eau, gaz, feu) ; mécanismes qui fonctionnent ; scènes cohérentes ; styles
  (réaliste, dessin, facettes, blocs) ; identité d'un personnage connu ou d'une photo ; échelle réelle ; et les
  quatre usages — web, jeu (budget de triangles, niveaux de détail), impression (solide fermé en mm, pièces
  séparables), film (objets nommés, hiérarchie propre).
- Compare-toi aux meilleurs modèles du moment sur les mêmes demandes quand c'est mesurable, et dis l'écart.
- N'adopte rien sans épreuve, n'écarte rien sans mesure. Un modèle installé et jamais branché est une dette : branche-le
  ou supprime-le, preuve à l'appui.
- Organise des sous-agents au niveau qu'il faut (écrivain fort, contradicteur moins cher, jamais d'effort réduit pour
  aller vite) et tiens le budget : peu d'agents à la fois, étapes courtes, un commit par étape.
- Ne sollicite Juan que pour l'irréversible (suppression, accès à demander sur son compte, dépense inhabituelle).

## 2. Règles (lis `AGENTS.md` à la racine du dépôt, elles priment)

- Zéro règle par sujet, par nom ou par mot-clé ; un défaut se corrige à la source par une loi générale.
- Pas de script jetable pour un résultat cité : preuves sous `application/output/3d/juge/<chantier>/<date>/`.
- Chaque seuil porte son origine (définition, norme, ou mesure datée sur des fichiers réels). Le juge mesuré
  (`application/python-services/juge_3d/`) décide ; un seuil ne se resserre que sur preuve et ne se relâche jamais.
- Une étape qui ne peut pas conclure le DIT ; jamais de repli silencieux, jamais de succès sans mesure.
- Aller vite en parallélisant, jamais en réfléchissant moins : chaque chantier passe par écrire → contredire
  (un second agent prouve les défauts par des tests qui échouent) → réparer.
- Commits locaux, un par étape cohérente, message en anglais, SANS ligne de co-auteur. Aucun push sur `main` sans
  l'accord de Juan. Ne jamais embarquer les fichiers d'un autre module (image, code, conversation).
- **Un seul calcul lourd à la fois, et il a toute la machine** (gel du poste le 05/12/2026 ; `AGENTS.md` règle 12) :
  toute commande lourde, sur la carte ou en mémoire vive, passe par
  `scripts/verrou_lourd.sh --nom <x> -- <commande>` (verrou commun `application/output/3d/juge/vague_20261128/carte.verrou`,
  journal `application/output/3d/juge/verrou_lourd/journal.log`). Par défaut le calcul reçoit toute la mémoire vive
  disponible au lancement moins la garde, et exige toute la carte moins sa garde. Le plafond du noyau (`MemoryMax`,
  échange coupé) n'est qu'un garde-fou contre le gel, jamais une limite de qualité : ne jamais abaisser un modèle, une
  résolution ou un déchargement pour y tenir. Le déchargement des modèles du calcul qui tient le verrou est permis ;
  pas de déchargement ni d'autre calcul lourd lancé hors du verrou pendant ce temps. Un calcul qui attend de la
  mémoire relâche le verrou pendant son attente.
  Poste : 30,5 Go de mémoire vive (MemTotal 31 999 888 kio), 64 Go d'échange, carte de 16 303 Mio. Gardes et origines :

  | Garde | Valeur | Origine |
  |---|---|---|
  | mémoire vive laissée au système | 3 Gio | bureau, navigateur et sessions : 6,2 Gio utilisés au repos le 05/12 à 21 h 47 ; la garde est ce qu'on leur laisse EN PLUS de ce qu'ils tiennent déjà (le plafond part du disponible) |
  | carte | 1 Gio | 745 Mio jamais libres au repos (16 303 au total, 15 558 libres, dont 285 Mio d'affichage ; nvidia-smi 05/12 21 h 50) |
  | échange coupé pour le calcul | `MemorySwapMax=0` | gel du 05/12 : 14 Gio d'échange occupés dès 20 h 10 (journal d'Ollama, `free_swap` 50 Gio sur 64), pression mémoire continue de 20 h 53 au gel de 20 h 59, aucun processus tué : le poste échangeait au lieu de tuer |

  Pics mesurés, utiles comme `--ram <minimum>` quand un calcul n'a pas besoin d'attendre toute la machine :

  | Calcul | pic | Origine |
  |---|---|---|
  | rejeu processeur de la loi de visibilité (`paroi_exterieure.py aval`, `--carte 0`) | 1,79 Go | `/usr/bin/time`, 05/12 (1,42 Go sans remaillage) |
  | instrument envers (`python -m juge_3d.envers`, `--carte 0`) | 4,15 Go | 3,46 à 4,15 Go sur 4 GLB du 27/11 (05/12) |
  | dépliage xatlas (626 k faces, `--carte 0`) | 0,23 Go | 05/12 |
  | génération TRELLIS.2, portes de raffinage, loi sur un GLB livré | non mesuré | appel par défaut (toute la machine) |

- Usage strictement personnel : une licence qui exclut l'UE ou qui est « non commercial » n'écarte plus un modèle
  (décision de Juan du 28/11). Conditions qui restent : gratuit, poids téléchargeables, local, et adoption seulement
  si une mesure du juge s'améliore sur le banc. Annoncer nom, source et taille de tout téléchargement.

## 3. Ce que tu peux faire selon l'endroit où tu tournes

| | Sur le PC de Juan | Sur une copie GitHub (nuage) |
|---|---|---|
| Code, tests à faux moteurs, documentation | oui | oui |
| Générateur 3D, banc, f3d, Blender, Ollama, modèles | oui (carte RTX 5070 Ti 16 Go) | NON : ni carte, ni poids, ni preuves |
| Étalonner un seuil sur des fichiers réels | oui | NON |

Sur GitHub : travaille sur une branche `suite-3d-<date>`, n'invente aucune mesure, et termine par la liste exacte de
ce qui reste à valider sur la carte. Les sorties (`application/output/`), `Inputs/` et les modèles ne sont pas dans git.

Sur le PC : tout calcul sur la carte passe par
`flock -w 4200 application/output/3d/juge/vague_20261128/carte.verrou <commande>` ; préfixe pytest et calculs lourds par
`systemd-run --user --scope -q -p MemoryMax=10G -p MemorySwapMax=0` ; ne lance jamais
`tests_agi/test_photo_to_3d_fidelity_and_deblur.py` (16 Go). Tests :
`PYTHONPATH=application/python-services:<venv aurora-remote-cli>/site-packages application/.venv/bin/python -m pytest tests_agi/<fichier> -q -p no:cacheprovider`.
N'installe rien dans `application/.venv` : environnements à part sous `~/.local/share/auroraia/envs/`.

## 4. État au 28/11/2026 (à revérifier)

Commité (local) : juge mesuré et ses instruments (fichier, solidité, impression, texture, rig, mouvement, fidélité
en perspective, vérité, scène, style, identité, matière) ; atlas isotrope ; tri de visibilité + orientation par la vue
(`paroi_exterieure.py`, interrupteur `AURORA_TRI_VISIBILITE`, éteint par défaut) ; transfert fidèle du mouvement
(`transfert_mouvement.py`) ; poids de peau à lois candidates ; mécanismes traversants (vis, glissière, pivot) ;
référence d'identité avec action ; prompt de référence par le contrat de lecture ; texture repeinte seulement sur
preuve ; échelle, pose au sol, journal de lecture, cible « jeu » dans le pipeline.

Sur le disque, PAS commité ou PAS branché : `generation_par_pieces.py`, `mouvement_source.py`,
`juge_3d/source_mouvement.py`, `cache_modeles.py`, `normales_cuites.py`, `juge_3d/normales.py`,
`visage_articule.py`, `juge_3d/visage.py`, `physique_secondaire.py`, `juge_3d/secondaire.py`, `solide_imprimable.py`.

Sources d'état : `git log` ; mémoire `~/.claude/projects/-home-juan-AuroraIA/memory/` (`reprise-3d-21-11-limite-usage`,
`licences-usage-perso-ue`, `pieges-outillage-3d`) ; plan des modèles `audit/3d_2026-11-28/modeles_candidats.json` ;
carnets `application/output/3d/juge/vague_20261128/*.md`.

## 5. Ce qui reste, dans l'ordre

### A. Brancher les modèles installés (sur le PC pour la preuve ; le câblage se prépare partout)

1. **Génération par pièces** — PartCrafter (code `~/.local/share/auroraia/external/PartCrafter`, poids dans le cache
   du Hub) tourne sur la carte : 3, 5, 8 pièces en 41 à 105 s, 5,4 Go, toutes fermées, mais elles se chevauchent
   (jusqu'à 24 %). Preuves : `application/output/3d/juge/pieces/20261128/`. Vu sur le rendu en couleurs par pièce
   (`partcrafter/apercus/planche_pieces.png`, 28/11) : à 8 pièces les cheveux et la cape sortent bien en pièces
   distinctes ; à 5 pièces la cape reste mêlée au corps en deux coques superposées ; le corps est coupé de façon
   arbitraire (une jambe et le torse d'un côté, l'autre jambe de l'autre), des fragments flottent autour du sujet,
   et le détail (visage, mains) est nettement plus grossier que celui de TRELLIS.2. PartCrafter ne remplace donc
   pas TRELLIS.2 : la piste à mesurer est de s'en servir comme guide de découpage. Reste : la cape et les cheveux sont-ils des
   pièces distinctes (rendu en couleurs par pièce) ; finesse face à TRELLIS.2 ; si elle est moindre, garder le
   maillage TRELLIS.2, l'étiqueter par la pièce la plus proche et refermer chaque pièce avec HoloPart ; reporter la
   texture ; brancher quand la lecture de la demande annonce des pièces distinctes. Épreuve d'adoption : l'escrimeuse
   (`banc/20261128_nuit/personnage_anime_mouvement_t0/`), mesures du juge avant → après (solidité par pièce, poids
   de peau du bras, intérieur visible).
2. **Source du mouvement choisie par la mesure** — le premier tirage est pris sans être regardé (marche de 3,7 m pour
   « salue puis se met en garde », saut de 170° en une image). Modules écrits, non vérifiés ; comparer MoMask,
   HY-Motion et MotionStreamer (installé, jamais branché, 20 Go : à supprimer s'il échoue). Preuves :
   `juge/source_mouvement/20261128/`.
3. **Raffinage de forme** — UltraShape-1.0 (poids sur le disque, 7,7 Go, jamais branché). Épreuve : sujet à vérité
   terrain (`verite.f_score`), doigts, mèches.
4. **Visage et doigts** — Anny (gabarit humain, 104 os, 52 actions ARKit ; roue dans `external/anny_roue`),
   CaptureForge (`external/captureforge`), repères MediaPipe (`external/mediapipe_face_landmarker`) : à croiser avec
   `visage_articule.py`.
5. **Mouvement non humanoïde** — MoCapAnything V2 (vidéo → BVH tout squelette ; remplacer son RMBG-1.4 par BiRefNet).
6. **Vues multiples** — Qwen-Image-Edit + LoRA Multiple-Angles (en cache, jamais cité dans le code) pour un dos net.
7. **À télécharger ensuite** (63 Go libres) : Puppeteer (rig toute morphologie, 11,3 Go), MVInverse (matières,
   4,1 Go), Particulate (objets articulés, 1,9 Go) ; Direct3D-V3 demande l'accès DINOv3 sur le compte de Juan. Le jeton
   Hugging Face enregistré est expiré : dépôts publics avec `HF_HUB_DISABLE_IMPLICIT_TOKEN=1`.

### B. Finir et prouver ce qui est ouvert

- Tri de visibilité — vrai tirage FAIT le 28/11 sur les deux branches (`application/output/3d/juge/paroi/20261128/
  tirage_reel/`, quatre fichiers natif/tri) : aire non orientable 0 partout ; faces en double 4 468 → 0 sans
  remaillage et 8 122 → 0 avec ; arêtes libres 3 723 → 613 avec remaillage mais 2 442 → 3 594 sans (trous cachés,
  donc pas un solide fermé : l'impression passe par `solide_imprimable.py`). L'intérieur visible mesuré par le juge
  sur ces fichiers est dans le carnet `juge/vague_20261128/orientation.md` (plancher de 0,47 à 0,62 % dû aux nappes
  ouvertes) : lis-le avant de décider de passer
  `AURORA_TRI_VISIBILITE` à 1 par défaut (rejeu mesuré : envers visible 1,83 % → 0,015 %).
- Carte des tests 3D du 28/11 au soir (110 fichiers, commit 250d5f6, plafond de 10 Go par fichier ; détail dans
  `application/output/3d/juge/etat_tests/20261128_soir/`) : 102 verts, 8 non verts —
  `test_mouvement_transfert_contre.py` (12 échecs), `test_orientation_apres_export_contre.py` (3),
  `test_juge_3d_cablage.py` (1), `test_juge_3d_cablage_contre.py` (1), `test_physique_secondaire.py` (1),
  `test_solide_imprimable.py` (1), `test_cli_doctor_resources.py` (1), et `test_visage_articule.py` tué pour avoir
  dépassé 10 Go de mémoire. Les tests D5/D5_bis et celui de la verticale, cités ci-dessous, passaient ce soir-là :
  revérifie avant d'y toucher.
- Tests rouges connus auparavant : `test_pipeline_cablage_3d_contre.py` D5 et D5_bis (borner les paliers de repli de
  `_raw_glb_ladder` et le plancher multi-entités par la cible quand elle vient d'un usage, dans
  `aurora_hunyuan/aurora_trellis_wrapper.py`) ; `test_juge_3d_rendu_fidelite_contre.py` (verticale du format).
- Chantiers interrompus : normales cuites depuis la surface décodée ; visage articulé ; physique secondaire (cape,
  cheveux) ; solide imprimable STL en mm ; suite des mécanismes (goupille qui traverse pendant le montage, filets
  réels dans les STL) ; réparations prouvées mais non faites de l'instrument de matière.
- Contrôles du juge à écrire pour les exigences encore « non jugées » : `scene_coherente`, `style_respecte`,
  `fidelite_identite`, `aucun_voisin`, `matiere_animee`, `mecanisme_juste`, `physique_secondaire`, et le fichier
  d'impression. Chaque seuil s'étalonne sur les livraisons du banc (PC seulement).

- Bancs du 28/11 (`application/output/3d/banc/20261128_{nuit,matin,soir}/`) : les créneaux rejoués sont encore
  REFUSÉS par le juge (objet multi-matières : fragments séparés ; multi-photos à vérité terrain ; récipient avec
  liquide). Le module n'est pas au but : chaque refus est un chantier, lis les verdicts.

### C. « Utilisable par tous »

Parité des trois voies (voir la matrice du maître) : chaque option nouvelle (usages, cote, pièces, interrupteurs) et
le verdict du juge doivent être exposés par le pont HTTP, la ligne de commande et l'interface (`ModelView`), avec le
motif d'un refus affiché à l'utilisateur.

### D. Banc et documentation

Rejouer le banc par le pipeline natif (`cd application/python-services && PYTHONPATH=. ../.venv/bin/python -m
banc_3d.lanceur --sortie ../output/3d/banc/<date> --creneau <id>`), relire les verdicts, vérifier chaque livraison à
`/home/juan/.local/bin/f3d` (face, dos, profils), puis mettre à jour `ARCHITECTURE_MAITRE.md` et lancer
`python3 scripts/documentation/doc_master.py --write`.

## 6. Ne pas toucher

`application/output/3d/juge/` et `banc/` (preuves citées par les commits), `modele/renforce/` (registres du juge),
`Inputs/banc_3d/`, `archives/`, les modèles des autres modules, les secrets. Une suppression se propose avec sa
taille et s'exécute après l'accord de Juan ; `cache_modeles.py` dédoublonne sans perte (à blanc par défaut).

## 7. Compte rendu attendu

Pour chaque chantier : verdict chiffré d'abord (avant → après), cause prouvée, loi retenue et lois écartées par la
mesure, tests, limites honnêtes, et ce qui n'a PAS été vérifié sur la carte.

## 8. Terminé veut dire

Chaque créneau du banc fixe est ACCEPTÉ par le juge mesuré, sans exigence « non jugée », livraisons regardées à f3d ;
les quatre usages produisent leur fichier ; les trois voies (application, web, ligne de commande) exposent les mêmes
options et le même verdict ; `ARCHITECTURE_MAITRE.md` dit l'état réel ; aucun modèle installé ne reste sans emploi
ni sans décision. Tant que ce n'est pas vrai, il reste du travail : continue.

### Reprise Claude et publication du chantier 3D

- Inspecter `git status`, `git fetch origin main` et les derniers commits avant d’éditer. Une session peut
  reprendre `/home/juan/AuroraIA-claude-notredame` si ce worktree existe et que son agent a terminé. Garder
  les changements locaux de `/home/juan/AuroraIA` et les preuves des tentatives.
- Notre-Dame : le rejeu local sous `application/output/3d/juge/rejeu_architecture/20261129/continuite_TnVXJA/`
  a produit un premier Hunyuan3D à 100 000 faces. Le juge visuel a donné 95/100, puis `volume_ferme` a
  refusé le fichier. Le large manque arrière est visible dans `apercus/notre-dame-essai1-refuse.png`. Les
  preuves `apres_identite/epreuve_vues_alternatives.json` identifient deux vraies vues latérales qui montrent
  la flèche absente de la référence synthétique. Vérifier la couverture angulaire et les éléments visibles
  dans les ancres réelles avant de retenir une référence. Mesurer le volume et les détails documentés sur le
  fichier livré. Une vue arrière sans preuve reste à établir.
- Qualité maximale : exécuter le pipeline natif `--max-precision` dans le budget mesuré du poste. Documenter
  la résolution **effectivement embarquée** de chaque texture, les détails réellement présents dans la
  géométrie, la fidélité multi-angle et les limites dues aux références. Viser 8K à 16K de texture lorsque
  le moteur et la mémoire le permettent. Un agrandissement seul n’ajoute aucun détail mesuré. Toute annonce
  de précision géométrique doit indiquer l’unité, la référence et l’erreur mesurée.
- La demande du propriétaire autorise Claude comme Codex à committer et pousser sur `main` les correctifs
  validés. Rejouer les tests concernés et vérifier le verdict mesuré et les planches `f3d` avant d’annoncer
  qu’une génération est validée. Pousser uniquement des fichiers relus, sans secrets ni traces privées,
  en avance rapide sur `origin/main` (`git push origin HEAD:refs/heads/main`). Vérifier la référence distante.
  En cas de divergence, intégrer les nouveaux commits et refaire les contrôles avant de pousser.

## 9. Chantiers à ouvrir après le § 5 (non commencés)

Choix du moteur de forme par la mesure quand une forme est refusée ; noms d'os des quadrupèdes et créatures par la
vision ; cheveux fins ; visage au-delà de l'entrée de 518 px ; niveaux de détail et export pour moteurs de jeu ;
découpe d'un modèle en pièces imprimables ; détourage des références sans l'ombre au sol (puis retour des contrôles
de silhouette à la décision) ; garde de continuité à la source du mouvement ; émetteur de particules qui fait sauter
les gouttes ; scènes sur plusieurs niveaux et animation de scène ; affichage du verdict et de ses motifs dans
l'interface.
