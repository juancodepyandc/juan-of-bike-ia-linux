# Chantier textures 8K : état et reste à faire

Mis à jour le 06/12/2026 vers 21 h 30 (heure du PC). Ce fichier doit permettre à n'importe quelle IA (Claude, un modèle local de Juan) de reprendre le chantier sans contexte. Le mettre à jour à chaque lot de travail et le fusionner dans main.

## But (exigence de Juan)

- Les meilleures textures possibles en local : atlas **8K** (8192), sans craquelures ni taches, avec un détail « atomique » (articulations des doigts, ongles, fourrure réaliste).
- Cela vaut pour **toute génération** : personnages, objets, animaux, métal, bois, tissu, peau.
- **Rien en dur par cas.** Le juge décide avec des mesures valables pour tout sujet.
- Tout est local et gratuit, uniquement avec des modèles ouverts. Hy3D 3.6 (payant) est refusé.

## Où est le code (main)

| Fichier | Rôle |
|---|---|
| `application/python-services/atlas_8k.py` | `deplier(maillages, 8192)` : soudure position+normale, morceaux de 40 000 faces par k-moyennes dépliés en parallèle par xatlas, marge 4, recherche dichotomique de la densité. Densité uniforme entre matériaux. Les textures répétées et les groupes qui perdraient en densité sont laissés tels quels. `refaire(entree, sortie)` recuit toutes les cartes sur le même maillage. |
| `application/python-services/faces_retournees.py` + `juge_3d/envers.py` | Répare les faces retournées des coques TRELLIS.2 à deux feuillets (`AURORA_FACES_RETOURNEES`, actif par défaut). |
| `application/python-services/texture_reference_hd.py` | Projection multivue en boucle fermée avec témoins : une vue écartée reste témoin et bloque la peinture rasante. `affiner_meilleur(..., super_resolue=)`. |
| `application/python-services/vues_angles_qwen.py` | Vues générées (Qwen-Image-Edit-2511 + LoRA multi-angles) avec portes d'orientation et d'identité. Le seuil d'identité (0,26) est provisoire. |
| `application/python-services/super_resolution_vues.py` | `agrandir` : SeedVR2 7B fp16 2048, avec échange de blocs sur la carte de 16 Go. |
| `application/python-services/ultratex_entree.py`, `ultratex_inference.py` | UltraTex (MIT) : G-buffer de 6 vues → 6 vues 2048, albédo + MR. |
| `juge_3d/texture.py`, `juge_3d/rendu.py` | Juge texture : structure, ΔE, rapport d'énergie HF. Mémoire bornée (49 → 6 Go). |
| `application/python-services/aurora_3d_pipeline.py` | Étape `texture_haute_definition` (`AURORA_TEXTURE_HD=1` par défaut ; `AURORA_TEXTURE_SR=0` par défaut depuis le banc multivue du 06/12, voir « Mesures acquises »). |
| `scripts/jobs_distants/` | Jobs pour Kaggle et Colab : ultratex, seedvr2, vues_qwen, vues_qwen_banc, atlas_juge_banc, detourage, sonde_carte. |
| `scripts/evaluation/banc_super_resolution_vues.py` | Projette SANS puis AVEC SeedVR2 sur 4 vues (puis sur les seules vues gagnantes si partagé) ; le juge compare chaque vue à son image d'ORIGINE. ≈ 3 h 10 sur le PC (3 projections × boucle fermée, chaque tour rejuge 4 vues). |
| `scripts/evaluation/etalonnage_identite_vues.py` | Étalonne la porte d'identité de `vues_angles_qwen` sur les rendus face/dos/côtés des livrables du banc (authentiques contre imposteurs). |

## Mesures acquises (personnage du banc)

