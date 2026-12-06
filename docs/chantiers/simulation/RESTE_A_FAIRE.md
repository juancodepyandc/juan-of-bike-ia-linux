# Chantier « simulation » : validation physique et marche simulée

Ce document est à jour au 6 décembre 2026, après les PR 63 et 68, toutes deux fusionnées dans main.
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
  - poussée/poids ≥ 2 ;
  - centre de gravité ≤ 10 % du rayon des rotors.
- **Stabilité au repos** des objets passifs posés, et assise d'un objet à carène (`_assise`).
- **Objet fixé à un support non modélisé** : une pièce fabriquée qui déclare `trous_existants` a sa fixation au mur contrôlée par la statique du corps rigide.
- **Imprimabilité et roulage** : dans `engineering_fabrication.py`.

### Robot bipède : `application/engineering_dynamique.py`

- Marche simulée dans MuJoCo 4.1 : prévision du ZMP, filtre dynamique sur le corps entier, stabilisateur d'assiette.
- Thermique des actionneurs et bilan d'énergie. Les pertes cuivre sont calculées par (τ/Km)², avec les Km publiés dans `engineering_catalogue.RESISTANCE_KM` ; les pertes de réducteur sont comptées à part.
- `reboucler()` : la conception est redimensionnée à partir des mesures de la marche simulée.
- Déroulé du pied (talon → pointe, `DEROULE_PIED`) : coût de transport 0,76, autonomie 88 min. Dossier : `/mnt/project-files/simulation-humanoide/dossier_humanoide_deroule/`.
- Film de la marche par un rendu logiciel. Le rendu MuJoCo est impossible dans le cloud (ni OSMesa ni EGL).

### Documentation

Le document maître décrit ces deux parties : §1.57 pour la physique des assemblages, §1.58 pour la dynamique du bipède.

## Reste à faire, par priorité

