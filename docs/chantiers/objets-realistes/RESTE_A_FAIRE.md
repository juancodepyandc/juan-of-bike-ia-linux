# Chantier « Objets générés réalistes » : état et reste à faire

Mis à jour le 6/12/2026 au soir (après PR 67 et la loi des détails fonctionnels). Lire en entier avant de reprendre.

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
0. **Boîtier en coquille (priorité haute, constat du 6/12).** La radiocommande a sa batterie et sa carte à nu sous la platine.
   La platine fait 3 mm et ne tient pas le filet de deux coques, donc `habiller` se replie sur une seule coque (décision
   « une seule coque sur platine »). Un vrai boîtier est une coquille : la vis traverse le bossage de la coque du dessous et la
   platine, puis se visse dans le bossage de la coque du dessus (insert ou vis à plastique). Tête en lamage SOUS l'objet (face
   cachée), rien de visible dessus. Plan :
   - (a) `_coque_sur_face(..., bossages_imposes=[(x, y), ...])` : sauter le choix des bossages (l. ~1321-1381 de
     engineering_style.py) et prendre ceux de la première coque (refuser si un candidat n'est pas libre).
   - (b) dans `habiller`, branche `len(faces) == 2` en échec : poser la coque du dessus, puis celle du dessous avec ses bossages,
     platine percée au passage (jeu du procédé).
   - (c) une liaison par bossage entre [coque_dessous, porteur, coque_dessus], vis depuis le dessous. Il faut une variante de
     `liaison_vis` à 3 corps (traversée de la platine, filet dans le bossage du dessus) ; `liaison_boulon` empile la tête en haut,
     ce qui ne convient pas tel quel.
   - (d) ensuite seulement, une **trappe de batterie** dans la coque du dessous, en face de la batterie : panneau découpé avec
     lèvre, tenu par un clip (`liaison_clip`) côté opposé à une languette. Le contrôle `acces` l'acceptera comme accès sans outil.
   Tester avec la radiocommande (`lecture_telecommande_rc.json`) : batterie couverte, accès « trappe », verdict conforme.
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
1. **Gouvernail du bateau.** Ajouter un safran profilé (galbe NACA symétrique déjà prévu pour « safran ») derrière l'hélice, sur une mèche qui traverse la coque dans un tube étanche, avec un servo et un palonnier.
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
