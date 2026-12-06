# Module 3D — état et reste à faire (passation)

Mis à jour à chaque lot d'environ 1 h. Dernière mise à jour : 07/12/2026 00:30. Pixal3D tourne sur colab-g4 depuis 06/12 22:00 ; Hi3D fauteuil en file derrière. Ce fichier suffit pour reprendre le
chantier sans l'historique des conversations. La référence d'architecture reste `ARCHITECTURE_MAITRE.md` (§ 1.55) ; le
code et les mesures font foi.

## 0. Reprendre en 5 minutes

1. **Verrou du poste** — file : `cat /home/juan/AuroraIA/application/output/3d/juge/vague_20261128/carte.verrou.file` (une ligne `pid démarrage état` par ticket, le premier `prete` passe) ; détenteur actuel : `grep DEBUT /home/juan/AuroraIA/application/output/3d/juge/verrou_lourd/journal.log | tail -1`. Au 06/12 20:10 : le banc SeedVR2 (textures, pid 1201924) tient le verrou depuis 18:05 pour ≈ 1 h attendue ; derrière lui : juge r0 bouchage (atlas-tri), suite imprimable du fauteuil (rejeu main), cuisson 2×2 (mesure), transfert mouvements, examen d'un modèle. Ne tuer aucun de ces processus.
2. **File distante** — `python3 /home/juan/AuroraIA/scripts/repartiteur.py etat` (jobs en file / en cours / faits) ; journal : `tail -30 /home/juan/AuroraIA/application/output/calcul_distant/repartiteur/journal.log`.
3. **Banc** — `tail -5 /home/juan/AuroraIA/application/output/3d/juge/non_regression/journal.log`.
4. **Prochain pas exact** — quand la suite imprimable du fauteuil (rejeu main) sort du verrou : lire `/home/juan/AuroraIA/application/output/3d/juge/imprimable/20261206/e2e_fauteuil/journal/imprimable.json` et juger `…/e2e_fauteuil/modele/modele_couleurs.imprimable.glb` avec `juge_3d.verdict --exigences imprimable,sans_fragment` ; annoncer chaque fichier par son chemin absolu. Ensuite : rapatrier les jobs distants finis (`repartiteur.py resultat`) et lire leur `etapes.json`.
5. **Mettre à jour ce fichier** à la fin de chaque lot, puis `git add -f docs/chantiers/module_3d/RESTE_A_FAIRE.md` (les `.md` sont ignorés par `.gitignore`), commit en anglais sans co-auteur, push sur `main`.

## 1. Où on en est (fusionné dans `main`)

| Sujet | Commits | Réglage par défaut |
|---|---|---|
| Tri de visibilité de l'atlas | (antérieur) | actif : `AURORA_TRI_VISIBILITE=1` (`aurora_3d_pipeline.py`) |
| Loi de paroi : retrait des torsions cachées + coupes obligatoires | c709b30, 0529c43, 0f3cbeb | loi entière ; la perte (1 579 faces) est mesurée négligeable : 0,0070 % des pixels couverts |
| Raffinage de forme (porte) | (antérieur), 65b2509, 63df181 | AUCUN moteur par défaut depuis le 06/12 (Direct3D-V3 refusé partout) ; moteurs par `AURORA_RAFFINAGE_MOTEURS` ; pic mémoire mesuré par étape ; `--depuis` rejoue une porte |
| Atlas isotrope / atlas_8k | (antérieur) | `AURORA_ATLAS_ISOTROPE=1` |
| Export imprimable (solide fermé + couleur) | f97ed82, d2f6976, 36c5438, 0fe185c, b3fa473, 816c41d | OPTIONNEL : `--imprimable on` ou `AURORA_IMPRIMABLE=1` ; suite détachée `--suite-imprimable JOURNAL` sous le verrou ; présent SEULEMENT si `juge_3d.verdict` tient `imprimable` sur le solide |
| Juge : auto-intersections par prédicat exact | 5ebbb3a, 3365613 | seuil inchangé (au plus 0) ; une paire signalée en flottant ne compte que si l'arithmétique rationnelle exacte la confirme |
| Blender à distance + parité | 45af86e, c42e37b, c90bf9c | archive officielle 5.1.1 vérifiée par SHA-256 ; `parite_epreuve.py` compare deux essais à l'arrondi du juge |
| Banc de non-régression | 272c605, 1a77954, 2418922 | une référence par type de carte ; tolérance de bruit MESURÉE sur des passages répétés de la même tête ; un recul ne devient jamais référence |
| Verrou lourd | 8fb3e0d | file à tickets sûre face au disque plein ; ticket perdu repris à sa place |
| Points sombres (constat) | 9886a86 | rien de corrigé ; voir § 2 |