1. **Escalier.**
   - Ajouter des marches au sol du modèle MuJoCo, avec une hauteur paramétrable (par exemple 17 cm, la hauteur normale d'une marche).
   - Planifier la montée du pied (hauteur de levée supérieure à la marche) et la hauteur du bassin par pas.
   - Mesures : couples de crête du genou et de la hanche à la montée, comparés à l'actionneur choisi.
2. **Bras et manipulation.**
   - Ajouter à `modele_bipede` les bras (épaule à 3 axes, coude), à partir des sous-systèmes de bras du dossier.
   - Saisir et porter une charge (« porte 5 kg avec ses deux bras »).
   - Mesures : couples d'épaule et de coude, ZMP avec la charge, autonomie.
3. **Seuil poussée/poids selon l'usage.**
   - Aujourd'hui il vaut 2. Le rendre dépendant de l'usage : course ou voltige plus de 3, photo ou charge lourde environ 1,7.
   - Chaque valeur doit être sourcée par une recherche web avant d'être codée.
4. **Point de charge et accès à la batterie** (demande de Juan du 6 décembre) : tout objet actif à batterie (robot, drone,
   voiture RC, enceinte) doit avoir un connecteur de charge placé, nécessaire mais discret. Il doit être accessible
   quand l'objet est posé ou au repos (dos ou dessous d'un humanoïde, sous le châssis d'un drone), loin des pièces
   mobiles et des hélices, et protégé des projections. Il faut aussi une trappe ou un accès pour changer la batterie.
   - Choisir le connecteur selon le courant de charge (XT60 jusqu'à 60 A, XT30, barillet DC 5,5 × 2,1, USB-C PD
     jusqu'à 100 W, 240 W en EPR) et le dimensionner, avec la section de câble selon IEC 60364-5-52.
   - Vérifier dans la validation physique que le connecteur reste accessible (gamme de montage et volumes balayés),
     qu'il ne traverse aucune coque, et que la durée de charge est cohérente (C/1 à C/2 pour le Li-ion).
   - Le carénage (fil « Rendre les objets réalistes ») doit le noyer dans une découpe affleurante.
5. **Fixation murale.**
   - Ajouter un catalogue de chevilles (béton, brique, plaque de plâtre) avec leurs charges admissibles publiées, et les comparer à `arrachement_requis_cheville_n`.
7. **Semi-rigide sans PARDISO** : préconditionneur adapté aux ressorts d'interface (voir les pièges).
6. **Autres lois physiques à intégrer**, partout où un objet en relève :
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
  tests_agi/test_engineering_dynamique.py       # 9 tests, environ 2 min
  tests_agi/test_engineering_style.py           # 28 tests, environ 9 min (avion RC)
  tests_agi/test_objets_portes.py tests_agi/test_pivot_sur_arbre.py tests_agi/test_liaisons_dans_les_pieces.py
  tests_agi/test_engineering_conception.py
```

- **Corpus** : `scripts/evaluation/corpus_fidelite_assemblage.py`, environ 25 min. Il a deux cliquets, un géométrique et un physique. « PHY » signale un refus physique réel, pas une régression : c'est le cas du drone colab_0612, à 1,98.
- **Humanoïde complet** : `python application/engineering_conception.py --cahier <cahier.json>` appelle `dy.reboucler`.
- **Désactiver le film** : `AURORA_SANS_FILM=1`.
- **Désactiver la physique** : `AURORA_SANS_PHYSIQUE=1`, qui laisse le verdict géométrique seul.

## Pièges connus

- **Mémoire du cloud** : la machine a 15 Go. Un calcul fin non borné l'a déjà tuée, d'où la borne de 1,25 × 120 k mailles.
- **Durée des calculs dans le cloud** : le conteneur redémarre entre deux tours. Aucun calcul en arrière-plan ne survit ; lance les calculs au premier plan, 10 minutes au plus par commande.
- **Sans PARDISO (macOS, CI)** : les ressorts d'interface des liaisons semi-rigides rendent le système trop mal
  conditionné pour le gradient conjugué + multigrille (plafond de 800 itérations dès la première résolution, test du
  drone au-delà de 45 min). Garder la hiérarchie entre itérations de contact (`resoudre(..., cache=)`) ne suffit pas.
  Au-delà de 40 000 ddl, sans pypardiso, les liaisons restent donc collées, et le rapport le dit (`liaisons_vissees`).
  Le test du drone en PLA passe alors en 7 min environ. Pour retrouver le semi-rigide partout : installer pypardiso, ou
  écrire un préconditionneur qui traite les ressorts d'interface à part (multigrille par bloc, ou complément de Schur
  sur les nœuds dédoublés). C'est la piste 7 ci-dessous.
- **CI GitHub « runtime »** : elle est rouge à la collecte (cv2, numba, shapely absents), sans lien avec ce chantier. flask est absent dans le cloud, donc `test_engineering_api` et `test_route_du_pont…` ne tournent pas.
- **Contact des liaisons** : une liaison par vis dans une lecture est regroupée par paire de pièces (`_dedoubler_liaisons_vissees`). `_vis_de` exclut les inserts, écrous et rondelles.
- **Stabilisateur d'assiette du bipède** : un gain supérieur à 0,5 fait tomber le robot. Le bassin ne doit être bas qu'en double appui.
- **Système** : ne jamais réinstaller de bibliothèque système (apt, micromamba). Le garde-fou le refuse.

## Règles du PC de Juan (si le calcul y passe)

- **Machine** : 30,5 Go de RAM, carte de 16 Go.
- **Calcul lourd** : il passe par `scripts/verrou_lourd.sh`, une file à tickets. Jamais de flock direct, et un seul calcul lourd à la fois.
- **Calcul distant gratuit** (Kaggle 2×T4, Colab) : `scripts/kaggle_lourd.py`.
- **Modèles à garder** : ne jamais supprimer les modèles Ollama utilisés, ni SDXL. Le disque est presque plein ; les suppressions passent par Juan.
- **Chemins de sortie** : donner à Juan le chemin absolu de chaque fichier produit. Dossier humanoïde : `/mnt/project-files/simulation-humanoide/dossier_humanoide_reboucle/`.
