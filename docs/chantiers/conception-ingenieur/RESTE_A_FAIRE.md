# Chantier « conception d'ingénieur » : état et reste à faire

Fichier de reprise : une autre IA, ou un modèle local, doit pouvoir continuer le chantier avec lui seul. À mettre à jour à chaque lot et à fusionner dans `main`.
Référence d'architecture : `ARCHITECTURE_MAITRE.md` §1.56 (conception, dimensionnement, mise en volume) et §1.57 (validation physique). Lis `AGENTS.md` avant de commencer.

## But

Aurora conçoit seule des projets réels : drone, rover, bras, humanoïde de 1,70 m fonctionnel, etc.
- Entrée : une demande en français.
- Le modèle local écrit le cahier des charges.
- Le moteur choisit les composants du catalogue, dimensionne (lois physiques), conçoit l'électricité et met en volume.
- Le moteur vérifie (chocs, débattements, centre de gravité, masses), reboucle jusqu'au point fixe, puis exporte (STEP, STL, 3MF, OBJ, GLB, USD, rendus f3d).

Règles :
- Aucun cas codé en dur : chaque cote vient d'un calcul, d'une table anthropométrique citée ou du catalogue.

## Où on en est (06/12/2026, `main` 35dceb0)

| Élément | État |
|---|---|
| Banc des 13 demandes, mode cahiers (sans modèle) | 110/110 critères, 13 cas parfaits |
| Banc, mode modèle local (Qwen3.8-27B sur le PC) | banc5 : 105/110 ; les deux échecs sont corrigés, et le rejeu banc6 tient 18/18 |
| Humanoïde mis en volume (v7 sur le PC) | 12/12 contrôles, 34,3 kg, 129 pièces, centre de gravité à 70 mm du bord d'appui |
| Quadrupède mis en volume | conforme (tests) |

Modules :
- `application/engineering_conception.py` : cahier lu par le modèle, normalisation, capteurs, architecture électrique (rails, régulateurs en cascade, fusible, fils AWG, connecteurs, brochage du microcontrôleur, schéma SVG).
- `application/engineering_dimensionnement.py` : pattes (Winter), bras, pince (levier tiré de la main humaine), vol, roulage, batterie.
- `application/engineering_catalogue.py` : composants réels avec leur source.
- `application/engineering_mise_en_volume.py` : robots à pattes en B-rep build123d, coques, bassin, cou, mains, biellettes dimensionnées, `verifier`, `reboucler_sur_maquette`, exports, rendus.
- `application/engineering_formats.py` et `engineering_reconstruction.py` : formats et rétro-conception (maillage ou scan vers STEP).

## Objectif final (Juan, 06/12)

Une seule demande de projet complexe doit suffire : Aurora pense à tout ce qui compte (finitions, électronique, mouvements), respecte l'échelle demandée, vérifie le fonctionnement et vise la qualité maximale. Ce chantier est le pivot : `depuis_demande` (engineering_conception) enchaîne cahier → concepts → dimensionnement → électricité et protections → netlist → mise en volume ou assemblage → dynamique → dossier → recette (`engineering_recette`, tests `tests_agi/test_engineering_recette.py`).

Briques des autres chantiers encore à brancher dans cette chaîne (chacune avec son contrôle dans la recette) :
- cartes électroniques routées (fil « Concevoir des cartes électroniques pro ») : lit `netlist.json`, rendre son DRC dans la recette ;
- validation physique (fil « Simuler et valider le fonctionnement réel », `engineering_physique.valider`) : déjà appelée par l'assemblage générique, pas par la mise en volume des robots à pattes ;
- mouvements (fil « Perfectionner les mouvements ») : animer la maquette avec la marche simulée par `engineering_dynamique` ;
- textures et rendu réaliste (fils textures et « Rendre les objets réalistes ») : finitions de surface sur la maquette livrée ;
- firmware et faisceau (ce chantier, ci-dessous).

## Reste à faire, par priorité

0. **Organes d'usage dans le carénage 3D.** Fait pour les robots à pattes (`_percer_acces`, test `test_organes_d_usage_perces_discrets`) : trappe batterie, capot de service (charge, équilibrage, USB, interrupteur), arrêt d'urgence ; liste `acces` dans le dossier (centre et normale 3D, ouverture, capot) pour le fil cartes. Assemblage générique fait (`engineering_style.ports_de_service`, test `test_organes_d_usage_perces_dans_la_coque`). Reste : modéliser le bouton d'arrêt d'urgence comme pièce achetée de l'assemblage (catégorie interrupteur affleurant, liaison à la coque) pour percer son Ø22 ; préférer l'arrière au flanc quand un composant y gêne (déplacer le panneau le long de la face), les ouïes d'aération quand `organes_usage` les dit nécessaires, les corps de connecteurs et le voyant modélisés derrière la paroi, la recette qui contrôle `acces` au lieu de « non couvert ».

