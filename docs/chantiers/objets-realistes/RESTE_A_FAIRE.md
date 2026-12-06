# Chantier « Objets générés réalistes » : état et reste à faire

Mis à jour le 6/12/2026 au soir (après la trappe de batterie clipsée). Lire en entier avant de reprendre.

## But
Ce chantier vise les objets assemblés : drones, voiture RC, radiocommande, robot à roues, bateau, avion, et tout autre objet.
Ils doivent être fidèles et réalistes, avec une ingénierie réelle : fixations normalisées, propulsion, flottaison et imprimabilité.
Le code reste générique : aucun cas codé en dur, la qualité et la précision au maximum.
La conformité mécanique pure (premier passage avec le modèle local) relève du fil « assemblages ». Ce chantier-ci s'occupe du réalisme : forme, coque, rendu et physique de l'usage.

## Où est le code
- `application/engineering_style.py` :
  - style et carénage (`habiller`, `_coque_sur_face`, `carene`, `fuseau`) ;
  - galbe NACA (`galber`), détourage et allègement ;
  - contrôle de propulsion (`controle_propulsion`) et flottaison par Archimède (`flottaison`) ;
  - tube d'étambot (`tube_etambot`) ;
  - carène en V à relevé constant de 20° (`RELEVE_FOND_DEG`, `bouchain_relatif`).
- `application/engineering_mates.py` :
  - `liaison_ecrou_arbre` : hélice au bout d'un arbre fabriqué, tenon M(d), écrou ISO 10511 ;
  - `liaison_accouplement` : moteur vers arbre.
- `application/engineering_fabrication.py` : `tronconner` (pièces plus grandes que le plateau, pions ISO 8734) et `imprimabilite`.
- `application/engineering_assembly_pipeline.py` : `calculer()` et l'ordre des étapes, avec les contrôles et `valider_physique`.
- `application/python-services/rendu_studio_blender.py` : rendu studio Cycles, GPU via `_activer_gpu`.
- Documentation de référence : `ARCHITECTURE_MAITRE.md` §1.53. Mets-le à jour à chaque lot, c'est une règle d'AGENTS.md.

## Lectures de test (fixtures, sans modèle de langage)
Dans `tests_agi/fixtures/`, une par objet : `lecture_bateau_rc.json`, `lecture_avion_rc.json`, `lecture_voiture_rc.json`, `lecture_telecommande_rc.json`, `lecture_robot_roues.json` et `lecture_libre_drone_qwen27b.json` (tours).

## Commandes
```bash
# environnement cloud : venv avec manifold3d shapely trimesh numpy scipy rtree pytest pillow pytest-xdist
python -m pytest -q -n 4 tests_agi/test_engineering_style.py tests_agi/test_assemblage_premier_passage.py \
  tests_agi/test_lecture_libre_drone.py tests_agi/test_volumes_balayes.py tests_agi/test_engineering_composants.py \
  tests_agi/test_engineering_assembly.py tests_agi/test_mecanisme_traversant.py      # ~13 min, à lancer avant chaque fusion
# un objet de bout en bout (rendus f3d + studio si AURORA_BPY_PYTHON pointe vers un python avec bpy 5.0)
python - <<'PY'
import json, copy; from pathlib import Path
from application.engineering_assembly_pipeline import concevoir
ex = json.loads(Path("tests_agi/fixtures/lecture_bateau_rc.json").read_text())
r = concevoir(copy.deepcopy(ex), Path("/tmp/bateau"), demande="une vedette radiocommandée de 40 cm avec moteur et batterie", rendre_f3d=True)
print(r["verdict"], {k: v["ok"] for k, v in r["controles"].items() if not v["ok"]})
PY
```
- Déjà en échec sur main, ce n'est pas une régression : `test_mecanisme_traversant::test_serre_piece_se_construit_et_sa_course_est_verifiee` (imprimabilité) et 3 tests de `test_engineering_physique` (étagère, bras de drone, drone de référence).
- Banc 4K sur le PC : `scripts/jobs_lourds/rendus_4k_assemblages/` (catalogue.json, 7 objets), déposé avec `scripts/repartiteur.py`.
  Les sorties vont dans `/home/juan/AuroraIA/application/output/calcul_distant/repartiteur/faits/<id>/execution/<run>/sorties/<objet>/`.