**Audit des branches (06/12 20:30).** Aucune PR ouverte du chantier 3D. Ouvertes mais pas à nous : #35 répartiteur, #43 CI, #48 « do not merge ». Toutes les branches locales du chantier sont déjà dans `main` (vérifié avec `git cherry`) : blender-distant-20261206, imprimable-20261206, paroi-perte-20261206, suite-3d-20261205, flux-115dc10. Il en reste trois hors de `main`, et c'est voulu :
- `atlas-tri-20261206` : la loi « bouchons » est refusée et ses notes sont remplacées par le paragraphe du maître ;
- `cuisson-carreaux-20261206` : refusée, elle n'est pas identique au texel ;
- `restes-juge-20261128` : des restes non mesurés.

Les branches `codex/*` appartiennent à Codex.

## 2. Ce qui reste, classé par GAIN ATTENDU (règle de Juan du 06/12 : des sauts de qualité, pas de petites évolutions)

Règle de nettoyage (Juan, 06/12) : un modèle COMPLÈTEMENT refusé par la mesure est supprimé aussitôt du poste (sauf modèles Ollama et SDXL) ; le code et la recette de réinstallation restent ici. Une branche refusée reste dans git, son worktree est supprimé.

**A. Gros gain possible (changent nettement le résultat)**

