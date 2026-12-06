# Chantier « simulation » : validation physique et marche simulée

Ce document est à jour au 6 décembre 2026 (nuit), après la PR bras / manipulation / descente d'escalier, fusionnée dans main.
Il doit permettre à une autre IA, ou à un modèle local, de reprendre le chantier sans contexte.
Mets-le à jour à chaque lot et fusionne-le dans main en même temps que le code.

## Où on en est

### Assemblages : `application/engineering_physique.py`

Le pipeline lance cette validation par `valider_physique`, dans `engineering_assembly_pipeline.py`. Elle vérifie, avec des lois réelles :

- **Résistance** par éléments finis en voxels (`engineering_fem.py`). Le calcul se fait d'abord sur un modèle d'ensemble, puis sur un sous-modèle fin par pièce. La sécurité statique et la flèche sont mesurées par rapport aux appuis.
- **Liaisons vissées semi-rigides** :
  - sous chaque vis, le cône de pression suit VDI 2230 ;
  - la raideur de vis suit EN 1995 pour le bois, et vaut E·A_s/L_k (tige d'acier) pour le métal ;
  - ailleurs, le contact est unilatéral, avec frottement de Coulomb (`FROTTEMENT_SEC`).
- **Vis** : effort de traction et de cisaillement comparé à la capacité de la classe (EN 1993-1-8), et arrachement du filet (EN 1995 §8.7.2 dans le bois).
- **Charges de mobilier** : EN 1730 / 1728 / 16122, appliquées aux objets passifs seulement.
- **Vol** :
  - poussée tirée de l'essai au banc du catalogue, sinon de la quantité de mouvement bornée par le moteur et la vitesse en bout de pale ;
  - poussée/poids minimale selon la mission lue dans la demande (`poussee_poids_min`) : rapport chiffré par la demande
    d'abord ; sinon course 10, freestyle 6, FPV cinéma 3, vent fort 3, gros porteur 1,8 (Webiano « Thrust-to-weight
    ratio » et guide heavy-lift) ; sinon 2. Le dimensionnement et la validation physique utilisent le même seuil ;
  - centre de gravité ≤ 10 % du rayon des rotors.
- **Stabilité au repos** des objets passifs posés, et assise d'un objet à carène (`_assise`).
- **Objet fixé à un support non modélisé** : une pièce fabriquée qui déclare `trous_existants` a sa fixation au mur contrôlée par la statique du corps rigide.
- **Imprimabilité et roulage** : dans `engineering_fabrication.py`.

### Robot bipède : `application/engineering_dynamique.py`

