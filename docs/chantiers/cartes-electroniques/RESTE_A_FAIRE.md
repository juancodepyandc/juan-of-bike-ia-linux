# Chantier « cartes électroniques » : état et reste à faire

Fichier de reprise : une autre IA, ou un modèle local, doit pouvoir continuer le chantier avec lui seul. À mettre à jour à chaque lot et à fusionner dans `main`.
Référence d'architecture : `ARCHITECTURE_MAITRE.md` §1.59. Lis `AGENTS.md` avant de commencer.

## But

Aurora conçoit seule une carte électronique (PCB) de niveau professionnel, prête à être fabriquée :
- schéma (netlist), composants réels, placement, routage ;
- largeurs selon le courant, plans de masse, impédance contrôlée, découplage, CEM ;
- DRC, puis Gerber, perçage, nomenclature, positions (pick-and-place) et rendu 3D.

Règles : tout en local et gratuit (KiCad, Freerouting). Aucune cote en dur : chaque choix vient d'un calcul (IPC-2221B/2152, IPC-2141A, Hammerstad-Jensen…) ou d'une donnée sourcée, et un juge mesure la carte routée.

## Partage avec le fil « conception d'ingénieur »

- Ce fil-là fournit la netlist : `application/engineering_netlist.py`, écrite dans chaque dossier de conception sous `netlist.json` (schéma `aurora.netlist.v1`). Il ajoute aussi les protections (LM7480-Q1, MOSFET tête-bêche, TVS, condensateurs de bus) et, pour les pièces sûres, le champ `empreinte` (`Bibliothèque:Nom` KiCad) et `decouple` (refs servies).
- Ce chantier-ci fait tout ce qui suit la netlist : `application/engineering_pcb*.py`.

## Où on en est (06/12/2026)

| Élément | État |
|---|---|
| Lois et normes (`engineering_pcb_calculs.py`) | largeur IPC, échauffement, isolement tab. 6-1, impédance (microruban, triplaque, paires), découplage, vias, fusion |
| Chaîne (`engineering_pcb.py` + `engineering_pcb_kicad.py`) | implantation, classes, placement par recuit, Freerouting, coulées de masse, DRC, fabrication, rendus |
| Serre automatique du banc | conforme au 2e passage : 2 couches, 91 × 70 mm, 100 % routée, 0 erreur DRC, ΔT ≤ 10 K, chute 0,5 % |
| Tests | `tests_agi/test_engineering_pcb.py` : 6 tests, environ 15 s (la chaîne complète est sautée sans KiCad) |
| Lot 2 (06/12 soir) | composants discrets (champ `empreinte`, brochage par boîtier `BROCHAGES_BOITIERS`, R et C déduits), plan interne automatique (4 couches, couches internes « plans »), surfaces de cuivre pour les autres réseaux trop larges, chute de tension par réseau résistif (`chute_reseau`), placement incrémental et légalisation |
| Humanoïde du banc | conforme au juge (4 couches, 100 % routé, 0 erreur DRC), mais un connecteur moteur (M3) était posé hors du contour : critère ajouté au juge, carte agrandie automatiquement ; rejeu conforme en 4 essais : 275 × 212 mm, 4 couches, DRC 0, chute 0,71 % (+3V3_1) ; à partager par membre (priorité 3) |
| Correctifs fin de lot 2 | juge « empreintes hors du contour » ; placement illégal (chevauchement ou débord d'une empreinte mobile) → pas de routage, carte agrandie ×1,2 ; pistes rétrécies par Freerouting remises à la largeur de leur classe avant le DRC (`pistes_retablies` dans `mesures.json`) |

| Humanoïde, lot 3 | conforme au 5e essai : 4 couches 272 × 210 mm, LM7480 posé (WSON générée), Teensy au brochage réel avec l'USB au bord, découplage tenu, DRC 0, chute 0,97 % ; sorties dans `/mnt/project-files/cartes-electroniques/humanoide_v3/` |
| Humanoïde, lot 4 | conforme à 240 × 184 mm (− 23 % de surface) : Raspberry Pi 5 déporté par câble, connecteurs tassés au bord, découplage sur pastilles réelles ; DRC 0, chute 0,67 % ; repris une fois avec `--reprendre` (la chute oscillait autour de 1 % d'un routage à l'autre) ; sorties dans `/mnt/project-files/cartes-electroniques/humanoide_v4/` |
| Humanoïde, lot 5 | régulateurs Pololu au brochage réel : conforme du premier routage (repris avec `--reprendre` depuis le lot 4), 240 × 184 mm, DRC 0 ; sorties dans `/mnt/project-files/cartes-electroniques/humanoide_v5/` |
| Lot 3 (06/12 nuit) | empreintes générées depuis le dessin du fabricant (`engineering_pcb_empreintes.py`, bibliothèque `Aurora_Generees` en cache `~/.cache/aurora/empreintes`) : LM7480 WSON-12 DRR (TI DRR0012E), pastille thermique sans réseau (fiche : RTN flottante) ; câblage du LM7480 corrigé d'après la fiche (VSNS et SW reliés à VS, 100 nF VS–GND) dans `engineering_netlist.py` ; brochage réel des modules (`MODULES`, Teensy 4.1 d'après la carte PJRC) ; module à port d'accès (USB) posé au bord, port vers l'extérieur, jugé ; découplage : distance d = ESL/L' imposée au placement et jugée |