1. **Pixal3D comme générateur** (pas un raffineur) — **Pixal3D** — À DISTANCE SEULEMENT (`--cibles colab-g4`), job `20261206-124536-banc-pixal3d-distant`. Ne jamais le relancer en local (licence UE + disque) ; `banc4.sh` a été désactivé pour ça.
2. **(Hors de ce fil) Volume de couleur noir de TRELLIS (≈ 4,2 % de la surface visible, réel, tri ou natif ; seul l'excès attribué au tri était un artefact)** — CONFIÉ au fil textures (`docs/chantiers/textures/RESTE_A_FAIRE.md`). Constat : **Points sombres — CLOS pour le tri** (06/12, `/home/juan/AuroraIA/application/output/3d/juge/atlas_tri/20261206/echantillonnage/`) : l'« excès » du tri venait du détecteur (silhouette par seuil de couleur qui classe la texture noire en fond). Avec la vraie silhouette (passe de position), tri/natif = 0,98 à 1,07, et à points égaux la cuisson échantillonne la même couleur au même endroit. Le « ≈ 4,2 % de surface noire » n'est PAS un défaut (vérifié le 06/12 vers 21 h 45, voir `docs/chantiers/textures/RESTE_A_FAIRE.md` priorité 0) : il comptait les pixels à ±30 du fond gris 63/255 du rendu, c'est-à-dire la fourrure gris foncé (moyenne 70/255) ; vrais noirs < 20/255 : 0,9 % en moyenne, contre 1,65 % dans la référence. Piste « voxels noirs de la génération » abandonnée. Reste utile : corriger `blender/detecteur_speck.py` et `taille_taches.py` pour qu'ils prennent la silhouette d'une passe de position (modèle : `echantillonnage/silhouette_vraie.py`). Instruments retirés : la sonde « aire visible des 64 directions » et la silhouette par couleur.
3. **Hi3D, seul raffineur de forme encore candidat** — **Hi3D du fauteuil sur G4** — job `20261206-140608-porte-fauteuil-distant`, `--cibles colab-g4` seulement (la 5070 Ti manque de mémoire : 13,63/15,47 Go). Juger avec Blender à distance. RÈGLE : s'il est refusé sur G4, supprimer `/home/juan/.cache/huggingface/hub/models--hi3d-official--Hi3Dv1.0` (7,2 Go) et `/home/juan/.local/share/auroraia/envs/hi3d` (354 Mo), garder `hi3d_moteur.py` et noter la recette ici.

**B. Gain net sur une voie (imprimable)**

4. **Escaliers de grille du solide imprimable** — cause : signe du champ décidé nœud par nœud par projection, qui bascule dans les coutures (`solide_imprimable.champ_signe`). Loi candidate « boules vides » (champ 1-lipschitzien des boules vides extérieures), branche locale `imprimable-lisse-20261206` dans `/home/juan/AuroraIA-imprimable-lisse` : géométrie seule, 95e centile 0,403 → 0,346 mm, sommets à plus d'un pas 1,28 % → 0,61 %, arêtes vives 25,0 → 17,1 m/m², imprimable et 0 auto-intersection gardés ; fidélité couleur en file sous le verrou (`lissage/boules_vides_couleur/`). Historique : un agent cherchait une extraction sous-voxel (ou un lissage borné à ½ voxel) pour ramener structure et relief au niveau de l'affichage ; sorties `/home/juan/AuroraIA/application/output/3d/juge/imprimable/20261206/lissage/`. Fusion seulement si imprimable est accepté et que structure et relief remontent sans autre recul.
5. **Grilles fines de l'imprimable** — jobs `…-imprimable-grille-0-6-r1-tri`, `…-imprimable-fauteuil-0-9` (colab-g4) et `20261206-123718-imprimable-grille-0-9-r1-tri` (fini sur Kaggle, à rapatrier et lire dans `etapes.json`). Le défaut ne change que si 0,9 ou 0,6 mm rapprochent relief et structure de l'affichage. Le réglage par défaut ne tient pas sur un Colab à 2 CPU (tué à 11,8 Go).
6. **Fauteuil imprimable de bout en bout — FAIT le 06/12 21:37** (code de main e1bc57d) : solide accepté par `juge_3d.verdict` (0 paire d'auto-intersection), 1 coque fermée orientée, 1 365 506 faces, 999 mm, 377 L ; écarts solide − affichage : recouvrement −0,002, hors référence +0,0017, ΔE +0,014, structure −0,041, relief +0,36°. Fichiers : `/home/juan/AuroraIA/application/output/3d/juge/imprimable/20261206/e2e_fauteuil/modele/modele_couleurs.imprimable.{stl,glb}`, état `…/journal/imprimable.json`, planches `…/apercus_imprimable_f3d/`. Reste : pieds avant rugueux et escaliers aux coutures des coussins (vus en f3d) → les grilles fines (item 5) diront si 0,9/0,6 mm les lissent. Depuis ce lot, une demande classée `printable_prototype` (intention de l'interface ou du pont, `--purpose`) déclenche l'export elle-même (`imprimable_demande` dans `aurora_3d_pipeline.py`) ; `--imprimable on|off` ou `AURORA_IMPRIMABLE` posé l'emportent.

**C. Outils et dossiers clos**

7. **Bruit du banc** — un 3e passage de 632d514 sur L4 (`…-bruit2-banc-non-regression-3d`) affine la tolérance ; avec 2 passages, acd6a5e dépasse encore le bruit d'un cheveu (0,01086 contre 0,01074 en hors référence).
8. **Détails fonctionnels discrets (demande de Juan du 06/12)** — un objet utile doit porter ce qui le fait marcher, placé là où un concepteur réel le mettrait et le moins visible possible : port de charge, connecteurs, trappe de pile, aérations, boutons, charnières, vis, passe-câbles. À faire comme LOI GÉNÉRALE dans le moteur d'assemblages (`application/engineering_assembly*.py`, `engineering_requirements.py`) : la catégorie fonctionnelle de l'objet (lue par le LLM dans la phrase, jamais une liste de noms) implique des exigences (alimentation → point de charge ; boîtier → fixations et aération), et la place est choisie par des critères mesurables : face d'appui ou arrière, hors des surfaces de prise et de vue principale, accessible quand l'objet est posé. Validation : rendus f3d multi-vues, l'élément existe dans le maillage, il est accessible et masqué de face. Rien n'est commencé ; chantier porté par le fil « assemblages » (renvoi).
9. **Raffinage de forme : Direct3D-V3 RETIRÉ (06/12 22:15)** — refusé par le juge actuel (relief compris) sur les trois sujets : buste de lion (05/12), fauteuil (06/12, deux fois), personnage atlas_8k (06/12 : ΔE 7,82 → 7,93, hors référence 0,0422 → 0,0471, recouvrement 0,9457 → 0,9430, structure 0,620 → 0,600). `MOTEURS_PAR_DEFAUT = ()` dans `raffinage_geometrie.py` : sans `AURORA_RAFFINAGE_MOTEURS` la porte ne tourne pas (motif « aucun moteur demandé » dans l'audit). Supprimés (14 Go libérés, 60 → 74 Go libres) : `/home/juan/.cache/huggingface/hub/models--wushuang98--Direct3D-V3` (9,3 Go), `/home/juan/.cache/huggingface/hub/models--facebook--dinov3-vith16plus-pretrain-lvd1689m` (3,2 Go, utilisé seulement par Direct3D-V3 ; TRELLIS.2 emploie dinov3-vitl16), `/home/juan/.local/share/auroraia/external/Direct3D-V3` (844 Mo), `/home/juan/.local/share/auroraia/envs/direct3d_v3`. Code gardé : `direct3d_moteur.py`, `direct3d_substituts.py` (aussi utilisé par Hi3D). RECETTE de réinstallation : `git clone https://github.com/DreamTechAI/Direct3D-V3.git ~/.local/share/auroraia/external/Direct3D-V3` puis `git checkout d18f498943257c430258dca739fa99824a43fb5a` ; `/usr/bin/python3.12 -m venv --without-pip ~/.local/share/auroraia/envs/direct3d_v3` et, dans son site-packages, un `zz_aurora_application.pth` contenant `/home/juan/AuroraIA/application/.venv/lib/python3.12/site-packages` ; poids : `wushuang98/Direct3D-V3` (instantané eb07ea6f…, ≈ 9,3 Go) et `facebook/dinov3-vith16plus-pretrain-lvd1689m` (instantané c807c9ee…, ≈ 3,2 Go, accès restreint) dans le cache du Hub — téléchargement avec l'accord de Juan seulement. La porte distante du personnage (`…-124008-porte-personnage-atlas8k-distant`) ne mesure plus rien d'utile.
10. **Cuisson 8192² par tuiles : REFUSÉE** (non identique au texel) ; worktree `/home/juan/AuroraIA-porte-memoire` supprimé, branche `cuisson-carreaux-20261206` gardée. Détail : **Pic mémoire de la cuisson 8192² (porte de raffinage du personnage)** — pic mesuré : Blender 17,2 Go, arbre 19,4 Go (`…/raffinage_forme/20261206/personnage_atlas8k_memoire_avant/porte.json`), plafond local ≈ 17,9 Go → oom-kill. La CUISSON PAR TUILES a été construite et mesurée puis REFUSÉE par la règle « identique au texel » : 0,3 % des texels intérieurs diffèrent d'exactement 1/255 (arrondi simple précision de Blender relatif au coin de l'image) et la marge de Blender diffère jusqu'à 174/255 près des coutures (elle copie depuis des faces d'une autre tuile). Code gardé non poussé : branche locale `cuisson-carreaux-20261206` (ae34647) dans `/home/juan/AuroraIA-porte-memoire`, test rouge `tests_agi/test_transfert_texture_tuiles.py` = la preuve. Mesure du pic 2×2 en file sous le verrou → `…/raffinage_forme/20261206/personnage_atlas8k_memoire_tuiles2/` (informative seulement). DÉCISION (coordination, 06/12 20:10) : on garde la cuisson d'un seul bloc, identique. La porte tient au PC (pic 19,4 Go, code 0, `…/personnage_atlas8k_memoire_avant/porte.json`) quand le verrou lui laisse la mémoire : toute porte avec cuisson 8192² se déclare `verrou_lourd.sh --ram 21G`. La copie colab-g4 (`20261206-124008-porte-personnage-atlas8k-distant`) reste en file. La mesure 2×2 a été retirée de la file (option refusée). Fusionné : mesure mémoire par étape (65b2509) et lien physique au lieu de copie (63df181).
11. **Loi « bouchons » : REFUSÉE** ; worktree `/home/juan/AuroraIA-atlas-tri` supprimé, branche `atlas-tri-20261206` gardée.