- Atlas 8K : 626 k faces dépliées en 254 s. Densité ×2,02 (1 235 → 2 491 texels/unité), couverture 52 %. Une marge de 8 ne donne que ×1,39.
- Multivue avec témoins (PR 37) : structure de face 0,636 → 0,648, HF 0,708 → 0,835, ΔE +0,14.
- SeedVR2 sur la vue de face seule : structure 0,620 → 0,635 (juge à une vue).
- **SeedVR2 en multivue : REFUSÉ** (banc du 06/12, 18 h 05 → 21 h 13, `/home/juan/AuroraIA/application/output/3d/juge/seedvr2_multivue_20261206/rapport.json`). Personnage du banc, 4 vues, chaque vue jugée contre son ORIGINE. Bruit : structure ±0,001, ΔE +0,3.

  | Vue | Structure sans → avec (face seule) | ΔE sans → avec (face seule) | Rapport HF sans → avec (face seule) |
  |---|---|---|---|
  | face | 0,6284 → 0,6326 (0,6380) | 11,276 → 11,333 (11,199) | 0,855 → 0,840 (0,816) |
  | dos | 0,1334 → 0,1337 (0,1334) | 13,414 → 13,404 (13,414) | 4,060 → 4,058 (4,060) |
  | profil 90 | 0,1776 → **0,0867** (0,1773) | 14,988 → **15,731** (15,010) | 0,411 → 0,455 (0,410) |
  | profil 270 | 0,0656 → 0,0614 (**0,0639**) | 12,136 → 12,165 (12,102) | 0,780 → 0,863 (0,774) |
  | accord global | 0,2512 → 0,2286 (0,2531) | | |

  Avant toute projection : accord global 0,2482. Verdict juge_3d (fidelite_reference) : accepté dans les trois cas. SeedVR2 partout fait perdre le profil 90 et le global ; sur la face seule, le global monte mais le profil 270 recule au-delà du bruit → refusé par la règle. `AURORA_TEXTURE_SR` passe à `0` par défaut. Leçon : le juge à une vue de l'étape du pipeline adoptait un gain de face payé par les côtés.
- **Porte d'identité** (06/12, `/home/juan/AuroraIA/application/output/3d/juge/identite_etalonnage_20261206/rapport.json`) : 34 livrables, 14 cas. Côté contre face+dos du même sujet : médiane 0,320 (p05 0,192, p95 0,604) ; contre un autre sujet : médiane 0,913 (min 0,443). Seuil d'erreur minimale 0,526 (3 %), mais la vue générée qui avait changé de sujet (0,341) tombe dans les vues fidèles : la mesure de couleur repère un AUTRE sujet, pas une identité dérivée. 0,26 refuse la majorité des vues fidèles. Valeur laissée à 0,26 en attendant les vues réellement générées.
- Relief en carte de normales (Marigold + juge MoGe-2, commit 04754e5 sur la branche `claude/project-thread-t5vkgw`, volontairement non fusionné) : **refusé**. Le détail passe de 0,096 à 0,125, mais l'angle médian passe de 20,846° à 20,860°.

## Reste à faire, par priorité

0. ~~**Noir dans le volume de couleur TRELLIS**~~ CLOS le 06/12 vers 21 h 45 : **artefact de mesure, pas un défaut**. Le « ≈ 4,2 % noir » compte les pixels de surface à ±30 du FOND du rendu (`echantillonnage/silhouette_vraie.py`, rendu non éclairé de `rendre_couple.py`, fond Blender 0,05 linéaire = gris 63/255 en sRGB, pas noir). Les pixels ainsi comptés valent 70/255 en moyenne (minimum 33) : ce sont les mèches gris foncé de la fourrure, l'intérieur de la capuche et la fermeture. La référence elle-même a 7,8 % de ses pixels dans cette bande. Vrais noirs (< 20/255) : modèle r0_natif 0,01 / 1,19 / 1,36 / 0,84 % selon la vue (z+, x+, z-, x-), référence 1,65 %. Rien à corriger dans la génération ; un détecteur de « noir » doit comparer au noir absolu (ou à la référence), jamais à la couleur du fond.
1. ~~**Trancher SeedVR2 en multivue.**~~ FAIT le 06/12 : refusé, voir « Mesures acquises ». Piste restante : SeedVR2 vue par vue SEULEMENT si un juge multivue l'accepte dans l'étape elle-même (aujourd'hui l'étape ne juge que la face). Banc en cours sur le PC, pid 1201924. Sorties : `/home/juan/AuroraIA/application/output/3d/juge/seedvr2_multivue_20261206/` (`rapport.json`, `modele_couleurs_sans.glb`, `modele_couleurs_avec.glb`, `rendus_f3d/`).
   - Relancer : `python scripts/evaluation/banc_super_resolution_vues.py` sous `verrou_lourd.sh` (le lanceur utilisé sur le PC est `/home/juan/AuroraIA/application/output/3d/juge/seedvr2_multivue_20261206/lancer.sh`).
2. **UltraTex** : job répartiteur `20261206-082730`, sur une carte Colab G4 ou A100 uniquement (une T4 dégrade sans bf16).
   - Poids : miroir public HF `Comfy-Org/UltraTex` (LoRA + klein-base, mêmes SHA). `decoder.pt` est seulement sur modelscope.ai.
   - Comparer au juge avec la projection multivue actuelle, et garder seulement si le gain est net.