- Marche simulée dans MuJoCo 4.1 : prévision du ZMP, filtre dynamique sur le corps entier, stabilisateur d'assiette.
- Thermique des actionneurs et bilan d'énergie. Les pertes cuivre sont calculées par (τ/Km)², avec les Km publiés dans `engineering_catalogue.RESISTANCE_KM` ; les pertes de réducteur sont comptées à part.
- `reboucler()` : la conception est redimensionnée à partir des mesures de la marche simulée.
- Déroulé du pied (talon → pointe, `DEROULE_PIED`) : coût de transport 0,76, autonomie 88 min. Dossier : `/mnt/project-files/simulation-humanoide/dossier_humanoide_deroule/`.
- Escalier à la hauteur du cahier (18 cm pour l'humanoïde, giron de Blondel borné à 28-32 cm) : `monter_escalier` et
  `descendre_escalier` (palier haut, pied avancé au-delà du nez puis posé). Humanoïde : 6 marches montées (cheville
  saturée 5,8 % du temps) et 6 descendues, sans chute. Sur escalier seulement, retour du point de capture par les
  chevilles (`RETOUR_POINT_DE_CAPTURE`, gain 0,2).
- Bras et manipulation : `bras_du_dossier`, `modele_bipede(..., bras=)`, `simuler_manipulation` (prise à 0,53 H,
  levée à la vitesse du cahier, centre de masse recalé sur les pieds, ZMP corps entier), `manipuler` (levée puis marche
  en portant, thermique des bras). Humanoïde : 5 kg levés en 0,72 s, ZMP à 119 mm du bord, portage à 1 m/s, 107 min.
- Dossier complet avec films (marche, montée, descente, manipulation) :
  `/mnt/project-files/simulation-humanoide/dossier_humanoide_bras/`.
- Film de la marche par un rendu logiciel. Le rendu MuJoCo est impossible dans le cloud (ni OSMesa ni EGL).

### Documentation

Le document maître décrit ces deux parties : §1.57 pour la physique des assemblages, §1.58 pour la dynamique du bipède.

## Reste à faire, par priorité

1. **Suites du bipède.**
   - Contact main-objet réel : l'objet est aujourd'hui une masse au bout du bras (déjà saisi). Simuler la pince
     (sous-système « prehension ») et le frottement de serrage : force de la pince ≥ m g / (2 µ) × marge.
   - Retour du point de capture aussi en latéral (roulis de cheville) et réglé à plat sans perte de robustesse.
   - Impact à la pose du pied en descente (crête de genou) et pieds souples (semelle élastique).
   - Escalier tournant, marche sur pente, poussée extérieure (récupération par un pas).
2. **Point de charge et accès à la batterie** (demande de Juan du 6 décembre) : tout objet actif à batterie (robot, drone,
   voiture RC, enceinte) doit avoir un connecteur de charge placé, nécessaire mais discret. Il doit être accessible
   quand l'objet est posé ou au repos (dos ou dessous d'un humanoïde, sous le châssis d'un drone), loin des pièces
   mobiles et des hélices, et protégé des projections. Il faut aussi une trappe ou un accès pour changer la batterie.
   - Choisir le connecteur selon le courant de charge (XT60 jusqu'à 60 A, XT30, barillet DC 5,5 × 2,1, USB-C PD
     jusqu'à 100 W, 240 W en EPR) et le dimensionner, avec la section de câble selon IEC 60364-5-52.
   - Vérifier dans la validation physique que le connecteur reste accessible (gamme de montage et volumes balayés),
     qu'il ne traverse aucune coque, et que la durée de charge est cohérente (C/1 à C/2 pour le Li-ion).
   - Le carénage (fil « Rendre les objets réalistes ») doit le noyer dans une découpe affleurante.
3. **Fixation murale.**
   - Ajouter un catalogue de chevilles (béton, brique, plaque de plâtre) avec leurs charges admissibles publiées, et les comparer à `arrachement_requis_cheville_n`.
4. **Semi-rigide sans PARDISO** : préconditionneur adapté aux ressorts d'interface (voir les pièges).
5. **Autres lois physiques à intégrer**, partout où un objet en relève :
   - fatigue des pièces vibrées (drone, moteur : courbe S-N, Goodman) ;
   - flambement des barres comprimées (Euler) ;
   - dilatation thermique ;
   - échauffement de l'électronique, et sections de câbles (IEC 60364-5-52) ;
   - aérodynamique de l'avion RC (portance et décrochage de l'aile).

## Commandes

- Environnement cloud : venv `/home/claude/venv`, avec manifold3d, pypardiso, mujoco 4.1, scipy, shapely et trimesh.
- Lancer les suites depuis la racine du dépôt :

```
PYTHONPATH=application/python-services:application:. python -m pytest -q -p no:cacheprovider \
  tests_agi/test_engineering_physique.py        # 20 tests, environ 9 min
  tests_agi/test_engineering_dynamique.py       # 17 tests, environ 15 min : lancer par morceaux de 10 min dans le cloud
  tests_agi/test_engineering_style.py           # 28 tests, environ 9 min (avion RC)
  tests_agi/test_objets_portes.py tests_agi/test_pivot_sur_arbre.py tests_agi/test_liaisons_dans_les_pieces.py
  tests_agi/test_engineering_conception.py
```

- **Corpus** : `scripts/evaluation/corpus_fidelite_assemblage.py`, environ 25 min. Il a deux cliquets, un géométrique et un physique. « PHY » signale un refus physique réel, pas une régression : c'est le cas du drone colab_0612, à 1,98.
- **Humanoïde complet** : `python application/engineering_conception.py --cahier <cahier.json>` appelle `dy.reboucler`.
- **Désactiver le film** : `AURORA_SANS_FILM=1`.
- **Désactiver la physique** : `AURORA_SANS_PHYSIQUE=1`, qui laisse le verdict géométrique seul.

## Pièges connus

- Le test `test_composants_reels_imposes_a_la_lecture_mecanique` lit une structure de 570 g (lecture libre Qwen
  27B) pour un drone de course 5" : le vol y est désormais REFUSÉ contre le rapport 8 de la demande (7,06), c'est voulu.

- **Mémoire du cloud** : la machine a 15 Go. Un calcul fin non borné l'a déjà tuée, d'où la borne de 1,25 × 120 k mailles.
- **Durée des calculs dans le cloud** : le conteneur redémarre entre deux tours. Aucun calcul en arrière-plan ne survit ; lance les calculs au premier plan, 10 minutes au plus par commande.
- **Sans PARDISO (macOS, CI)** : les ressorts d'interface des liaisons semi-rigides rendent le système trop mal
  conditionné pour le gradient conjugué + multigrille (plafond de 800 itérations dès la première résolution, test du
  drone au-delà de 45 min). Garder la hiérarchie entre itérations de contact (`resoudre(..., cache=)`) ne suffit pas.
  Au-delà de 40 000 ddl, sans pypardiso, les liaisons restent donc collées, et le rapport le dit (`liaisons_vissees`).
  Le test du drone en PLA passe alors en 7 min environ. Pour retrouver le semi-rigide partout : installer pypardiso, ou
  écrire un préconditionneur qui traite les ressorts d'interface à part (multigrille par bloc, ou complément de Schur
  sur les nœuds dédoublés). C'est la piste 5 ci-dessous.