## Reste à faire, par priorité

1. **Fin des composants discrets** :
   - Fait au lot 3 : LM7480 (empreinte générée, câblage de la fiche), découplage à d = ESL/L'.
   - Un autre circuit intégré sans empreinte KiCad : ajouter son « land pattern » à `BOITIERS` de `engineering_pcb_empreintes.py` (cotes du dessin du fabricant, source citée), jamais une estimation.
   - Diamètres des électrolytiques : table `DIAMETRES_ELECTROLYTIQUES` en ordre de grandeur, à remplacer par la référence exacte.
   - Isolement : à 42 V, IPC-2221B B2 demande 0,6 mm ; une puce au pas de 0,5 mm (WSON) ne peut pas le tenir entre ses propres pastilles. Vérifier ce que dit le DRC sur U1 et, si besoin, passer en B4 (vernis de tropicalisation, 0,13 mm) pour la zone de la puce, avec le vernis dans la nomenclature.
   - Serre : le rejeu du lot 3 passe en 4 couches (élargissement de +5V pour la chute, plus large que ses pastilles). Préférer d'abord des surfaces de cuivre sur 2 couches quand la cause est la chute de tension et non le courant.
2. **Connecteurs de charge et d'accès, discrets dans le carénage** (Juan, 06/12) :
   - charge de la batterie (et équilibrage), port USB de programmation, interrupteur, arrêt d'urgence, voyants ;
   - leur bord et leur position sur la carte doivent venir de la maquette 3D : la mise en volume (fil conception) donne l'emplacement de la carte dans le corps et une « fenêtre d'accès » dans la coque (là où un trou se cache : dessous, dos, sous un capot) ;
   - `placer` doit alors fixer ces connecteurs face à cette fenêtre au lieu d'un bord au hasard, et le juge vérifie que chaque connecteur d'accès est à moins de quelques millimètres de son ouverture ;
   - contrat conclu : la mise en volume écrit `acces` dans le dossier (PR 87 du fil conception) : fonction, réf., ouverture_mm, centre_mm et normale en 3D, axes_u_v, `sous` (capot_service ou null).
   - Fait au lot 3 : le module qui porte le port de programmation (USB) va au bord, port tourné vers l'extérieur, et le juge le vérifie. Le port de charge (XT30) et la prise d'équilibrage vont de la coque à la batterie par le faisceau : ils ne sont pas sur la carte.
   - Fait aussi : la mise en volume écrit `pose_cartes` (PR 100 du fil conception, robots à pattes ; l'assemblage générique suivra). `python -m application.engineering_pcb netlist.json --sortie … --pose mise_en_volume.json` prend l'entrée `commande: true` ; son `vers_programmation.bord` (« +x », « -x », « +y », « -y », repère x = plus grande cote, y = normale × x) fixe le bord du port USB (`COTE_DE_BORD`), et le juge vérifie ce bord.
   - Hypothèse : la carte routée prend la place et les axes de la carte du microcontrôleur dans la maquette, et sa plus grande cote suit l'axe x de la pose. Si la carte routée est plus grande que l'enveloppe prévue, la maquette doit être reprise avec la taille réelle (`carte_mm` du rapport) : à boucler avec le fil conception.
3. **Humanoïde (bus 42 V, 12 A continus, crêtes de 180 A)** : 4 couches faites (In1 = masse, In2 = VBUS, surfaces de cuivre pour VBAT, VBAT_PROT et Q_MID).
   - À juger : le courant du plan (section = largeur × épaisseur) et les vias en nombre (`vias_par_transition`).
   - Carte de 251 × 193 mm : la partager en cartes par membre (partition de la netlist par proximité des actionneurs dans la maquette), plutôt qu'une seule grande carte.
4. **Chute de tension** : faite par réseau résistif (`chute_reseau`). En cas d'échec, la reprise partage le rapport (chute mesurée / admise) entre l'élargissement et le poids du réseau au placement (√ chacun), car élargir seul bloquait le routage ; au deuxième échec du même réseau, tout le rapport passe sur la largeur (la variation d'un routage à l'autre, environ 5 %, noie les petits pas). Une conception arrêtée faute d'essais se reprend avec `--reprendre <rapport_carte.json>` (exigences apprises du dernier essai). Les découplages serrés (d ≈ 1,8 mm pour un 0603 sur piste de 50 Ω) peuvent être cassés par l'arrondi final des positions à la grille de 0,5 mm : arrondir sans casser les contraintes. Les plans et les surfaces de cuivre n'y sont pas encore (on prend leur résistance comme nulle) : les mailler.
5. **Étranglement par Freerouting** : il rétrécit parfois une piste pour passer entre deux obstacles (serre : VBAT 0,227 mm au lieu de 0,303 sur 6 mm). Fait : la largeur de classe est rétablie à l'import ; si elle n'a plus la place, le DRC échoue et la carte grandit. Mieux : trouver le réglage Freerouting qui interdit ce rétrécissement.
6. **Brochage physique des modules** : Teensy 4.1 fait (carte PJRC). Lot 4 : un module marqué `"montage": "entretoises"` au catalogue (Raspberry Pi 5, Jetson Orin Nano, Arduino Mega, contrôleurs de vol) n'est plus soudé sur la carte mais relié par câble (bornier au bord). Lot 5 : Pololu D36V50Fx fait (`MODULES["Pololu D36V50F"]`, positions du dessin coté reg24d, étiquettes lues sur sa vue isométrique agrandie : le PDF `pololu.com/file/0J1732` passe par Firecrawl en `formats: ["file"]`, alors que les images de `a.pololu-files.com` sont bloquées par le proxy). Un module peut décrire ses trous un par un (`trous` : étiquette, x, y en vue de dessus) au lieu de deux rangées. Reste Pico W, XL4015, SN65HVD230, MCP2515 (cartes de vendeurs différents : choisir une référence précise au catalogue, avec son dessin, avant de l'ajouter), BNO085, VL53L1X, MAX98357A… : ajouter chacun à `MODULES` (rangées depuis l'extrémité d'accès, étiquettes de la carte du fabricant, alias des noms de la netlist). Sans entrée, empreinte à deux rangées d'après `enveloppe_mm`, marquée « à relire ». La caméra et les capteurs sont déjà déportés (liste CAPTEURS). Depuis la PR 103 du fil conception, chaque ligne du brochage porte `type`, `roles` (TX/RX, CS/INT, BCLK/LRC/DIN…) et `objet` (Serial2, CAN1…) : s'en servir pour nommer les broches des connecteurs déportés sur la sérigraphie.
7. **Placement au bord** (lot 4) : la taille part du périmètre utile = 2 (L + H) − 8 × (profondeur des connecteurs + marge), chaque élément de bord comptant sa longueur le long du bord (`boite_mm[0]` à angle nul). La légalisation cherche les trous libres exacts le long de chaque côté, et tasse les connecteurs d'un côté (`compacter`) quand il en reste en conflit. Une carte 2 couches qui doit passer en 4 est détectée avant le placement. En cas d'échec de placement, `mesures.json` donne `conflits` et `empreintes_place` pour rejouer `placer` hors de KiCad.
8. **Taille de carte** : la densité de départ (0,45) laisse de la place. Ajouter une boucle de réduction (on réduit tant que le juge reste conforme) et la contrainte de cotes du cahier (`dimensions_max_mm`).
9. **Paires différentielles** (CAN, USB) : Freerouting ne route pas en paire couplée. Mesurer l'écart réel entre les deux pistes et la différence de longueur, ou router les paires à part.
10. **Rendu 3D réaliste** : KiCad 7 n'exporte ni cuivre ni couleurs dans le STEP. Avec KiCad 9 (`kicad-cli pcb render`), ou en habillant le STEP avec les PNG des pistes en texture. Les modules générés n'ont pas de modèle 3D : générer une boîte à leur enveloppe.
11. **Composants nus** (puce de régulateur, transceiver CAN, microcontrôleur) au lieu des modules : blocs de circuit calculés depuis les fiches (inductance et condensateurs d'un abaisseur, résistances de rétroaction, terminaison CAN de 120 Ω), puis BOM avec références fabricant (LCSC) pour l'assemblage.

## Commandes exactes

Nuage, ou tout poste Linux :
- KiCad ≥ 7 avec bibliothèques : `apt-get install kicad kicad-footprints kicad-symbols kicad-packages3d`. Le dépôt Launchpad de KiCad 9 est bloqué par le proxy du nuage, d'où KiCad 7.0.11 d'Ubuntu 24.04. Le module `pcbnew` vient du Python système (`/usr/bin/python3`) ; sinon régler `AURORA_KICAD_PYTHON`.
- Freerouting 2.5.0 : `freerouting-2.5.0.jar`, depuis les versions GitHub de freerouting, rangé dans `~/outils/` ou `application/outils/`, ou désigné par `AURORA_FREEROUTING_JAR`. Il exige Java ≥ 25 (`apt-get install openjdk-25-jre-headless`, ou `AURORA_JAVA`). Le binaire natif `freerouting-cli` 2.5.0 plante (sérialisation GraalVM) : ne pas l'utiliser.
- Venv : `numpy`, `pytest`, `cairosvg` (PNG des pistes) et `f3d` (rendus 3D ; dans le nuage, `apt-get install libosmesa6`).

```bash
PYTHONPATH=. python -m pytest -q tests_agi/test_engineering_pcb.py                       # ~15 s
PYTHONPATH=. python scripts/evaluation/banc_conception.py --mode cahiers --sortie /tmp/banc  # écrit les netlist.json
PYTHONPATH=. python -m application.engineering_pcb /tmp/banc/cahiers/serre_auto/netlist.json --sortie <dossier> [--essais 4] [--pose mise_en_volume.json]
```

Sorties, dans `<dossier>/essai_N/` (le dernier essai fait foi ; `<dossier>/rapport_carte.json` donne le verdict) :
- `carte.kicad_pcb`, `.kicad_pro`, `.kicad_dru` : ouvrables dans KiCad ;
- `fabrication/` : Gerber, perçage, nomenclature et positions ; `fabrication_gerber.zip` à envoyer au fabricant ;
- `carte.step` ;
- `pistes_dessus.png` et `pistes_dessous.png` ;
- `rendu_*.png` ;
- `drc.rpt`, `freerouting.log`, `mesures.json`.

Sur le PC de Juan :
- Vérifier d'abord si KiCad et Java 25 y sont (`which kicad-cli java`, `python3 -c "import pcbnew"`). Le disque est presque plein : ne pas installer `kicad-packages3d` (5,7 Go) ; les rendus 3D se font dans le nuage.
- Le routage est léger : environ 1 s pour la serre, quelques minutes pour une grosse carte, sans carte graphique. Une carte de plus de 50 composants passe quand même par `scripts/verrou_lourd.sh --carte 0`.

## Juges et critères

`engineering_pcb.juger` :
- DRC KiCad : 0 erreur ;
- 0 connexion manquante ;
- aucune empreinte hors du contour (le DRC ne le voit pas si les pastilles sont loin du bord) ;
- ports d'accès (USB de programmation) au bord, tournés vers l'extérieur ;
- chaque condensateur de découplage céramique à moins de d = ESL / L' de la pastille servie (les réservoirs et actionneurs déportés n'entrent pas) ;
- échauffement de la piste la plus sollicitée ≤ `echauffement_K` (10 K), sur la largeur réellement posée ;
- chute de tension par réseau ≤ `chute_max_pct` (1 %) ;
- aucune piste de puissance (plus de 0,1 A) sous sa largeur de classe ;
- impédances imposées tenues.