## 3. Commandes exactes

Interpréteur des générations : `/home/juan/AuroraIA/application/.venv/bin/python` (lecture seule, n'y rien installer). Tests :
```bash
PYTHONPATH=/home/juan/aurora-remote-cli/.venv/lib/python3.12/site-packages:/home/juan/AuroraIA/application/.venv/lib/python3.12/site-packages AURORA_ATTENTE_MEMOIRE_S=0 /home/juan/aurora-remote-cli/.venv/bin/python -m pytest -p no:cacheprovider tests_agi/<fichier>.py
```
Ne jamais lancer `tests_agi/test_photo_to_3d_fidelity_and_deblur.py`.

- Pipeline (depuis `application/python-services`) : `python aurora_3d_pipeline.py --prompt "un fauteuil" --output-dir <dossier> [--image REF] [--max-precision] [--imprimable on]` ; suite imprimable seule : `python aurora_3d_pipeline.py --suite-imprimable <run>/journal`.
- Porte de raffinage (aucun moteur par défaut ; Direct3D-V3 à réinstaller d'abord, § 2 item 9) : `AURORA_RAFFINAGE_MOTEURS=hi3d python raffinage_geometrie.py <run_du_banc> <sortie> [--depuis <porte_antérieure>]`.
- Juge : `python -m juge_3d.verdict <fichier.glb> --exigences fidelite_reference,imprimable,sans_fragment --reference <face_detouree.png>` (code 0 accepté, 2 refusé).
- Banc de non-régression (depuis un worktree détaché sur `origin/main`) : `python3 scripts/banc_non_regression_3d.py deposer|relancer|comparer|surveiller` ; état et journal : `application/output/3d/juge/non_regression/{etat.json,journal.log}`.
- Répartiteur (`scripts/repartiteur.py`, NON suivi par git, à garder) : `etat`, `deposer JOB --fil "module 3D" --cibles kaggle,colab,colab-g4 [--priorite N]`, `reserve JOB --fil NOM`, `resultat`, `ronde`, `bilan`. File : `application/output/calcul_distant/repartiteur/{file,en_cours,faits}/`, journal `journal.log`.
- Verrou lourd : `scripts/verrou_lourd.sh [--ram 16G] [--carte Mio|0] [--nom "x"] [--attente s] -- commande` ; journal `application/output/3d/juge/verrou_lourd/journal.log` ; file `application/output/3d/juge/vague_20261128/carte.verrou.file`.
- Blender à distance : dans un job, `import blender_distant; blender_distant.assurer()` (exporte `AURORA_BLENDER`) ; en ligne : `python3 scripts/blender_distant.py [--cache DOSSIER] [--rapport F.json]`.
- Documentation : `python3 scripts/documentation/doc_master.py --write` puis `python3 scripts/documentation/doc_master.py`.

## 4. Où sont les sorties et les preuves

- Preuves par chantier : `application/output/3d/juge/<chantier>/<date>/` (paroi, imprimable, raffinage_forme, atlas_tri, non_regression, pixal3d, coupe_exacte…).
- Sorties distantes rapatriées : `application/output/calcul_distant/repartiteur/faits/<id>/execution/*/sorties/`.
- Chaque fichier produit est annoncé avec son CHEMIN ABSOLU (règle de Juan).
- Ne jamais toucher aux preuves existantes, `archives/`, `modele/renforce/`, `Inputs/banc_3d/`.

## 5. Règles du poste

- Tout calcul lourd local passe par `verrou_lourd.sh` (file équitable). Ne jamais modifier ce script en place : fichier temporaire du même dossier puis `mv`.
- Ne jamais tuer un lanceur du répartiteur ; pour changer un job, le redéposer sous le même nom (« REMPLACE »). Un passage du banc en file ou en cours n'est jamais remplacé.
- Tuer seulement par PID explicite (`pkill`/`pgrep -f` attrapent son propre shell), et seulement ses propres processus.
- Disque proche du plein (48 Go libres sur 915 le 06/12 20:10) : aucun téléchargement local sans l'accord de Juan ; annoncer nom, source et taille de tout téléchargement. Aucune suppression sans l'accord de Juan.
- Jamais de baisse de qualité (résolution, échantillons, budget de faces) ni de seuil relâché ; chaque seuil porte son origine.
- Fusion dans `main` seulement si mesuré meilleur ou neutre, tests liés verts, depuis un worktree détaché après `git fetch`. Messages de commit en anglais, SANS ligne de co-auteur.
- `pipeline.json` de TRELLIS.2 est corrigé localement (copie poste ; voir `PIPELINE_POSTE` dans `scripts/banc_non_regression_3d.py`).
- Pas de code jetable par sujet : toute correction est une loi générale dans le pipeline natif.

## 6. Pièges connus

- Les anciens worktrees ne sont PAS jetables : `/home/juan/AuroraIA-suite-3d-20261205/scripts/verrou_lourd.sh` est encore appelé par des processus d'autres fils (vérifier avec `ps -eo args | grep <worktree>/scripts/verrou` et `lsof +D`). Leur suppression va dans la liste de fin de chantier, avec l'accord de Juan.

- « → OK » du répartiteur = seulement `main.py` sorti en 0 : toujours lire `etapes.json` (un solide tué par manque de mémoire a été annoncé OK).
- Colab refuse souvent toutes les VM (« Colab refuse toutes les VM ») et un compte gratuit n'ouvre que 2 sessions ; CPU > 30 min → `--cibles kaggle` de préférence.
- Kaggle : limite de sessions GPU (« Maximum batch GPU session count ») ; un noyau en file occupe une place.
- Une L4, une A100 et une T4 ne donnent pas les mêmes flottants : comparer sur la même carte ; deux tirages de la même tête sur L4 diffèrent déjà de 0,011 en hors référence.
- Pics mémoire mesurés : cuisson 8192² Blender 17,2 Go ; solide imprimable 15 Go (couleur 8192²) ; TRELLIS 21 à 23 Go.
- Un disque plein a vidé la file du verrou (corrigé en 8fb3e0d) et fait échouer des copies : préférer les liens physiques.
- `banc4.sh` (pixal3d/20261205) relançait Pixal3D en local : désactivé (`chmod -x`).
- f3d du poste 2.5 ; la grille f3d fausse la comparaison des faces arrière ; f3d ne voit pas l'envers.