3. **Porte d'identité des vues générées** : l'étalonnage sur rendus est fait (voir « Mesures acquises ») ; il montre qu'un seuil de couleur seul ne détecte pas une identité dérivée. Reste : les vues réellement générées sur 8 sujets (job répartiteur `20261206-022806-vues-qwen-banc`, en file, banc de réserve), puis une mesure d'identité plus fine que l'histogramme Lab (par exemple, des descripteurs par bande comparés au même sujet).
   - Le modèle d'angles se trompe de côté pour la vue 270° générée depuis la face.
4. **Relief** : chercher une autre approche que Marigold, par exemple un relief de la référence projeté puis jugé par vue, sans dégrader l'angle médian.
5. **Juge de détail local** : mesurer les doigts, les ongles et les poils sur des recadrages, pas seulement sur la vue entière.
6. **Banc large par matière** : métal, bois, tissu, peau, fourrure et objets, pour éviter qu'un réglage gagne sur le personnage et perde ailleurs.
7. Taches brunes à l'arrière des jambes : ce sont des anses topologiques de la coque du pantalon, confiées au chantier module 3D.

## Règles du PC (à respecter absolument)

- **Un seul calcul lourd à la fois** (RAM 30,5 Go et carte 16 Go), toujours via `scripts/verrou_lourd.sh --nom "…" [--ram 14G] [--carte Mio] -- commande`. Cela passe par une file à tickets, servie dans l'ordre d'arrivée. Jamais de `flock` direct sur `carte.verrou`.
  - Le verrou depuis 8fb3e0d répare un ticket perdu.
  - La tâche qui tient le verrou a droit à toute la machine, offload compris : ne jamais abaisser la qualité pour tenir dans un plafond.
- Lancer les tâches longues **détachées** (`setsid`). Quand la session Remote Control s'arrête, ses tâches en file meurent avec elle.
- Analyses locales sous `systemd-run --user --scope -p MemoryMax=4G`. Une SVD a déjà pris 22,9 Go.
- **Disque** : vérifier `df` avant et après chaque lot, et s'arrêter sous 5 Go libres.
  - Pas de téléchargement local de plus de 1 Go sans vérifier la place.
  - Les gros calculs se font à distance (Kaggle 2×T4, Colab, deuxième compte Colab avec une carte à la fois) via `scripts/kaggle_lourd.py` et le répartiteur du PC (`scripts/repartiteur.py` : deposer, reserve, resultat).
- **Répartiteur** :
  - Ne jamais envoyer SIGKILL à un lanceur.
  - Pour changer un job, le re-déposer sous le même nom.
- **Ne jamais supprimer** les modèles Ollama ni SDXL. Toute suppression demande une liste précise et l'accord de Juan. Le garde-fou du PC bloque `rm`.
- Ne jamais arrêter les processus d'un autre chantier.
- Ne pas toucher au checkout `/home/juan/AuroraIA`. Travailler dans `/home/juan/AuroraIA.worktrees/texture-hd`.
- Rien dans `application/.venv`, pas de sudo, pas de pip dans le système.
- Ne jamais écrire un jeton HF en clair dans un fichier envoyé.
- Venvs : `~/venvs/ultratex` (torch 2.11 cu128). SeedVR2 : `/home/juan/AuroraIA/modele/comfyui/models/SEEDVR2/`. UltraTex : `/home/juan/AuroraIA/modele/external/UltraTex`.

## Pièges connus

- xatlas sur 626 k faces d'un seul bloc prend plus de 90 min, d'où le dépliage en morceaux.
- Les 42 881 îlots sont dus aux 10 616 arêtes non manifold.
- Le juge doit comparer une vue agrandie à l'image **d'origine**, jamais à elle-même.
- Le rendu du juge ignore `doubleSided`.
- `device_commit_files` refuse les GLB de plus de 25 Mo.
- La CI `runtime` est rouge sur main (cv2, shapely et numba absents). Cela n'est pas dû aux PR du chantier.

## Livraison

- Commits en anglais, un par étape, puis PR vers main, puis fusion. Jamais de push direct sur main.
- Pour chaque fichier produit, donner à Juan le **chemin absolu sur le PC**, et pour un GLB la commande `/home/juan/.local/bin/f3d --up=+Y <chemin>`.