- Livrables visibles sans le PC : `/mnt/project-files/assemblages-styles-v2/<objet>/` (GLB, rendus studio, DOSSIER.md, rapport.json).

## Fait récemment
- Propulsion réelle et flottaison (PR 67), tube d'étambot, carène en V à relevé constant de 20°.
- **Détails fonctionnels discrets** : aérations générées face aux sources de chaleur (`aerations`) et contrôle
  `acces` (batterie, composants affleurants, chaleur). Tests : `test_voiture_aerations_discretes_et_acces_batterie`,
  `test_acces_refuse_une_batterie_collee_sous_coque`. Voir ARCHITECTURE_MAITRE §1.53.

## Reste à faire (par priorité)
0. **Boîtier en coquille : FAIT le 6/12** (`_coquille`, `_fixation_coquille`, option `coquille` de `_coque_sur_face`).
   Quand le porteur est trop mince pour tenir un filet, la coque du dessus se visse depuis le dessous du porteur. La coque du
   dessous a des bossages qui traversent le porteur, percé au passage avec un jeu de 0,3 mm. Ils rejoignent des colonnes ajoutées
   à la coque du dessus, qui s'arrêtent au milieu de sa paroi. Vis M3 ISO 4762 avec insert, imposées par `_diametres` dans
   `liaison_vis`, entrant par des puits profonds de la coque du dessous (têtes cachées).
   Test : `test_radiocommande_boitier_en_coquille`. Rendus : `/mnt/project-files/assemblages-styles-v2/radiocommande-coquille/`.
   **Trappe de batterie : FAIT le 6/12** (`trappes_de_batterie`, `_empreinte_trappe`, `_fixation_trappe`).
   Règle générale : toute coque vissée sur la face cachée (dessous, hors carène) qui couvre une batterie reçoit une trappe.
   - L'ouverture découvre la batterie et sa sangle (il faut l'ouvrir pour sortir la batterie). Elle est élargie sur les deux
     petits côtés pour loger les crochets et leur flèche.
   - La trappe est la paroi elle-même découpée, elle épouse donc le galbe (pente maximale 35°). Elle repose sur une
     feuillure de 3 mm (la paroi décalée d'une épaisseur vers l'intérieur).
   - Deux crochets en porte-à-faux à bec 45° passent sous des gâches de la coque. La contre-dépouille fait 1 mm et le crochet
     est le plus épais que permet ε ≤ 0,7 ε admissible (≈ 13 N d'emboîtement en ABS). Le crochet glisse le long du côté pour
     éviter la sangle.
   - Une encoche à l'ongle est creusée sans descendre sous la paroi minimale du procédé (sinon l'imprimabilité échoue).
   - `_coque_sur_face` réserve la zone de la trappe : aucun bossage n'y est placé.
   - Le contrôle `acces` remplace « dépose de coque_dessous » par « ouverture sans outil de trappe_coque_dessous ».
   - La trappe prend la teinte de la coque (`role`).
   - Test : `test_radiocommande_boitier_en_coquille`. Rendus : `/mnt/project-files/assemblages-styles-v2/radiocommande-trappe/`.
   **Reste sur la trappe :**
   - une trappe sur une face visible (drone : batterie dessus) ou à l'arrière ;
   - la porte de pile d'une coque de dessus quand il n'y a pas de coque dessous ;
   - une trappe à charnière ou coulissante ;
   - une trappe étanche pour un bateau (joint et aimants, voir 0bis).
