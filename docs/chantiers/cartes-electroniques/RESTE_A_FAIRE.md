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

## Reste à faire, par priorité

1. **Composants discrets de la netlist** (arrivés avec la PR 77 du fil conception) : lire `empreinte` en priorité.
   - Brochage physique par boîtier : la netlist numérote les broches logiques (G, D, S ; K, A). Il faut une table nom → pastilles par famille de boîtier (TDSON-8 : S = 1-3, G = 4, D = 5-8 et pastille exposée ; D_SMB : 1 = K, 2 = A ; SOT-23 MOSFET : 1 = G, 2 = S, 3 = D ; TO-252 : 1 = G, 2 = D, 3 = S), à sourcer sur les fiches.
   - Sans empreinte : R par la puissance dissipée (P = I² R), C par la tension (marge de 2 × en céramique), électrolytiques par le produit C × V (diamètre à sourcer sur une série réelle), LM7480-Q1 (boîtier à vérifier sur la fiche TI).
   - Découplage : placer chaque C `decouple` à moins de `distance_max_decouplage_esl` de la broche servie (terme de coût dans `placer`), et le juger.
2. **Connecteurs de charge et d'accès, discrets dans le carénage** (Juan, 06/12) :
   - charge de la batterie (et équilibrage), port USB de programmation, interrupteur, arrêt d'urgence, voyants ;
   - leur bord et leur position sur la carte doivent venir de la maquette 3D : la mise en volume (fil conception) donne l'emplacement de la carte dans le corps et une « fenêtre d'accès » dans la coque (là où un trou se cache : dessous, dos, sous un capot) ;
   - `placer` doit alors fixer ces connecteurs face à cette fenêtre au lieu d'un bord au hasard, et le juge vérifie que chaque connecteur d'accès est à moins de quelques millimètres de son ouverture ;
   - contrat à convenir avec le fil conception : `acces: [{ref, fonction, cote: "gauche|haut|droite|bas", position_mm}]` dans netlist.json ou dans le dossier.
3. **Humanoïde (bus 42 V, 12 A continus, crêtes de 180 A)** : passer en 4 couches avec un plan de puissance interne (déjà codé : In2 = réseau le plus chargé), vérifier le courant du plan (section = largeur × épaisseur), les vias en nombre (`vias_par_transition`) et les connecteurs XT30 / XT60 par branche. Un réseau au-delà des connecteurs de carte part en faisceau (écart noté).
4. **Chute de tension exacte** : aujourd'hui borne haute (toute la longueur routée × tout le courant). Résoudre le réseau résistif (nœuds = extrémités de pistes et pastilles, source au power_out, puits aux charges) avec un laplacien.
5. **Étranglement par Freerouting** : il rétrécit une piste à l'approche des pastilles. Le juge le compte (sauf pour la masse, coulée sur les deux faces). Remède : réélargir après import et garder seulement ce que le DRC accepte.
6. **Brochage physique des modules** (Pico W, Teensy 4.1, Pololu, TB6612…) : aujourd'hui une empreinte générée à deux rangées au pas de 2,54 mm d'après `enveloppe_mm`, marquée « à relire ». Le fil conception ajoutera le brochage réel au catalogue ; KiCad a déjà `Module:…` pour certains (Arduino Nano, Pololu Breakout-16…).
7. **Taille de carte** : la densité de départ (0,45) laisse de la place. Ajouter une boucle de réduction (on réduit tant que le juge reste conforme) et la contrainte de cotes du cahier (`dimensions_max_mm`).
8. **Paires différentielles** (CAN, USB) : Freerouting ne route pas en paire couplée. Mesurer l'écart réel entre les deux pistes et la différence de longueur, ou router les paires à part.
9. **Rendu 3D réaliste** : KiCad 7 n'exporte ni cuivre ni couleurs dans le STEP. Avec KiCad 9 (`kicad-cli pcb render`), ou en habillant le STEP avec les PNG des pistes en texture. Les modules générés n'ont pas de modèle 3D : générer une boîte à leur enveloppe.
10. **Composants nus** (puce de régulateur, transceiver CAN, microcontrôleur) au lieu des modules : blocs de circuit calculés depuis les fiches (inductance et condensateurs d'un abaisseur, résistances de rétroaction, terminaison CAN de 120 Ω), puis BOM avec références fabricant (LCSC) pour l'assemblage.

## Commandes exactes

Nuage, ou tout poste Linux :
- KiCad ≥ 7 avec bibliothèques : `apt-get install kicad kicad-footprints kicad-symbols kicad-packages3d`. Le dépôt Launchpad de KiCad 9 est bloqué par le proxy du nuage, d'où KiCad 7.0.11 d'Ubuntu 24.04. Le module `pcbnew` vient du Python système (`/usr/bin/python3`) ; sinon régler `AURORA_KICAD_PYTHON`.
- Freerouting 2.5.0 : `freerouting-2.5.0.jar`, depuis les versions GitHub de freerouting, rangé dans `~/outils/` ou `application/outils/`, ou désigné par `AURORA_FREEROUTING_JAR`. Il exige Java ≥ 25 (`apt-get install openjdk-25-jre-headless`, ou `AURORA_JAVA`). Le binaire natif `freerouting-cli` 2.5.0 plante (sérialisation GraalVM) : ne pas l'utiliser.
- Venv : `numpy`, `pytest`, `cairosvg` (PNG des pistes) et `f3d` (rendus 3D ; dans le nuage, `apt-get install libosmesa6`).

```bash
PYTHONPATH=. python -m pytest -q tests_agi/test_engineering_pcb.py                       # ~15 s
PYTHONPATH=. python scripts/evaluation/banc_conception.py --mode cahiers --sortie /tmp/banc  # écrit les netlist.json
PYTHONPATH=. python -m application.engineering_pcb /tmp/banc/cahiers/serre_auto/netlist.json --sortie <dossier> [--essais 4]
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
- Raccords thermiques « starved » sur les connecteurs au bord. Le nombre minimal de rayons est calculé pour le courant (`.kicad_dru`), pas laissé à la valeur par défaut de 2.