Les exigences par défaut sont dans `EXIGENCES_DEFAUT` et sont écrites comme hypothèses dans le rapport. Un critère ne se relâche jamais pour passer : on corrige la carte (boucle de reprise de `concevoir_carte`).

## Pièges connus

- `BOX2I.Merge` sur la boîte rendue par `GetBoundingBox()` d'un objet modifie la mémoire interne de KiCad, ce qui fait planter un chargement suivant (`malloc_consolidate`). Il faut lire les coordonnées, jamais fusionner.
- KiCad 7 : les formes d'une empreinte sont des `FP_SHAPE` (un `PCB_SHAPE` ajouté à une empreinte n'est pas géré), et les pastilles veulent `SetPos0`.
- `BOARD.Save` réécrit un `.kicad_pro` vide. Il faut écrire le projet (classes de réseaux) après, et le relire dans un processus neuf : `engineering_pcb_kicad.py --suite`. Sans cela, l'export Specctra n'a qu'une classe et toutes les pistes sortent à 0,2 mm.
- `pcbnew.ImportSpecctraSES` ne marche pas hors de l'éditeur : la session `.ses` est relue par `lire_ses` (y inversé, résolution lue dans le fichier).
- Freerouting route aussi sur les couches internes si elles sont « signal » : les déclarer `LT_POWER` (fait).
- Freerouting peut passer plusieurs minutes en optimisation après un routage complet (humanoïde : 2 min de routage, 3 min en tout) ; son journal est écrit au fil de l'eau dans `freerouting.log`.
- Windows : tout texte (.kicad_mod, .kicad_pro, JSON, CSV) se lit et s'écrit en `encoding="utf-8"` (cp1252 par défaut casse les guillemets « » ; KiCad attend de l'UTF-8).
- Freerouting 2.5 tente de joindre `api.freerouting.app` (refusé par le proxy du nuage) : sans effet sur le routage.
- Raccords thermiques « starved » sur les connecteurs au bord. Le nombre minimal de rayons est calculé pour le courant (`.kicad_dru`), pas laissé à la valeur par défaut de 2.