0bis. **Suite des détails fonctionnels discrets** (demande de Juan du 6/12 : loi générale, sans liste par objet).
   - **Écoutille ou trappe.** Fait le 6/12 : la carène d'un bateau se dépose (vis dans des puits fermés, au-dessus de la flottaison)
     et son plan de joint porte un cordon EPDM (`joint_de_carene`, exigé par le contrôle `acces`), comme sur un pont amovible réel.
     Reste à faire : une vraie trappe pour éviter de tout démonter. Ce serait une pièce découpée dans une coque ou dans le pont au-dessus de
     la batterie, avec lèvre et joint, tenue par clips ou aimants (`liaison_clip` / `liaison_aimant`). Ce cas couvre la trappe à piles
     d'une télécommande. Piège : la batterie du bateau est sanglée sous le pont, et ses fentes de sangle bordent la zone de la trappe.
   - **Port de charge.** Une batterie qui se charge en place (télécommande, robot) a besoin d'une prise (USB-C, XT60, jack) sur la
     face discrète la plus proche (arrière ou dessous). À coordonner avec le fil « cartes électroniques », qui place les connecteurs
     sur la carte : l'ouverture se taille en face du connecteur, comme pour `AFFLEURANTES_*`.
   - **Passe-câbles** entre sous-ensembles (moteur vers variateur, à travers une cloison).
   - **Vis apparentes** noyées en lamage côté face visible, sinon tête placée sur la face cachée.
   - **Charnières et boutons** : déjà gérés en partie (`liaison_charniere`, `AFFLEURANTES_DESSUS`). Reste à les placer par défaut sur
     l'arête la moins visible.
1. **Chaîne cinématique et direction (lot en cours, commencé le 6/12 au soir).**
   - **FAIT : contrôle `pilotage`** (`controle_pilotage` dans engineering_style.py, branché dans `calculer`). Il porte deux
     vérifications.
     - *Transmission* : chaque moteur de propulsion atteint un propulseur par une chaîne de liaisons qui ne traverse que des
       pièces de transmission (arbre, pignon, poulie, biellette… voir `_TRANSMISSION`). Le châssis qui porte les deux ne
       compte pas.
     - *Direction* : il faut un différentiel (deux moteurs dont les propulseurs entraînés sont écartés d'au moins 30 % de
       la largeur), une surface orientable articulée reliée à un servo, ou une roue directrice (porte-roue articulé relié
       à un servo).
     - **Il n'est pas encore bloquant** (`PILOTAGE_EXIGE = False`) : `ok` reste vrai et `conforme` dit la vérité. Passer
       `PILOTAGE_EXIGE` à True quand voiture, bateau et avion sont refaits. Le vérificateur ne relaie ses remèdes que s'il
       bloque.
   - **FAIT : robot différentiel** (`lecture_robot_roues.json`).
     - Deux motoréducteurs (`motoreducteur_g` orienté à 90°, `motoreducteur_d` à −90°) ; chaque roue arrière est emmanchée
       sur l'arbre de sortie (liaison fournisseur, roue en second dans `entre`). Arbre de sortie à 22,75 mm du centre du
       motoréducteur selon sa longueur, d'où les décalages.
     - La batterie est avancée de 15 mm pour que les ports de service du flanc droit passent entre les roues.
     - Test : `test_pilotage_robot_differentiel_et_engins_qui_ne_tournent_pas`.
   - **Piège des ports de service** (`ports_de_service`, autre fil) : une ouverture de port posée près d'une autre
     ouverture ou d'un bossage laisse des parois de 0,9 à 1,2 mm. L'imprimabilité tombe alors selon la position exacte de
     la batterie. Il faudrait une distance minimale entre ouvertures dans `ports_de_service`.
   - **Reste, dans l'ordre :**
     - *Voiture* : une transmission réelle. Il n'existe ni pignon, ni poulie, ni courroie dans le moteur de liaisons. À
       créer : pignon moteur et couronne de module 0,8 ou 1 avec rapport calculé (vitesse cible, kv, tension), essieu
       arrière (arbre) en paliers, roues par écrou d'arbre. Ensuite la direction : fusées en pivot d'axe vertical sur
       des porte-fusées, servo, biellettes (Ackermann).
     - *Bateau* : safran, voir plus bas.
     - *Avion* : gouvernes, voir le point 3.
     - Réutiliser `dimensionner_biellette` de `engineering_mise_en_volume.py` (fil ingénieur, prévenu : import seul).
   **Gouvernail du bateau.** Ajouter un safran profilé (galbe NACA symétrique déjà prévu pour « safran ») derrière l'hélice, sur une mèche qui traverse la coque dans un tube étanche, avec un servo et un palonnier.
   - Ajouter un contrôle générique de direction : tout véhicule radiocommandé a besoin d'un organe de direction (safran, roues directrices, gouvernes). Sinon, refus avec remède.