1. **Électronique réelle complète.** Aujourd'hui : rails, régulateurs, fils, brochage et schéma de principe SVG.
   - Fait (06/12) : netlist exportable, `application/engineering_netlist.py` (`construire`, `kicad`, `neutre`), écrite par `ecrire_dossier` en `netlist.net` (KiCad E) et `netlist.json` (`aurora.netlist.v1`, contrat avec le chantier « cartes électroniques pro »). Tests : `tests_agi/test_engineering_netlist.py` (13 cas).
   - Prochaine étape demandée par le chantier « cartes électroniques pro » : brochage physique (numéro réel et empreinte KiCad) des modules au catalogue (Pico W, Teensy 4.1, Pololu, TB6612…) ; il génère en attendant une empreinte provisoire à 2,54 mm marquée « à relire ».
   - LM7480-Q1 aux broches réelles de la fiche TI (WSON-12 DRR, empreinte `Package_SON:WSON-12-1EP_3x3mm_P0.5mm` à générer par le fil cartes), VS sur l'entrée, CAP 100 nF vers VS (valeur typique, à relire sur la fiche), OV à la masse, VSNS/SW marquées no_connect (à confirmer sur la fiche). Le fusible classe T 150 A ne tient sur aucun porte-fusible de carte : il est sur le faisceau.
   - Limites de la netlist : broches logiques (pas de numéro physique de module), drones sans réseaux contrôleur de vol → ESC (DShot/PWM) ni télémétrie, pas de protections.
   - Puis une carte de distribution routée (KiCad 8 et freerouting en local, sans service payant).
   - Fait (06/12) : protections (`_proteger_bus` dans engineering_conception, tests `test_protections_*` et `test_un_engin_volant_*`) : fusible par tension assignée, TVS, découplage, LM7480 + MOSFET, rampe d'appel, arrêt d'urgence (> 80 W) ou désarmement radio.
   - Reste sur les protections : coordination fusible / section du tronc (le fil doit tenir le calibre ; le catalogue AWG s'arrête à 8), capacité d'entrée réelle des pilotes (fiches), écrêtage actif (hacheur de freinage) quand la TVS dépasse la tenue des charges (remarque écrite dans le dossier), arrêt de catégorie 1 pour un bipède (s'accroupir avant de couper).
   - Fait (06/12) : faisceau des robots à pattes (`application/engineering_faisceau.py`) : longueurs mesurées sur la maquette (articulations traversées, boucles de service, mou), chute ≤ 3 % par branche, sections relevées si besoin ; test `test_faisceau_longueurs_mesurees_sur_la_maquette`. Fait aussi (06/12) : masse des fils recalculée sur les longueurs mesurées (masse totale mise à jour) ; bus CAN tracés (`bus_can` : actionneurs chaînés membre par membre, bus du brochage remplis dans l'ordre, longueur ≤ 40 m à 1 Mbit/s, terminaisons, `d["faisceau"]["bus_can"]` donne l'ordre des nœuds par bus pour le firmware et les cartes ; humanoïde : 5 bus de 0,8 à 1,7 m). Fait aussi : le firmware numérote les nœuds dans cet ordre (`NoeudCan` dans `broches.h`, tableau dans `PROTOCOLE.md`, quand la mise en volume a tracé les bus). Reste : faisceau de l'assemblage générique (moteur d'assemblages).
   - Fait (06/12) : le SPI des MCP2515 est sur le SPI matériel de chaque carte (`spi` au catalogue, test `test_spi_des_mcp2515_sur_les_broches_materielles`). I2S fait aussi (Teensy I2S2 4/3/2, MCLK2 33 réservée).
   - Fait (06/12) : `pose_cartes` (mise en volume des robots à pattes) donne au fil cartes la pose de chaque carte et le bord tourné vers le port de programmation (test `test_pose_des_cartes_pour_le_chantier_cartes`). Reste : la même chose pour l'assemblage générique (`engineering_style.ports_de_service`), et tourner la carte elle-même dans son logement quand le bord USB n'est pas le plus court.
   - Fait (06/12) : firmware de base généré depuis le brochage (`application/engineering_firmware.py`, projet PlatformIO dans `firmware/` du dossier, `PROTOCOLE.md`), brochage structuré (`type`, `roles`, `objet`), UART USB jamais attribué, I2S sur broches dédiées. Compilation vérifiée dans le nuage pour les cartes AVR (avr-g++ + `arduino-core-avr` via apt ; les dépôts PlatformIO et GitHub sont bloqués par le proxy du nuage).
   - Fait (06/12) : mesure de la batterie branchée (ADC VBAT au brochage, R1/R2/100 nF dans la netlist sur VBAT_MES, désarmement firmware sous la tension minimale).
   - Compilé sur le PC le 06/12 (`pio run`, venv /home/juan/AuroraIA.worktrees/pio-venv) : Pico W (serre_auto, robot_livreur) et Teensy 4.1 (humanoide, quadrupede) sans avertissement.
   - ESP32 compilé aussi (quadrupède forcé sur ESP32, 06/12) ; seul avertissement : pilote TWAI historique (`driver/twai.h`) déclaré obsolète par le cœur Arduino-ESP32 3.x, à porter vers `esp_twai.h`. Les broches des UART/SPI/I2S/CAN/I2C ne sont plus prises par une ligne quelconque avant leurs appareils.
   - Fait (06/12) : drones, configuration Betaflight générée (`generer_controleur_de_vol`, test `test_configuration_betaflight_du_drone`). Fait aussi : ports par réglages de fonction 2026.12 (rx_uart sur le port du fabricant, gps_uart sur le premier port non réservé, ports au catalogue des contrôleurs), failsafe_throttle et gps_rescue_throttle_hover tirés du gaz de stationnaire du bilan de vol. Reste : filtres RPM si variateur bidirectionnel, ports des contrôleurs de vol ajoutés plus tard au catalogue.
   - Reste firmware : protocoles des actionneurs CAN (le firmware relaie les trames sans les interpréter) ; ruban WS2812 (FastLED) ; I2S hors Teensy  ; arrêt de catégorie 1 pour un bipède.
   - Critères : netlist sans broche flottante, règles DRC de KiCad passées, chute de tension inférieure à 3 % par branche, firmware qui compile (`arduino-cli` ou `pio`).
2. **Lois physiques partout.**
   - Le dimensionnement couvre les couples, le flambage des biellettes, la flexion des tubes, la batterie (crête réelle) et le vol.
   - Fait : thermique des actionneurs du bipède (couple efficace de la marche simulée, `engineering_dynamique`) ; fatigue (Goodman, Marin) et raideur (flèche ≤ 1 % L) des tubes de patte (06/12, `tube_flexion`).
   - Fait (06/12) : segments de bras (`profile_de_bras`) : profilé carré 6061 vérifié en contrainte, fatigue (Goodman, Marin) et flèche au bout ≤ précision (ou 1 % de la portée), masse linéique relevée et bras redimensionné si besoin (humanoïde 0,25 → 0,26 g/mm, 19,5 mm).
   - À ajouter : fatigue des pièces imprimées (carters PETG, S-N du PETG) et des plaques, modes propres (FEM dans `engineering_fem.py`, fil simulation) et l'impact (chute).
   - Chaque loi doit écrire une vérification dans le dossier.
3. **Mise en volume, aspect.**
   - Fait (06/12, v10) : épaulière en demi-ellipsoïde (dôme sur l'axe 1, sans socle) ; patin et semelle oblongs (talon et pointe arrondis), polygone d'appui = contour échantillonné.
   - Fait (06/12, v11) : carénages de segment (`_carenage_segment`) : manchons PETG ouverts aux bouts entre les tambours, cuisse et tibia (sous les moteurs de cheville) ; segments de bras trop courts (plus courts que larges) laissés nus. Le balayage confronte maintenant aussi le corps parent (sauf l'actionneur de la liaison).
   - Pieds anatomiques : orteils articulés ou non, semelle bombée.
   - Paume aux arêtes arrondies.
   - Coques de roulis de hanche raccordées au dos (elles dépassent d'environ 6 cm vers l'arrière).
   - Jour entre bras et tronc.
4. **Débattements.** Fait (06/12) : toutes les articulations motorisées sont balayées (`DEBATTEMENTS_FONCTIONNELS`, `_poser_debattements` : lacet de hanche ±22,5°, roulis de hanche 2 × report du bassin (≥ 10°), cheville ±25° / ±10°, bras ±90° par axe), biellettes à rotules traitées comme passives, chaque sous-arbre confronté à la chaîne qui le porte jusqu'au tronc. Humanoïde et quadrupède conformes, 11 s. Reste : collisions entre membres en mouvement couplé (jambe contre jambe, main contre cuisse) à contrôler dans la simulation dynamique (contacts MuJoCo sur la marche et la manipulation), pas par balayage d'un axe seul.
5. **Vitesse.** Fait (06/12) : `verifier` passe de 470 s à 3 s sur l'humanoïde. Les intersections OCC ne prenaient qu'1 s : le temps partait dans les boîtes englobantes optimales recalculées à chaque paire et dans la rotation du B-rep à chaque angle. Boîtes mémorisées sur la forme (`_boite`) et pré-filtre par la boîte tournée (huit coins, `_boite_tournee`) : le B-rep n'est tourné que si une pièce fixe est proche. Tests de la mise en volume : 5 min → 18 s.
6. **Catalogue.** Pas de motoréducteur 24 V ; régulateurs 3,3 V à large entrée ; plus de capteurs (couple, force au pied).
7. **CAO par code et rétro-conception.**
   - Brancher `engineering_reconstruction` sur la sortie image vers 3D.
   - Évaluer la génération build123d par le modèle local.

## Commandes exactes

Nuage, ou tout poste Linux avec venv (`numpy scipy shapely trimesh manifold3d rtree build123d usd-core pillow pytest`) :

```bash
PYTHONPATH=. python -m pytest -q tests_agi/test_engineering_conception.py tests_agi/test_lecture_demande_conception.py tests_agi/test_engineering_mise_en_volume.py   # ~1 min
PYTHONPATH=. python scripts/evaluation/banc_conception.py --mode cahiers --sortie <dossier>     # 110/110 attendu
PYTHONPATH=. python -m application.engineering_mise_en_volume conception.json --sortie <dossier> [--sans-rendu]
python3 scripts/documentation/doc_master.py --write && python3 scripts/documentation/doc_master.py   # après toute modification de ARCHITECTURE_MAITRE.md
```

f3d dans le nuage : `apt-get install libosmesa6`, `pip install f3d`, `f3d.Engine.create_osmesa()`. Sur le PC : binaire `/home/juan/.local/bin/f3d`, car le module Python y échoue (OpenSSL 3.2).

PC de Juan (via Remote Control) :
- Mise en volume : worktree `/home/juan/AuroraIA.worktrees/volume`, `application/.venv/bin/python`, `PYTHONPATH=.`.
- Cahier de l'humanoïde : `/home/juan/AuroraIA.worktrees/conception-sorties/banc4/modele/humanoide/journal.json` (clé `cahier`).
- Sorties : `/home/juan/AuroraIA.worktrees/conception-sorties/humanoide_3d_vN/`, sans jamais écraser une version.
- Banc en mode modèle : worktree `/home/juan/AuroraIA.worktrees/conception`. Ces calculs passent par le verrou lourd, par exemple `scripts/verrou_lourd.sh --nom "banc conception" -- application/.venv/bin/python scripts/evaluation/banc_conception.py --mode modele [--seulement cas…] --sortie /home/juan/AuroraIA.worktrees/conception-sorties/bancN`. Compter environ 1 h 30 pour les 13 cas.

## Juges et critères

- Banc : `scripts/evaluation/banc_conception.py` avec `tests_agi/fixtures/banc_conception.json` (13 demandes, 110 critères).
- Maquette : `verifier`, avec ses règles :
  - 0 interpénétration entre corps distincts, et rien ne traverse une coque ;
  - débattements libres ;
  - pieds au sol, centre de gravité dans l'appui ;
  - hauteur à ±2 % ;
  - masse à ±10 % ;
  - toujours conforme après rebouclage.
- Rendus f3d obligatoires pour tout livrable 3D (`AGENTS.md` §11).

## Pièges connus

- Le rebouclage peut rendre le projet infaisable, par exemple avec des mains lourdes : le genou dépasse le catalogue au-delà d'environ 38 kg. Toute pièce ajoutée au bout d'un bras ou d'une jambe se paie dans tous les actionneurs en amont. Il faut alléger par le calcul, jamais en baissant une exigence.
- Une cote nulle dans `dimensions_max_mm` veut dire « non imposée », pas une limite de 0.
- Un `intersect` build123d rend une ShapeList : il faut sommer les volumes.
- Le push forcé de la branche de travail est refusé : prendre une nouvelle branche `claude/<sujet>-<horodatage>` par PR.
- La CI runtime de `main` était rouge avant ce chantier (cv2, torch absents) : ce n'est pas un échec du chantier.

## Règles du PC (impératives)

- 30,5 Go de RAM et une carte de 16 Go. **Un seul calcul lourd à la fois**, toujours via `scripts/verrou_lourd.sh`, avec ticket et jamais de `flock` direct. Ne jamais modifier ce script en place.
- Disque presque plein (il a déjà été plein le 06/12). Vérifier `df` avant tout calcul qui écrit, et garder au moins 2 Go libres.
- Ne jamais supprimer les modèles Ollama utilisés ni SDXL. Ne rien supprimer sans Juan. Ne tuer aucun processus.
- Ne pas toucher à `/home/juan/AuroraIA` (autre chantier). Aucun push depuis le PC.
- Donner à Juan le chemin absolu de chaque fichier produit. Copier aussi les rendus dans `/mnt/project-files/conception/<version>/` quand il n'a pas accès au PC.