- **CI GitHub « runtime »** : elle est rouge à la collecte (cv2, numba, shapely absents), sans lien avec ce chantier. flask est absent dans le cloud, donc `test_engineering_api` et `test_route_du_pont…` ne tournent pas.
- **Contact des liaisons** : une liaison par vis dans une lecture est regroupée par paire de pièces (`_dedoubler_liaisons_vissees`). `_vis_de` exclut les inserts, écrous et rondelles.
- **Stabilisateur d'assiette du bipède** : un gain supérieur à 0,5 fait tomber le robot. Le bassin ne doit être bas qu'en double appui.
- **Cible de la cinématique inverse** : le site `pied_<côté>` est à la cheville et les cibles valent appui + h_cheville.
  Un site à la semelle lâchait le robot de 6,6 cm au départ. Genoux à 35° au repos : à 20°, un humanoïde de 37 kg
  tombait même aux couples illimités.
- **Retour du point de capture** : à plat, il fait tomber les robots lourds aux couples illimités (gain 0,3 et plus) ;
  il n'est actif que sur escalier, gain 0,2. À 0 sur escalier, la dérive vers l'avant fait chuter à la 6e marche.
- **Bras et bilan** : avec les bras simulés, les consommateurs du sous-système bras sortent du forfait « autres »
  (sinon compté deux fois). L'autonomie de l'humanoïde passe de 88 à 113 min : ce n'est pas une erreur.
- **Système** : ne jamais réinstaller de bibliothèque système (apt, micromamba). Le garde-fou le refuse.
- **Flèche et cas accidentels** : la flèche n'est jugée que sous les cas `service` ; l'atterrissage dur (4 g) ne
  compte qu'en résistance. Ne pas remettre un cas accidentel dans l'enveloppe de flèche.
- **Corpus** : un test par sujet (`test_aucun_sujet_ne_baisse[drone_quadrirotor]`…), le drone dure ≈ 20 min seul
  (11 lectures, environ 2 min chacune). Une référence physique notée conforme par erreur se corrige à la main, avec la
  mesure qui le prouve dans le message de commit (cas du drone p6e0_t1 : polycarbonate 3 mm, 1/59).

## Règles du PC de Juan (si le calcul y passe)

- **Machine** : 30,5 Go de RAM, carte de 16 Go.
- **Calcul lourd** : il passe par `scripts/verrou_lourd.sh`, une file à tickets. Jamais de flock direct, et un seul calcul lourd à la fois.
- **Calcul distant gratuit** (Kaggle 2×T4, Colab) : `scripts/kaggle_lourd.py`.
- **Modèles à garder** : ne jamais supprimer les modèles Ollama utilisés, ni SDXL. Le disque est presque plein ; les suppressions passent par Juan.
- **Chemins de sortie** : donner à Juan le chemin absolu de chaque fichier produit. Dossier humanoïde : `/mnt/project-files/simulation-humanoide/dossier_humanoide_bras/`.