2. **Arbre d'hélice incliné.** Le moteur ne pose une pièce que selon x, y ou z (rotation seulement autour de Z). Un vrai bateau incline l'arbre d'environ 8 à 12° pour passer une grande hélice sous la coque.
   - Il faut une inclinaison par pièce, à faire suivre par la mise en place, les liaisons et le tube d'étambot.
   - Aujourd'hui, avec un arbre horizontal coaxial au moteur, l'hélice est limitée à environ 27 mm sur une coque de 40 cm, sinon la flottaison la refuse.
3. **Avion.** Fermer le dessus du fuselage avec une verrière autour de l'aile. Ajouter un contrôle des gouvernes : profondeur et direction articulées sur charnières, avec servos et tringles.
4. **Bateau.** Rouf (cabine) et écoutille d'accès à la batterie, car le pont est aujourd'hui la base et la coque se visse dessous.
5. **Propulsion terrestre.** Vérifier que les roues motrices sont reliées au moteur (motoréducteur sur l'axe, ou transmission). Aujourd'hui, le contrôle vérifie seulement que des roues sont présentes.
6. **Rendu pro.**
   - Matières PBR CC0 (plastique, alu brossé, carbone), éclairage HDRI 4K sur le PC (`application/assets/rendu/`, ignoré par git, que le proxy cloud bloque) et profondeur de champ.
   - Le rendu 4K du bateau actuel (avec hélice) n'a pas encore été fait sur le PC. Le job `20261206-140129-rendus-4k-bateau-avion` montre l'ANCIEN bateau, sans hélice.
7. **Électronique réelle.** Câblage (batterie vers variateur vers moteur, récepteur vers servos), sections de fil selon le courant, connecteurs XT60/JST et passe-fils dans les coques.

## Pièges connus
- L'avant correspond à −Y dans le repère de conception.
- Une pièce posée « cote traverse » + liaison pivot donne un palier avec épaulement et goupille. Utiliser `arret_axial: false` quand l'arbre est tenu en long par ailleurs (accouplement, hélice).
- L'arbre d'hélice doit être monté après la carène, par l'arrière. Sinon la coque, qui se pose de dessous, ne peut plus passer.
- Le nom d'un composant du commerce fixe son diamètre (« hélice 27 mm » l'emporte sur `dimensions_mm`).
- « un châssis/cadre de … » désigne la structure seule : pas de coque et pas de contrôle de propulsion.
- Pas de force push : `git merge -s ours FETCH_HEAD` puis un push normal. Fusion par PR en squash avec `gh api`.

## Règles du PC de Juan
- Ne jamais modifier l'arbre de travail `/home/juan/AuroraIA` (un autre chantier l'utilise). Utiliser des worktrees dans `/home/juan/AuroraIA.worktrees/`.
- Toute tâche lourde passe par `scripts/verrou_lourd.sh`, une seule à la fois (le PC a déjà gelé faute de RAM, 30,5 Go).
- Ne jamais supprimer les modèles Ollama ni SDXL. Le disque est presque plein : éviter les gros téléchargements.
- Donner à Juan le chemin absolu de chaque fichier produit.

- 06/12 nuit : gâches de trappe reliées à la paroi. Sur une coque galbée (drone de course), la gâche posée sous le
  dessous de la trappe ne touchait pas la feuillure : coque_dessous en 3 morceaux, contrôle solides_fermes rouge.
  La gâche monte désormais en colonne hors de l'ouverture jusqu'à la paroi (bornée par l'enveloppe convexe de la
  coque), et une position de crochet qui laisserait une gâche détachée est refusée.
- 06/12 nuit : chants de la trappe sans lame. Un chant vertical dans une paroi inclinée de θ laissait une arête à
  90° − θ, sous la paroi minimale (radiocommande : 1,43 % de la trappe sous 1,2 mm, mesure à 4000 points graine 7).
  `_decoupe_trappe` : côté où la peau redescend vers l'extérieur, le chant suit la normale à la peau (dépouille) ;
  côté opposé (la normale ferait une contre-dépouille), chant dans l'axe d'approche et arête abattue par un méplat
  de hauteur c (c·cotθ ≥ paroi min et e/cosθ − c ≥ paroi min). Résultat : 0,15 %.
